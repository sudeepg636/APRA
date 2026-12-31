"""APRA assistant: one chat entry point that plans, executes and controls the other agents.

Each message:
1. Coordinator classifies it (rules, then the router model) and rewrites follow-ups as standalone
   requests. If something essential is missing it asks ONE question and remembers what it was for.
2. Research tasks (questions about the papers, summaries, comparisons, gap analysis, reports)
   become a ResearchPlan, shown to the user; long ones are confirmed first. The Orchestrator runs
   the plan through the Retrieval, Report Generation and Citation agents with checks, retries,
   a bounded recovery round and checkpoints.
3. Everything else (general questions, memory, web search, ingest, report edits) goes to the
   tool-calling chat agent, which shares the conversation thread.
4. The Coordinator turns the run into the answer: verified text with numbered sources, what was
   removed and why, file paths, or which step failed and why.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from apra.agents.coordinator import Coordinator, match_papers
from apra.schemas.plan import Intent, ResearchPlan


def _doc_hint(chapters) -> str:
    """'rewrite the Introduction section', 'add a table to Background' - named after the document's own sections."""
    first = chapters[0]
    second = chapters[1] if len(chapters) > 1 else chapters[0]
    return f"'rewrite the {first} section', 'add a table to {second}'."


@dataclass
class Turn:
    answer: str
    route: str                         # "chat" | "orchestrator" | "clarification" | "cancelled"
    intent: Optional[Intent] = None
    plan: Optional[ResearchPlan] = None
    run: Optional[object] = None


