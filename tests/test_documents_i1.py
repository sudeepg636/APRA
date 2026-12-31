"""Stage I1 part 2: the document-type system (registry, routing, builder, layout, task)."""
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from apra.analysis import analyse
from apra.documents import all_types, detect, get, topic_of
from apra.schemas.report import ReportBlock
from tests.test_analysis_i1 import DOSSIERS, YEARS


def _dossiers():
    d = copy.deepcopy(DOSSIERS)
    n = 0
    for facts in d.values():
        for lst in facts.values():
            for f in lst:
                n += 1
                f["claim_id"] = f"CLM-{n:04d}"
                f["ids"] = [f"S{n:05d}"]                 # real source-id format (the schema checks it)
    return d


def _bundle(d):
    smap = {f["ids"][0]: {"page": f["page"]} for facts in d.values() for lst in facts.values() for f in lst}
    return SimpleNamespace(papers={fn: SimpleNamespace(shown_dossier=x) for fn, x in d.items()}, source_map=smap)


class FakeWriter:
    """Stands in for the grounded writer: one generated paragraph per section, bullets when asked."""
    brief, docs = "", None

    def __init__(self):
        self.calls = []
        self.llm = SimpleNamespace(chat=lambda system, user: "It grounds the topic in a measured method.")

    def plan_chapter(self, chapter, sections):
        return {}

    def write(self, chapter, heading, **kw):
        self.calls.append((chapter, heading, kw.get("about_project", False)))
        out = [ReportBlock(kind="paragraph", provenance="generated", text=f"{heading} text written here.")]
        if kw.get("bullets"):
            out.append(ReportBlock(kind="bullet", provenance="generated", text="Point: an explanation."))
        return out

    def table(self, *a, **k):
        return []

    def flowchart(self, *a, **k):
        return []

    def architecture(self, *a, **k):
        return []

    def diagram(self, *a, **k):
        return []


def test_registry_detect_and_topic():
    keys = [t.key for t in all_types()]
    assert keys == ["project_paper", "research_paper", "executive_summary", "systematic_review", "proposal", "comparative_analysis",
                    "annotated_bibliography"]
    cases = {"write an executive summary on retrieval augmented generation": ("executive_summary",
                                                                              "retrieval augmented generation"),
             "draft a review paper on RAG": ("research_paper", "RAG"),
             "write a systematic literature review on dense retrieval": ("systematic_review", "dense retrieval"),
             "prepare a research proposal about red teaming agents": ("proposal", "red teaming agents"),
             "make a comparative analysis report of my papers": ("comparative_analysis", ""),
             "annotated bibliography": ("annotated_bibliography", "")}
    for msg, (key, topic) in cases.items():
        doc = detect(msg)
        assert doc is not None and doc.key == key, msg
        assert topic_of(msg, doc) == topic, msg
    assert detect("how does REALM train its retriever") is None
    assert get("proposal").needs_text().startswith("at least 1")
    with pytest.raises(KeyError):
        get("novel")


def _coord(lib=("a.pdf", "b.pdf", "c.pdf")):
    from apra.agents.coordinator import Coordinator

    class Router:
        def chat_json(self, system, user, schema, validate=None, retries=2):
            return {"intent": "chat", "request": user.rsplit("User message: ", 1)[-1]}
    return Coordinator(llm=Router(), library=lambda: list(lib), covers=lambda t: False, log=lambda *x: None,
                       relevance=lambda t, ps: {}, projects=lambda: [])


def test_routing_clarification_and_plan():
    c = _coord()
    i = c.classify("write a systematic literature review on dense retrieval")
    assert (i.intent, i.doc_type, i.topic) == ("write_document", "systematic_review", "dense retrieval")
    assert c.classify("write an executive summary").doc_type == "executive_summary"
    assert c.classify("what is an executive summary and why do companies use them").intent != "write_document"
    assert c.classify("write a literature survey on RAG").intent == "literature_survey"      # reports unchanged
    plan = c.plan(i)
    assert [s.subroutine for s in plan.steps] == ["check_library", "write_document"]
    assert plan.steps[1].params["doc_type"] == "systematic_review" and "systematic literature review" in plan.deliverable
    one = _coord(lib=("a.pdf",))
    q = one.clarification(one.classify("write a comparative analysis report"))
    assert q and "at least 2" in q


@pytest.mark.parametrize("key", ["research_paper", "executive_summary", "systematic_review", "proposal",
                                 "comparative_analysis", "annotated_bibliography"])
