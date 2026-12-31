"""Stage H: memory kinds, provenance, dedup, correction, deletion, findings, report log. Offline."""
import json
import sqlite3
from datetime import date

import pytest

from apra import config
from apra.chat import memory_handler as mh
from apra.memory import research
from apra.memory.store import MemoryStore, store

UID = "u1"
APRA = {"title": "APRA - Agentic Personal Research Assistant", "aliases": ["APRA", "Agentic Personal Research Assistant"]}


@pytest.fixture
def projects(monkeypatch):
    import apra.agents.report_generation as rg
    monkeypatch.setattr(rg, "load_projects", lambda path=None: [APRA])


ANSWER = {   # a paper_question task output: [P#]-tagged paragraphs + passages
    "status": "supported",
    "passages": [{"n": 1, "source_id": "realm.pdf:p3:c2", "filename": "realm.pdf", "page": 3, "text": "...",
                  "section": ""},
                 {"n": 2, "source_id": "2005.11401.pdf:p1:c0", "filename": "2005.11401.pdf", "page": 1,
                  "text": "...", "section": ""}],
    "paragraphs": ["REALM pre-trains a retriever jointly with the language model [P1]. RAG combines a parametric "
                   "generator with a dense retriever [P2]. This matters for grounding.",
                   "Taken together, retrieval quality limits how well answers are grounded."]}


def test_store_kinds_dedup_replace_correct_delete(tmp_apra):
    s = store()
    a, _ = s.add(UID, "personal", "My guide is Dr. A.", subject="guide")
    same, rep = s.add(UID, "personal", "my guide is dr a")                    # same text: no duplicate
    assert same.id == a.id and rep == [] and len(s.items(UID)) == 1
    b, rep = s.add(UID, "personal", "My guide is Mrs. B.", subject="guide")  # newer fact on the subject wins
    assert [m.id for m in rep] == [a.id] and b.history[0]["replaced"] == "My guide is Dr. A."
    assert [m.text for m in s.items(UID)] == ["My guide is Mrs. B."]
    c = s.correct(UID, b.id, "My guide is Mrs. Priya Sharma")
    assert c.text.endswith("D. B.") and c.history[-1]["was"] == "My guide is Mrs. B."
    assert s.delete(UID, b.id) and s.get(UID, b.id) is None and not s.delete(UID, b.id)
    with pytest.raises(ValueError):
        s.add(UID, "gossip", "x")


def test_verified_needs_a_page(tmp_apra):
    m, _ = store().add(UID, "research", "RAG uses a dense retriever.", status="verified", source={"filename": "x.pdf"})
    assert m.status == "note"                                  # §12.5: no unsourced 'verified'
    m, _ = store().add(UID, "research", "REALM trains the retriever.", status="verified",
                       source={"filename": "realm.pdf", "page": 3})
    assert m.status == "verified" and m.cite() == "realm.pdf, p. 3"
    m2 = store().correct(UID, m.id, "REALM trains the retriever and the reader.")
    assert m2.status == "note"                                 # edited: no longer the paper's words


def test_old_table_is_migrated(tmp_path):
    db = tmp_path / "memory.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, user_id TEXT, category TEXT, fact TEXT, "
                "created_at TEXT)")
    con.execute("INSERT INTO memories (user_id, category, fact, created_at) VALUES ('default', 'project', "
                "'My final year project is APRA.', '2026-12-01T10:00:00')")
    con.commit()
    con.close()
    s = MemoryStore(db)
    items = s.items("default")
    assert len(items) == 1 and items[0].kind == "personal" and items[0].subject == "final year project"
    assert items[0].created_at.startswith("2026-12-01")
    assert len(MemoryStore(db).items("default")) == 1            # once only
    s.close()


def test_remember_kinds_and_project_recall(tmp_apra, projects):
    assert "(preference)" in mh.handle_memory("remember I prefer more bullets in reports")
    out = mh.handle_memory("remember for APRA we use Chroma for the vector store")
    assert "(project APRA)" in out
    assert "Chroma" in mh.handle_memory("what did we decide for APRA?")
    out = mh.handle_memory("remember that my final year project is APRA")      # 'my ...' stays personal
    assert "(project" not in out
    listing = mh.handle_memory("list my memories")
    assert "Your preferences:" in listing and "Project APRA:" in listing and "About you:" in listing


def test_correct_and_forget_by_number(tmp_apra):
    out = mh.handle_memory("remember my study time is 4 hours")
    n = int(out.rsplit("#", 1)[1])
    assert "5 hours" in mh.handle_memory(f"correct #{n} to My study time is 5 hours")
    assert mh.handle_memory(f"forget #{n}").startswith(f"Deleted #{n}")
    assert "no memory" in mh.handle_memory(f"forget #{n}")


