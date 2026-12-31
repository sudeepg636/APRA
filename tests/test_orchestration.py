"""Stage F: Coordinator (intent, clarification, plan), grounded answers, Orchestrator graph, assistant."""
import re

import pytest

from apra.agents.coordinator import Coordinator, match_papers
from apra.agents.orchestrator import Orchestrator
from apra.graph.tasks import Services
from apra.reports.grounded_answer import Passage, render_answer, verify_answer
from apra.schemas.evidence import RetrievedPassage
from apra.schemas.plan import Intent

LIB = ["2026-AdvancedNetwork.pdf", "Packetsniffing.pdf", "Study_of_Packet_Sniffer_Tools.pdf"]
TEXT_A = "The sniffer captures packets with libpcap and reached an accuracy of 94.1% on the campus testbed."
TEXT_B = "Wireshark parses and displays protocol fields for hundreds of protocols."
TEXT_X = "The weather in the city was mild during the conference week."


class FakeNLI:
    def _load(self):
        return True

    def _score(self, premise, hyp):
        words = [w for w in re.findall(r"[a-z0-9.]+", hyp.lower()) if len(w) > 3 and w not in ("this", "paper")]
        ok = words and all(w.strip(".") in premise.lower() for w in words)
        return {"entailment": 0.95 if ok else 0.05, "contradiction": 0.0, "neutral": 0.0}


class FakeLLM:
    """Router + answer writer. The answer cites P1 well, adds an invented number and a bad tag."""
    model = "fake"

    def __init__(self):
        self.calls = []

    def chat_json(self, system, user, schema, validate=None, retries=2):
        self.calls.append(user)
        props = schema.get("properties", {})
        if "intent" in props:
            d = {"intent": "paper_question", "request": "What accuracy did the sniffer reach?", "papers": []}
        elif "Passages:" in user:
            if "libpcap" in user:
                d = {"paragraphs": ["The sniffer captures packets with libpcap [P1]. It reached an accuracy of "
                                    "94.1% [P1]. It was tested in 2019 [P1]. Wireshark is faster [P9]. "
                                    "Packet capture is a common monitoring technique."], "answered": True}
            else:
                d = {"paragraphs": ["The sniffer reached very high accuracy [P1]."], "answered": True}
        else:
            d = {"paragraphs": ["x"]}
        return validate(d) if validate else d


def _rp(i, fn, text, page=2):
    return RetrievedPassage(rank=i, source_id=f"S{1000 + i}", canonical_id=f"SRC-DOC0001-P{page:04d}-C0001-SPAN01",
                            document_id="DOC0001", filename=fn, page_number=page, chunk_index=1, text=text,
                            fused_score=0.1)


class FakeRetrieval:
    def __init__(self, fail_first=0, relevant_only_when_wide=False):
        self.calls = 0
        self.fail_first = fail_first
        self.wide = relevant_only_when_wide

    def search(self, query, top_k=6, papers=None):
        self.calls += 1
        if self.calls <= self.fail_first:
            raise ConnectionError("ollama down")
        if self.wide and top_k < 10:                 # first search: 6 (FAST) or 8 (DEEP); widened: 12+
            return [_rp(1, LIB[0], TEXT_X)]
        return [_rp(1, LIB[0], TEXT_A, 6), _rp(2, LIB[2], TEXT_B, 1)]

    def library(self):
        return LIB

    def check_library(self, papers=(), min_papers=1):
        return {"library": LIB, "scope": list(papers) or LIB, "missing": [], "ok": True}


def _coord(llm=None, relevance=None, projects=()):
    # stands in for the embedding check (real distances: sniffer questions 0.11-0.25, general chat >= 0.54)
    return Coordinator(llm=llm or FakeLLM(), library=lambda: LIB,
                       covers=lambda t: any(w in t.lower() for w in ("promiscuous", "sniffer")),
                       log=lambda *a: None, relevance=relevance or (lambda t, ps: {p: 0.6 for p in ps}),
                       projects=lambda: list(projects), profile=lambda: PROFILE)


