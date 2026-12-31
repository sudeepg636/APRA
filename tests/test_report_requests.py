"""Richer VTU reports: report-request routing and extraction, paper relevance, project documents,
picture captioning, list styling. Offline (fake models)."""
import pytest

from apra.agents.coordinator import Coordinator, normalize_designation, people_changes
from apra.reports.project_docs import ProjectDocs, chunk_text, find_project

LIB = ["2026-AdvancedNetwork.pdf", "Packetsniffing.pdf", "Study_of_Packet_Sniffer_Tools.pdf"]
PROFILE = {"department": "CSE (IoT & CSBT)",
           "coordinator": {"name": "Krishna Kumari N", "designation": "Assistant Professor"},
           "guide": {"name": "Dr. Komala CR", "designation": "Professor", "department": "CSE (IoT & CSBT)"}}
APRA = {"title": "APRA - Agentic Personal Research Assistant", "aliases": ["APRA"],
        "brief": ("APRA is a multi-agent research assistant built with Python, LangGraph and Ollama. " * 3).strip(),
        "documents": []}
MSG = (r"bro i need a vtu style report on topic APRA - AGENTIC PERSONAL RESEARCH ASSISTANT the images are in "
       r"{folder} foldder also add caption to screenshots rather than Screenshot1,2..etc and the new project "
       r"coordinator is Mrs. Lakshmi Hegde Asst prof same dept. and its Major Project Phase 1")


class ReportLLM:
    model = "fake"

    def chat_json(self, system, user, schema, validate=None, retries=2):
        props = schema.get("properties", {})
        if "people" in props:
            d = {"title": "APRA - AGENTIC PERSONAL RESEARCH ASSISTANT",
                 "people": [{"role": "coordinator", "name": "Mrs. Lakshmi Hegde", "designation": "Asst prof",
                             "same_department": True}]}
        else:
            d = {"intent": "chat", "request": user}
        return validate(d) if validate else d


def _coord(relevance, projects=(APRA,)):
    return Coordinator(llm=ReportLLM(), library=lambda: LIB, covers=lambda t: False, log=lambda *a: None,
                       relevance=relevance, projects=lambda: list(projects), profile=lambda: PROFILE,
                       memory_project=lambda: "APRA")


def test_vtu_request_routes_to_project_report(tmp_path):
    (tmp_path / "images").mkdir()
    c = _coord(lambda t, ps: {p: 0.6 for p in ps})
    i = c.classify(MSG.format(folder=tmp_path / "images"))
    assert i.intent == "project_report" and i.method == "rules" and i.outline == "phase1"
    assert i.topic == APRA["title"] and i.brief == APRA["brief"]               # the saved project's brief
    assert i.image_folder == str(tmp_path / "images")
    co = i.detail_changes["coordinator"]
    assert co["name"] == "Mrs. Lakshmi Hegde" and co["designation"].startswith("Assistant Professor, Department of CSE")
    plan = c.plan(c.review(i)[0])
    s2 = plan.steps[-1].params
    draft = next(s for s in plan.steps if s.subroutine == "draft_report")
    assert s2["image_folder"] and s2["detail_changes"] and "Phase 1" in draft.description
    # one step per agent stage; pictures captioned first because the folder was given
    assert [(s.agent.value, s.subroutine) for s in plan.steps] == [
        ("retrieval", "check_library"), ("report", "caption_images"), ("citation", "verify_evidence"),
        ("report", "draft_report"), ("citation", "audit_report"), ("report", "render_report")]
    assert "coordinator = Mrs. Lakshmi Hegde" in plan.deliverable


@pytest.mark.parametrize("text,intent", [
    ("write a literature survey report on packet sniffing", "literature_survey"),
    ("generate my major project phase 2 report on Packet Sniffing", "project_report"),
    ("change the coordinator in my report to Mrs. X", "report_edit"),
    ("add a flowchart to the system design section of my report", "report_edit"),
])
def test_new_report_vs_edit(text, intent):
    assert _coord(lambda t, ps: {}).classify(text).intent == intent


def test_full_outline_for_phase_two():
    i = _coord(lambda t, ps: {}).classify("generate my major project phase 2 report on Packet Sniffing")
    assert i.outline == "full"


