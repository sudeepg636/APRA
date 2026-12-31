"""Agent 1 - Coordinator (spec 5.1): the user-facing research lead.

    coord = Coordinator(llm)
    intent = coord.classify("compare the papers on packet sniffing", history)
    question = coord.clarification(intent)          # one focused question, or None
    plan = coord.plan(intent)                       # ResearchPlan for the Orchestrator

Classification is rules first (exact, instant), then one small JSON call to the router model for
everything the rules do not settle; the model also rewrites a follow-up ("and what about the
second one?") into a standalone request. The Coordinator never retrieves or summarises documents
itself (spec 5.1 "must not").
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from apra.config import settings
from apra.schemas.common import AgentName, QualityMode, TaskType
from apra.schemas.plan import INTENTS, Intent, PlanStep, ResearchPlan
from apra.schemas.request import ResearchRequest

# ------------------------------------------------------------------ rules (checked in order)
# a request for a NEW report (checked before edits: "...also add captions..." inside it is not an edit)
_NEW_REPORT = (r"\b(need|want|write|generate|create|make|prepare|produce|give me|build|do)\b[^.?!\n]{0,80}?"
               r"\breport\b")
# "generate a vtu mini project report on X ... change the names in the report": a NEW report, whatever follows
_NEW_STRONG = (r"\b(need|want|write|generate|create|make|prepare|produce|give me|build|draft|do)\b\s+(?:me\s+)?"
               r"(?:a|an|one)\b[^.?!\n]{0,60}?\breport\s+(?:on|about|for|of|titled|named)\b")
_PROJECT_WORDS = (r"\b(vtu|major project|mini project|project|phase[- ]?(?:1|i|one|2|ii|two)|final year|"
                  r"report on topic|report on)\b")
_SURVEY_WORDS = r"\b(literature (survey|review)|survey report)\b"
_EDIT = (r"\b(change|update|set|replace|rename)\b.*\b(guide|hod|principal|coordinator|students?|usn|title|"
         r"academic year|college|cover|caption)\b|\b(remove|delete|add|restore|drop)\b[^.?!]{0,40}\bpage borders?\b|\bfont sizes?\b[^.?!]{0,60}\breport\b|\badd (a |an |another |the |this |my )?(flowchart|flow chart|diagram|image|picture|"
         r"screenshot|figure|section)\b|\b(rewrite|expand|shorten|elaborate)\b.*\bsection\b|"
         r"\bremove\b.*\b(table|figure|diagram|section|image)\b|\bundo\b|\brevert\b|"
         r"\b(outline|sections) of (my|the) report\b|\bmy reports\b|"
         r"\bsave (these |the |my |this report'?s? )?details\b|\bfor (future|next|all) reports\b|"
         # "add all the students(4 of them): Arjun M (1AB23CS060); ..." - and any message listing USNs
         r"\b(add|include|insert|put|fix|correct)\b[^.?!]{0,40}\b(students?|usns?|team members)\b|"
         r"\b\d[a-z]{2}\d{2}[a-z]{2,3}\d{3}\b")
_HELP = (r"^\s*/?(help|manual|commands)\b(\s+\w+)?\s*[?!.]*$|\b(orchestrator|coordinator|citation|retrieval|"
         r"report generation) agents?\b|\b(which|your|apra'?s?|the five|all the|all five) agents\b|"
         r"\bhow does apra work\b|\bwhere is (the |my )?orchestrator\b|\b(user )?manual\b|\b(list|show)( me)?( all)?( the)? "
         r"commands\b|\bwhat commands\b|\bhow (do|can|should) i use (the )?(memory|reports?|search|modes?|edits?)\b|"
         r"^\s*how (do|can|should|to) (i )?(use|add|ingest|index|find|download|write|generate|make|create|edit|"
         r"change|save|remember|forget|correct|delete|list|switch|undo)\b[^.?!]{0,40}\b(papers?|pdfs?|reports?|"
         r"memor(y|ies)|findings?|modes?|chapters?|template|guide|diagrams?|commands?)\s*\??\s*$|"
         r"\bwho are you\b|\bwhat are you\b|\bwhat (all )?(can|do|could) you (do|help|offer)\b|"
         r"\byour (capabilit\w*|tools|features|abilities|functions|skills|commands|limitations)\b|"
         r"\bwhat (tools|features|commands|abilities) (do|can) you\b|\bhow (do|can|should) i use (you|apra|this)\b|"
         r"\b(what|how) (can|do) (you|apra) (help|work)\b|"
         r"\b(what|how) (does|do|is|to use) (the )?['\"]?/[a-z]+|['\"]?/[a-z]+['\"]? command\b")
# "add requirements table to the ieee paper ...", "make the scope section of my report more detailed"
_DOC_EDIT = re.compile(r"(?i)\b(add|change|edit|rewrite|remove|delete|insert|replace|update|expand|shorten|fix)\b"
                       r"[^.?!]{0,60}\b(the|my|this|that) (\w+ ){0,2}(paper|report|document|summary|proposal)\b"
                       # "in the apra report change the team mate from A to B": the document named first
                       r"|\b(in|on) (the|my|this|that) (\w+ ){0,2}(paper|report|document)\b[^.?!]{0,15}"
                       r"\b(add|change|edit|rewrite|remove|delete|replace|rename|update)\b")
from apra.chat.memory_handler import MEMORY_COMMAND  # noqa: E402
# Stage X4: a slide deck from a report (also honoured in Report Studio's chat, which otherwise only edits)
MAKE_SLIDES = (r"\b(make|create|generate|build|prepare|convert|turn|export)\b.{0,40}"
               r"\b(slides?|slide deck|pptx|ppt|power ?point|presentation)\b"
               r"|\b(slides?|pptx|ppt|deck)\b.{0,30}\b(from|for|of) (my|the|this|latest|that) (report|project)\b")

RULES: List[Tuple[str, str]] = [
    ("help", _HELP),
    # Stage X1 (before report edits: "check my report for plagiarism" is not an edit)
    ("similarity_check", r"\bplagiari[sz](m|ed)\b|\bsimilarity (check|score|report|test)\b|\bturnitin\b"
                         r"|\b(too close|copied|copy[- ]pasted?)\b.{0,40}\b(papers?|sources?|source papers)\b"),
    # Stage X4 (before report edits: "make slides from my report" is not an edit)
    ("make_slides", MAKE_SLIDES),
    ("memory", MEMORY_COMMAND.pattern),        # Stage H: findings, report log, corrections (before report edits)
    ("report_edit", _EDIT),
    ("memory", r"\b(remember|forget|what do you (know|remember) about me|my (saved )?memories)\b"),
    ("web_search", r"\b(search (the )?(web|internet|online)|latest news|on the internet|browse)\b"),
    ("ingest", r"\b(ingest|index|add) (?:(?:the|my|new|all|these) )*(pdfs?|papers?)\b"),
    ("list_papers", r"\b(which|what|list|show)( all)?( the)? (papers|pdfs|documents)\b.*\b(have|indexed|available|"
                    r"library|there)\b|\blist (the |my )?papers\b"),
    ("project_report", r"\bproject report\b|\breport (for|on) my project\b|\bphase[- ]?(1|i|one) report\b"),
    ("literature_survey", r"\b(literature (survey|review)|survey report)\b"),
    # Stage I1: the full analysis (before compare/gaps: "analyse my papers and find the gaps" is this one)
    ("analyse_papers", r"\b(analy[sz]e|analysis of)\b.{0,30}\b(papers|pdfs|library|literature|studies|research)\b"
                       r"|\b(deep|advanced|full|detailed|complete|research) analysis\b"
                       r"|\bcontradict(ions?|ory|s)\b|\b(conflicting|disagree\w*) (results|findings|papers|claims)\b"
                       r"|\bexperiments? (plan|design)\b|\bplan (an |some |the )?experiments?\b"
                       r"|\b(suggest|design|propose) (an |some )?experiments?\b"
                       r"|\b(themes?|trends?) (in|across|of) (my |the |these |all )?(papers|library|literature|studies)\b"),
    ("compare_papers", r"\bcompar(e|ison)\b.*\b(papers|pdfs|all|them|studies)\b|\bdifferences? between\b.*\bpapers\b"),
    ("summarize_paper", r"\b(summar(ise|ize|y)|overview of)\b.*\b(paper|pdf|study|article|\.pdf)\b"),
    ("research_gaps", r"\b(research gaps?|open problems|future (work|research) directions|limitations of the "
                      r"(papers|studies|literature))\b"),
]

ROUTER_SYSTEM = (
    "You route one user message for a research assistant. Choose the intent:\n"
    "paper_question = a question to answer from the user's indexed research papers;\n"
    "summarize_paper / compare_papers / research_gaps = those analyses of the papers;\n"
    "analyse_papers = a full analysis of the library (themes, trends, contradictions, gaps, experiment plans);\n"
    "literature_survey / project_report = write a report document;\n"
    "report_edit = change an existing report; memory = remember/recall facts about the user;\n"
    "web_search = current or online information; ingest = add PDFs; list_papers = which papers exist;\n"
    "discover = find NEW scholarly papers online on a topic (to download into the library);\n"
    "chat = greetings, small talk, maths, or general knowledge clearly unrelated to the papers' subject.\n"
    "If a question is about the subject the indexed papers cover, choose paper_question even when it sounds "
    "general: the assistant falls back to general knowledge when the papers do not answer it.\n"
    "Rewrite the message as a complete standalone request using the conversation for context "
    "(resolve 'it', 'they', 'the second one'). Copy paper file names exactly from the list given. "
    "Answer only with the JSON.")
ROUTER_SCHEMA = {"type": "object", "required": ["intent", "request"], "properties": {
    "intent": {"type": "string", "enum": list(INTENTS)},
    "request": {"type": "string"},
    "papers": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
    "topic": {"type": "string"},
    "confidence": {"type": "number"}}}

REPORT_SYSTEM = (
    "You read a request for a project report. Extract: 'title' = the project title or topic exactly as the user "
    "wrote it (keep capitals and the expansion, e.g. 'APRA - Agentic Personal Research Assistant'; not the words "
    "'vtu style report'); 'people' = any guide, coordinator, hod or principal the message names, with the "
    "designation as written and same_department=true when it says same department or gives none. Answer only "
    "with the JSON.")
REPORT_SCHEMA = {"type": "object", "required": ["title", "people"], "properties": {
    "title": {"type": "string"},
    "people": {"type": "array", "maxItems": 4, "items": {"type": "object", "required": ["role", "name"], "properties": {
        "role": {"type": "string", "enum": ["guide", "coordinator", "hod", "principal"]},
        "name": {"type": "string"}, "designation": {"type": "string"},
        "same_department": {"type": "boolean"}}}}}}
# Topic-paper cosine (all-minilm). Measured: packet sniffing topic vs its papers 0.52-0.73; APRA topic vs RAG/
# REALM/DPR papers 0.17-0.31; unrelated pairs 0.00-0.124. A paper is kept when it scores at least RELEVANCE_MIN
# and at least RELEVANCE_REL x the best paper's score.
RELEVANCE_MIN = 0.15
RELEVANCE_REL = 0.45


def relevant_papers(scores: dict) -> List[str]:
    best = max(scores.values(), default=0.0)
    cut = max(RELEVANCE_MIN, RELEVANCE_REL * best)
    return [p for p, s in scores.items() if s >= cut]

_DESIGNATIONS = [(r"\basst\.?\s*prof(essor)?\.?|\bassistant prof(essor)?\.?|\bap\b", "Assistant Professor"),
                 (r"\bassoc\.?\s*prof(essor)?\.?|\bassociate prof(essor)?\.?", "Associate Professor"),
                 (r"\bhod\b|\bhead of (the )?department\b", "Professor & HoD"),
                 (r"^\s*prof(essor)?\.?\s*$", "Professor")]


def _validate_report(d: dict) -> dict:
    title = re.sub(r"\s+", " ", str(d.get("title", ""))).strip().strip(".")
    if re.fullmatch(r"(a |the )?(vtu|project|major project|report)( style)?( report)?", title.lower()):
        raise ValueError("the title is the project's name or topic, not the kind of report")
    people = []
    for p in d.get("people", []) or []:
        name = re.sub(r"\s+", " ", str(p.get("name", ""))).strip().strip(",.")
        if name and p.get("role") in ("guide", "coordinator", "hod", "principal"):
            people.append({"role": p["role"], "name": name, "designation": str(p.get("designation", "")).strip(),
                           "same_department": bool(p.get("same_department", True))})
    return {"title": title, "people": people}


def normalize_designation(text: str) -> str:
    t = text.strip().strip(",.")
    for pat, full in _DESIGNATIONS:
        if re.search(pat, t, re.I):
            return full
    return t[:1].upper() + t[1:] if t else ""


def people_changes(people: List[dict], profile: dict) -> dict:
    """Front-matter fields for the people the message names, in the profile's own format."""
    out = {}
    dept = profile.get("department", "")
    for p in people:
        name = re.sub(r"(?i)\b(asst\.?|assistant|assoc\.?|associate)\s*prof(essor)?\.?$", "", p["name"]).strip(" ,.")
        if p["role"] == "principal":
            out["principal"] = name
            continue
        old = profile.get(p["role"]) or {}
        designation = normalize_designation(p.get("designation") or "") or old.get("designation", "")
        entry = {"name": name, "designation": designation,
                 "department": (old.get("department") or dept) if p.get("same_department", True) else ""}
        if p["role"] == "coordinator" and dept and "department" not in designation.lower():
            entry["designation"] = f"{designation}, Department of {dept}" if designation else f"Department of {dept}"
        out[p["role"]] = entry
    return out