PROFILE = {"department": "CSE (IoT & CSBT)",
           "coordinator": {"name": "Krishna Kumari N", "designation": "Assistant Professor"},
           "guide": {"name": "Dr. Komala CR", "designation": "Professor", "department": "CSE (IoT & CSBT)"}}


def _orch(tmp_apra, retrieval=None, llm=None):
    return Orchestrator(Services(llm=llm or FakeLLM(), nli=FakeNLI(), retrieval=retrieval or FakeRetrieval(),
                                 log=lambda *a: None),
                        checkpoint_path=tmp_apra / "ckpt.sqlite", log=lambda *a: None)


# ------------------------------------------------------------------ Coordinator
@pytest.mark.parametrize("text,intent", [
    ("compare all the papers", "compare_papers"),
    ("summarize the Packetsniffing.pdf paper", "summarize_paper"),
    ("write a literature survey on packet sniffing", "literature_survey"),
    ("write a project report for my project", "project_report"),
    ("what research gaps are there in packet sniffing?", "research_gaps"),
    ("change the guide of my report to Dr. X", "report_edit"),
    ("add a flowchart to System Design", "report_edit"),
    ("undo", "report_edit"),
    ("remember that my name is Asha", "memory"),
    ("search the web for the latest news on Wireshark", "web_search"),
    ("ingest the new pdfs", "ingest"),
    ("which papers do I have indexed?", "list_papers"),
    ("hi", "chat"),
])
def test_rules(text, intent):
    llm = FakeLLM()
    got = _coord(llm).classify(text)
    assert got.intent == intent and got.method in ("rules", "screen") and not llm.calls


def test_llm_routing_rewrites_followups():
    llm = FakeLLM()
    got = _coord(llm).classify("and how accurate was it?", [("user", "tell me about the sniffer paper")])
    assert got.intent == "paper_question" and got.method == "llm"
    assert got.request == "What accuracy did the sniffer reach?" and "tell me about the sniffer" in llm.calls[0]

    class Down:
        def chat_json(self, *a, **k):
            raise ConnectionError("no ollama")
    assert _coord(Down()).classify("how does it work?").intent == "chat"      # never crashes


def test_topic_questions_go_to_the_papers():
    from apra.agents.coordinator import on_library_topic

    class SaysChat(FakeLLM):
        def chat_json(self, system, user, schema, validate=None, retries=2):
            return {"intent": "chat", "request": user.rsplit("User message: ", 1)[-1]}
    c = _coord(SaysChat())
    assert c.classify("how do packet sniffers capture network traffic?").intent == "paper_question"
    assert c.classify("what is the capital of France?").intent == "chat"
    assert not on_library_topic("packets", LIB)
    assert c.classify("what is promiscuous mode?").intent == "paper_question"   # library vocabulary backstop
    assert c.classify("what research gaps are there in packet sniffing?").topic == "packet sniffing"


def test_match_papers_and_clarification():
    assert match_papers([], "summarise Study_of_Packet_Sniffer_Tools please", LIB) == [LIB[2]]
    assert match_papers(["packet sniffing"], "", LIB) == ["Packetsniffing.pdf"]
    assert match_papers([], "summarize paper 1", LIB) == [sorted(LIB)[0]]
    c = _coord()
    assert "project brief" in c.clarification(c.classify("write a project report for my project"))
    assert "Which paper" in c.clarification(c.classify("summarize the paper"))
    brief = "write a project report: " + " ".join(["The system captures packets and detects attacks."] * 8)
    assert c.clarification(c.classify(brief)) is None and c.classify(brief).brief


def test_plans_are_valid_dags():
    c = _coord()
    for text in ("compare all the papers", "summarize the Packetsniffing.pdf paper", "what research gaps are there?",
                 "write a literature survey on packet sniffing"):
        plan = c.plan(c.classify(text))
        assert plan.steps[0].agent.value == "retrieval" and plan.acceptance_criteria
    qa = c.plan(Intent(intent="paper_question", request="How does it capture packets?"))
    assert [s.subroutine for s in qa.steps] == ["search", "compose_answer", "verify_answer"]
    assert qa.steps[2].on_partial == "expand_retrieval"
    with pytest.raises(ValueError):
        c.plan(Intent(intent="chat", request="hi"))