def test_unrelated_papers_ask_once_then_continue(tmp_path):
    c = _coord(lambda t, ps: {p: 0.05 for p in ps})
    i = c.classify(MSG.format(folder=tmp_path))
    i2, q = c.review(i)
    assert q and "None of your indexed papers" in q and i2.excluded_papers == LIB
    assert c.review(i2.model_copy(update={"continue_anyway": True}))[1] is None
    # some relevant: keep those, drop the rest, no question
    c = _coord(lambda t, ps: {p: (0.6 if p == "Packetsniffing.pdf" else 0.1) for p in ps})
    i3, q = c.review(i)
    assert q is None and i3.papers == ["Packetsniffing.pdf"] and len(i3.excluded_papers) == 2


def test_relevant_papers_measured_scores():
    from apra.agents.coordinator import relevant_papers
    apra = {"1000.pdf": 0.167, "2005.11401.pdf": 0.305, "2026-AdvancedNetwork.pdf": 0.005, "2312.10997.pdf": 0.311,
            "Packetsniffing.pdf": 0.067, "Study_of_Packet_Sniffer_Tools.pdf": 0.092, "realm.pdf": 0.28}
    assert sorted(relevant_papers(apra)) == ["1000.pdf", "2005.11401.pdf", "2312.10997.pdf", "realm.pdf"]
    assert len(relevant_papers({"a": 0.52, "b": 0.73, "c": 0.6, "rag": 0.05})) == 3
    assert relevant_papers({"a": 0.083, "b": 0.112, "c": 0.124}) == []          # smart farming vs network papers


def test_report_without_project_asks_for_brief_or_document(tmp_path):
    c = _coord(lambda t, ps: {}, projects=())
    i = c.classify("i need a vtu report on Smart Irrigation System")
    q = c.clarification(i)
    assert q and "Smart Irrigation" in q and "document" in q
    doc = tmp_path / "irrigation.md"
    doc.write_text("# Overview\n" + "The system waters crops using soil moisture sensors. " * 10, encoding="utf-8")
    i = c.classify(f"i need a vtu report on Smart Irrigation System, project document {doc}")
    assert i.documents == [str(doc)] and c.clarification(i) is None


def test_people_changes():
    assert normalize_designation("Asst prof") == "Assistant Professor"
    assert normalize_designation("assoc. professor") == "Associate Professor"
    ch = people_changes([{"role": "guide", "name": "Dr. Ravi", "designation": "", "same_department": True}], PROFILE)
    assert ch["guide"] == {"name": "Dr. Ravi", "designation": "Professor", "department": "CSE (IoT & CSBT)"}


def test_assistant_continue_reply(tmp_path):
    from apra.chat.assistant import APRAAssistant
    asst = APRAAssistant.__new__(APRAAssistant)
    asst.coord = _coord(lambda t, ps: {})
    asst.pending = asst.coord.classify(MSG.format(folder=tmp_path))
    i = asst._resolve_pending("continue")
    assert i.continue_anyway and i.intent == "project_report"
    asst.pending = i
    doc = tmp_path / "x.md"
    doc.write_text("text", encoding="utf-8")
    assert asst._resolve_pending(f"use {doc}").documents[-1] == str(doc)


# ------------------------------------------------------------------ project documents
def test_project_docs_context(tmp_path):
    f = tmp_path / "spec.md"
    f.write_text("# Retrieval Agent\nThe retrieval agent runs hybrid BM25 and vector search over chunks.\n\n"
                 "# Citation Agent\nThe citation agent checks every claim with an NLI model before use.\n",
                 encoding="utf-8")
    docs = ProjectDocs.load("APRA is a research assistant with five agents.", [f])
    assert docs.words > 20 and docs.sources
    ctx = docs.context("how are claims checked with NLI", max_chars=400)
    assert ctx.startswith("APRA is") and "citation agent" in ctx.lower()
    assert all(c.heading for c in chunk_text(f.read_text(encoding="utf-8"), "spec.md"))
    assert find_project({"projects": [APRA]}, "APRA - AGENTIC PERSONAL RESEARCH ASSISTANT")["title"] == APRA["title"]
    assert find_project({"projects": [APRA]}, "Smart irrigation") is None