class APRAAssistant:
    def __init__(self, chat=None, coordinator: Optional[Coordinator] = None, orchestrator=None, log=print):
        if chat is None:
            from apra.chat.agent import ChatAgent
            chat = ChatAgent()
        self.chat = chat
        self.log = log
        self.coord = coordinator or Coordinator(log=log)
        if orchestrator is None:
            from apra.agents.orchestrator import Orchestrator
            orchestrator = Orchestrator(log=log)
        self.orch = orchestrator
        self.pending: Optional[Intent] = None
        self.last: Optional[Turn] = None
        self.mode = "auto"

    mode = "auto"
    pending_discovery = None                   # a shortlist waiting for "download 1,3"
    discovery_followup = None                  # what the user asked for after the download (folder, report)
    pending_report_details = None              # topic of a report waiting for the user's OK on the names
    pending_setup = None                       # a report waiting for 'go' on its setup (type, length, diagrams...)
    pending_choice = None                      # (message, [intent, intent]): "did you mean 1 or 2?"
    pending_question = ""                      # the clarification question last asked (e.g. how many chapters)
    last_answer = None                         # latest cited answer {"question", "data"}, for 'save that finding'
    _followup_chat = False                     # this message is about an item of the last chat answer
    last_question = None                       # {"route": web|papers|chat, "text"}: for 'give it step by step'
    MODES = {"auto": "the Coordinator decides: your papers or general chat",
             "research": "every question is answered from your papers",
             "chat": "questions are answered as general chat; your papers are not searched"}

    def set_mode(self, name: Optional[str]) -> str:
        if not name:
            return (f"Mode: {self.mode} ({self.MODES[self.mode]}).\nSwitch with /mode auto | research | chat; "
                    "for one message start it with ?? (papers) or !! (general chat).")
        name = name.lower()
        if name not in self.MODES:
            return f"Unknown mode '{name}'. Choose: auto, research or chat."
        self.mode = name
        return (f"Mode: {name} - {self.MODES[name]}. Reports, report edits, ingest, files, memory and help work "
                "in every mode.")

    def _in_context(self, text: str, had_pending: bool) -> str:
        """A follow-up made standalone from this session's conversation (user, 2026-12-08: 'expand idea 4' after
        a list, 'how to setup mongosh' after a MongoDB-on-Windows answer): a numbered item of the last answer
        is filled in directly; a message leaning on the conversation is rewritten by the router model."""
        from apra.chat import followup
        from apra.chat.prompt_screen import screen
        if had_pending or text.startswith("/"):
            return text
        try:
            history = self.chat.history(6)
        except Exception:                      # noqa: BLE001 - no checkpointer (tests): the message as it stands
            return text
        last = next((t for role, t in reversed(history) if role == "assistant"), "")
        if not last:
            return text
        ref = followup.numbered_reference(text, last) or followup.named_reference(text, last)
        if ref:
            self.log(f"  (understood as: {ref[:150]})")
            # an item of a chat / web answer is expanded in chat; of a paper answer, the router decides
            if "APRA research answer" not in last and ".pdf" not in last:
                self._followup_chat = True
            return ref
        from apra.chat.intent_match import closeness
        last_exchange = [t for _, t in history[-2:] if t]     # the last question and its answer
        s = screen(text)
        if (s.kind not in ("question", "command", "statement") or s.intent in ("memory", "exit", "save_document")
                or s.paths or s.report_ids or s.pasted or s.has("remember")
                or followup.style_followup(text, (self.last_question or {}).get("text", ""))
                or not followup.leans_on_context(text, lambda t: closeness(t, last_exchange))):
            return text
        from apra.agents.coordinator import RULES
        if not followup.refers_back(text) and any(re.search(p, text.lower()) for _, p in RULES):
            return text                        # 'which papers do I have' is complete ('...does APRA have' -> web)
        new = followup.with_context(text, history, getattr(self.coord, "llm", None))
        if new.strip().lower() != text.strip().lower():
            self.log(f"  (understood as: {new[:150]})")
        return new

    @staticmethod
    def _apply_mode(intent: Intent, mode: str) -> Intent:
        if mode == "research" and intent.intent == "chat":
            return intent.model_copy(update={"intent": "paper_question", "method": "rules"})
        if mode == "chat" and intent.intent == "paper_question":
            return intent.model_copy(update={"intent": "chat", "method": "rules"})
        return intent

    @property
    def debug(self) -> bool:
        return bool(getattr(self.chat, "debug", False))

    @debug.setter
    def debug(self, v: bool) -> None:
        self.chat.debug = v

    def _act(self, intent: Intent, text: str, route: str, handler: Callable[[], str], on_event=None,
             record: Optional[str] = None) -> Turn:
        """A chat action as a one-step Orchestrator run: shown, logged and stoppable like the research runs."""
        from apra.agents.coordinator import action_plan
        from apra.graph.tasks import PENDING_ACTIONS
        on_event = on_event or (lambda *a, **k: None)
        plan = action_plan(intent, text)
        on_event("plan", plan)
        if getattr(self, "orch", None) is None:         # an assistant built without __init__ (tests)
            from apra.agents.orchestrator import Orchestrator
            self.orch = Orchestrator(log=getattr(self, "log", print))
        PENDING_ACTIONS[plan.request.request_id] = handler
        try:
            run = self.orch.run(plan, on_event=on_event)
        finally:
            PENDING_ACTIONS.pop(plan.request.request_id, None)
        data = (run.final or {}).get("data") or {}
        answer = (data["answer"] or "Done, nothing to report.") if "answer" in data else self.compose(plan, run)
        self.chat.record(record or text, answer)
        turn = Turn(answer, route, intent, plan, run)
        return turn if record else self._keep(turn)

    def edit_report(self, report_id: str, text: str, on_event=None) -> Turn:
        """Report Studio's chat: every message is a change to this one report (rules, then the model)."""
        from apra.chat.report_edits import handle_report_edit
        from apra.reports.report_editor import EditError, ReportEditor
        llm = getattr(self.coord, "llm", None)
        try:
            ed = ReportEditor(report_id, llm=llm, log=self.log)
        except EditError as e:
            return Turn(str(e), "report_edit")
        from apra.agents.coordinator import MAKE_SLIDES
        note = f"(Report Studio, {ed.dir.name}) {text}"
        if re.search(MAKE_SLIDES, text, re.I):         # Stage X4: slides of this report, not an edit
            return self._act(Intent(intent="make_slides", request=text), text, "make_slides",
                             lambda: self.make_slides(f"{text} {ed.dir.name}"), on_event, record=note)
        return self._act(Intent(intent="report_edit", request=text), text, "report_edit",
                         lambda: handle_report_edit(text, llm=llm, log=self.log, editor=ed), on_event, record=note)

    # ---------------------------------------------------------------- one turn
    def ask(self, text: str, confirm: Optional[Callable[[ResearchPlan], bool]] = None,
            on_event: Optional[Callable[..., None]] = None, start: Optional[Intent] = None) -> Turn:
        """start: a report already set up (Report Studio) - no screening or routing, straight to review and plan."""
        on_event = on_event or (lambda *a, **k: None)
        t = text.strip()
        m = re.fullmatch(r"(?i)/mode(?:\s+(\S+))?", t)
        if m:
            return self._keep(Turn(self.set_mode(m.group(1)), "mode"))
        mode = self.mode
        if t.startswith("??") or t.startswith("!!"):  # one message in research / chat mode
            mode, text = ("research" if t.startswith("??") else "chat"), t[2:].strip()
        preset: Optional[Intent] = start
        if start is not None:                      # Report Studio replaces whatever chat was waiting for
            self.pending = self.pending_setup = self.pending_report_details = self.pending_discovery = None
            self.pending_choice = None
        fresh = False                              # a new request (not a reply): reports first show their setup
        if self.pending_setup is not None:         # the reply to the report setup
            from apra.chat import report_setup
            base, self.pending_setup = self.pending_setup, None
            chosen, problem = report_setup.apply(base, text, sorted(self.coord.library()))
            if chosen is None:
                answer = "OK, no report. Ask me anything else."
                self.chat.record(text, answer)
                return self._keep(Turn(answer, "report_setup"))
            if problem and not problem.startswith("I did not catch"):
                self.pending_setup = base
                self.chat.record(text, problem)
                return self._keep(Turn(problem, "report_setup", base))
            if not problem:
                preset = chosen
            # no choice in the reply: it is a new message, the report is dropped
        if self.pending_report_details is not None:   # the reply to "check the names before the report"
            topic, self.pending_report_details = self.pending_report_details, None
            preset, answer = self._report_after_discovery(topic, text)
            if answer:
                self.chat.record(text, answer)
                return self._keep(Turn(answer, "report_details"))
        if self.pending_discovery is not None:     # the reply to a shortlist: which papers to download
            from apra.chat.discovery_chat import parse_approval
            run, self.pending_discovery = self.pending_discovery, None
            picks = parse_approval(text, len(run.shortlist))
            if picks is not None:
                answer = self.acquire_papers(run, picks, on_event)
                if picks and len(picks) < len(run.shortlist) and self.pending_report_details is None:
                    self.pending_discovery = run       # the list stays open: "download 1", then "download 4"
                    answer += "\n\nThe list is still open: reply 'download <numbers>' for more, or 'cancel'."
                self.chat.record(text, answer)
                return self._keep(Turn(answer, "acquire"))
        if self.pending_choice is not None:        # the reply to "did you mean 1 or 2?"
            (orig, options), self.pending_choice = self.pending_choice, None
            from apra.chat.intent_match import choice
            pick = choice(text, options)
            if pick:                               # else: a new message, the question is dropped
                text, preset, fresh = orig, self.coord.intent_for(orig, pick), True
        had_pending = self.pending is not None
        raw = text                                 # before the follow-up rewrite ("realm.pdf" -> "the paper titled ...")
        intent = preset or self._resolve_pending(text)
        if intent is None:
            self._followup_chat = False
            on_event("phase", {"agent": "coordinator", "text": "Reading your message with the conversation so far"})
            text = self._in_context(text, had_pending)
            if self._followup_chat:
                intent = Intent(intent="chat", request=text, method="rules")
        if intent is None:
            # prompt screening: what kind of message this is and what the user wants, before any routing
            from apra.chat.prompt_screen import screen
            s = screen(text, pending=had_pending)
            on_event("screen", s)
            if self.debug:
                self.log("Understood as: " + s.summary())
            answer = ""
            if had_pending and s.kind == "reply" and re.match(r"(?i)^\W*(cancel|stop|skip|no|nope|none)\W*$",
                                                              s.instruction):
                answer = "OK, cancelled."
            elif s.intent == "exit":
                answer = "Goodbye. (Type /exit to close APRA.)"
            elif s.intent == "no_pending":
                answer = ("Nothing is waiting for an answer right now, so there is nothing to "
                          f"'{s.instruction}'. Tell me what you would like to do - for example 'find papers on "
                          "<topic>' or 'write a project report on <topic>'.")
            elif s.intent == "save_document":
                answer = self.save_document(s)
            elif s.intent == "save_answer":
                answer = self.save_answer(s)
            if answer:
                self.chat.record(text[:2000], answer)
                return self._keep(Turn(answer, "screen"))
            turn, intent = self._style_followup(text, had_pending, on_event)
            if turn is not None:
                return turn
            if intent is None:
                from apra.chat.report_setup import DRAFT
                m = DRAFT.match(raw) or DRAFT.match(text)
                intent = (Intent(intent="literature_survey", request=text, topic=m.group(1), method="rules") if m
                          else self.coord.classify(text, self.chat.history(6), screened=s))
                fresh = True
        if intent.choices:                         # two actions about as likely: ask, never guess
            from apra.chat.intent_match import LABELS
            self.pending_choice = (text, list(intent.choices))
            q = ("I'm not sure which of these you mean:\n"
                 + "\n".join(f"{n}. {LABELS.get(c, c)}" for n, c in enumerate(intent.choices, 1))
                 + "\n\nReply 1 or 2, or say it another way.")
            self.chat.record(text, q)
            return self._keep(Turn(q, "choose", intent))
        if intent.intent in ("chat", "project"):   # "what is my final year project?" -> the saved fact
            from apra.chat.memory_handler import memory_answer
            known = memory_answer(text)
            if known:
                self.chat.record(text, known)
                return self._keep(Turn(known, "memory", intent))
        intent = self._apply_mode(intent, mode)
        on_event("intent", intent)
        from apra.chat import report_setup
        if fresh and intent.intent in report_setup.REPORT_INTENTS:   # a long job: show its setup, wait for 'go'
            self.pending_setup = report_setup.initial(intent, raw, sorted(self.coord.library()))
            q = report_setup.question(self.pending_setup, sorted(self.coord.library()))
            self.chat.record(text, q)
            return self._keep(Turn(q, "report_setup", intent))
        if intent.is_research and hasattr(self.coord, "review"):
            intent, question = self.coord.review(intent)
        else:
            question = self.coord.clarification(intent)
        if question:
            self.pending = intent if intent.intent in ("project_report", "literature_survey",
                                                       "summarize_paper", "write_document") else None
            self.pending_question = question
            self.chat.record(text, question)
            return self._keep(Turn(question, "clarification", intent))
        if intent.intent == "help":            # facts about APRA itself: never invented by the chat model
            answer = self.capabilities(text)
            self.chat.record(text, answer)
            return self._keep(Turn(answer, "help", intent))
        if intent.intent == "list_papers":     # deterministic: the tool agent overflowed after a long answer
            from apra.tools.retrieval.corpus import list_indexed_pdfs
            return self._act(intent, text, "list_papers", list_indexed_pdfs, on_event)
        if intent.intent == "ingest":          # deterministic: no need for the chat model to pick a tool
            return self._act(intent, text, "ingest", lambda: self.ingest(text, on_event), on_event)
        if intent.intent == "similarity_check":    # Stage X1: wording kept from the cited papers
            return self._act(intent, text, "similarity_check", lambda: self.similarity(text), on_event)
        if intent.intent == "make_slides":     # Stage X4: a PPTX from a report, filled without the model
            return self._act(intent, text, "make_slides", lambda: self.make_slides(text), on_event)
        if intent.intent == "discover":        # Stage G: search scholarly providers, show a shortlist, wait
            return self._act(intent, text, "discover", lambda: self.discover_papers(text), on_event)
        if intent.intent == "memory":          # deterministic: newer facts replace older ones
            from apra.chat.memory_handler import handle_memory
            return self._act(intent, text, "memory", lambda: handle_memory(text, last_answer=self.last_answer),
                             on_event)
        if intent.intent == "project":         # the user's own project: its brief + documents, not the papers
            from apra.chat.project_qa import answer_about_project
            project = self.coord.project_named(text) or {"title": intent.topic}
            self.log(f"Reading your saved documents for '{project.get('title')}'...")
            answer = answer_about_project(text, project)
            self.chat.record(text, answer)
            return self._keep(Turn(answer, "project", intent))
        if intent.intent == "chat":
            from apra.chat.agent import is_web_search_request
            from apra.chat.web_answer import needs_web
            if is_web_search_request(text) or needs_web(text):   # facts that change: the model's knowledge is old
                intent = intent.model_copy(update={"intent": "web_search"})
        if intent.intent == "web_search":      # compact, filtered results: the tool dump overflowed the context
            from apra.chat.web_answer import answer_from_web
            query = text
            if intent.method == "llm" and intent.request.strip() and intent.request.strip() != text.strip():
                query = intent.request.strip()  # the Coordinator's standalone rewrite ("it" -> what it is)
            self.last_question = {"route": "web", "text": query}
            return self._act(intent.model_copy(update={"intent": "web_search"}), text, "web",
                             lambda: answer_from_web(query, log=self.log), on_event)
        if intent.intent == "file":            # a path the user named: read it and answer from its content
            from apra.chat.file_reader import answer_about_files
            self.log("Reading the file(s) you named...")
            answer = answer_about_files(text)
            self.chat.record(text, answer)
            return self._keep(Turn(answer, "file", intent))
        if intent.intent == "report_edit":     # deterministic: the chat model tended to refuse instead of editing
            from apra.chat.report_edits import handle_report_edit
            return self._act(intent, text, "report_edit",
                             lambda: handle_report_edit(text, llm=getattr(self.coord, "llm", None), log=self.log),
                             on_event)
        if not intent.is_research:
            on_event("phase", {"agent": "chat", "text": "Writing the answer"})
            from apra.chat.memory_handler import memory_context
            context, used = memory_context(text)          # user's choice: saved memory is used in chat
            from apra.chat.prompt_screen import asks_ideas
            try:
                if intent.intent == "chat" and (asks_ideas(text) or self._followup_chat):
                    answer = (self.chat.expand_answer(text, context) if self._followup_chat
                              else self.chat.ideas_answer(text, context))
                    self.chat.record(text, answer)
                else:
                    answer = ((self.chat.ask(text, context=context) if context else self.chat.ask(text))
                              or self.chat.general_answer(intent.request, papers_searched=False))
            except Exception as e:            # noqa: BLE001 - e.g. a web tool result overflowed the 4k context
                self.log(f"(chat agent failed: {str(e)[:90]}; answering directly)")
                from apra.chat.web_answer import answer_from_web
                if re.search(r"(?i)\b(search|web|online|latest|current)\b", text):
                    answer = answer_from_web(text, log=self.log)
                    self.last_question = {"route": "web", "text": text}
                    self.chat.record(text, answer)
                    return self._keep(Turn(answer, "web", intent))
                answer = self.chat.general_answer(intent.request, papers_searched=False)
            if answer and used:
                answer += "\n\n(Used from memory: " + ", ".join(f"#{m.id}" for m in used) + ")"
            if intent.intent == "chat" and len(text.split()) >= 3:
                self.last_question = {"route": "chat", "text": text}
            return self._keep(Turn(answer or "I could not produce an answer.", "chat", intent))

        plan = self.coord.plan(intent)
        on_event("plan", plan)
        if confirm is not None and plan.estimated_minutes >= 1 and not confirm(plan):
            msg = "Cancelled. Nothing was run."
            self.chat.record(text, msg)
            return self._keep(Turn(msg, "cancelled", intent, plan))
        run = self.orch.run(plan, on_event=lambda kind, t: on_event(kind, t))
        on_event("phase", {"agent": "coordinator", "text": "Putting the answer together from the verified results"})
        answer = self.compose(plan, run)
        self.chat.record(text, answer)
        return self._keep(Turn(answer, "orchestrator", intent, plan, run))

    def _style_followup(self, text: str, had_pending: bool, on_event) -> Tuple[Optional[Turn], Optional[Intent]]:
        """'give step by step answer bro' after a question: answer that question again, by the same route, in
        the form asked (user, 2026-12-08). -> (finished turn, None) for web/chat, (None, paper intent) for
        papers (it goes through the plan), (None, None) when this is not such a follow-up."""
        from apra.chat.followup import restate, style_followup
        last = self.last_question
        style = style_followup(text, last["text"]) if last and not had_pending else None
        if not style:
            return None, None
        self.log(f"(follow-up: answering '{last['text'][:80]}' again - {style})")
        if last["route"] == "papers":
            return None, Intent(intent="paper_question", request=restate(last["text"], style), method="rules")
        if last["route"] == "web":
            from apra.chat.web_answer import answer_from_web
            answer = answer_from_web(last["text"], log=self.log, style=style)
            self.chat.record(text, answer)
            return self._keep(Turn(answer, "web", Intent(intent="web_search", request=last["text"],
                                                          method="rules"))), None
        answer = self.chat.ask(restate(last["text"], style)) or "I could not produce an answer."
        return self._keep(Turn(answer, "chat", Intent(intent="chat", request=last["text"], method="rules"))), None

    def resume(self, request_id: str, on_event=None) -> Turn:
        from apra.schemas.plan import ResearchPlan as RP
        run = self.orch.resume(request_id, on_event=on_event)
        plan = RP.model_validate_json((run.run_dir / "plan.json").read_text(encoding="utf-8"))
        return self._keep(Turn(self.compose(plan, run), "orchestrator", plan.intent, plan, run))

    def _keep(self, t: Turn) -> Turn:
        self.last = t
        return t

    def save_document(self, s) -> str:
        """'remember this as my final year project # APRA ... (a pasted specification)': keep the document as
        a project document (reports and project questions read it), never as one huge memory fact."""
        from apra import config
        from apra.agents.report_generation import load_projects, register_project
        title = s.pasted_title or "My project"
        slug = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")[:60] or "document"
        folder = config.DATA_DIR / "user_documents"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{slug}.md"
        path.write_text(s.pasted, encoding="utf-8")
        try:
            rel = str(path.relative_to(config.ROOT_DIR))
        except ValueError:
            rel = str(path)
        short = re.split(r"\s+[-—:]\s+", title)[0].strip()
        old = next((p for p in load_projects() if p.get("title", "").lower() == title.lower()
                    or short.lower() in [a.lower() for a in p.get("aliases", [])]), None)
        project = dict(old) if old else {"title": title, "aliases": [short] if short != title else [], "brief": ""}
        project["documents"] = list(dict.fromkeys(project.get("documents", []) + [rel]))
        register_project(project)
        lines = [f"Saved the document you pasted ({len(s.pasted):,} characters) as {path}.",
                 f"It is now a project document of '{project['title']}': reports and questions about that "
                 "project will read it."]
        if re.search(r"(?i)\b(final[- ]year project|my project|major project)\b", s.instruction):
            from apra.chat.memory_handler import handle_memory
            lines.append(handle_memory(f"remember that my final year project is {short}"))
        return "\n".join(lines)

    def save_answer(self, s) -> str:
        """The last answer (or, with 'conversation' / 'chat' / 'everything', the whole session) as a .md / .txt
        file named after its title, in outputs/notes or a folder the message names."""
        from pathlib import Path
        from apra import config
        from apra.chat.prompt_screen import SAVE_FILE
        from apra.chat import sessions
        try:
            turns = self.chat.history(40)
        except Exception:                          # noqa: BLE001
            turns = []
        answers = [t for role, t in turns if role == "assistant"]
        if not answers:
            return "There is no answer in this conversation to save yet."
        whole = re.search(r"(?i)\b(conversation|chat|session|everything|whole)\b", s.instruction)
        if whole:
            body = "\n\n".join(f"**{'You' if role == 'user' else 'APRA'}:** {t}" for role, t in turns)
        else:
            body = answers[-1]
        m = (re.search(r"(?m)^#\s+(.+)$", body) or re.search(r"\*\*[\"“]?([^*\"”\n]{4,80}?)[\"”]?\*\*", body)
             or re.search(r"(?m)^#{2,3}\s+(.+)$", body))
        from apra.chat.followup import list_items
        if len(list_items(body)) >= 3:         # a list of ideas / topics: named after what was asked, not item 1
            m = None
        asked = [t for role, t in turns if role == "user" and not SAVE_FILE.search(t.lower())]
        title = m.group(1) if m else (asked[-1] if asked else "APRA answer")
        title = re.sub(r"\s*\(item \d+ of your previous answer.*$", "", title, flags=re.S)   # 'expand idea 4' text
        title = re.sub(r'^(expand|explain|elaborate( on)?)\s+"?|"$', "", title, flags=re.I)
        title = re.sub(r"\s+", " ", title).strip(" :#*\"")[:70] or "APRA answer"
        ext = ".txt" if re.search(r"(?i)\b(txt|text file)\b", s.instruction) else ".md"
        folder = next((Path(p) for p in s.paths if Path(p).is_dir()), config.OUTPUT_DIR / "notes")
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")[:60] or "answer"
        path, n = folder / f"{slug}{ext}", 2
        while path.exists():
            path, n = folder / f"{slug}_{n}{ext}", n + 1
        path.write_text((f"# {title}\n\n" if ext == ".md" and not body.lstrip().startswith("#") else "") + body + "\n",
                        encoding="utf-8")
        sessions.add_output("Saved answer", title, path)
        return (f"Saved {'this conversation' if whole else 'the last answer'} ({len(body.split()):,} words) "
                f"as {path}")

    @staticmethod
    def _report_folder(text: str):
        """The folder of the report the message names (folder path or report id), else the latest one."""
        from apra.chat.file_reader import find_paths
        from apra.reports.report_editor import resolve_report
        folder = next((p for p in find_paths(text) if p.is_dir() and (p / "research_report.json").exists()), None)
        if folder is None:
            rid = next((w for w in re.findall(r"\b[\w.-]*(?:RPT-\d{8}-\w+|_\d{4}-\d{2}-\d{2}(?:_\d+)?)\b", text)),
                       "latest")
            folder = resolve_report(rid)            # EditError when there is none
        return folder

    def make_slides(self, text: str) -> str:
        """Stage X4: slides from the latest (or named) report, in the template the message names."""
        from apra.reports import slides
        from apra.reports.report_editor import EditError
        try:
            folder = self._report_folder(text)
        except EditError as e:
            return str(e)
        if not (folder / "report_spec.json").exists():
            return f"{folder.name} has no report_spec.json; slides are made from a generated report."
        name = slides.pick_template(text)
        self.log(f"Building slides from {folder.name} with the '{name}' template...")
        path = slides.build(folder, name)
        from pptx import Presentation
        count = len(Presentation(str(path)).slides)
        from apra.chat import sessions
        sessions.add_output("Slides", f"{folder.name}: {count} slides ({name})", path)
        others = [t for t in slides.templates() if t != name]
        return (f"Slides ready: {count} slides, template '{name}'.\n{path}"
                + (f"\nOther templates: {', '.join(others)} (say 'make slides using {others[0]}')." if others else ""))

    def similarity(self, text: str) -> str:
        """The latest report or document, or the one the message names (folder path or report id)."""
        from apra.reports.report_editor import EditError
        from apra.schemas.report import ResearchReport
        from apra.verification.similarity import check_report, save, summary
        try:
            folder = self._report_folder(text)
        except EditError as e:
            return str(e)
        path = folder / "research_report.json"
        if not path.exists():
            return f"{folder.name} has no research_report.json to check."
        report = ResearchReport.model_validate_json(path.read_text(encoding="utf-8"))
        online = not re.search(r"(?i)\b(offline|local(ly)?|no web|without (the )?(web|internet))\b", text)
        self.log(f"Checking '{report.title}': wording and paraphrase against your indexed papers"
                 + (", then OpenAlex and the web (a few minutes; short phrases are sent to them)" if online else ""))
        res = check_report(report, online_check=online, log=self.log)
        path = save(res, folder, report.title)
        from apra.chat import sessions
        sessions.add_output("Plagiarism check", f"{report.title}: {res.index}%", path)
        return f"{folder.name}\n" + summary(res, path=path)

    def _resolve_pending(self, text: str) -> Optional[Intent]:
        """The answer to the last clarification question, if this message is one."""
        p, self.pending = self.pending, None
        if p is None:
            return None
        t = text.strip()
        if p.intent == "project_report" and p.draft_brief and not p.brief:   # answer to APRA's drafted brief
            from apra.reports.brief_draft import OK_RE, revise_brief
            from apra.chat.report_setup import skipped_papers
            skip = skipped_papers(t, self.coord.library())
            if skip:                                           # "ok but don't use realm.pdf": approve, leave it out
                p = p.model_copy(update={"excluded_papers": list(dict.fromkeys(list(p.excluded_papers) + skip)),
                                         "papers": [x for x in p.papers if x not in skip]})
            if OK_RE.match(t) or (skip and re.match(r"(?i)^\W*(ok(ay)?|yes|yeah|fine|good|looks good|go ahead|"
                                                    r"proceed|approved?)\b", t)):
                try:                                           # the next report on it needs no brief
                    from apra.agents.report_generation import load_projects, register_project
                    title = p.topic or p.request[:120]
                    old = next((x for x in load_projects() if x.get("title", "").lower() == title.lower()), None)
                    register_project({**(old or {"title": title, "aliases": []}), "brief": p.draft_brief,
                                      "brief_drafted": True})
                except Exception as e:                         # noqa: BLE001
                    self.log(f"(brief not saved to the project: {str(e)[:80]})")
                return p.model_copy(update={"brief": p.draft_brief, "brief_drafted": True, "draft_brief": "",
                                            "method": "clarification"})
            if skip and len(t.split()) <= 12:
                return p.model_copy(update={"method": "clarification"})
            if not re.search(r"[A-Za-z]:[\\/]", t):          # a path: handled below as a project document
                if len(t.split()) >= 60:                       # the user's own brief
                    return p.model_copy(update={"brief": t, "draft_brief": "", "method": "clarification"})
                try:                                           # changes: revise and show again
                    revised = revise_brief(p.draft_brief, t, self.coord.llm)
                except Exception as e:                         # noqa: BLE001
                    self.log(f"(brief not revised: {str(e)[:80]})")
                    revised = ""
                if revised:
                    return p.model_copy(update={"draft_brief": revised, "method": "clarification"})
        if p.intent == "project_report" and p.chapters is None:     # answer to "how many chapters?"
            from apra.agents.coordinator import chapter_count
            m = re.fullmatch(r"(?i)\W*(\d{1,2}|all)\W*(chapters?)?\W*", t)
            n = (99 if m.group(1).lower() == "all" else int(m.group(1))) if m else chapter_count(t)
            asked = (getattr(self, "pending_question", "") or "").startswith("Your template")
            if not n and asked and re.fullmatch(r"(?i)\W*(yes|ok|okay|go ahead|proceed|continue|default)\W*", t):
                n = 4                                             # "go ahead" to the chapters question
            if n:
                return p.model_copy(update={"chapters": n, "method": "clarification"})
        if p.intent == "write_document":
            if re.fullmatch(r"(?i)(yes|ok|okay|continue|go ahead|proceed)( anyway)?[.!]?", t):
                return p.model_copy(update={"continue_anyway": True, "excluded_papers": [], "papers": [],
                                            "method": "clarification"})
            if len(t.split()) >= 15:
                return p.model_copy(update={"brief": t, "method": "clarification"})
        if p.intent in ("project_report", "literature_survey"):
            if re.fullmatch(r"(?i)(yes|ok|okay|continue|go ahead|proceed)( anyway)?[.!]?", t):
                return p.model_copy(update={"continue_anyway": True, "excluded_papers": [],
                                            "method": "clarification"})
            paths = [x.rstrip(".,;)") for x in re.findall(r"[A-Za-z]:[\\/][^\s\"'<>|]+", t)]
            files = [x for x in paths if Path(x).is_file()]
            folders = [x for x in paths if Path(x).is_dir()]
            if files or folders:
                return p.model_copy(update={"documents": p.documents + files, "method": "clarification",
                                            "image_folder": folders[0] if folders else p.image_folder})
            if p.intent == "project_report" and len(t.split()) >= 15:
                return p.model_copy(update={"brief": t, "method": "clarification"})
        if p.intent == "summarize_paper":
            lib = sorted(self.coord.library())
            t = text.strip()
            papers = [lib[int(t) - 1]] if t.isdigit() and 0 < int(t) <= len(lib) else match_papers([t], t, lib)
            if len(papers) == 1:
                return p.model_copy(update={"papers": papers, "method": "clarification"})
        return None                                         # something else: classify it normally

    # ---------------------------------------------------------------- help
    def capabilities(self, text: str = "") -> str:
        """'help' -> overview with the live state; 'help memory' / 'how do i use memory' -> that topic
        (apra/chat/manual.py, the same text as docs/APRA_USER_MANUAL.md). Fixed text: always true."""
        from apra.chat import manual
        cmd = re.search(r"/([a-z]+)", text.lower()) if text else None
        if cmd:                                # 'what does /trace do?': that command's line
            rows = [(k, v) for k, v in manual.TOPICS["modes"]["entries"] if re.search(rf"/{cmd.group(1)}\b", k)]
            if rows:
                return "\n".join(f"{k}: {v}" for k, v in rows) + "\n(All commands: help modes)"
        topic = manual.topic_of(text) if text else None
        if topic:
            return manual.topic_text(topic)
        try:
            lib = self.coord.library()
        except Exception:                     # noqa: BLE001
            lib = []
        try:
            from apra.reports.report_editor import list_reports
            last = list_reports(1)
        except Exception:                     # noqa: BLE001
            last = []
        state = [f"Mode: {self.mode} (/mode auto|research|chat).",
                 f"Papers: {len(lib)} indexed" + (f" ({', '.join(lib[:6])}{', ...' if len(lib) > 6 else ''})"
                                                  if lib else " - none yet")]
        if last:
            state.append(f"Latest report: {last[0].get('name', last[0]['id'])} - {last[0]['title']}")
        return manual.overview(state)

    # ---------------------------------------------------------------- ingest
    # ---------------------------------------------------------------- discovery (Stage G)
    def discover_papers(self, text: str, discover=None) -> str:
        from apra.chat.discovery_chat import parse_followup, parse_request, render_shortlist
        topic, criteria = parse_request(text)
        if len(topic) < 3:
            return ("Which topic should I search for? For example: find papers on retrieval augmented generation "
                    "since 2021 (open access only).")
        if discover is None:
            from apra.agents.discovery import discover
        self.log(f"Looking for papers on '{topic}' (OpenAlex, arXiv, Semantic Scholar)...")
        try:
            run = discover(topic, criteria, llm=getattr(self.coord, "llm", None), log=self.log)
        except Exception as e:                    # noqa: BLE001
            return f"The paper search failed ({str(e)[:150]}). Check the internet connection and try again."
        follow = parse_followup(text)
        out = render_shortlist(run)
        if run.shortlist:
            self.pending_discovery, self.discovery_followup = run, follow
            after = []
            if follow["folder"]:
                after.append("put this topic's papers in " + ("their own folder" if follow["folder"] == "new"
                                                              else follow["folder"]))
            if follow["report"]:
                after.append("show you the names for the report (students, guide ...) and wait for your OK "
                             "before writing it")
            if after:
                out += "\nAfter the download I will " + ", then ".join(after) + "."
        return out

    def _report_after_discovery(self, topic: str, text: str):
        """-> (report intent to run, None) | (None, answer) | (None, None) when the message is something else."""
        from apra.chat.report_details import parse, reply_kind
        kind = reply_kind(text)
        if kind == "stop":
            return None, "OK, no report. The papers are in your library; ask for a report on them any time."
        if kind == "other":
            return None, None
        from apra.agents.report_generation import load_profile
        changes = parse(text, load_profile()) or {}
        survey = bool(re.search(r"(?i)\bsurvey\b", text))
        name = "literature_survey" if survey else "project_report"
        req = f'i need a {"literature survey" if survey else "vtu project"} report on topic "{topic}"'
        intent = self.coord._report_intent(req, name, "clarification")
        intent = intent.model_copy(update={"topic": topic, "detail_changes": {**intent.detail_changes, **changes}})
        return intent, None

    def acquire_papers(self, run, picks, on_event=None, acquire=None, indexer=None) -> str:
        from apra.chat.discovery_chat import render_acquisition
        follow, self.discovery_followup = self.discovery_followup or {}, None
        if not picks:
            return "OK, nothing was downloaded" + (" and no report started." if follow.get("report") else ".")
        if acquire is None:
            from apra.agents.discovery import acquire
        self.log(f"Getting {len(picks)} paper(s): open-access PDFs only...")
        results = acquire(run, picks, log=self.log)
        indexed = ""
        if any(r.status == "downloaded" for r in results):
            indexed = self.ingest("", on_event, indexer=indexer)
        out = render_acquisition(results, indexed)
        held = [r.filename for r in results if r.filename]
        if follow.get("folder") and held:
            from apra.tools.acquisition.library import collection_dir, link_into
            folder = collection_dir(run.topic) if follow["folder"] == "new" else Path(follow["folder"])
            try:
                linked = link_into(held, folder)
                out += f"\n\nThis topic's {len(linked)} paper(s) are also in their own folder: {folder}"
            except OSError as e:
                out += f"\n\n(Could not fill the folder {folder}: {str(e)[:100]})"
        if follow.get("report") and held:
            from apra.agents.report_generation import load_profile
            from apra.chat.report_details import show
            self.pending_report_details = run.topic
            out += (f"\n\nBefore I write the report on \"{run.topic}\", check the names (from "
                    f"report_profile.json):\n{show(load_profile())}\n"
                    "Reply with what changes, for example:\n"
                    "  students are Ravi K 1AB23CS010, Anu S 1AB23CS011; guide is Dr. Meena R, Associate Professor\n"
                    "or 'go ahead' to use these names, or 'no report'. New names are also saved for later reports. "
                    "It will be a VTU project report (say 'survey report' for a literature survey instead).")
        elif follow.get("report"):
            out += "\n\nNo paper could be downloaded, so I have not started the report."
        return out

    def ingest(self, text: str, on_event=None, indexer=None) -> str:
        """Copy the PDFs from any folder/file the message names into the library (originals untouched),
        then index the library. Re-running is safe: unchanged chunks are not embedded again."""
        import shutil
        from apra import config
        paths = [Path(p.rstrip(".,;:)'\"")) for p in re.findall(r"[A-Za-z]:[\\/][^\s\"'<>|]+", text)]
        found = []
        for p in paths:
            if p.is_dir():
                found += sorted(p.glob("*.pdf"))
            elif p.is_file() and p.suffix.lower() == ".pdf":
                found.append(p)
            else:
                return f"I cannot find {p}. Check the path and send it again."
        if paths and not found:
            return f"There are no PDF files in {', '.join(map(str, paths))}."
        config.PAPERS_DIR.mkdir(parents=True, exist_ok=True)
        copied = []
        for f in found:
            dest = config.PAPERS_DIR / f.name
            if not dest.exists() or dest.stat().st_size != f.stat().st_size:
                shutil.copy2(f, dest)
                copied.append(f.name)
        if indexer is None:
            from apra.tools.retrieval.indexing import ingest_pdfs as indexer
        self.log(f"Indexing the papers in {config.PAPERS_DIR} (this can take a few minutes)...")
        raw = indexer()
        ready = re.findall(r"Ready: (\S+\.pdf)\s*\n\s*Pages: (\d+).*?Indexed pieces: (\d+)", raw)
        failed = re.findall(r"Failed to process (\S+\.pdf): (.+)", raw)
        new = {f.name for f in found}
        lines = []
        if copied:
            lines.append(f"Copied {len(copied)} PDF(s) into {config.PAPERS_DIR}: {', '.join(copied)}")
        elif found:
            lines.append(f"The {len(found)} PDF(s) were already in the library; re-checked the index.")
        lines.append("Indexed:" if ready else "Nothing was indexed.")
        lines += [f"  {n}: {p} pages, {c} passages" + ("  (new)" if n in new else "") for n, p, c in ready]
        if failed:
            lines.append("Failed (run the same request again to retry; finished passages are kept):")
            lines += [f"  {n}: {why[:160]}" for n, why in failed]
        if ready:
            lines.append("You can now ask questions about them or ask for a report; papers unrelated to a "
                         "report's topic are left out of its Literature Survey automatically.")
        return "\n".join(lines)

    # ---------------------------------------------------------------- the answer
    def compose(self, plan: ResearchPlan, run) -> str:
        it = plan.intent.intent
        failed = [t for t in run.tasks if t["status"] in ("failed", "blocked")]
        if run.status == "failed" or run.final is None:
            why = "; ".join(f"{t['description']}: {t['details'] or t['status']}" for t in failed) or "unknown"
            return (f"I could not complete this ({plan.deliverable}). Failed step(s): {why}\n"
                    f"Run log: {run.run_dir}")
        data = run.final["data"]
        if it in ("paper_question", "research_gaps") or "paragraphs" in data:   # a cited answer, also summaries
            return self._compose_answer(plan, run, data)
        if it == "analyse_papers":
            return (f"Research analysis done (status: {run.status}). Paper statements are cited with page and "
                    f"source id; APRA's own inferences and suggestions are labelled.\n\n"
                    f"{data.get('preview', '').rstrip()}\n\nFull analysis: {data.get('path')}\n"
                    f"Structured data (for documents built on it): {data.get('json')}")
        if data.get("chat") is not None:        # a summary written for the chat
            self.last_question = {"route": "papers", "text": plan.intent.request}
            return data["chat"] + ("\n\nSources:\n" + "\n".join(f"  {s}" for s in data["sources"])
                                   if data.get("sources") else "")
        if it in ("summarize_paper", "compare_papers"):
            head = "Summary" if it == "summarize_paper" else "Comparison"
            return (f"{head} written from verified facts only (status: {run.status}).\n\n"
                    f"{data.get('preview', '')[:1200].rstrip()}\n...\n\nFull text: {data.get('path')}")
        # reports
        files = "\n".join(f"  {p}" for _, p in data.get("files", []))
        bad = data.get("failed_checks") or []
        stats = data.get("stats") or {}
        extra = ""
        if stats:
            extra += ("Content: " + ", ".join(f"{v} {k}" for k, v in stats.items()) + "\n")
        changes = plan.intent.detail_changes
        if changes:
            extra += ("Front matter updated (also saved to report_profile.json): " + ", ".join(
                f"{k} = {v['name']}, {v.get('designation', '')}" if isinstance(v, dict) else f"{k} = {v}"
                for k, v in changes.items()) + "\n")
        if plan.intent.excluded_papers:
            extra += f"Papers left out: {', '.join(plan.intent.excluded_papers)}\n"
        for w in data.get("warnings") or []:
            extra += f"Warning: {w}\n"
        what = data.get("document_type") or "Report"
        return (f"{what} '{data.get('name') or data.get('report_id')}' written (status: {data.get('status')}, evidence gate: "
                f"{data.get('gate')}).\nFiles:\n{files}\n" + extra
                + (f"Checks that failed: {bad}\n" if bad else "All document checks passed.\n")
                + "".join(f"Similarity: {d}\n" for n, _, d in data.get("checks") or [] if n == "similarity")
                + ("You can now change it here, e.g. "
                   + _doc_hint(data.get("chapters") or ["Overview", "Key Findings"])
                   if data.get("document_type") else
                   "You can now change it here, e.g. 'change the guide to ...', 'add a flowchart to System Design'."))

    def _compose_answer(self, plan: ResearchPlan, run, data: dict) -> str:
        from apra.reports.grounded_answer import Passage, Verified, render_answer
        passages = [Passage(**p) for p in data["passages"]]
        v = Verified(paragraphs=data["paragraphs"], kept=data["kept"], cited_kept=data["cited_kept"],
                     removed=[tuple(x) for x in data["removed"]], used=data["used"], answered=data["answered"])
        if data["status"] == "unverified":
            v.nli_available = False
        text, sources = render_answer(v, passages)
        self.last_answer = {"question": plan.intent.request, "data": data}
        self.last_question = {"route": "papers", "text": plan.intent.request}
        lines: List[str] = []
        if v.cited_kept == 0:
            lines.append("Your indexed papers do not answer this directly"
                         + (" (searched again more widely, still nothing supported)."
                            if any(t["status"] == "superseded" for t in run.tasks) else "."))
            if text.strip():
                lines += ["", text]
            general = self.chat.general_answer(plan.intent.request)
            if general:
                lines += ["", "General answer (not from your papers, not verified):", general]
            return "\n".join(lines)
        lines.append(text)
        if sources:
            lines += ["", "Sources:"] + [f"  {s}" for s in sources]
        notes = []
        if v.removed:
            notes.append(f"{len(v.removed)} drafted sentence(s) were removed because the passages did not support "
                         "them")
        if data["status"] == "unverified":
            notes.append("the NLI checker was unavailable, so citations were NOT verified")
        if any(t["status"] == "superseded" for t in run.tasks):
            notes.append("a second, wider search was needed")
        if notes:
            lines += ["", "Note: " + "; ".join(notes) + "."]
        lines += self._related_findings(plan.intent.request, text)
        lines += ["", "(Say 'save that finding' to keep this with its sources.)"]
        return "\n".join(lines)

    @staticmethod
    def _related_findings(question: str, answer: str) -> List[str]:
        """Findings saved in earlier sessions that are about this question (not already in the answer)."""
        try:
            from apra import config
            from apra.memory.research import recall_findings
            from apra.memory.store import norm
            items = [m for m in recall_findings(config.USER_ID, question, limit=3, min_score=2)
                     if norm(m.text) not in norm(answer)]
        except Exception:                     # noqa: BLE001 - memory must never break an answer
            return []
        if not items:
            return []
        return ["", "Saved findings related to this:"] + [f"  #{m.id} {m.text} ({m.cite()})" for m in items[:2]]

    def close(self) -> None:
        self.chat.close()
        self.orch.close()
