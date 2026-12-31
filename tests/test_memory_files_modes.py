"""Memory that updates, reading files by path, and the chat / research mode switch. Offline."""
import pytest

from apra import config
from apra.chat.memory_handler import handle_memory, memory_answer
from apra.tools.memory import user_memory


# ------------------------------------------------------------------ memory
def test_newer_fact_replaces_older(tmp_apra):
    uid = config.USER_ID
    user_memory.save_memory(uid, "project", "My final-year project is Packet Sniffing with Anomaly Detection.")
    user_memory.save_memory(uid, "project", "My final-year project is Packet Sniffing with Anomaly Detection.")
    user_memory.save_memory(uid, "final_year_project", "APRA")          # what the chat model used to save
    user_memory.save_memory(uid, "skills", "I use Python for programming.")
    out = handle_memory("remember that my final year project is APRA")
    assert out.startswith("Saved: My final year project is APRA.") and "Packet Sniffing" in out
    facts = user_memory.list_memories(uid)
    assert "Packet Sniffing" not in facts and facts.count("APRA") == 1 and "Python" in facts
    assert memory_answer("what is my final year project?") == "Your final year project is APRA."
    assert memory_answer("what is the capital of france?") is None


def test_forget_and_list(tmp_apra):
    handle_memory("remember that my daily study time is 4 hours")
    handle_memory("bro remember my guide is Dr. Komala CR")
    assert "Dr. Komala CR" in handle_memory("what do you know about me")
    assert handle_memory("forget my study time").startswith("Deleted: My daily study time")
    assert "study time" not in user_memory.list_memories(config.USER_ID)
    assert memory_answer("who is my guide") == "Your guide is Dr. Komala CR."


def test_subject_of():
    assert user_memory.subject_of("My final-year project is APRA.") == "final year project"
    assert user_memory.subject_of("APRA", "final_year_project") == "final year project"
    assert user_memory.subject_of("I use Python.", "skills") == ""


# ------------------------------------------------------------------ files
class EchoLLM:
    def __init__(self):
        self.user = ""

    def chat(self, system, user, schema=None, images=None):
        self.user = user
        return "ANSWER"


def test_file_question_reads_the_file(tmp_path):
    from apra.chat.file_reader import answer_about_files, find_paths
    f = tmp_path / "My Notes" / "README.md"
    f.parent.mkdir()
    f.write_text("# APRA\nAPRA has five agents: Coordinator, Retrieval, Orchestrator, Citation, Report.",
                 encoding="utf-8")
    assert find_paths(f"what is in {f} and who wrote it?") == [f]           # path with a space
    llm = EchoLLM()
    out = answer_about_files(f"what agents are described in {f}", llm=llm)
    assert out.startswith("README.md:") and "five agents" in llm.user and "Question: what agents are described in" \
        in llm.user
    listing = answer_about_files(f"what files are in {f.parent}", llm=llm)
    assert "README.md" in listing and "1 item" in listing
    assert "cannot find" in answer_about_files(r"read C:\no\such\file.md", llm=llm)


def test_long_file_uses_matching_parts(tmp_path):
    from apra.chat.file_reader import answer_about_files
    f = tmp_path / "spec.md"
    f.write_text("\n\n".join(f"# Section {i}\n" + "Filler text about nothing in particular. " * 40
                             for i in range(30)) + "\n\n# Citation Agent\nThe citation agent uses NLI with a "
                 "threshold of 0.80.", encoding="utf-8")
    llm = EchoLLM()
    out = answer_about_files(f"what threshold does the citation agent use in {f}", llm=llm)
    assert "most relevant parts" in out and "0.80" in llm.user and len(llm.user) < 8000
    g = tmp_path / "migration.md"
    g.write_text("\n\n".join(f"## Stage {s}\nStage {s} changed " + "many small things. " * 60
                             for s in "ABCDE") + "\n\n## Stage F (2026-12-06): Coordinator\nThe chat now plans.",
                 encoding="utf-8")
    answer_about_files(f"read {g} and tell me what changed in stage F", llm=llm)
    assert "The chat now plans" in llm.user


@pytest.mark.parametrize("text,intent", [
    (r"what is in {f}", "file"),
    (r"summarise {f} for me", "file"),
    (r"this is my research papers on apra {d}", "ingest"),
    (r"remember that my project document is {f}", "memory"),
    (r"add the image {img} to Screenshots with caption X", "report_edit"),
])
def test_path_routing(tmp_path, text, intent):
    from test_report_requests import _coord
    d = tmp_path / "papers"
    d.mkdir()
    f = tmp_path / "notes.md"
    f.write_text("x", encoding="utf-8")
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    msg = text.format(f=f, d=d, img=img)
    assert _coord(lambda t, ps: {}).classify(msg).intent == intent