# ------------------------------------------------------------------ pictures
class Vision:
    model = "fake-vision"

    def __init__(self):
        self.calls = 0

    def chat_json(self, system, user, schema, validate=None, retries=2, images=None):
        self.calls += 1
        assert images
        photo = "review" in str(images[0]).replace("\\", "/").split("/")[-1]
        d = {"shows": "students presenting" if photo else "the chat window answering a question",
             "kind": "photo" if photo else "screenshot",
             "caption": "Project review presentation to the panel" if photo else
                        "Chat interface answering a research question with citations",
             "on_topic": True}
        return validate(d) if validate else d


def test_describe_images(tmp_path):
    from apra.reports.images import describe_images, _validate
    from PIL import Image
    folder = tmp_path / "images"
    folder.mkdir()
    for n, colour in (("screenshot1.png", "white"), ("review1.png", "black")):   # different content, own cache
        Image.new("RGB", (40, 30), colour).save(folder / n)
    v = Vision()
    out = describe_images(folder, "APRA", v, tmp_path / "cache", log=lambda *a: None)
    by = {p["path"].split("\\")[-1].split("/")[-1]: p for p in out}
    assert by["screenshot1.png"]["section"] == "Screenshots" and "Chat interface" in by["screenshot1.png"]["caption"]
    assert by["review1.png"]["section"] == "Project Reviews"
    Image.new("RGB", (40, 30), "red").save(folder / "screenshot2.png")
    again = describe_images(folder, "APRA", v, tmp_path / "cache", log=lambda *a: None)
    assert v.calls == 3                                   # cached by content: only the new picture is read
    caps = [d["caption"] for d in again if "screenshot" in d["file"]]
    assert caps[0].endswith("(view 1 of 2)") and caps[1].endswith("(view 2 of 2)")
    with pytest.raises(ValueError):
        _validate({"shows": "x", "kind": "screenshot", "caption": "Screenshot 1", "on_topic": True})


def test_papers_folder_message_ingests(tmp_apra, tmp_path, monkeypatch):
    from apra import config
    from apra.chat.assistant import APRAAssistant
    src = tmp_path / "apra_research_papers"
    src.mkdir()
    for n in ("rag.pdf", "realm.pdf"):
        (src / n).write_bytes(b"%PDF-1.4 fake")
    monkeypatch.setattr(config, "PAPERS_DIR", tmp_path / "library")
    msg = f"this is my research papers on apra {src}"
    assert _coord(lambda t, ps: {}).classify(msg).intent == "ingest"
    asst = APRAAssistant.__new__(APRAAssistant)
    asst.log = lambda *a: None
    out = asst.ingest(msg, indexer=lambda: "Ready: rag.pdf\nPages: 19 | Extracted blocks: 9 | Indexed pieces: 80 "
                                           "(new)\n\nFailed to process realm.pdf: Ollama error: too long")
    assert sorted(p.name for p in (tmp_path / "library").glob("*.pdf")) == ["rag.pdf", "realm.pdf"]
    assert (src / "rag.pdf").exists()                         # originals stay
    assert "rag.pdf: 19 pages, 80 passages  (new)" in out and "realm.pdf: Ollama error" in out
    assert "cannot find" in asst.ingest(r"add papers from C:\no\such\folder", indexer=lambda: "")


def test_list_written_as_code_becomes_bullets():
    from apra.reports.grounded_writer import _unpack_lists
    d = _unpack_lists({"paragraphs": ["Real prose here.", 'bullets=[\n"Coordinator Agent: plans the work.",\n'
                                      '"Retrieval Agent: finds passages."\n]'], "bullets": []})
    assert d["paragraphs"] == ["Real prose here."]
    assert d["bullets"] == ["Coordinator Agent: plans the work.", "Retrieval Agent: finds passages."]
    assert _unpack_lists({"paragraphs": ["Uses [1] lists."]})["paragraphs"] == ["Uses [1] lists."]