# task settings by intent
TASK_TYPE = {"paper_question": TaskType.QUESTION, "summarize_paper": TaskType.SUMMARY,
             "compare_papers": TaskType.COMPARISON, "literature_survey": TaskType.LITERATURE_REVIEW,
             "project_report": TaskType.PROJECT_REPORT, "research_gaps": TaskType.GAP_ANALYSIS,
             "analyse_papers": TaskType.RESEARCH_ANALYSIS, "write_document": TaskType.RESEARCH_DOCUMENT}
BRIEF_MIN_WORDS = 40
# chat actions the Orchestrator runs as one step: intent -> (agent, subroutine, what the step does)
ACTION_STEPS = {
    "report_edit": (AgentName.REPORT, "edit_report", "Change the report: rules first, the model for the rest"),
    "make_slides": (AgentName.REPORT, "make_slides", "Build the slide deck from the report"),
    "similarity_check": (AgentName.CITATION, "similarity_check", "Check the report's wording against the papers"),
    "ingest": (AgentName.RETRIEVAL, "ingest", "Copy the PDFs into the library and index them"),
    "discover": (AgentName.RETRIEVAL, "discover", "Search scholarly providers and shortlist papers"),
    "list_papers": (AgentName.RETRIEVAL, "list_papers", "List the indexed papers"),
    "web_search": (AgentName.RETRIEVAL, "web_search", "Search the web and answer from the results"),
    "memory": (AgentName.COORDINATOR, "memory", "Save, show or forget a fact in your memory"),
}