def test_every_type_builds_and_renders(key, tmp_path):
    from apra.documents.builder import build_document
    from apra.reports.docx_export import export_report
    d = _dossiers()
    a = analyse(d, YEARS)
    w = FakeWriter()
    doc = get(key)
    rep = build_document(doc, a, _bundle(d), w, title="Retrieval for Question Answering", log=lambda *x: None,
                         bibliography={fn: f"A. Author, “{fn}”, 2020." for fn in d})
    heads = [s.heading for s in rep.sections]
    for chapter, _ in doc.outline:
        assert chapter in heads, (key, chapter)
    if key not in ("executive_summary", "comparative_analysis"):   # those cite through tables and the writer
        assert rep.reported_blocks(), key                     # verified facts with claim ids
    assert not [x for x in w.calls if x[2]], "no brief: nothing is written as the user's own project"
    if doc.abstract_words:
        assert rep.sections[0].heading == "Abstract"
    files, warnings, spec = export_report(
        rep, tmp_path, ["docx", "md"], preset=doc.preset, meta={"document_type": doc.title},
        references=[f"Ref {fn}" for fn in d], diagrams=False,
        layout={"title_block": [doc.title], "toc": doc.toc, "page_breaks": False,
                **{k: v for k, v in doc.layout.items() if k != "subtitle"}})
    assert files["docx"].exists()
    ids = [s.id for s in spec.sections]
    assert ids[0] == "title" and ("toc" in ids) == doc.toc
    chapters = [s for s in spec.sections if s.kind == "chapter"]
    assert not any(s.new_page for s in chapters[1:])          # sections run on
    from docx import Document
    text = "\n".join(p.text for p in Document(str(files["docx"])).paragraphs)
    first = ("I. " + doc.outline[0][0]) if doc.preset == "apra_ieee" else "1. " + doc.outline[0][0].upper()
    assert "Retrieval for Question Answering" in text and first in text


def test_inferred_and_suggested_text_is_labelled():
    from apra.documents.builder import build_document
    d = _dossiers()
    rep = build_document(get("research_paper"), analyse(d, YEARS), _bundle(d), FakeWriter(), title="T",
                         log=lambda *x: None)
    text = " ".join(b.text for s in rep.sections for b in s.blocks)
    assert "inferred by this review" in text
    exp = build_document(get("executive_summary"), analyse(d, YEARS), _bundle(d), FakeWriter(), title="T",
                         log=lambda *x: None)
    assert "APRA's suggestions" in " ".join(b.text for s in exp.sections for b in s.blocks)


def test_task_and_chat_answer(tmp_path):
    from apra.graph import tasks
    from apra.schemas.common import CheckStatus

    class Agent:
        report_name = "RAG Executive Summary 2026-12-08"

        def write_document(self, req, doc_type, brief="", results=""):
            assert doc_type == "executive_summary" and req.user_question == "RAG"
            rep = SimpleNamespace(report_id="RPT-1", warnings=[], evidence_gate="VERIFIED_DRAFT", sections=[])
            res = SimpleNamespace(artifacts=[SimpleNamespace(artifact_type="docx", uri=str(tmp_path / "x.docx"))],
                                  validation_results=[SimpleNamespace(name="docx_reopens", mandatory=True,
                                                                      status=CheckStatus.PASSED, details="")],
                                  status=SimpleNamespace(value="completed"), metrics={})
            return rep, res
    ctx = tasks.TaskContext(request={}, params={"doc_type": "executive_summary", "title": "RAG"},
                            inputs={"s1": {"scope": ["a.pdf"]}}, run_dir=tmp_path,
                            services=SimpleNamespace(report=Agent()))
    tasks.report_stats = lambda r: {}
    out = tasks.t_write_document(ctx)
    assert out.checks[0].status == CheckStatus.PASSED and out.data["document_type"] == "Executive Summary"
    assert out.data["name"] == "RAG Executive Summary 2026-12-08"


def test_titles_and_experiment_names():
    from apra.documents.blocks import experiments
    from apra.documents.types import display_title
    assert display_title("a survey of rag for open-domain qa") == "A Survey of RAG for Open-Domain QA"
    assert display_title("APRA - Agentic Personal Research Assistant") == "APRA - Agentic Personal Research Assistant"
    d = _dossiers()
    a = analyse(d, YEARS)
    titles = {"realm.pdf": "REALM: Retrieval-Augmented Language Model Pre-Training"}
    text = " ".join(b.text for b in experiments(a, list(d), titles))
    assert "the method of realm" not in text and "the method in." not in text
    assert "'REALM'" in text or "dense_retrieval" in text