# ------------------------------------------------------------------ grounded answers
def test_verify_answer_removes_unsupported_sentences():
    ps = [Passage(1, "S1", LIB[0], 6, TEXT_A), Passage(2, "S2", LIB[2], 1, TEXT_B)]
    draft = {"paragraphs": ["The sniffer captures packets with libpcap [P1]. It reached an accuracy of 94.1% [P1]. "
                            "It was tested in 2019 [P1]. Wireshark is faster [P9]. Wireshark parses protocol "
                            "fields [P1]. It reached 99% accuracy. Packet capture is a common technique."]}
    v = verify_answer(draft, ps, FakeNLI(), LIB)
    text = " ".join(v.paragraphs)
    assert "libpcap [P1]" in text and "94.1% [P1]" in text
    assert "Wireshark parses protocol fields [P2]" in text                 # re-cited to the passage that says it
    assert "2019" not in text and "faster" not in text and "99%" not in text
    assert "common technique" in text                                     # uncited framing kept
    reasons = " ".join(r for _, r in v.removed)
    assert "not in the cited passage" in reasons and "not retrieved" in reasons and "without citing" in reasons
    framed = {"paragraphs": [f"The indexed papers mention that the sniffer captures packets with libpcap [P1]. "
                             f"The {LIB[0]} paper reached an accuracy of 94.1% [P1]."]}
    v2 = verify_answer(framed, ps, FakeNLI(), LIB)
    assert v2.cited_kept == 2 and "2026" not in " ".join(v2.paragraphs), v2.removed
    assert "This paper reached" in v2.paragraphs[0]
    untagged = {"paragraphs": ["Wireshark parses protocol fields. The papers say sniffers are illegal everywhere."]}
    v3 = verify_answer(untagged, ps, FakeNLI(), LIB)
    assert v3.paragraphs == ["Wireshark parses protocol fields [P2]."] and v3.cited_kept == 1     # rescued + cited
    assert "without citing" in v3.removed[0][1]
    ps3 = ps + [Passage(3, "S3", LIB[1], 4, "Popular tools include Ethereal and TCP Dump.")]
    lst = {"paragraphs": ["The papers mention Wireshark, Ethereal, TCP Dump and libpcap as tools [P1, P2, P3]. "
                          "Nmap is a sniffer [P2]. These tools are free [P2]. Packet capture matters."]}
    v4 = verify_answer(lst, ps3, FakeNLI(), LIB)
    assert v4.paragraphs[0].startswith("The papers mention Wireshark, Ethereal, TCP Dump and libpcap as tools [P")
    assert [r for _, r in v4.removed] == ["not supported by the cited passage (entailment 0.05)",
                                          "refers back to a sentence that was removed"]
    out, sources = render_answer(v, ps)
    assert "[1]" in out and "[2]" in out and "[P" not in out
    assert sources == [f"[1] {LIB[0]}, p. 6", f"[2] {LIB[2]}, p. 1"]


# ------------------------------------------------------------------ Orchestrator
def _qa_plan(text="How does the sniffer capture packets?"):
    return _coord().plan(Intent(intent="paper_question", request=text))


def test_orchestrator_runs_question_end_to_end(tmp_apra):
    orch = _orch(tmp_apra)
    events = []
    run = orch.run(_qa_plan(), on_event=lambda k, t: events.append((k, t["step_id"])))
    assert run.status == "completed", run.tasks
    assert [t["status"] for t in run.tasks] == ["completed"] * 3
    assert run.final["data"]["cited_kept"] == 2 and (run.run_dir / "trace.json").exists()
    assert ("start", "s1") in events and ("done", "s3") in events
    assert (run.run_dir / "s3.result.json").exists()


def test_targeted_retrieval_round_when_unsupported(tmp_apra):
    retrieval = FakeRetrieval(relevant_only_when_wide=True)
    run = _orch(tmp_apra, retrieval).run(_qa_plan())
    steps = {t["step_id"]: t for t in run.tasks}
    assert steps["s3"]["status"] == "superseded" and steps["s4"]["params"]["top_k"] >= 12
    assert steps["s6"]["status"] == "completed" and run.status == "completed"
    assert run.final["step"]["step_id"] == "s6" and run.final["data"]["cited_kept"] >= 1