def action_plan(intent: Intent, text: str) -> ResearchPlan:
    """A chat action as a one-step plan: the Orchestrator runs, logs and can stop it like any other run.
    Not retried: an edit or an ingest must not run twice."""
    agent, sub, what = ACTION_STEPS[intent.intent]
    req = ResearchRequest.from_settings(text[:2000] or intent.intent, TaskType.ASSISTANT_ACTION)
    return ResearchPlan(request=req, intent=intent, deliverable=what[0].lower() + what[1:], estimated_minutes=0.1,
                        steps=[PlanStep(step_id="s1", agent=agent, subroutine=sub, description=what,
                                        completion_checks=["answered"], max_retries=0)])


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


_STOP = {"which", "what", "there", "about", "their", "would", "could", "should", "these", "those", "where", "papers",
          "paper", "please", "explain", "tell", "using", "works", "doing", "describe", "between", "other", "thing"}


def on_library_topic(text: str, library: Sequence[str]) -> bool:
    """A substantive question that shares a subject word with the library's file names
    ("packet sniffers" vs Packetsniffing.pdf). Greetings and one-word messages never match."""
    if not library or len(text.split()) < 3:
        return False
    blob = " ".join(re.sub(r"[^a-z]+", "", fn.lower().rsplit(".", 1)[0]) + " " + _norm(fn) for fn in library)
    words = [w for w in re.findall(r"[a-z]{5,}", text.lower()) if w not in _STOP]
    return any(w[:5] in blob for w in words)


def match_papers(names: Sequence[str], text: str, library: Sequence[str]) -> List[str]:
    """Indexed filenames the user means: named by the model, or mentioned in the text
    ("the packet sniffing paper", "paper 2", "Study_of_Packet_Sniffer_Tools")."""
    out: List[str] = []
    lib_norm = {fn: _norm(fn.rsplit(".", 1)[0]) for fn in library}
    for name in list(names):
        n = _norm(name.rsplit(".", 1)[0])
        if not n:
            continue
        best = max(library, key=lambda fn: SequenceMatcher(None, n, lib_norm[fn]).ratio(), default=None)
        if best and (SequenceMatcher(None, n, lib_norm[best]).ratio() >= 0.6 or n in lib_norm[best]):
            out.append(best)
    t = _norm(text)
    for fn, n in lib_norm.items():
        if n and (n in t or fn.lower() in text.lower()):
            out.append(fn)
    for m in re.finditer(r"\b(?:paper|pdf)\s*(?:no\.?|number|#)?\s*(\d+)\b", text, re.I):
        i = int(m.group(1)) - 1
        if 0 <= i < len(library):
            out.append(sorted(library)[i])
    return list(dict.fromkeys(out))