def test_research_paper_ieee_layout(tmp_path):
    """The research paper follows the user's IEEE conference paper: title across the page, then two columns,
    'Abstract—' run-in, 'I. Introduction' / 'A. ...' headings, 'TABLE I' captions, 8 pt references."""
    from docx import Document
    from docx.oxml.ns import qn
    from apra.agents.report_generation import index_terms
    from apra.documents.builder import build_document
    from apra.reports.docx_export import export_report
    d = _dossiers()
    a = analyse(d, YEARS)
    doc = get("research_paper")
    assert doc.preset == "apra_ieee" and doc.layout["columns"] == 2
    rep = build_document(doc, a, _bundle(d), FakeWriter(), title="Retrieval for Question Answering",
                         log=lambda *x: None, bibliography={fn: f"A. Author, “{fn}”, 2020." for fn in d})
    rep.sections[3].blocks.append(__import__("apra.schemas.report", fromlist=["ReportBlock"]).ReportBlock(
        kind="table", provenance="apra", caption="Example", header=["A", "B"], rows=[["1", "2"]]))
    lay = {"title_block": ["Prepared with APRA"], "toc": False, "page_breaks": False, **doc.layout,
           "index_terms": index_terms("retrieval for question answering", a)}
    lay.pop("subtitle")
    files, _, spec = export_report(rep, tmp_path, ["docx"], preset=doc.preset, meta={"document_type": doc.title},
                                   references=["A. Author, “X”, 2020."], diagrams=False, layout=lay)
    assert [s.columns for s in spec.sections][:2] == [1, 2] and all(s.columns == 2 for s in spec.sections[1:])
    docx = Document(str(files["docx"]))
    cols = [s._sectPr.find(qn("w:cols")).get(qn("w:num")) for s in docx.sections]
    assert cols == ["1", "2"]                                  # one continuous break after the title
    text = " ".join(p.text for p in docx.paragraphs)
    assert "Abstract—" in text and "Index Terms—Retrieval for question answering" in text
    heads = [p.text for p in docx.paragraphs if p.style.name.startswith("Heading")]
    assert heads[0] == "I. Introduction" and any(h.startswith("A. ") for h in heads) and heads[-1] == "References"
    assert "TABLE I" in text


def test_prisma_counts_from_discovery_logs(tmp_path):
    """Counts come only from saved discovery runs; the user's own PDFs are 'identified via other methods'."""
    from apra.documents.builder import search_blocks, timeline_blocks
    from apra.documents.prisma import prisma_counts

    def work(key, include, reason="matches"):
        return {"key": key, "decision": {"include": include, "reasons": [reason]}}
    run = {"run_id": "DSC-1", "topic": "dense retrieval for question answering", "created_at": "2026-12-07T10:00",
           "strategy": {"queries": ["dense retrieval qa"]},
           "provider_results": [{"provider": "arxiv", "count": 7}, {"provider": "openalex", "count": 5}],
           "works": [work("a", True), work("b", True), work("c", False, "low relevance score 0.2 (needs 0.35)"),
                     work("d", False, "low relevance score 0.3 (needs 0.35)"), work("e", True)],
           "shortlist": ["a", "b"],
           "_acquired": [{"status": "downloaded", "filename": "dense.pdf"}, {"status": "metadata_only"}]}
    other = {"run_id": "DSC-2", "topic": "packet sniffing tools", "provider_results": [{"provider": "arxiv",
             "count": 9}], "works": [work("z", True)], "shortlist": [], "_acquired": []}
    c = prisma_counts(["dense.pdf", "mine.pdf"], "", runs=[run, other])
    assert c["runs"] == ["DSC-1"]                               # linked by the download, not the other topic
    assert (c["identified"], c["duplicates_removed"], c["screened"], c["excluded"]) == (12, 7, 5, 2)
    assert c["exclusion_reasons"] == [("low relevance score", 2)] and c["sources"] == ["OpenAlex", "arXiv"]
    assert (c["sought"], c["retrieved"], c["not_retrieved"]) == (2, 1, 1)
    assert (c["included_from_search"], c["other_sources"], c["included"]) == (1, 1, 2)
    assert prisma_counts(["x.pdf"], "packet sniffing tools", runs=[run, other])["runs"] == ["DSC-2"]
    assert prisma_counts(["x.pdf"], "", runs=[run, other]) is None
    blocks = search_blocks(["dense.pdf", "mine.pdf"], c, tmp_path)
    assert [b.kind for b in blocks] == ["paragraph", "table", "figure"]
    assert (tmp_path / "prisma_flow.png").exists() and "read from the saved search logs" in blocks[0].text
    t = timeline_blocks(8, tmp_path)
    assert t[-1].kind == "figure" and (tmp_path / "work_plan_gantt.png").exists()