def test_page_base_accepts_arabic_chapter_numbers():
    import re
    pat = r"CHAPTER\s+(I|1)\b"
    assert re.match(pat, "CHAPTER 1 INTRODUCTION") and re.match(pat, "CHAPTER I INTRODUCTION")
    assert not re.match(pat, "CHAPTER 10 X") and not re.match(pat, "CHAPTER II X")


# ------------------------------------------------------------------ list styling
def test_rich_item_bolds_lead_in():
    from report_agent import spec as S
    from apra.reports.docx_export import rich_item
    runs = rich_item("Retrieval Agent: searches the indexed papers.", S)
    assert runs[0].style.bold and runs[0].text == "Retrieval Agent: " and runs[1].text.startswith("searches")
    assert rich_item("A plain sentence without a lead-in.", S) == "A plain sentence without a lead-in."


class BriefLLM(ReportLLM):
    """Drafts and revises briefs (auto-brief); records what it was asked."""
    def __init__(self):
        self.calls = []

    def chat(self, system, user, schema=None, images=None):
        self.calls.append((system, user))
        if "edit a project brief" in system:
            return user.split("Brief:\n", 1)[1].split("\n\nChanges", 1)[0].replace("Django", "Flask")
        return "## Brief\nSmart Irrigation waters crops from **soil moisture** readings. Technologies: Django."


def test_auto_brief_draft_ok_and_changes(monkeypatch):
    """User, 2026-12-07: draft the brief like Claude/ChatGPT would, but show it - 'ok' or changes."""
    import apra.reports.brief_draft as bd
    from apra.chat.assistant import APRAAssistant
    monkeypatch.setattr(bd, "gather_context", lambda title, **k: {"papers": ["p.pdf, p. 1: moisture"], "web": ""})
    llm = BriefLLM()
    c = Coordinator(llm=llm, library=lambda: LIB, covers=lambda t: False, log=lambda *a: None,
                    relevance=lambda t, ps: {p: 0.6 for p in ps}, projects=lambda: [], profile=lambda: PROFILE)
    i = c.classify("i need a vtu report on Smart Irrigation System")
    i2, q = c.review(i)
    assert i2.draft_brief.startswith("Smart Irrigation waters crops from soil moisture")   # heading, bold removed
    assert "Reply 'ok'" in q and "AI-drafted" in q
    assert "Project title: Smart Irrigation System" in llm.calls[0][1] and "p.pdf, p. 1" in llm.calls[0][1]
    a = APRAAssistant.__new__(APRAAssistant)
    a.coord, a.log = c, (lambda *x: None)
    monkeypatch.setattr("apra.agents.report_generation.register_project", lambda p, path=None: None)
    a.pending = i2
    changed = a._resolve_pending("it uses Flask, not Django")
    assert "Flask" in changed.draft_brief and not changed.brief
    i3, q3 = c.review(changed)
    assert q3.startswith("Here is the brief with your changes") and len(llm.calls) == 2   # no new draft
    a.pending = i3
    ok = a._resolve_pending("ok go ahead")
    assert ok.brief == i3.draft_brief and ok.brief_drafted and not ok.draft_brief
    assert c.review(ok)[1] is None                         # brief given: on to the plan
    a.pending = i2
    own = a._resolve_pending("My project " + "measures soil moisture with sensors and " * 12)
    assert own.brief.startswith("My project") and not own.brief_drafted


def test_drafted_brief_is_noted_in_the_report_plan(monkeypatch):
    i = _coord(lambda t, ps: {p: 0.6 for p in ps}).classify("write a project report on APRA")
    plan = _coord(lambda t, ps: {p: 0.6 for p in ps}).plan(i.model_copy(update={"brief_drafted": True}))
    assert plan.steps[-1].params["brief_drafted"] is True


@pytest.mark.parametrize("msg,title", [
    ("i need a vtu project report on Smart Attendance System using Face Recognition",
     "Smart Attendance System using Face Recognition"),
    (r"write a project report on Smart Irrigation using the images in C:\x\images", "Smart Irrigation"),
    ("report on topic Packet Sniffing with Anomaly Detection", "Packet Sniffing with Anomaly Detection"),
    ("write a project report on APRA with 7 chapters", "APRA"),
])
def test_title_keeps_using_and_with(msg, title):
    assert Coordinator._title_rule(msg) == title