# ------------------------------------------------------------------ the user's own project
@pytest.mark.parametrize("text,intent", [
    ("summarize about my project apra in 3-6 sentences", "project"),
    ("summarize my final year project", "project"),
    ("what are the agents in APRA?", "project"),
    ("summarize realm.pdf", "summarize_paper"),
    ("summarize the paper on dense passage retrieval", "summarize_paper"),
    ("remember that my final year project is APRA", "memory"),
    ("i need a vtu report on topic APRA", "project_report"),
])
def test_project_questions_route_to_the_project(text, intent):
    from test_report_requests import _coord
    assert _coord(lambda t, ps: {}).classify(text).intent == intent


def test_project_answer_uses_project_documents(tmp_path, monkeypatch):
    from apra.chat.project_qa import answer_about_project, named_project
    spec = tmp_path / "spec.md"
    spec.write_text("# Agents\nAPRA has a Coordinator, a Retrieval agent and a Citation agent that checks claims "
                    "with NLI.", encoding="utf-8")
    proj = {"title": "APRA - Agentic Personal Research Assistant", "aliases": ["APRA"],
            "brief": "APRA is a local multi-agent research assistant built with LangGraph and Ollama.",
            "documents": [str(spec)]}
    llm = EchoLLM()
    out = answer_about_project("summarize my project apra", proj, llm=llm)
    assert "LangGraph" in llm.user and "Citation agent" in llm.user and "spec.md" in out
    assert named_project("tell me about my project", [proj, {"title": "Other"}], "APRA") is proj
    assert named_project("tell me about my project", [proj, {"title": "Other"}], "") is None
    assert named_project("what is a rapid prototype", [proj]) is None        # 'apra' inside another word


# ------------------------------------------------------------------ web
def test_off_topic_results_dropped():
    from apra.tools.web.web_search import on_query, query_terms
    t = query_terms("Prime Minister of India 2026 current PM")
    assert t == {"prime", "minister", "india", "pm"}
    assert on_query({"title": "PM Modi's 2026 Wrapped", "body": "India's year ... Prime Minister"}, t)
    assert not on_query({"title": "Kansas and Missouri fans hope basketball rivalry continues after final game "
                                  "under current contract"}, t)


def test_web_answer_is_compact_and_cites(tmp_apra):
    from apra.chat.web_answer import answer_from_web, search_query
    assert search_query("bro search the web for latest LangGraph release") == "latest LangGraph release"
    results = [{"title": f"T{i}", "url": f"https://x{i}.org", "publisher": "x", "date": "2026-12-01",
                "snippet": "s", "content": "Prime Minister of India content. " * 100} for i in range(4)]
    llm = EchoLLM()
    out = answer_from_web("who is the current PM of India", llm=llm, search=lambda q, n: results,
                          log=lambda *a: None)
    assert len(llm.user) < 3600 and "https://x0.org" in out and "not verified" in out    # ~1,000 tokens


def test_best_excerpt_finds_the_answer_mid_page():
    from apra.tools.web.web_search import best_excerpt, query_terms
    page = ("The prime minister heads the government. " + "History of the office and its powers. " * 60 +
            "Narendra Modi is the current prime minister of India, in office since 2014. " +
            "Other trivia about the residence. " * 40)
    ex = best_excerpt(page, query_terms("who is the current prime minister of india"), 300)
    assert "Narendra Modi" in ex
    # the real Wikipedia shape: the answer sentence sits deep in a long page full of 'prime minister'
    page = ("The prime minister of India is the prime minister and the prime minister's office. " * 500 +
            "Narendra Modi, who is the current prime minister of India, serving since 26 May 2014. " +
            "The prime minister ranks third. " * 100)
    assert "Narendra Modi" in best_excerpt(page, query_terms("who is the current prime minister of india"), 450)


def test_current_events_go_to_the_web(tmp_apra, monkeypatch):
    import apra.chat.web_answer as wa
    monkeypatch.setattr(wa, "answer_from_web", lambda text, log=None: "WEB")
    a = _assistant("chat")
    assert a.ask("who is the current prime minister of india").route == "web"
    assert a.ask("tell me a joke").route == "chat"


@pytest.mark.parametrize("text,web", [
    ("who is the cm of karnataka", True),
    ("who is the prime minister of india", True),
    ("who is the CEO of OpenAI", True),
    ("who won the IPL", True),
    ("what is the price of gold in india", True),
    ("what is the latest version of python", True),
    ("weather in bengaluru today", True),
    ("what is the capital of france", False),
    ("what is the rank of a matrix", False),
    ("what is a good learning rate for adam", False),
    ("who is the author of the RAG paper", False),
    ("tell me a joke", False),
    ("explain machine learning", False),
])
def test_changing_facts_need_the_web(text, web):
    from apra.chat.web_answer import needs_web
    assert needs_web(text) is web