def test_transient_failure_retried_and_permanent_failure_blocks(tmp_apra):
    run = _orch(tmp_apra, FakeRetrieval(fail_first=1)).run(_qa_plan())
    assert run.status == "completed" and run.tasks[0]["retries"] == 1

    class Broken(FakeRetrieval):
        def search(self, *a, **k):
            raise ValueError("index corrupt")
    run = _orch(tmp_apra, Broken()).run(_qa_plan("another question"))
    assert run.status == "failed" and [t["status"] for t in run.tasks] == ["failed", "blocked", "blocked"]


def test_resume_does_not_repeat_finished_steps(tmp_apra):
    llm = FakeLLM()
    real = llm.chat_json
    state = {"n": 0}

    def flaky(system, user, schema, validate=None, retries=2):
        state["n"] += 1
        if state["n"] == 1:
            raise KeyboardInterrupt                  # user pressed Ctrl+C during the draft
        return real(system, user, schema, validate, retries)
    llm.chat_json = flaky
    retrieval = FakeRetrieval()
    orch = _orch(tmp_apra, retrieval, llm)
    plan = _qa_plan()
    with pytest.raises(KeyboardInterrupt):
        orch.run(plan)
    assert plan.request.request_id in orch.unfinished_runs()
    run = orch.resume(plan.request.request_id)
    assert run.status == "completed" and retrieval.calls == 1            # the search was not repeated


# ------------------------------------------------------------------ assistant (Coordinator + Orchestrator + chat)
class FakeChat:
    debug = False

    def __init__(self):
        self.recorded, self.asked = [], []

    def history(self, n=6):
        return [(r, t) for u, a in self.recorded for r, t in (("user", u), ("assistant", a))][-n:]

    def record(self, u, a):
        self.recorded.append((u, a))

    def ask(self, text):
        self.asked.append(text)
        return "chat answer"

    def general_answer(self, q, papers_searched=True):
        return "general knowledge answer"

    def close(self):
        pass


def test_assistant_routes_and_answers(tmp_apra):
    from apra.chat.assistant import APRAAssistant
    chat = FakeChat()
    bot = APRAAssistant(chat=chat, coordinator=_coord(), orchestrator=_orch(tmp_apra))
    t = bot.ask("what accuracy did the sniffer reach on the testbed?")
    assert t.route == "orchestrator" and "Sources:" in t.answer and f"[1] {LIB[0]}, p. 6" in t.answer
    assert "removed" in t.answer and chat.recorded[-1][1] == t.answer
    assert bot.ask("hi").route == "chat" and chat.asked == ["hi"]
    # the report setup first, 'go', then the clarification, then the brief in the next message
    t = bot.ask("write a project report for my project")
    assert t.route == "report_setup" and "b) Project report" in t.answer and "<- chosen" in t.answer
    t = bot.ask("go")
    assert t.route == "clarification" and bot.pending.intent == "project_report"
    t = bot.ask("Packet sniffing with anomaly detection " * 3, confirm=lambda plan: False)
    assert t.route == "cancelled" and t.plan.steps[1].params["brief"].startswith("Packet sniffing")


def test_recorded_answers_carry_no_citation_format():
    from apra.chat.agent import context_note
    note = context_note(f"Sniffers use libpcap [1]. Wireshark decodes fields [1, 2].\n\nSources:\n"
                        f"  [1] {LIB[0]}, p. 6\n  [2] {LIB[2]}, p. 1\n\nNote: 2 drafted sentence(s) were removed.")
    assert "[" not in note.split("\n(")[0] and "Sources" not in note and "Note:" not in note
    assert note.endswith(f"verified against: {LIB[0]}, {LIB[2]})")