def test_project_paper_uses_only_the_users_results(tmp_path):
    """The project paper is about the user's own project: named from the brief, results only from the numbers
    the user gave, and without them the results section says none were measured."""
    from apra.documents.builder import build_document
    from apra.documents.types import detect, project_title, results_in
    assert detect("write an ieee paper on my project").key == "project_paper"
    assert detect("write a research paper on retrieval").key == "research_paper"
    brief = ("APRA - Agentic Personal Research Assistant is a multi-agent assistant that answers from the user's "
             "papers. It uses a coordinator, retrieval and citation agents. Recall@8 was 0.82 on 200 questions.")
    assert project_title(brief) == "APRA - Agentic Personal Research Assistant"
    assert results_in(brief) == "Recall@8 was 0.82 on 200 questions."
    c = _coord()
    intent, q = c.review(c.classify("write an ieee paper on my project"))
    assert intent.doc_type == "project_paper" and "brief of your project" in q and "measured results" in q
    plan = c.plan(intent.model_copy(update={"brief": brief}))
    step = plan.steps[-1].params
    assert step["title"] == "APRA - Agentic Personal Research Assistant" and step["results"].startswith("Recall@8")
    d = _dossiers()
    doc = get("project_paper")
    w = FakeWriter()
    w.brief, w.results = brief, ""
    rep = build_document(doc, analyse(d, YEARS), _bundle(d), w, title="APRA", log=lambda *x: None)
    res = next(s for s in rep.sections if s.heading == "Results and Discussion")
    assert "No measured results were given" in res.blocks[0].text
    assert any(x[2] for x in w.calls), "the design sections are written from the brief"


def test_paper_for_a_saved_project_uses_its_report(tmp_path):
    """'give a ieee conference paper for apra based on this report C:\...\RPT-...': the saved project's
    brief and documents plus the report's text; the project's own report PDF is not related work."""
    from apra.agents.coordinator import Coordinator, own_report, project_files
    rpt = tmp_path / "RPT-1"
    rpt.mkdir()
    (rpt / "APRA_Report.md").write_text("# System Design\nThe coordinator plans.", encoding="utf-8")
    (rpt / "evidence_trace.md").write_text("trace", encoding="utf-8")
    (rpt / "brief.txt").write_text("brief", encoding="utf-8")
    assert [Path(f).name for f in project_files([rpt])] == ["APRA_Report.md", "brief.txt"]
    lib = ["a.pdf", "b.pdf", "APRA_Agentic_Personal_Research_Assistant.pdf"]
    assert own_report(lib[2], ["APRA - Agentic Personal Research Assistant"]) and not own_report("a.pdf", ["APRA x y"])
    proj = {"title": "APRA - Agentic Personal Research Assistant", "aliases": ["APRA"],
            "brief": "APRA is a multi-agent research assistant built with LangGraph and Ollama that answers "
                     "from the user's papers with verified citations.", "documents": ["docs/spec.md"]}

    class Router:
        def chat_json(self, system, user, schema, validate=None, retries=2):
            return {"intent": "chat", "request": user}
    c = Coordinator(llm=Router(), library=lambda: list(lib), covers=lambda t: False, log=lambda *x: None,
                    relevance=lambda t, ps: {}, projects=lambda: [proj])
    i = c.classify(f"give a ieee conference paper for apra based on this report {rpt}")
    assert (i.intent, i.doc_type, i.topic) == ("write_document", "project_paper", proj["title"])
    assert i.brief == proj["brief"] and i.documents[0].endswith("APRA_Report.md") and "docs/spec.md" in i.documents
    assert i.papers == ["a.pdf", "b.pdf"]                       # the project's own report is not cited
    i, q = c.review(i)
    assert q is None
    step = c.plan(i).steps[-1].params
    assert step["title"] == proj["title"] and step["documents"] == i.documents
    assert c.classify("write a research paper on dense retrieval").doc_type == "research_paper"