def test_abbreviations_expanded_for_search():
    from apra.chat.web_answer import expand
    from apra.tools.web.web_search import on_query, query_terms
    q = expand("who is the cm of karnataka")
    assert q == "who is the chief minister of karnataka"
    assert on_query({"title": "Chief Minister of Karnataka - Wikipedia"}, query_terms(q))


def test_search_falls_back_to_wikipedia_and_stops_on_time(monkeypatch):
    import time
    import apra.tools.web.web_search as ws

    class Refusing:
        calls = 0

        def text(self, *a, **k):
            Refusing.calls += 1
            time.sleep(0.05)
            raise RuntimeError("No results found.")
    assert ws.text_search(Refusing(), "q", 5, budget=0.2) == [] and Refusing.calls < 10   # budget, not 20 tries

    class FakeDDGS(Refusing):
        def __init__(self, timeout=None): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr("ddgs.DDGS", FakeDDGS)
    monkeypatch.setattr(ws, "SEARCH_BUDGET_S", 0.1)
    monkeypatch.setattr(ws, "wikipedia_results", lambda q, n: [{"title": "Chief Minister of Karnataka - Wikipedia",
                                                              "url": "https://en.wikipedia.org/x"}])
    assert ws.search_results("who is the chief minister of karnataka")[0]["title"].startswith("Chief Minister")


def test_long_history_is_trimmed():
    from apra.chat.agent import MAX_MESSAGE_CHARS
    assert MAX_MESSAGE_CHARS <= 2000


# ------------------------------------------------------------------ modes
class Chat:
    def __init__(self):
        self.asked = []

    def record(self, *a):
        pass

    def history(self, n):
        return []

    def ask(self, text):
        self.asked.append(text)
        return "chat answer"

    def general_answer(self, *a, **k):
        return "general"


def _assistant(router_intent):
    from apra.agents.coordinator import Coordinator
    from apra.chat.assistant import APRAAssistant

    class Router:
        def chat_json(self, system, user, schema, validate=None, retries=2):
            return {"intent": router_intent, "request": user.rsplit("User message: ", 1)[-1]}
    a = APRAAssistant.__new__(APRAAssistant)
    a.coord = Coordinator(llm=Router(), library=lambda: ["rag.pdf"], covers=lambda t: False, log=lambda *x: None,
                          relevance=lambda t, ps: {})
    a.chat, a.pending, a.log, a.mode, a.last = Chat(), None, lambda *x: None, "auto", None
    a.coord.plan = lambda intent: (_ for _ in ()).throw(RuntimeError(f"PLANNED {intent.intent}"))
    return a


def test_modes(tmp_apra):
    a = _assistant("chat")
    assert a.ask("tell me about transformers").route == "chat"
    assert "research" in a.ask("/mode research").answer and a.mode == "research"
    with pytest.raises(RuntimeError, match="PLANNED paper_question"):
        a.ask("tell me about transformers")
    assert a.ask("/mode chat").route == "mode"
    a2 = _assistant("paper_question")
    a2.mode = "chat"
    assert a2.ask("what is RAG").route == "chat"
    with pytest.raises(RuntimeError, match="PLANNED paper_question"):
        a2.ask("?? what is RAG")                           # one message in research mode
    assert a2.ask("!! what is RAG").route == "chat"
    assert a2.mode == "chat"
    assert "Unknown mode" in a2.ask("/mode turbo").answer


def test_memory_question_beats_research_mode(tmp_apra):
    handle_memory("remember that my final year project is APRA")
    a = _assistant("chat")
    a.mode = "research"
    t = a.ask("what is my final year project?")
    assert t.route == "memory" and t.answer == "Your final year project is APRA."


def test_help_topics_and_manual():
    """User, 2026-12-07: a help / manual page for APRA's commands."""
    import re
    from apra.agents.coordinator import _HELP
    from apra.chat import manual
    for msg, topic in [("help", None), ("/help memory", "memory"), ("help reports", "reports"),
                       ("how do i use memory", "memory"), ("what commands are there", None), ("manual", None)]:
        assert re.search(_HELP, msg.lower()), msg
        assert manual.topic_of(msg) == topic, msg
    assert not re.search(_HELP, "help me write a report on apra")
    assert re.search(_HELP, "how do i add papers") and re.search(_HELP, "how can i change the guide in my report?")
    assert not re.search(_HELP, "how do i train a retriever according to the papers")
    assert "save that finding" in manual.topic_text("memory") and "help <topic>" in manual.topic_text("memory")
    over = manual.overview(["Papers: 4 indexed"])
    assert all(f"help {n}" in over for n in manual.ORDER) and "APRA_USER_MANUAL.md" in over
    from pathlib import Path
    doc = Path(__file__).resolve().parent.parent / "docs" / "APRA_USER_MANUAL.md"
    assert doc.read_text(encoding="utf-8") == manual.manual_markdown()     # regenerate: python -m apra.chat.manual