def test_save_findings_with_sources(tmp_apra):
    assert "no answer from your papers" in mh.handle_memory("save that finding", last_answer=None)
    out = mh.handle_memory("save these findings", last_answer={"question": "how does REALM retrieve?",
                                                                "data": ANSWER})
    assert "Saved 3 finding(s)" in out and "realm.pdf, p. 3; verified" in out
    assert "APRA's inference, not verified" in out             # the 'Taken together' sentence
    assert "This matters" not in out                            # untagged filler is not a finding
    recall = mh.handle_memory("what findings have I saved about the retriever")
    assert "REALM pre-trains a retriever" in recall and "realm.pdf, p. 3" in recall
    by_paper = mh.handle_memory("what findings have I saved about realm")         # the paper's name, not the text
    assert f"(realm.pdf, p. 3; verified; saved {date.today().isoformat()})" in by_paper
    assert "(APRA's inference, not verified; saved" in by_paper            # status said once
    again = mh.handle_memory("save that finding", last_answer={"question": "q", "data": ANSWER})
    assert len(store().items(config.USER_ID, kinds=["research"])) == 3 and "Saved 3" in again   # no duplicates
    unchecked = {**ANSWER, "status": "unverified"}
    fs = research.findings_from_answer(unchecked)
    assert fs[0]["status"] == "note"                           # NLI did not run: not verified


def test_research_note(tmp_apra):
    out = mh.handle_memory("save research question: how do agents verify their citations?")
    assert "research question" in out and "not a verified finding" in out
    m = store().items(config.USER_ID, kinds=["research"])[0]
    assert m.status == "user_fact" and m.source["type"] == "research_question"


def test_report_names_and_log(tmp_apra, projects):
    root = tmp_apra / "reports"
    root.mkdir()
    name, folder = research.report_name(APRA["title"], "project_report", APRA, root, date(2026, 12, 7))
    assert (name, folder) == ("APRA Project Report 2026-12-07", "APRA_Project_Report_2026-12-07")
    (root / folder).mkdir()
    assert research.report_name(APRA["title"], "project_report", APRA, root, date(2026, 12, 7)) == \
        ("APRA Project Report 2026-12-07 (2)", "APRA_Project_Report_2026-12-07_2")
    name2, _ = research.report_name("AI-Based Semi Autonomous Red Teaming Framework with Human-in-the-Loop Feedback",
                                    "literature_review", None, None, date(2026, 12, 8))
    assert name2.startswith("AI-Based Semi Autonomous") and name2.endswith("Literature Survey 2026-12-08")
    research.log_report(config.USER_ID, name=name, report_id="RPT-20261207-abc12345", folder=str(root / folder),
                        kind="project_report", title=APRA["title"], project="APRA", chapters=10,
                        template="apra_phase1", papers=["REALM: Retrieval-Augmented Language Model Pre-Training"])
    out = mh.handle_memory("which papers did my APRA report cite?")
    assert "APRA Project Report 2026-12-07" in out and "10 chapters" in out and "REALM" in out
    assert "Reports: APRA Project Report 2026-12-07" in mh.handle_memory("what did we decide for APRA")


def test_memory_commands_are_routed(tmp_apra):
    from apra.chat.prompt_screen import screen
    for msg in ("save that finding", "what findings have I saved about RAG", "which papers did my APRA report cite",
                "correct #3 to my guide is X", "forget #4", "my report history"):
        assert screen(msg).intent == "memory", msg


def test_memory_context_only_strong_matches(tmp_apra):
    mh.handle_memory("remember I prefer bullet points in my reports")
    ctx, used = mh.memory_context("make the reports with more bullet points")
    assert used and "bullet points" in ctx
    assert mh.memory_context("what is the capital of france") == ("", [])


def test_report_ref_readable_names():
    from apra.chat.report_edits import report_ref
    assert report_ref("change the guide in APRA_Project_Report_2026-12-07_2 to X") == "APRA_Project_Report_2026-12-07_2"
    assert report_ref("change the guide to X") == "latest"


def test_memory_list_wordings_and_uni_synonym(tmp_apra):
    from apra.chat.memory_handler import handle_memory
    from apra.tools.memory import user_memory
    user_memory.remember("u", "College is under VTU (Visvesvaraya Technological University)")
    assert "VTU" in handle_memory("what is my uni", "u")
    for t in ("list memory", "whats in the memory", "what's in your memory", "show memories"):
        assert handle_memory(t, "u").startswith("What I have saved about you"), t