def test_assistant_says_when_papers_do_not_answer(tmp_apra):
    from apra.chat.assistant import APRAAssistant

    class Nothing(FakeRetrieval):
        def search(self, query, top_k=6, papers=None):
            return [_rp(1, LIB[0], TEXT_X)]
    bot = APRAAssistant(chat=FakeChat(), coordinator=_coord(), orchestrator=_orch(tmp_apra, Nothing()))
    t = bot.ask("what is the capital of the moon?")
    assert "do not answer this directly" in t.answer and "searched again" in t.answer
    assert "General answer (not from your papers" in t.answer


def test_report_setup_reads_choices_and_summaries_answer_in_chat(tmp_apra):
    from apra.chat import report_setup as rs
    from apra.schemas.plan import Intent
    lib = ["realm.pdf", "1000.pdf"]
    base = Intent(intent="literature_survey", request="draft a report on RAG", topic="RAG")
    assert rs.apply(base, "go", lib) == (base, "") and rs.apply(base, "cancel", lib) == (None, "")
    i, _ = rs.apply(base, "b, 6 chapters, no diagrams", lib)
    assert (i.intent, i.chapters, i.outline, i.diagrams) == ("project_report", 6, "full", False)
    i, _ = rs.apply(base, "make it a research paper on realm.pdf; title: Retrieval in LMs", lib)
    assert (i.intent, i.doc_type, i.papers, i.topic) == ("write_document", "research_paper", ["realm.pdf"],
                                                         "Retrieval in LMs")
    assert rs.apply(base, "i want 12 chapters", lib)[1].startswith("A report can have 4 to 10")
    assert rs.DRAFT.match("Draft a report on REALM retriever training").group(1) == "REALM retriever training"
    c = _coord()
    for text, chat in (("give me a summary of " + LIB[0], True), ("write a summary report of " + LIB[0], False)):
        plan = c.plan(c.classify(text))
        assert [st.subroutine for st in plan.steps] == ["check_library", "summarize"], text
        assert plan.steps[1].params["chat"] is chat and (plan.estimated_minutes < 1) is chat, text
    plan = c.plan(c.classify("compare the papers"))
    assert [st.subroutine for st in plan.steps] == ["search", "compose_answer", "verify_answer"]
    assert plan.steps[0].params["split_papers"]


def test_verify_answer_keeps_a_table_number_worded_like_the_passage():
    class TableNLI(FakeNLI):                       # NLI reads table text badly: always under the bar
        def _score(self, premise, hyp):
            return {"entailment": 0.2, "contradiction": 0.0, "neutral": 0.0}
    table = "Model NQ TQA Exact Match Natural Questions RAG-Seq. 44.5 56.8 DPR 41.5 57.9 achieves score"
    ps = [Passage(1, "S1", LIB[0], 6, table)]
    draft = {"paragraphs": ["RAG achieves an Exact Match score of 44.5 on Natural Questions [P1]. "
                            "RAG achieves an Exact Match score of 44.5 on TriviaQA questions [P1]. "
                            "DPR beats RAG on Natural Questions [P1]."]}
    text = " ".join(verify_answer(draft, ps, TableNLI(), LIB).paragraphs)
    assert "44.5 on Natural Questions [P1]" in text
    assert "TriviaQA" not in text and "beats" not in text      # a word not in the passage / no number: still removed


def test_ollama_down_while_drafting_then_asked_again(tmp_apra):
    llm, up = FakeLLM(), {"ok": False}
    real = llm.chat_json

    def down(system, user, schema, validate=None, retries=2):
        if not up["ok"]:
            raise ConnectionError("[WinError 10061] No connection could be made: localhost:11434")
        return real(system, user, schema, validate, retries)
    llm.chat_json = down
    retrieval = FakeRetrieval()
    orch = _orch(tmp_apra, retrieval, llm)
    plan = _qa_plan()
    run = orch.run(plan)
    s1, s2, s3 = run.tasks
    assert run.status == "failed" and s1["status"] == "completed" and s2["retries"] >= 1   # retried first
    assert s2["details"].startswith("Cannot connect to the Ollama server. Start Ollama") and s3["status"] == "blocked"
    up["ok"] = True                                       # Ollama started again: asking again answers
    assert orch.run(_qa_plan("What accuracy did the sniffer reach, again?")).status == "completed"