def test_agents_help_names_the_orchestrator(capsys):
    """User, 2026-12-07: 'where is my orchestrator agent??' - all five agents in the help, and the
    Orchestrator's own lines in chat."""
    import re
    from apra.agents.coordinator import _HELP
    from apra.chat import manual
    from apra.chat.prompt_screen import screen
    for msg in ("where is my orchestrator agent", "bro main thing where is my orchestrator agent ??",
                "what does the citation agent do", "how does apra work", "help agents"):
        assert re.search(_HELP, msg.lower()) and manual.topic_of(msg) == "agents", msg
        assert screen(msg).intent in (None, "", "chat") or screen(msg).intent != "memory", msg
    over = manual.overview()
    assert all(a in over for a in ("Coordinator", "Orchestrator", "Retrieval", "Citation", "Report Generation"))
    assert "3. Orchestrator Agent (orchestrator.py)" in manual.topic_text("agents")
    from apra.cli.chat import _event
    _event("start", {"step_id": "s2", "agent": "report", "description": "Write the report", "attempt": 1,
                     "max_retries": 0})
    _event("blocked", {"step_id": "s3", "agent": "citation"})
    _event("finish", {"status": "completed", "steps": 2, "seconds": 3.0, "run_dir": "runs/x"})
    out = capsys.readouterr().out
    assert "[Orchestrator] step s2 -> Report Generation Agent: Write the report ..." in out
    assert "[Orchestrator] step s3 -> Citation Agent: BLOCKED" in out and "[Orchestrator] run completed" in out
    from apra.graph.orchestrator import Orchestrator as Old            # old import path still works
    from apra.agents.orchestrator import Orchestrator
    assert Old is Orchestrator


def test_style_followup_reuses_the_previous_question(tmp_apra, monkeypatch):
    """User, 2026-12-08: 'how to install and setup mongodb in windows ?' then 'give step by step answer bro'
    searched the web for 'give step by step answer bro'."""
    from apra.chat.followup import style_followup
    prev = "how to install and setup mongodb in windows ?"
    assert style_followup("give step by step answer bro", prev) == "give step by step answer bro"
    for new in ("explain RAG step by step", "give me examples of mongodb queries", "what is the price of mongodb"):
        assert style_followup(new, prev) is None, new
    assert style_followup("in detail", "") is None
    import apra.chat.web_answer as wa
    asked = []
    monkeypatch.setattr(wa, "answer_from_web", lambda q, log=None, style="", **k: asked.append((q, style)) or "ANS")
    a = _assistant("web_search")
    t1 = a.ask("how to install and setup mongodb in windows ?")
    assert t1.route == "web" and asked[-1] == ("how to install and setup mongodb in windows ?", "")
    t2 = a.ask("give step by step answer bro")
    assert t2.route == "web" and asked[-1] == ("how to install and setup mongodb in windows ?",
                                               "give step by step answer bro")
    a.last_question = {"route": "papers", "text": "how does REALM train its retriever?"}
    a.coord.plan = lambda intent: (_ for _ in ()).throw(RuntimeError(f"PLANNED {intent.request}"))
    with pytest.raises(RuntimeError, match="PLANNED how does REALM train its retriever - answer: explain in detail"):
        a.ask("explain in detail")


def test_web_install_questions_and_real_urls():
    from apra.chat.web_answer import needs_web
    from apra.tools.web.web_search import real_url
    assert needs_web("how to install and setup mongodb in windows ?") and needs_web("mongodb installation steps")
    assert not needs_web("how to write a for loop in python")
    assert real_url("/go/v1/AXA3M1jb6NZQ") == ""                       # tracking link: dropped
    assert real_url("//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa&rut=1") == "https://example.com/a"
    assert real_url("https://r.search.yahoo.com/RV=2/RU=https%3a%2f%2fwww.geeksforgeeks.org%2fmongodb%2f/RK=2") == \
        "https://www.geeksforgeeks.org/mongodb/"
    assert real_url("https://www.mongodb.com/docs/") == "https://www.mongodb.com/docs/"