_NUMBER_WORDS = {"four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def chapter_count(text: str) -> Optional[int]:
    """'with 7 chapters' / 'seven chapters' / 'all chapters' / 'all 10 chapters' -> a number (99 = all)."""
    low = text.lower()
    if re.search(r"\ball (?:the )?(?:\d+ )?chapters\b|\bevery chapter\b", low):
        return 99
    m = re.search(r"\b(\d{1,2}|four|five|six|seven|eight|nine|ten)[- ]chapters?\b", low)
    if m:
        v = m.group(1)
        return int(v) if v.isdigit() else _NUMBER_WORDS[v]
    return None


_REPORT_SKIP = {"evidence_trace.md", "qa.md", "analysis.md", "brief.txt", "project_documents.txt"}


def project_files(paths) -> List[str]:
    """Files the project paper is written from: a named file, or for an APRA report folder its exported
    report (.md, else .docx) and its brief.txt."""
    out: List[str] = []
    for p in paths:
        p = Path(p)
        if p.is_file() and p.suffix.lower() in (".md", ".txt", ".docx", ".pdf"):
            out.append(str(p))
        elif p.is_dir():
            reports = [f for f in p.glob("*.md") if f.name not in _REPORT_SKIP] or list(p.glob("*.docx"))
            out += [str(f) for f in sorted(reports, key=lambda f: -f.stat().st_size)[:1]]
            if (p / "brief.txt").is_file():
                out.append(str(p / "brief.txt"))
    return out


def own_report(filename: str, names) -> bool:
    """'APRA_Agentic_Personal_Research_Assistant.pdf' is the APRA project's own report, not related work."""
    stem = set(re.findall(r"[a-z0-9]+", Path(filename).stem.lower()))
    for n in names:
        words = set(re.findall(r"[a-z0-9]+", (n or "").lower()))
        if len(words) >= 3 and len(words & stem) >= max(3, len(words) - 1):
            return True
    return False


# Summaries, comparisons and overviews answer in the chat (cited, verified) unless the message asks for a file
IN_CHAT = ("compare_papers", "analyse_papers")          # summaries: the verified facts, see plan()
_WANTS_DOC = re.compile(r"(?i)\b(report|document|docx|word|pdf|markdown|files?|save|export|download)\b")


def wants_document(text: str) -> bool:
    return bool(_WANTS_DOC.search(re.sub(r"\S+\.(pdf|md|docx|txt)\b", " ", text)))   # 'realm.pdf' names a paper


def chat_question(intent) -> tuple:
    """The question and the searches behind an in-chat summary / comparison / overview."""
    names = intent.papers
    if intent.intent == "compare_papers":
        q = f"Compare {' and '.join(names) or 'the papers'}: their goals, approaches, results and limitations."
        return q, [q, "proposed method approach", "experiments evaluation results", "limitations"]
    q = ("What are the main themes, approaches, results and open problems across the papers"
         + (f" about {intent.topic}" if intent.topic else "") + "?")
    return q, [q, "proposed method approach", "experiments evaluation results", "limitations future work"]


class Coordinator:
    def __init__(self, llm=None, library: Optional[Callable[[], List[str]]] = None,
                 covers: Optional[Callable[[str], bool]] = None, log=print,
                 relevance: Optional[Callable[[str, List[str]], dict]] = None,
                 projects: Optional[Callable[[], List[dict]]] = None,
                 profile: Optional[Callable[[], dict]] = None,
                 memory_project: Optional[Callable[[], str]] = None, matcher: Optional[Callable] = None):
        from apra.chat.intent_match import match
        self._matcher = matcher or match          # intent by meaning, between the rules and the router model
        self._llm = llm
        self._library = library
        self._covers = covers
        self._relevance = relevance
        self._projects = projects
        self._profile = profile
        self._memory_project = memory_project
        self.log = log

    def relevance(self, topic: str, papers: List[str]) -> dict:
        """Retrieval agent: how close each paper is to the topic (cosine of embeddings)."""
        if self._relevance is None:
            from apra.agents.retrieval_agent import RetrievalAgent
            self._relevance = RetrievalAgent().relevance
        try:
            return dict(self._relevance(topic, papers))
        except Exception as e:                # noqa: BLE001 - no embedder: do not block the report
            self.log(f"(relevance check unavailable: {str(e)[:80]})")
            return {}

    def projects(self) -> List[dict]:
        if self._projects is not None:
            return list(self._projects())
        from apra.agents.report_generation import load_projects
        return load_projects()

    def profile(self) -> dict:
        if self._profile is not None:
            return dict(self._profile())
        from apra.agents.report_generation import load_profile
        return load_profile()

    def covers(self, text: str) -> bool:
        """Retrieval agent: is some indexed passage close to this message in meaning? (embedding distance;
        shared words like 'tools' or 'capabilities' are not enough)"""
        if self._covers is None:
            from apra.agents.retrieval_agent import RetrievalAgent
            self._covers = RetrievalAgent().on_topic
        try:
            return bool(self._covers(text))
        except Exception:                     # noqa: BLE001
            return False

    # ---------------------------------------------------------------- helpers
    @property
    def llm(self):
        if self._llm is None:
            from apra import config
            from report_agent.llm import OllamaLLM
            self._llm = OllamaLLM(config.model_for("router"), num_ctx=config.MODEL_CONTEXT, temperature=0.0,
                                  timeout=120)
        return self._llm

    def library(self) -> List[str]:
        if self._library is not None:
            return list(self._library())
        try:
            from apra.tools.retrieval.corpus import known_papers
            return known_papers()
        except Exception:                     # noqa: BLE001 - no index yet
            return []

    # ---------------------------------------------------------------- classify
    def classify(self, text: str, history: Sequence[Tuple[str, str]] = (), screened=None) -> Intent:
        """history: recent (role, text) pairs, oldest first. screened: the message's prompt screen
        (apra/chat/prompt_screen.py), made here when not given."""
        from apra.chat.prompt_screen import screen
        full = text.strip()
        s = screened or screen(full)
        self.last_screen = s
        if s.intent in ("chat", "memory", "web_search"):      # clear from the message itself: no rules, no model
            return Intent(intent=s.intent, request=full, method="screen", confidence=1.0)
        # decide on the user's own words: a pasted document is content, not instructions
        text = s.instruction or full
        lib = self.library()
        low = text.lower()
        brief, outline = self._brief(full), self._outline(low)
        # first: "find papers on X, download them to C:\... and then write the report" is a search with
        # follow-ups (folder, report, names) - not a report request, a path or a report edit
        from apra.chat.discovery_chat import is_discovery
        if is_discovery(text) and not re.search(_HELP, low):
            return Intent(intent="discover", request=full, topic=self._topic(text), method="rules")
        if re.search(MAKE_SLIDES, low) and not re.search(_HELP, low):   # "create a ppt based on my project
            # report" is no new report
            return Intent(intent="make_slides", request=full, method="rules")
        doc = self.document_type(text)       # Stage I1: "write an executive summary on ...", "draft a review paper"
        if doc is not None:
            from apra.documents import topic_of
            intent = Intent(intent="write_document", request=full, doc_type=doc.key, topic=topic_of(text, doc),
                            papers=match_papers([], text, lib), brief=brief, method="rules")
            return self._project_document(intent, text, low, lib)
        if re.search(_NEW_STRONG, low) or (re.search(_NEW_REPORT, low)
                                           and not re.search(r"\b(my|the|this|last) report\b", low)):
            if re.search(_SURVEY_WORDS, low):
                return self._report_intent(full, "literature_survey", "rules")
            if re.search(_PROJECT_WORDS, low):
                return self._report_intent(full, "project_report", "rules")
        routed = self._path_route(text, low)
        if routed:
            return Intent(intent=routed, request=full, method="rules")
        if re.search(_NEW_STRONG, low):          # a new report the rules above did not type: the model decides
            pass
        elif _DOC_EDIT.search(text) and not re.search(r"\b(library|index|indexed|ingest|collection)\b", low):
            return Intent(intent="report_edit", request=full, method="rules")
        for name, pattern in RULES:
            if name == "literature_survey":    # before the paper analyses: "summarize my project APRA"
                project = self.project_named(text)
                if project:
                    return Intent(intent="project", request=full, topic=project.get("title", ""), method="rules")
            if re.search(pattern, low):
                if name == "report_edit" and (re.search(_NEW_STRONG, low) or re.search(
                        r"\b(write|generate|create|make) (a |an |me a )?(new )?(project|survey) report\b", low)):
                    continue                  # "write a project report" is not an edit
                if name == "project_report":
                    return self._report_intent(full, name, "rules")
                return Intent(intent=name, request=full, papers=match_papers([], text, lib), brief=brief,
                              topic=self._topic(text), outline=outline, method="rules")
        project = self.project_named(text)
        if project:
            return Intent(intent="project", request=full, topic=project.get("title", ""), method="rules")
        if len(text.split()) <= 4 and re.match(r"^(hi|hello|hey|thanks|thank you|ok|okay|bye|good (morning|"
                                               r"evening|night))\b", low):
            return Intent(intent="chat", request=full, method="rules")
        m = self._matcher(text, question=s.kind == "question")
        if m and m[0] == "ask":                   # two actions about as close: the assistant asks which
            return self.intent_for(full, m[1][0], "examples", confidence=0.5).model_copy(update={"choices": m[1]})
        if m and not (m[0] in ("paper_question", "research_gaps") and not lib):
            return self.intent_for(full, m[0], "examples", confidence=min(float(m[1]), 1.0))
        return self._classify_llm(text, history, lib, brief, outline, hints=s.hints())

    def intent_for(self, text: str, name: str, method: str = "clarification", confidence: float = 1.0) -> Intent:
        """An intent the rules did not find (example matching, or the user's pick between two)."""
        if name in ("project_report", "literature_survey"):
            return self._report_intent(text, name, method).model_copy(update={"confidence": confidence})
        if name == "project":
            project = self.project_named(text)
            return Intent(intent=name, request=text, topic=(project or {}).get("title", ""), method=method,
                          confidence=confidence)
        lib, low = self.library(), text.lower()
        return Intent(intent=name, request=text, papers=match_papers([], text, lib), brief=self._brief(text),
                      topic=self._topic(text), outline=self._outline(low), method=method, confidence=confidence)

    def _classify_llm(self, text, history, lib, brief, outline, hints: str = "") -> Intent:
        convo = "\n".join(f"{r}: {t[:300]}" for r, t in list(history)[-4:])
        user = (f"Indexed papers: {', '.join(lib) or 'none'}\n"
                + (f"Conversation so far:\n{convo}\n" if convo else "")
                + (f"Screening of the message: {hints}\n" if hints else "")
                + f"\nUser message: {text}")
        try:
            d = self.llm.chat_json(ROUTER_SYSTEM, user, ROUTER_SCHEMA, retries=1)
            intent = d.get("intent", "chat")
            if intent not in INTENTS or intent == "help":
                intent = "chat"               # "help" (about APRA itself) is decided by rules only: the model
                                              # read "help me plan my studies" as a question about APRA
            if intent in ("paper_question", "research_gaps") and not lib:
                intent = "chat"               # nothing indexed: answer generally and say so
            elif intent == "chat" and len(text.split()) >= 3 and lib and self.covers(text):
                intent = "paper_question"     # close in meaning to a passage: answer from the papers first
            req = (d.get("request") or text).strip() or text
            if intent in ("project_report", "literature_survey"):
                return self._report_intent(text, intent, "llm")
            return Intent(intent=intent, request=req, papers=match_papers(d.get("papers") or [], text, lib),
                          topic=(d.get("topic") or "").strip()[:120], brief=brief, outline=outline, method="llm",
                          confidence=min(max(float(d.get("confidence") or 0.7), 0.0), 1.0))
        except Exception as e:                # noqa: BLE001 - routing must never crash the chat
            self.log(f"(router unavailable: {str(e)[:80]}; answering as chat)")
            return Intent(intent="chat", request=text, method="fallback", confidence=0.0)

    def _project_document(self, intent: Intent, text: str, low: str, lib: List[str]) -> Intent:
        """A paper about the user's own project: 'ieee conference paper for apra based on this report C:\\...',
        'edit my apra research paper'. The saved project (brief, documents) and any report folder or file
        the message names become the project documents; the project's own report PDF, if it was indexed as a
        paper, is not cited as related work."""
        from apra.chat.file_reader import find_paths
        from apra.documents import get
        doc = get(intent.doc_type)
        if doc.key not in ("research_paper", "project_paper"):
            return intent
        project = self.project_named(text)
        files = project_files(find_paths(text))
        mine = bool(re.search(r"\bmy\s+(?:\w+\s+){0,2}(?:research |ieee |conference |journal )?paper\b", low))
        if doc.key == "research_paper" and not (project or files or (mine and self.projects())):
            return intent                         # a review paper on a topic
        if project is None and mine:
            project = self.project_named("my project")
        brief = intent.brief or (project.get("brief", "") if project else "")
        if not brief:
            brief = next((Path(f).read_text(encoding="utf-8", errors="replace").strip() for f in files
                          if Path(f).name == "brief.txt"), "")
        docs = [f for f in files if Path(f).name != "brief.txt"]
        docs = list(dict.fromkeys(docs + (project.get("documents", []) if project else [])))
        title = (project or {}).get("title") or intent.topic
        names = [title] + list((project or {}).get("aliases", []))
        scope = [p for p in (intent.papers or lib) if not own_report(p, names)]
        return intent.model_copy(update={"doc_type": "project_paper", "topic": title, "brief": brief,
                                         "documents": docs, "papers": scope if len(scope) < len(lib) else []})

    def project_named(self, text: str) -> Optional[dict]:
        """The user's saved project this message is about (by name, or 'my project')."""
        from apra.chat.project_qa import memory_project_title, named_project
        try:
            projects = self.projects()
            if not projects:
                return None
            mem = (self._memory_project or memory_project_title)()
            return named_project(text, projects, mem)
        except Exception:                     # noqa: BLE001 - never block routing
            return None

    @staticmethod
    def _path_route(text: str, low: str) -> Optional[str]:
        """A message that names a file/folder path: the path says what it is about."""
        from apra.chat.file_reader import find_paths, named_paths
        if not named_paths(text):
            return None
        if re.search(_EDIT, low):
            return "report_edit"               # "add the image C:\...png to Screenshots"
        if re.search(r"^\W*(?:(?:please|bro|hey|ok)\W+)*(remember|note|keep in mind|forget)\b", low):
            return "memory"
        paths = find_paths(text)
        papers = re.search(r"\b(papers?|pdfs?|research papers?|articles?)\b", low)
        if re.search(r"\b(ingest|index)\b", low) or (re.search(r"\badd\b", low) and papers) or (
                papers and any(p.is_dir() for p in paths)):
            return "ingest"
        return "file"

    # ---------------------------------------------------------------- report requests
    @staticmethod
    def _outline(low: str) -> str:
        if re.search(r"\b(full|final|complete) (project )?report\b|\bphase[- ]?(2|ii|two)\b", low):
            return "full"
        return "phase1"

    def _report_intent(self, text: str, kind: str, method: str) -> Intent:
        """A new report: title, outline, image folder, project documents and front-matter changes the
        message states ("the new project coordinator is Mrs. X, Asst. Prof") - paths and outline by
        rules, title and people by one small model call."""
        low = text.lower()
        paths = [p.rstrip(".,;:)'\"") for p in re.findall(r"[A-Za-z]:[\\/][^\s\"'<>|]+", text)]
        folders = [p for p in paths if Path(p).is_dir()]
        files = [p for p in paths if Path(p).is_file()]
        image_folder = next((p for p in folders if re.search(r"image|screenshot|photo|pic", p, re.I)),
                            folders[0] if folders else "")
        d = {}
        rule_title = self._title_rule(text)
        if re.search(r"\b(guide|coordinator|hod|head of|principal)\b", low):
            try:                              # people and their designations need the model
                d = self.llm.chat_json(REPORT_SYSTEM, f"Message: {text}", REPORT_SCHEMA, _validate_report,
                                       retries=1)
            except Exception as e:            # noqa: BLE001
                self.log(f"(report details not read by the model: {str(e)[:80]})")
        title = d.get("title") or rule_title or self._topic(text)
        if re.fullmatch(r"(?i)(my|the|this|our) project", title.strip()):
            title = ""
        changes = people_changes(d.get("people", []), self.profile())
        project = self._find_project(title)
        docs = list(dict.fromkeys(files + (project.get("documents", []) if project else [])))
        brief = self._brief(text) or (project.get("brief", "") if project else "")
        if project:
            title = project.get("title", title)
        return Intent(intent=kind, request=text, topic=title, brief=brief, outline=self._outline(low),
                      papers=match_papers([], text, self.library()), method=method, documents=docs,
                      image_folder=image_folder, detail_changes=changes, chapters=chapter_count(low),
                      brief_drafted=bool(project and not self._brief(text) and project.get("brief_drafted")))

    def _find_project(self, title: str) -> Optional[dict]:
        from apra.reports.project_docs import find_project
        return find_project({"projects": self.projects()}, title) if title else None

    @staticmethod
    def _title_rule(text: str) -> str:
        m = re.search(r"\b(?:on (?:the )?topic|topic|titled|title|on|about)\s*[:\-]?\s*(?:the (?:topic|title)\s*[:\-]?\s*)?"
                      r"[\"']?(.{3,120}?)[\"']?"
                      r"(?=\s+(?:the images|images|also|and the|and its|and it|and (?:i|we|please|change|set|update|"
                      r"add|use|make)|for my|with (?:\d+|all|every|the images|images?|pictures?|photos?|"
                      r"screenshots?|my|chapters?|a brief|brief|(?:four|five|six|seven|eight|nine|ten) chapters?)|using (?:the |my |these |"
                      r"this |those )?(?:images?|pictures?|photos?|screenshots?|papers?|pdfs?|documents?|files?|"
                      r"folder|template))\b|[,.;\n]|$)",
                      text, re.I)
        return m.group(1).strip() if m else ""

    def review(self, intent: Intent) -> Tuple[Intent, Optional[str]]:
        """Check a research intent before planning; returns (possibly narrowed intent, one question or None).
        Report requests: papers must be about the topic, the project must be described somewhere, and
        the image folder must exist."""
        if (intent.intent == "project_report" and not intent.brief and not intent.documents and self.library()
                and callable(getattr(self.llm, "chat", None))):   # auto-brief: draft and show (user, 2026-12-07)
            from apra.reports.brief_draft import brief_question, draft_brief
            draft = intent.draft_brief
            if not draft:
                title = intent.topic or intent.request[:120]
                self.log(f"No brief for '{title}': drafting one from the title, your papers and the web...")
                try:
                    draft = draft_brief(title, self.llm, log=self.log)
                except Exception as e:        # noqa: BLE001 - no model: ask for a brief as before
                    self.log(f"(brief not drafted: {str(e)[:80]})")
            if draft:
                return (intent.model_copy(update={"draft_brief": draft}),
                        brief_question(intent.topic or intent.request[:120], draft, revised=bool(intent.draft_brief)))
        q = self.clarification(intent)
        if q or intent.intent not in ("project_report", "literature_survey", "write_document"):
            return intent, q
        if intent.intent == "write_document" and not intent.topic and not intent.brief and not intent.documents:
            return intent, None               # no topic: the document covers the whole library
                                              # (a project paper's brief selects its related work)
        lib = self.library()
        told = list(intent.excluded_papers)             # papers the user said to leave out
        scope = [p for p in (intent.papers or lib) if p not in told]
        if told:
            intent = intent.model_copy(update={"papers": scope})
        topic = f"{intent.topic or intent.request}. {intent.brief[:400]}"
        if intent.intent == "write_document" and intent.doc_type == "project_paper" and intent.brief:
            topic = intent.brief[:800]        # the project's name ('Agentic ...') pulls in look-alike papers
        scores = self.relevance(topic, scope)
        if scores and not intent.continue_anyway:
            good = set(relevant_papers({p: scores[p] for p in scope if p in scores}))
            keep = [p for p in scope if p in good or p not in scores]
            off = [p for p in scope if p not in keep]
            if not keep:
                names = ", ".join(off)
                return intent.model_copy(update={"excluded_papers": told + off}), (
                    f"None of your indexed papers is about '{intent.topic or intent.request[:60]}' "
                    f"({names} - similarity to the topic below {RELEVANCE_MIN}), so the "
                    + ("document" if intent.intent == "write_document" else "Literature Survey chapter")
                    + " would review unrelated work. Add PDFs on this topic to research_library\\papers "
                    "and say 'ingest the new pdfs', then ask for the report again. Or reply 'continue' to write "
                    "it with the current papers anyway.")
            if off:
                intent = intent.model_copy(update={"papers": keep, "excluded_papers": told + off})
        if intent.intent == "project_report" and intent.chapters is None:
            q = self.chapters_question(intent)
            if q:
                return intent, q
        return intent, None

    @staticmethod
    def document_type(text: str):
        """The I1 document a message asks APRA to write, or None ('what is an executive summary' is not one)."""
        from apra.documents import detect
        doc = detect(text)
        if doc is None or re.search(_HELP, text.lower()):
            return None
        if re.search(r"(?i)\b(write|draft|make|create|generate|prepare|produce|build|give|need|want)\b", text) \
                or len(text.split()) <= 6:
            return doc
        if re.search(r"(?i)\b(edit|rewrite|redo|update|improve)\b", text) and \
                re.search(r"(?i)\b(using|based on|from)\b[^.?!]{0,30}\b(report|document|file)\b", text):
            return doc                        # rewritten from the user's report: written again, not patched
        return None

    def chapters_question(self, intent: Intent) -> Optional[str]:
        """The project's template offers more than the four Phase-I chapters (apra_phase1: ten): ask how many."""
        from apra.agents.report_generation import chapter_choices
        project = self._find_project(intent.topic or intent.request[:120])
        names = chapter_choices(project.get("template") if project else None)
        if len(names) <= 4:
            return None
        listing = "\n".join(f"  {i}. {n}" for i, n in enumerate(names, 1))
        return (f"Your template '{project['template']}' has {len(names)} chapters:\n{listing}\n"
                f"How many should this report have? Reply with a number from 4 to {len(names)} - the report gets "
                f"chapters 1 to that number (4 = the Phase-I chapters, about 25 minutes; each extra chapter adds "
                f"about 3 minutes), or 'all'.")

    @staticmethod
    def _brief(text: str) -> str:
        """A project brief is a long description in the same message (after ':' or on later lines)."""
        parts = re.split(r":\s*|\n", text, maxsplit=1)
        body = parts[1] if len(parts) == 2 else ""
        return body.strip() if len(body.split()) >= BRIEF_MIN_WORDS else ""

    @staticmethod
    def _topic(text: str) -> str:
        m = re.search(r"\b(?:on|about|for|of|in|regarding)\s+(?!(?:the|my|this|that|it|them|all)\b\s*(?:[.?:\n]|$))"
                      r"(.{4,120}?)\s*(?:[.?!:\n]|$)", text, re.I)
        return m.group(1).strip() if m else ""

    # ---------------------------------------------------------------- clarification (one question at most)
    def clarification(self, intent: Intent) -> Optional[str]:
        lib = self.library()
        if intent.is_research and not lib:
            return ("No research papers are indexed yet. Put PDFs in the papers folder and ask me to ingest them "
                    "first.")
        if intent.intent == "project_report" and not intent.brief and not intent.documents:
            return (f"To write the report on '{intent.topic or 'your project'}' I need to know the project: paste "
                    "a brief (what it does, how it works, the tools/dataset used and any results) in your next "
                    "message (a project brief), or give the path of a project document (.md, .docx, .pdf or .txt).")
        if intent.image_folder and not Path(intent.image_folder).is_dir():
            return f"I cannot find the image folder {intent.image_folder}. Check the path and send it again."
        if intent.intent == "summarize_paper" and len(intent.papers) != 1:
            names = "\n".join(f"  {i}. {fn}" for i, fn in enumerate(sorted(lib), 1))
            return f"Which paper should I summarise?\n{names}"
        if intent.intent == "compare_papers" and len(lib) < 2:
            return "Comparison needs at least two indexed papers."
        if intent.intent == "write_document":
            from apra.documents import get
            doc = get(intent.doc_type)
            n = len(intent.papers or lib)
            if n < doc.min_papers:
                return f"A {doc.title.lower()} needs {doc.needs_text()}; {n} {'is' if n == 1 else 'are'} available."
            if doc.brief == "required" and len(intent.brief.split()) < 15 and not intent.documents:
                return (f"For the {doc.title.lower()} I need a brief of your project: paste a few sentences (its name, "
                        "what it does, how it works, the tools used) in your next message."
                        + (" Add any measured results (e.g. 'Recall@8 was 0.82 on 200 questions'): they are the "
                           "only numbers the results section will report." if doc.results != "no" else ""))
        return None

    # ---------------------------------------------------------------- planning
    def plan(self, intent: Intent, request_id: Optional[str] = None) -> ResearchPlan:
        if not intent.is_research:
            raise ValueError(f"'{intent.intent}' is handled by the chat agent, not the Orchestrator")
        lib = self.library()
        quality = QualityMode(settings.quality_mode)
        req = ResearchRequest.from_settings(
            intent.request, TASK_TYPE[intent.intent], topic=intent.topic or None,
            source_scope=intent.papers, **({"request_id": request_id} if request_id else {}))
        R, C, G = AgentName.RETRIEVAL, AgentName.CITATION, AgentName.REPORT
        k = 8 if quality == QualityMode.DEEP else 6
        it = intent.intent
        in_chat = it in IN_CHAT and not wants_document(intent.request)   # "summarise X": text, not a file
        if it in ("paper_question", "research_gaps") or in_chat:
            question, queries = chat_question(intent) if in_chat else (None, None)
            question = question or (intent.request if it == "paper_question" else (
                f"What limitations, open problems and future work do the papers report"
                f"{' about ' + intent.topic if intent.topic else ''}? Which research gaps follow from them?"))
            query = question if it in ("paper_question",) or in_chat else \
                f"limitations future work open problems {intent.topic}"
            queries = queries or ([question] if it == "paper_question" else [
                "future research work could be extended", "limitations drawbacks challenges of the approach",
                "existing tools do not provide lack", f"{intent.topic} open problems".strip()])
            steps = [
                PlanStep(step_id="s1", agent=R, subroutine="search", description=f"Search the papers for: {query[:80]}",
                         params={"query": query, "queries": queries, "top_k": k + (2 if in_chat else 0),
                                 "papers": intent.papers, "split_papers": it == "compare_papers"},
                         completion_checks=["passages_found"]),
                PlanStep(step_id="s2", agent=G, subroutine="compose_answer", depends_on=["s1"],
                         description="Draft an answer from the retrieved passages, citing each one used",
                         params={"question": question, "mode": "gaps" if it == "research_gaps" else "answer"},
                         completion_checks=["answer_drafted"]),
                PlanStep(step_id="s3", agent=C, subroutine="verify_answer", depends_on=["s1", "s2"],
                         description="Check every cited sentence against its passage (NLI); drop unsupported ones",
                         completion_checks=["claims_verified"], on_partial="expand_retrieval"),
            ]
            crit = ["every sentence that states a paper finding cites a retrieved passage",
                    "each cited sentence is entailed by its passage", "say so when the papers do not answer it"]
            deliverable, minutes = "a cited answer from your papers", 0.7
            if in_chat:
                deliverable = {"summarize_paper": "a cited summary", "compare_papers": "a cited comparison",
                               "analyse_papers": "a cited overview"}[it] + " in the chat"
        elif it == "write_document":
            from apra.documents import get
            from apra.documents.types import project_title, results_in
            doc = get(intent.doc_type)
            if doc.brief == "required":           # a paper about the user's project: named after it
                title = (intent.topic if intent.documents else "") or project_title(intent.brief)                     or intent.topic or "Project Paper"
            else:
                title = intent.topic or "Review of the Indexed Research Papers"
            steps = [
                PlanStep(step_id="s1", agent=R, subroutine="check_library", description="Check the indexed papers",
                         params={"papers": intent.papers, "min_papers": doc.min_papers},
                         completion_checks=["papers_available"]),
                PlanStep(step_id="s2", agent=G, subroutine="write_document", depends_on=["s1"],
                         description=(f"Write the {doc.title.lower()} on '{title[:80]}': verified evidence, research "
                                      "analysis, " + ", ".join(c for c, _ in doc.outline) + "; DOCX/PDF with "
                                      "document QA"),
                         params={"doc_type": doc.key, "title": title, "papers": intent.papers, "brief": intent.brief,
                                 "documents": intent.documents, "diagrams": intent.diagrams,
                                 "results": results_in(intent.brief) if doc.results != "no" else ""},
                         completion_checks=["report_written"], max_retries=0)]
            crit = ["paper statements cite verified facts", "APRA's inferences and suggestions labelled",
                    "document checks pass", "evidence gate VERIFIED_DRAFT"]
            deliverable, minutes = f"a {doc.title.lower()} (DOCX + PDF)", doc.minutes
            if intent.excluded_papers:
                deliverable += f"; leaving out unrelated papers {intent.excluded_papers}"
        elif it == "analyse_papers":
            steps = [
                PlanStep(step_id="s1", agent=R, subroutine="check_library", description="Check the indexed papers",
                         params={"papers": intent.papers, "min_papers": 1}, completion_checks=["papers_available"]),
                PlanStep(step_id="s2", agent=G, subroutine="analyse", depends_on=["s1"],
                         description="Analyse the verified facts: themes and trends, results with their conditions, "
                                     "possible contradictions (NLI), reported vs inferred gaps, suggested experiments",
                         completion_checks=["analysis_written"], max_retries=0)]
            crit = ["every paper statement cites page and source id", "APRA's inferences and suggestions labelled",
                    "results compared only on the same metric and dataset"]
            deliverable, minutes = "a research analysis (Markdown + JSON)", 2 if quality == QualityMode.FAST else 6
        elif it == "summarize_paper":
            chat = not wants_document(intent.request)
            steps = [
                PlanStep(step_id="s1", agent=R, subroutine="check_library", description="Confirm the paper is indexed",
                         params={"papers": intent.papers, "min_papers": 1}, completion_checks=["papers_available"]),
                PlanStep(step_id="s2", agent=G, subroutine="summarize", depends_on=["s1"],
                         description=f"Summarise {intent.papers[0] if intent.papers else 'the paper'} from verified facts",
                         params={"paper": intent.papers[0] if intent.papers else "", "chat": chat,
                                 "short": bool(re.search(r"(?i)\b(short|brief|quick)", intent.request))},
                         completion_checks=["summary_written"], max_retries=0)]
            crit = ["only facts the Citation agent marks supported", "citations with page numbers"]
            deliverable, minutes = "a verified summary (Markdown)", 1 if quality == QualityMode.FAST else 4
            if chat:                            # answered in the chat; quick once the paper's facts are cached
                deliverable, minutes = "a verified summary in the chat", 0.7
        elif it == "compare_papers":
            steps = [
                PlanStep(step_id="s1", agent=R, subroutine="check_library", description="Check the indexed papers",
                         params={"papers": intent.papers, "min_papers": 2}, completion_checks=["papers_available"]),
                PlanStep(step_id="s2", agent=G, subroutine="compare", depends_on=["s1"],
                         description="Compare the papers aspect by aspect from verified facts",
                         completion_checks=["comparison_written"], max_retries=0)]
            crit = ["equivalent aspects compared", "only supported facts", "no ranking across different conditions"]
            deliverable, minutes = "a verified comparison (Markdown)", 2 if quality == QualityMode.FAST else 10
        else:                                  # literature_survey / project_report
            kind = "project" if it == "project_report" else "survey"
            # one step per agent stage (graph/tasks.py): a failed step is retried or resumed on its own
            job = {"title": intent.topic or intent.request[:120], "kind": kind,
                   "brief": intent.brief, "outline": intent.outline, "papers": intent.papers,
                   "documents": intent.documents, "image_folder": intent.image_folder,
                   "detail_changes": intent.detail_changes, "chapters": intent.chapters,
                   "brief_drafted": intent.brief_drafted, "diagrams": intent.diagrams,
                   "template": intent.template}
            length = (f"{intent.chapters} chapters" if intent.chapters else
                      "Phase 1" if intent.outline == "phase1" else "full")
            pics = ["s2"] if intent.image_folder else []
            steps = [
                PlanStep(step_id="s1", agent=R, subroutine="check_library", description="Check the indexed papers",
                         params={"papers": intent.papers, "min_papers": 1}, completion_checks=["papers_available"])]
            if intent.image_folder:
                steps.append(PlanStep(step_id="s2", agent=G, subroutine="caption_images", params=job,
                                      description="Caption your pictures with the vision model",
                                      completion_checks=["pictures_captioned"]))
            steps += [
                PlanStep(step_id="s3", agent=C, subroutine="verify_evidence", depends_on=["s1"], params=job,
                         description="Collect each paper's facts and check every one against its passage",
                         completion_checks=["evidence_verified"]),
                PlanStep(step_id="s4", agent=G, subroutine="draft_report", depends_on=["s3"] + pics, params=job,
                         description=f"Draft the {kind} report ({length} outline): grounded chapters, tables, "
                                     "diagrams", completion_checks=["chapters_drafted"], max_retries=0),
                PlanStep(step_id="s5", agent=C, subroutine="audit_report", depends_on=["s4"], params=job,
                         description="Audit the draft: which verified facts it presents, the evidence gate",
                         completion_checks=["report_audited"]),
                PlanStep(step_id="s6", agent=G, subroutine="render_report", depends_on=["s4", "s5"] + pics,
                         params=job, description="Build the DOCX/PDF with the template, run the document checks",
                         completion_checks=["report_written"], max_retries=0)]
            crit = ["literature survey from verified facts only", "document checks pass",
                    "evidence gate VERIFIED_DRAFT"]
            deliverable, minutes = f"a {kind} report (DOCX + PDF)", 25 if kind == "project" else 8
            if kind == "project" and intent.chapters and intent.chapters > 4:
                minutes += 3 * (intent.chapters - 4)          # about 3 minutes per extra chapter on the 4b
                deliverable = f"a {intent.chapters}-chapter project report (DOCX + PDF)"
            if intent.detail_changes:
                deliverable += "; front matter: " + ", ".join(
                    f"{k} = {v['name'] if isinstance(v, dict) else v}" for k, v in intent.detail_changes.items())
            if intent.excluded_papers:
                deliverable += f"; leaving out unrelated papers {intent.excluded_papers}"
        return ResearchPlan(request=req, intent=intent, steps=steps, acceptance_criteria=crit,
                            deliverable=deliverable, estimated_minutes=minutes)
