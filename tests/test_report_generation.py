"""Stage E: Report Generation Agent - verified evidence + grounded LLM writing -> project / survey
report -> DOCX, QA and gates. Fully offline (fake LLM, fake NLI, no LibreOffice)."""
import re

import pytest
from pydantic import ValidationError

from apra.agents.citation_agent import CitationAgent
from apra.agents.report_generation import ReportGenerationAgent
from apra.reports.document_qa import check_citations, check_ieee_citations, docx_text, inspect_docx
from apra.reports.docx_export import export_report, to_report_spec
from apra.reports.evidence_audit import EvidenceBundle, PaperEvidence, verify_dossiers
from apra.reports.grounded_writer import FindingIndex, GroundedWriter, check_sentence, split_sentences
from apra.reports.research_report import cite
from apra.schemas import ResearchRequest, TaskType
from apra.schemas.claims import EvidenceGate
from apra.schemas.common import CheckStatus
from apra.schemas.report import ReportBlock
from apra.tools.evidence.provenance import assign_source_ids

pytest.importorskip("report_agent")

TEXT = {
    ("a.pdf", 2): "The proposed sniffer captures packets with libpcap on Linux and stores them in rotated PCAP files.",
    ("a.pdf", 6): "In the evaluation the detection engine reached an accuracy of 94.1% with a false positive rate of 3.8%.",
    ("b.pdf", 1): "Wireshark parses and displays protocol fields and supports display filters for captured traffic.",
}
BRIEF = ("The project builds a lightweight packet sniffer for a small campus lab. It captures traffic with "
         "libpcap, shows protocol statistics on a web dashboard and raises alerts for unusual traffic. "
         "It is written in Python with Flask.")


class FakeNLI:
    """Entails when every content word of the claim is in the premise."""
    def _load(self):
        return True

    def _score(self, premise, hypothesis):
        from apra.utils.text import norm_terms
        ok = norm_terms(hypothesis) <= norm_terms(premise)
        return {"entailment": 1.0 if ok else 0.1, "contradiction": 0.0, "neutral": 0.0}

    def classify_pair(self, claim_a, span_a, claim_b, span_b):
        from apra.verification.nli import ComparisonVerdict
        return ComparisonVerdict.NEI, {}


class FakeLLM:
    """Writes one good cited sentence, one framing sentence and two bad sentences per section."""
    model = "fake-llm"

    def __init__(self):
        self.calls = 0

    def chat_json(self, system, user, schema, validate=None, retries=2):
        self.calls += 1
        self.last_user = user
        section = re.search(r"Section: (.+)", user).group(1)
        props = schema.get("properties", {})
        if "rows" in props:
            n = props["rows"]["items"]["minItems"]
            names = ["Packet capture", "Web dashboard", "Alert engine", "Report export", "User login", "Log storage",
                     "Rule editor", "Traffic graph", "Data backup", "Help page", "Settings page", "Search tool",
                     "Theme switch", "Audit trail"]
            data = {"rows": [[f"{name} {c}" for c in "abcd"[:n]] for name in names[:props["rows"]["minItems"]]]
                    + [["Runs at 77% load"] * n]}
        elif "steps" in props and "paragraphs" not in props:
            data = {"steps": ["Start", "Capture packets", "Extract features", "Anomaly detected? yes->Raise alert, "
                              "no->Capture packets", "Raise alert", "End"]}
        elif "answers" in props:
            data = {"answers": ["The alert engine of the project watches for unusual traffic."]
                    * props["answers"]["minItems"]}
        elif "system" in props:
            data = {"system": "Packet Sniffer", "entities": ["Administrator"],
                    "flows": [{"from": "Administrator", "to": "Packet Sniffer", "label": "settings"},
                              {"from": "Packet Sniffer", "to": "Administrator", "label": "alerts"}]}
        elif "processes" in props:
            data = {"entities": ["Administrator"], "processes": ["Capture packets", "Extract features", "Raise alerts"],
                    "stores": ["Packet log"],
                    "flows": [{"from": "Capture packets", "to": "Packet log", "label": "packets"},
                              {"from": "Capture packets", "to": "Extract features", "label": "packets"},
                              {"from": "Extract features", "to": "Raise alerts", "label": "features"},
                              {"from": "Raise alerts", "to": "Administrator", "label": "alerts"}]}
        elif "actors" in props:
            data = {"actors": ["Administrator"], "use_cases": ["Start capture", "View dashboard", "Review alerts"],
                    "links": [{"actor": "Administrator", "use_case": u} for u in
                              ("Start capture", "View dashboard", "Review alerts")]}
        elif "participants" in props:
            data = {"participants": ["Administrator", "Dashboard", "Capture Engine"],
                    "messages": [{"from": "Administrator", "to": "Dashboard", "text": "start capture"},
                                 {"from": "Dashboard", "to": "Capture Engine", "text": "capture packets"},
                                 {"from": "Capture Engine", "to": "Dashboard", "text": "statistics"},
                                 {"from": "Dashboard", "to": "Administrator", "text": "show alerts"}]}
        elif "inputs" in props:
            data = {"inputs": ["Network traffic"], "stages": ["Capture", "Feature extraction", "Alerting"],
                    "outputs": ["Dashboard"]}
        elif "components" in props:
            data = {"components": [{"name": "Packet Capture", "layer": "Capture"},
                                   {"name": "Feature Extractor", "layer": "Processing"},
                                   {"name": "Dashboard", "layer": "Presentation"}],
                    "links": [{"from": "Packet Capture", "to": "Feature Extractor", "label": "packets"},
                              {"from": "Feature Extractor", "to": "Dashboard", "label": "alerts"}]}
        elif section.startswith("[1]"):
            data = {"paragraphs": ["The proposed sniffer captures packets with libpcap on Linux [1, pp. 2, 6]. "
                                   "The detection engine reached an accuracy of 94.1% [1, p. 6]."]}
        elif section.startswith("[2]"):
            data = {"paragraphs": ["Wireshark parses and displays protocol fields [2, p. 1]. "
                                   "Wireshark is the most popular tool in industry [2, p. 1]."]}
        else:
            data = {"paragraphs": [f"This part of the report explains the {section.lower()} of the work in "
                                   "general terms for the reader. "
                                   "A sniffer captures packets with libpcap on Linux [1, p. 2]. "
                                   "Wireshark reached an accuracy of 99.9% [2, p. 1]. "
                                   "The system reached 77% accuracy in all tests."],
                    "bullets": ["Capture packets with libpcap [1, p. 2].", "Detect everything [7, p. 1]."]}
        return validate(data) if validate else data


def _fact(fn, sid, page, category, fact, quote):
    return {"category": category, "fact": fact, "quote": quote, "scope": "this_paper",
            "evidence_status": "unclear", "ids": [sid], "page": page, "chunk": 0, "filename": fn,
            "supporting_quotes": [quote], "evidence": [{"source_id": sid, "page": page, "chunk": 0, "quote": quote}]}


@pytest.fixture
def bundle(tmp_apra, monkeypatch):
    import report_agent.build as ra_build
    monkeypatch.setattr(ra_build, "find_soffice", lambda: None)      # no LibreOffice in tests: fast, deterministic
    smap, ids = {}, {}
    for fn in ("a.pdf", "b.pdf"):
        chunks = [(t, {"page": p, "chunk": 0}) for (f, p), t in TEXT.items() if f == fn]
        recs, m = assign_source_ids(fn, chunks)
        smap.update(m)
        ids.update({(fn, r["page"]): r["source_id"] for r in recs})
    dossiers = {
        "a.pdf": {"methodology": [_fact("a.pdf", ids[("a.pdf", 2)], 2, "methodology",
                                        "The proposed sniffer captures packets with libpcap on Linux.",
                                        "The proposed sniffer captures packets with libpcap on Linux")],
                  "results": [_fact("a.pdf", ids[("a.pdf", 6)], 6, "results",
                                    "The detection engine reached an accuracy of 94.1%.",
                                    "the detection engine reached an accuracy of 94.1%")]},
        "b.pdf": {"methodology": [_fact("b.pdf", ids[("b.pdf", 1)], 1, "methodology",
                                        "Wireshark parses and displays protocol fields.",
                                        "Wireshark parses and displays protocol fields and supports")],
                  "results": [_fact("b.pdf", ids[("b.pdf", 1)], 1, "results",
                                    "Wireshark reached an accuracy of 99.9%.",          # not in the passage
                                    "Wireshark parses and displays protocol fields and supports")]},
    }
    agent = CitationAgent(nli=FakeNLI())
    shown, ctx = verify_dossiers(dossiers, agent)
    papers = {fn: PaperEvidence(fn, 2, 2, {"cache_hits": 2, "new": 0, "failed": 0}, dossiers[fn], shown[fn],
                                True, 1) for fn in dossiers}
    return EvidenceBundle(papers, smap, agent, ctx)


def _writer(bundle, tmp_path, llm=None, brief=BRIEF, kind="project report"):
    w = GroundedWriter(llm or FakeLLM(), FakeNLI(), FindingIndex(bundle, list(bundle.papers)), kind=kind,
                          topic="Packet sniffing", brief=brief, cache_dir=tmp_path / "cache", log=lambda *a: None)
    w.no_repeats = False       # the fake model writes the same lines in every section
    return w


def _build(bundle, tmp_path, task=TaskType.PROJECT_REPORT, brief=BRIEF, results="", images=None, outline="full"):
    agent = ReportGenerationAgent(citation_agent=bundle.agent, llm=FakeLLM(), log=lambda *a: None)
    req = ResearchRequest(user_question="Packet sniffing for a campus lab", task_type=task)
    w = _writer(bundle, tmp_path, brief=brief)
    return agent.build(req, bundle, brief, results, writer=w, images=images, outline=outline,
                       titles=["Paper A Title", "Paper B Title"])


def _png(path):
    from PIL import Image
    Image.new("RGB", (40, 30), "white").save(path)
    return str(path)


# ------------------------------------------------------------------ sentence checks
def test_sentence_checks(bundle):
    idx = FindingIndex(bundle, list(bundle.papers))
    nli, nums = FakeNLI(), idx.numbers
    ok = check_sentence("The proposed sniffer captures packets with libpcap on Linux [1, pp. 2, 6].", idx, nli, nums)
    assert ok.ok and ok.source_ids and ok.sentence.endswith("[1, p. 2].")       # re-cited to the supporting page
    assert not check_sentence("Wireshark reached an accuracy of 99.9% [2, p. 1].", idx, nli, nums).ok  # withheld fact
    assert not check_sentence("The tool is fast [1, p. 2].", idx, nli, nums).ok                      # not entailed
    assert not check_sentence("Capture packets with libpcap [7, p. 1].", idx, nli, nums).ok          # no such ref
    assert not check_sentence("Capture packets with libpcap [1, p. 4].", idx, nli, nums).ok          # page w/o facts
    assert not check_sentence("The system reached 77% accuracy.", idx, nli, nums).ok                  # invented number
    assert check_sentence("This chapter explains the design.", idx, nli, nums).ok                     # framing
    assert not check_sentence("This chapter explains the design.", idx, nli, nums, require_citation=True).ok
    # in a one-paper review an untagged sentence is checked against that paper and tagged
    c = check_sentence("The proposed sniffer captures packets with libpcap on Linux.", idx, nli, nums,
                       require_citation=True, default_ref=1)
    assert c.ok and c.sentence.endswith("[1, p. 2].")
    assert not check_sentence("Wireshark parses and displays protocol fields.", idx, nli, nums,
                              require_citation=True, default_ref=1).ok           # that is paper 2's finding


def test_combined_citations_and_attribution_framing(bundle):
    from apra.reports.grounded_writer import neutral_form, parse_citations
    assert parse_citations("x [1, p. 2; 3, p. 1] y [2, pp. 4-6] z [3]") == [(1, [2]), (3, [1]), (2, [4, 5, 6]), (3, [])]
    assert neutral_form("In terms of approach, the paper discusses NetworkMiner.") == "NetworkMiner."
    assert neutral_form("The authors note that sniffers are hard to detect.") == "Sniffers are hard to detect."
    idx = FindingIndex(bundle, list(bundle.papers))
    c = check_sentence("The paper notes that the proposed sniffer captures packets with libpcap on Linux "
                       "[1, p. 2; 2, p. 1].", idx, FakeNLI(), idx.numbers)
    assert c.ok and c.sentence.endswith("[1, p. 2].")      # page numbers of a combined tag are not "numbers"


def test_paper_details_never_describe_the_project(bundle, tmp_path):
    w = _writer(bundle, tmp_path)
    g = w.guard
    # a paper's finding cited for the author's project
    assert g.check("The proposed system captures packets with libpcap on Linux.", cited=True, in_survey=False)
    assert g.check("It captures packets.", cited=True, in_survey=False, about_project=True)
    # paper details without a citation (entity Linux, phrase from a finding)
    assert "linux" in g.check("The project runs on Linux.", cited=False, in_survey=False)
    assert g.check("It reached an accuracy of 94.1 and stores rotated PCAP files.", cited=False, in_survey=False)
    # what the brief says is fine; a paper review may say "the proposed system"
    assert not g.check("The project shows protocol statistics on a web dashboard built with Flask.",
                       cited=False, in_survey=False)
    assert not g.check("The proposed sniffer captures packets with libpcap on Linux.", cited=True, in_survey=True)
    # in an about-project section the model sees no paper findings, and a cited sentence is dropped
    blocks = w.write("SYSTEM DESIGN", "Module Description", about_project=True)
    assert "VERIFIED FINDINGS" not in w.llm.last_user
    dropped = dict((s[:40], r) for s, r in w.logs[-1].dropped)
    assert any("author's project" in r for r in dropped.values())
    assert blocks and "[1" not in " ".join(b.text for b in blocks)


def test_uncited_paper_detail_is_attributed(bundle, tmp_path):
    from apra.reports.grounded_writer import SectionLog
    w = _writer(bundle, tmp_path)
    log = SectionLog("x")
    blocks = w._clean({"paragraphs": ["The proposed sniffer captures packets with libpcap on Linux. "
                                      "Wireshark runs on Linux and was used in every campus."]}, False, log)
    text = " ".join(b.text for b in blocks)
    assert "libpcap on Linux [1, p. 2]." in text            # entailed by paper 1 -> cited
    assert "every campus" not in text and log.dropped        # not entailed by any paper -> dropped


def test_meta_sentences_dropped():
    from apra.reports.grounded_writer import _META_RE
    assert _META_RE.search("A previous draft was rejected because it repeated paper wording.")
    assert _META_RE.search("According to the project brief, the system uses Flask.")
    assert not _META_RE.search("The system uses Flask and Flask-SocketIO for the dashboard.")


def test_split_sentences_keeps_citations():
    s = split_sentences("First one [1, p. 2]. Second one [2, p. 1]. Third.")
    assert s == ["First one [1, p. 2].", "Second one [2, p. 1].", "Third."]


def test_writer_drops_bad_sentences_and_caches(bundle, tmp_path):
    w = _writer(bundle, tmp_path)
    blocks = w.write("INTRODUCTION", "Introduction", categories=("methodology",))
    text = " ".join(b.text for b in blocks)
    assert "libpcap on Linux [1, p. 2]" in text and "general terms" in text
    assert "99.9" not in text and "77%" not in text and "[7" not in text
    assert all(b.provenance == "generated" for b in blocks)
    log = w.logs[-1]
    assert log.kept >= 2 and len(log.dropped) >= 3

    class Broken:
        model = "fake-llm"
        def chat_json(self, *a, **k):
            raise AssertionError("must come from the cache")
    w2 = _writer(bundle, tmp_path, llm=Broken())
    assert [b.text for b in w2.write("INTRODUCTION", "Introduction", categories=("methodology",))] == \
           [b.text for b in blocks]
    assert w2.logs[-1].from_cache


# ------------------------------------------------------------------ report structure
def test_project_report_structure(bundle, tmp_path):
    report, audit, writer = _build(bundle, tmp_path)
    heads = [s.heading for s in report.sections]
    body = [s for s in report.sections if s.part == "body" and s.level == 1]
    assert [s.heading for s in body] == ["Introduction", "Literature Survey", "Requirement Specification",
                                         "System Design", "Implementation", "Testing and Results", "Conclusion"]
    phase1, _, _ = _build(bundle, tmp_path, outline="phase1")
    assert [s.heading for s in phase1.sections if s.part == "body" and s.level == 1] == \
           ["Introduction", "Literature Survey", "Requirement Specification", "System Design"]
    figs = {s.heading: b for s in report.sections for b in s.blocks if b.kind == "figure"}
    assert figs["System Flowchart"].steps[0] == "Start"
    assert figs["System Architecture"].engine == "graphviz" and "cluster_" in figs["System Architecture"].diagram_source
    # the VTU outline: more sections, lists, numbered steps and five more diagram kinds
    captions = [b.caption for s in report.sections for b in s.blocks if b.kind == "figure"]
    for c in ("Block diagram", "Use case diagram", "Level 0 data flow", "Level 1 data flow", "Sequence diagram"):
        assert any(x.startswith(c) for x in captions), (c, captions)
    dfd = next(b for s in report.sections for b in s.blocks if b.caption.startswith("Level 1"))
    assert "shape=\"cylinder\"" in dfd.diagram_source and "1.0" in dfd.diagram_source
    seq = next(b for s in report.sections for b in s.blocks if b.caption.startswith("Sequence"))
    assert seq.engine == "mermaid" and "\nsequenceDiagram\n" in seq.diagram_source
    for h in ("Motivation", "Applications", "Organization of the Report", "Use Case Identification",
              "Feasibility Study", "Data Flow Diagram", "UML Diagrams", "Data and Storage Design"):
        assert h in heads, h
    org = report.sections[heads.index("Organization of the Report")].blocks
    assert sum(b.kind == "numbered" for b in org) == 7 and "Chapter 2 - Literature Survey" in org[2].text
    # one level-3 subsection per module of the module table
    mod_i = heads.index("Module Description")
    assert report.sections[mod_i + 1].level == 3 and report.sections[mod_i + 1].heading == "Packet capture a"
    # answers about the project for each gap: checked like any project text
    answers = writer.respond("Research Gaps Identified", ["No anomaly detection [1, p. 2]", "Offline only"], "How?")
    assert answers == ["The alert engine of the project watches for unusual traffic."] * 2
    assert any(s.heading == "List of Abbreviations" and s.part == "front" for s in report.sections)
    assert report.sections[0].part == "front" and report.sections[0].heading == "Abstract"
    assert [s.heading for s in report.sections if s.part == "appendix"] == \
           ["Evidence Status", "Verification Summary", "Evidence Register"]
    # requirement tables from the brief, numbered FR1.. / NFR1..
    fr = next(b for s in report.sections if s.heading == "Functional Requirements" for b in s.blocks
              if b.kind == "table")
    assert fr.header[0] == "FR#" and fr.rows[0][0] == "FR1" and fr.provenance == "generated"
    assert len(fr.rows) == 6 and not any("77" in c for r in fr.rows for c in r)   # invented number dropped
    # the comparison table lives only in the literature survey
    lit = heads.index("Literature Survey")
    tables = [(i, b) for i, s in enumerate(report.sections) for b in s.blocks
              if b.caption.startswith("Literature survey summary")]
    assert len(tables) == 1 and lit < tables[0][0] < heads.index("Requirement Specification")
    assert report.sections[heads.index("Paper A Title")].level == 3
    # paper [1] got an LLM review, paper [2] fell back to its verified facts
    rev1 = report.sections[heads.index("Paper A Title")].blocks
    rev2 = report.sections[heads.index("Paper B Title")].blocks
    assert rev1[0].provenance == "generated" and "94.1%" in rev1[0].text
    assert all(b.provenance == "reported" for b in rev2 if b.kind != "note")
    # no results given -> honest note, no LLM text
    res = report.sections[heads.index("Results and Discussion")]
    assert res.blocks[0].kind == "note" and "No test results" in res.blocks[0].text
    assert audit.gate == EvidenceGate.VERIFIED_DRAFT
    assert "99.9" not in " ".join(b.text for s in report.sections if s.part != "appendix" for b in s.blocks)
    for b in report.generated_blocks():
        for ref, _ in [(int(m.group(1)), 0) for m in re.finditer(r"\[(\d+), p", b.text)]:
            assert b.source_ids, b.text


def test_survey_report_structure(bundle, tmp_path):
    report, _, _ = _build(bundle, tmp_path, task=TaskType.LITERATURE_REVIEW, brief="")
    body = [s.heading for s in report.sections if s.part == "body" and s.level == 1]
    assert body == ["Introduction", "Background", "Literature Survey", "Discussion",
                    "Research Gaps and Future Directions", "Conclusion"]


def test_screenshots_placed_by_section(bundle, tmp_path):
    imgs = [{"path": _png(tmp_path / "a.png"), "caption": "Dashboard", "section": "System Architecture"},
            {"path": _png(tmp_path / "b.png"), "caption": "Alert view", "section": ""}]
    report, _, _ = _build(bundle, tmp_path, images=imgs)
    heads = [s.heading for s in report.sections]
    arch = report.sections[heads.index("System Architecture")].blocks
    assert any(b.image_path.endswith("a.png") for b in arch)
    shots = report.sections[heads.index("Screenshots")]
    assert shots.blocks[0].image_path.endswith("b.png") and heads.index("Screenshots") < heads.index("Conclusion")


def test_architecture_validation():
    from apra.reports.grounded_writer import _validate_arch, arch_to_dot
    with pytest.raises(ValueError):
        _validate_arch({"components": [{"name": "A", "layer": "x"}, {"name": "B", "layer": "x"},
                                       {"name": "C", "layer": "y"}], "links": [{"from": "A", "to": "Z"}]})
    d = _validate_arch({"components": [{"name": 'A "q"', "layer": "x"}, {"name": "B", "layer": "x"},
                                       {"name": "C", "layer": "y"}],
                        "links": [{"from": 'A "q"', "to": "B"}, {"from": "b", "to": "C", "label": "data"}]})
    dot = arch_to_dot(d)
    assert '"' not in d["components"][0]["name"] and "n1 -> n2" in dot and dot.count("subgraph") == 2


def test_project_report_needs_brief(tmp_apra):
    agent = ReportGenerationAgent(citation_agent=CitationAgent(nli=FakeNLI()), llm=FakeLLM(), log=lambda *a: None)
    with pytest.raises(ValueError, match="brief"):
        agent.write(ResearchRequest(user_question="x", task_type=TaskType.PROJECT_REPORT), brief="too short")
    with pytest.raises(ValueError, match="not supported"):
        agent.write(ResearchRequest(user_question="x", task_type=TaskType.COMPARISON))


def test_reported_block_needs_provenance():
    with pytest.raises(ValidationError):
        ReportBlock(kind="bullet", provenance="reported", text="A fact.")
    with pytest.raises(ValidationError):
        ReportBlock(kind="table", header=["a", "b"], rows=[["only one"]])


def test_cite_format():
    assert cite(["a.pdf", "b.pdf"], "b.pdf", [6]) == "[2, p. 6]"
    assert cite(["a.pdf"], "a.pdf", [7, 6, 6]) == "[1, pp. 6, 7]"


# ------------------------------------------------------------------ rendering + QA
def test_docx_render_passes_qa_and_detects_tampering(bundle, tmp_path):
    report, _, _ = _build(bundle, tmp_path)
    files, warnings, spec = export_report(report, tmp_path / "out", ["docx", "md"], preset="apra_research",
                                          references=["a.pdf (local PDF)", "b.pdf (local PDF)"], diagrams=False)
    checks = {c.name: c for c in inspect_docx(files["docx"], report, bundle.source_map)}
    failed = {n: c.details for n, c in checks.items() if c.status != CheckStatus.PASSED}
    assert set(failed) == {"figures_present"}, failed      # diagrams not rendered in this test: QA notices

    # the delivered document: IEEE citations once per paragraph, no page tags, no audit appendices
    text, n_tables, _ = docx_text(files["docx"])
    assert n_tables >= 2 and "[1]" in text
    assert not re.search(r"\[\d+, pp?\.", text), "page tags leaked into the document"
    assert "Evidence Register" not in text and "Verification Summary" not in text
    assert check_ieee_citations(text + " see [7]", report, bundle.source_map)[0] == CheckStatus.FAILED
    assert check_ieee_citations(text + " [1, p. 6]", report, bundle.source_map)[0] == CheckStatus.FAILED

    # the full trace (clean=False) keeps sentence-level page tags, checked against the evidence
    raw, _, _ = export_report(report, tmp_path / "raw", ["docx"], preset="apra_research", diagrams=False,
                              clean=False)
    rtext, _, _ = docx_text(raw["docx"])
    assert "[1, p. 6]" in rtext
    assert check_citations(rtext.replace("[1, p. 6]", "[1, p. 5]"), report, bundle.source_map)[0] == CheckStatus.FAILED
    assert check_citations(rtext + " [7, p. 1]", report, bundle.source_map)[0] == CheckStatus.FAILED
    assert check_citations(rtext + " libpcap [9]", report, bundle.source_map)[0] == CheckStatus.PASSED

    from docx import Document
    doc = Document(str(files["docx"]))
    for p in doc.paragraphs:
        if "general terms" in p.text:
            p.text = "deleted"
    doc.save(str(files["docx"]))
    checks = {c.name: c for c in inspect_docx(files["docx"], report, bundle.source_map)}
    assert checks["generated_text_present"].status == CheckStatus.FAILED


def test_diagrams_render_into_docx(bundle, tmp_path):
    from report_agent.diagrams import find_dot, find_mmdc
    if not (find_dot() and find_mmdc()):
        pytest.skip("graphviz / mermaid-cli not installed")
    report, _, _ = _build(bundle, tmp_path, images=[{"path": _png(tmp_path / "s.png"), "caption": "Shot"}])
    files, warnings, _ = export_report(report, tmp_path / "out", ["docx"], preset="apra_research")
    checks = {c.name: c for c in inspect_docx(files["docx"], report, bundle.source_map)}
    assert checks["figures_present"].status == CheckStatus.PASSED, (checks["figures_present"].details, warnings)


def test_report_spec_structure(bundle, tmp_path):
    report, _, _ = _build(bundle, tmp_path)
    spec = to_report_spec(report, "apra_research", references=["r1", "r2"])
    kinds = [s.kind for s in spec.sections]
    assert kinds[:2] == ["abstract", "toc"] and kinds[-1] == "references" and "appendix" not in kinds
    assert sum(k == "chapter" for k in kinds) == 7 and not spec.auto_front_matter
    raw = [s.kind for s in to_report_spec(report, "apra_research", references=["r1"], clean=False).sections]
    assert raw[-3:] == ["appendix"] * 3
    # students in meta -> template front matter (cover, certificate, ...) is generated
    meta = {"students": [{"name": "A B", "usn": "1X"}], "guide": {"name": "Dr. G", "designation": "Professor"}}
    assert to_report_spec(report, "apra_research", meta=meta).auto_front_matter


def test_citation_style():
    from apra.reports.citation_style import cell_style, paragraph_style
    assert paragraph_style("A works [1, p. 2]. B fails [3, p. 1; 1, p. 4]. C is framing.", 3) == \
           "A works. B fails. C is framing [1, 3]."
    assert paragraph_style("Uses Snort [9] rules [2, p. 6].", 2) == "Uses Snort rules [2]."
    assert cell_style("Captures packets [1, pp. 2, 6]") == "Captures packets"


def test_template_front_matter_wording():
    from report_agent.frontmatter import _fill
    from report_agent.spec import Meta
    m = Meta(title="T", students=[{"name": "A", "usn": "1"}, {"name": "B", "usn": "2"}],
             guide={"name": "Dr. G", "designation": "Professor"})
    assert _fill("by {students_usn}", m) == "by Mr./Ms. A USN 1, and B USN 2"
    assert _fill("guide {guide_name}(( and coordinator {coordinator_name},)) for", m) == "guide Dr. G for"


def test_release_requires_gates(bundle, tmp_path):
    report, _, _ = _build(bundle, tmp_path)
    assert report.is_draft and not report.mark_release("docx")
    for g in ("execution_completed", "artifact_complete", "content_quality_passed", "provenance_passed"):
        setattr(report.gates, g, CheckStatus.PASSED)
    assert not report.mark_release("docx")              # document structure not checked yet
    report.gates.document_structure_passed = CheckStatus.PASSED
    assert report.mark_release("docx") and report.gates.visual_qa_passed == CheckStatus.NOT_RUN


def test_outline_prefers_bullets():
    """User 2026-12-07: 'the contents are given as paragraph, need more bullet points'."""
    from apra.reports.research_report import PHASE1_OUTLINE
    parts = [p for _, ps in PHASE1_OUTLINE for p in ps if not p.fixed and not p.summary]
    listed = [p for p in parts if p.bullets or p.steps or p.table]
    assert len(listed) >= 0.8 * len(parts)
    assert all(not p.paragraphs.endswith(("3", "4")) or p.heading == "Background Study" for p in parts)


# ------------------------------------------------------------------ smarter sections (user, 2026-12-07)
def test_section_does_not_open_mid_thought():
    from apra.reports.grounded_writer import fix_opening
    assert fix_opening("Furthermore, while agent red teaming remains niche, no framework exists.") == \
        "While agent red teaming remains niche, no framework exists."
    assert fix_opening("To address these gaps, this project builds a framework.") == "This project builds a framework."
    assert fix_opening("It integrates a model with tools. Second one.", "The proposed system") == \
        "The proposed system integrates a model with tools. Second one."
    assert fix_opening("It integrates a model with tools. Second one.") == "Second one."
    assert fix_opening("This process validates the scope.") == "This process validates the scope."
    assert fix_opening("It is important to log actions.") == "It is important to log actions."


def test_prose_is_capped():
    from apra.reports.grounded_writer import cap_prose
    from apra.schemas.report import ReportBlock
    long = " ".join(f"Sentence number {i} says something useful about the system here." for i in range(20))
    blocks = [ReportBlock(kind="paragraph", text=long), ReportBlock(kind="paragraph", text="Second paragraph."),
              ReportBlock(kind="paragraph", text="Third paragraph."), ReportBlock(kind="bullet", text="A: b.")]
    out = cap_prose(blocks, 2)
    assert [b.kind for b in out] == ["paragraph", "paragraph", "bullet"]
    assert len(out[0].text.split()) <= 130 and out[0].text.endswith(".")


def test_findings_ranked_by_meaning_and_chapter_plan(bundle, tmp_path):
    w = _writer(bundle, tmp_path)
    fs = w.index.select((), (), 50)
    target = fs[-1].fact
    w.embed = lambda t: [1.0, 0.0] if t == target or t.startswith(w.topic) else [0.0, 1.0]
    got = w.relevant(fs, f"{w.topic}. Background Study", 6)
    assert got[0].fact == target and len(got) == min(4, len(fs))

    class Planner:
        model = "fake-planner"
        def chat_json(self, system, user, schema, validate=None, retries=2):
            return validate({"sections": [{"heading": "Overview", "points": ["captures packets live"]},
                                          {"heading": "Motivation", "points": ["manual triage is slow"]},
                                          {"heading": "Not a section", "points": ["x"]}]})
    w.llm = Planner()
    plan = w.plan_chapter("Introduction", [("Overview", "what it is"), ("Motivation", "why")])
    assert plan == {"Overview": ["captures packets live"], "Motivation": ["manual triage is slow"]}
    prompt = w._prompt("INTRODUCTION", "Overview", 100, [], "Describe it.", [])
    assert "captures packets live" in prompt
    assert "manual triage is slow" not in prompt       # shown other sections' points, the 4b wrote them


def test_no_sentence_twice_in_a_report(bundle, tmp_path):
    from apra.schemas.report import ReportBlock
    w = _writer(bundle, tmp_path)
    w.no_repeats = True
    line = "Modern red teaming requires structured and efficient assessment methods today."
    first = w._unrepeated([ReportBlock(kind="paragraph", text=line + " The framework keeps a human in charge "
                                       "of every action it proposes during an assessment.")])
    assert line in first[0].text
    again = w._unrepeated([ReportBlock(kind="paragraph", text=line + " The planner proposes one step at a time "
                                       "and waits for the operator to approve it before running."),
                           ReportBlock(kind="bullet", text="Planner: proposes one step at a time and waits for the "
                                       "operator to approve it before running.")])
    assert line not in again[0].text if again[0].kind == "paragraph" else True
    assert [b.kind for b in again] == ["bullet"]          # the paragraph only restated the bullet and the old line


def test_padded_paraphrase_replaced_by_its_fact(bundle, tmp_path):
    w = _writer(bundle, tmp_path)
    f = next(x for x in w.index.findings if len(x.fact.split()) >= 6)
    padded = f"Current research clearly identifies that {f.fact.rstrip('.')} in every setting {f.tag}."
    got = w._fact_instead(padded)
    assert got and got.ok and got.sentence.startswith(f.fact.rstrip(".")) and f.tag in got.sentence
    assert w._fact_instead(f"Red teaming is always done in secret by unknown people {f.tag}.") is None


def test_uncited_credit_to_papers_is_dropped():
    from apra.reports.grounded_writer import _CREDITS_PAPERS
    assert _CREDITS_PAPERS.search("The authors propose strict command restrictions.")
    assert _CREDITS_PAPERS.search("Recent papers highlight human approval gates.")
    assert _CREDITS_PAPERS.search("Existing literature reports high cognitive load for analysts.")
    assert _CREDITS_PAPERS.search("Studies indicate inconsistent evidence organization.")
    assert not _CREDITS_PAPERS.search("The framework logs every approved action.")
    assert not _CREDITS_PAPERS.search("The research assistant reports its findings to the operator.")


def test_diagram_style_roles():
    """User, 2026-12-07: more shapes, colours and different border sizes."""
    from apra.reports.diagram_style import ROLES, arch_to_dot, dot_block, node
    assert len({r["shape"] for r in ROLES.values()}) >= 9 and len({r["border"] for r in ROLES.values()}) >= 10
    assert ROLES["system"]["pen"] > ROLES["process"]["pen"] > ROLES["external"]["pen"]
    n = node("x", "Store", "store")
    assert 'shape="cylinder"' in n and 'penwidth="2.0"' in n and "gradientangle" in n
    src = dot_block({"inputs": ["Target"], "stages": ["Plan", "Run", "Check"], "outputs": ["Report"]})
    assert 'shape="parallelogram"' in src and 'shape="box3d"' in src and 'shape="note"' in src
    arch = {"components": [{"name": f"C{i}", "layer": l} for i, l in enumerate(
        ["Interface", "Agents", "Storage", "Output", "Tools"])],
        "links": [{"from": f"C{i}", "to": f"C{i + 1}", "label": ""} for i in range(4)]}
    src = arch_to_dot(arch)
    assert "rankdir=TB" in src                                   # 5 layers: stacked, readable on a page
    assert 'shape="cylinder"' in src and 'shape="component"' in src and 'shape="tab"' in src


def test_flowchart_colours_by_step_kind():
    from report_agent.flowchart import steps_to_mermaid
    src = steps_to_mermaid(["Start", "Check input", "Valid? yes->Save, no->End", "Save", "End"])
    assert "classDef decision" in src and "classDef start" in src and "classDef finish" in src
    assert "stroke-width:3px" in src and "linkStyle default" in src


def test_mermaid_diagram_kinds():
    """User, 2026-12-07: not every diagram from graphviz - block, mind map, class, state and ER in mermaid."""
    import pytest
    from apra.reports.grounded_writer import DIAGRAMS
    from apra.reports.mermaid_diagrams import MERMAID_KINDS as K
    for k in ("block", "mindmap", "class", "state", "er"):
        assert DIAGRAMS[k]["engine"] == "mermaid"
    blk = K["block"]["render"](K["block"]["validate"](
        {"inputs": ["Target"], "stages": ["Validate scope", "AI planning", "Store logs"], "outputs": ["Report"]}))
    assert "flowchart TD" in blk and "shape: hex" in blk and "shape: cyl" in blk and "shape: doc" in blk
    mm = K["mindmap"]["render"](K["mindmap"]["validate"]({"root": "Red Team (AI)", "branches": [
        {"name": "Scope", "items": ["Allowlist"]}, {"name": "Plan", "items": ["Next step"]},
        {"name": "Report", "items": ["PDF"]}]}))
    assert "\nmindmap\n" in mm and "root((Red Team AI))" in mm
    cls = K["class"]["validate"]({"classes": [{"name": "Scope Engine", "attributes": ["allow list"], "methods": ["check()"]},
                                             {"name": "Planner", "attributes": ["model"], "methods": ["propose"]},
                                             {"name": "Executor", "attributes": ["timeout"], "methods": ["run"]}],
                                 "relations": [{"from": "Planner", "to": "Scope_Engine", "kind": "uses"},
                                               {"from": "Planner", "to": "Executor", "kind": "weird"}]})
    src = K["class"]["render"](cls)
    assert "class Scope_Engine {" in src and "+check()" in src and "Planner ..> Scope_Engine" in src
    assert "Planner --> Executor" in src
    st = K["state"]["validate"]({"states": ["Idle", "Running", "Done"], "start": "Idle", "final": ["Done"],
                                 "transitions": [{"from": "Idle", "to": "Running", "event": "start"},
                                                 {"from": "Running", "to": "Done", "event": "finish"},
                                                 {"from": "Running", "to": "Idle", "event": "pause"}]})
    src = K["state"]["render"](st)
    assert "[*] --> s0" in src and "s2 --> [*]" in src and "classDef first" in src
    with pytest.raises(ValueError):
        K["state"]["validate"]({"states": ["A", "B", "C"], "start": "A", "final": ["C"],
                                "transitions": [{"from": "A", "to": "Zebra", "event": "x"}]})
    er = K["er"]["render"](K["er"]["validate"]({"entities": [
        {"name": "Session", "attributes": [{"name": "session_id", "type": "varchar(20)", "key": "PK"}]},
        {"name": "Finding", "attributes": [{"name": "finding_id", "type": "int"}]}],
        "relations": [{"from": "Session", "to": "Finding", "cardinality": "one-to-many", "label": "has"}]}))
    assert 'SESSION ||--o{ FINDING : "has"' in er and "string session_id PK" in er


def test_detailed_contents_table(tmp_path):
    """User, 2026-12-07: 'detailed table of contents' - chapters, their sections and sub-sections."""
    from docx import Document
    from report_agent.build import build_docx
    from report_agent.spec import ReportSpec
    body = lambda t: {"type": "paragraph", "text": t}
    spec = ReportSpec.model_validate({"preset": "vtu_phase1", "meta": {"title": "T"}, "sections": [
        {"id": "toc", "kind": "toc", "title": "CONTENTS"},
        {"id": "c1", "kind": "chapter", "title": "Introduction", "blocks": [
            {"type": "heading", "level": 1, "text": "Overview"}, body("x"),
            {"type": "heading", "level": 1, "text": "Module Description"}, body("x"),
            {"type": "heading", "level": 2, "text": "Scope Validation"}, body("x")]},
        {"id": "c2", "kind": "chapter", "title": "Design", "blocks": [
            {"type": "heading", "level": 1, "text": "Architecture"}, body("x")]}]})
    out, _ = build_docx(spec, tmp_path / "r.docx", fill_pages=False)
    rows = [[c.text.strip() for c in r.cells] for r in Document(str(out)).tables[0].rows]
    nums = [r[0] for r in rows[1:]]
    assert nums == ["1", "1.1", "1.2", "1.2.1", "2", "2.1"]
    assert rows[1][1] == "INTRODUCTION" and rows[4][1] == "Scope Validation"


def test_bibliography_skips_arxiv_stamp():
    from apra.reports.bibliography import _STAMP
    assert _STAMP.match("arXiv:2312.11500v1  [cs.CR]  8 Dec 2023")
    assert not _STAMP.match("A Red Teaming Framework for Securing AI")


def test_apra_phase1_template(tmp_path):
    """User, 2026-12-07: their final APRA Phase-I report (PDF) saved as the template for APRA reports."""
    from docx import Document
    from report_agent.build import build_docx
    from report_agent.spec import ReportSpec
    from report_agent.templates import get_template
    info = get_template("apra_phase1")
    assert len(info["chapters"]) == 10 and info["outline"]["SYSTEM DESIGN"][0] == "System Architecture Overview"
    spec = ReportSpec.model_validate({"preset": "apra_phase1", "meta": {"title": "APRA", "academic_year": "2026-27",
                                                                         "department": "CSE (IoT & CSBT)"},
        "sections": [{"id": "toc", "kind": "toc", "title": "CONTENTS"},
                     {"id": "c1", "kind": "chapter", "title": "Introduction", "blocks": [
                         {"type": "heading", "level": 1, "text": "Background Study"},
                         {"type": "paragraph", "text": "Body text."}]}]})
    out, _ = build_docx(spec, tmp_path / "r.docx", fill_pages=False)
    doc = Document(str(out))
    texts = [p.text for p in doc.paragraphs]
    assert "CHAPTER 1: INTRODUCTION" in texts                        # one-line chapter title
    body = doc.sections[-1]
    assert "APRA" in body.header.paragraphs[0].text and "2026-27" in body.header.paragraphs[0].text
    assert body.footer.paragraphs[0].text.startswith("Dept. of CSE(IoT & CSBT)")
    assert doc.tables[0].rows[1].cells[0].text.strip() == "1"        # contents: chapter then its sections
    assert doc.tables[0].rows[2].cells[0].text.strip() == "1.1"
    xml = body._sectPr.xml
    assert 'w:val="nil"' in xml                                       # chapters: no page border


def test_project_template_and_team(tmp_path):
    import json
    from apra.agents.report_generation import project_for
    prof = tmp_path / "p.json"
    prof.write_text(json.dumps({"projects": [{"title": "APRA - Agentic Personal Research Assistant",
                                              "aliases": ["APRA"], "template": "apra_phase1",
                                              "team": {"students": [{"name": "Asha Rao", "usn": "1"}]}}]}))
    hit = project_for(ResearchRequest(user_question="APRA - Agentic Personal Research Assistant",
                                      task_type=TaskType.PROJECT_REPORT), prof)
    assert hit and hit["template"] == "apra_phase1"
    assert project_for(ResearchRequest(user_question="AI-Based Semi Autonomous Red Teaming Framework",
                                       task_type=TaskType.PROJECT_REPORT), prof) is None


def test_chapter_count_choice():
    """User, 2026-12-07: the 10-chapter APRA outline, but the user chooses how many chapters a report gets."""
    from apra.agents.coordinator import chapter_count
    from apra.agents.report_generation import chapter_choices, extra_chapters
    from apra.reports.research_report import project_plan
    assert chapter_count("write a project report on apra with 7 chapters") == 7
    assert chapter_count("report on apra, seven chapters") == 7
    assert chapter_count("write the report with all chapters") == 99
    assert chapter_count("write a project report on apra") is None
    extra = extra_chapters("apra_phase1")
    assert len(extra) == 6 and len(chapter_choices("apra_phase1")) == 10
    assert extra_chapters("vtu_phase1") == ["CONCLUSION"]                 # its 5th chapter
    assert extra_chapters(None) == [] and len(chapter_choices(None)) == 4
    heads = [c for c, _ in project_plan("phase1", extra, 6)]
    assert heads[4:] == ["Agent Design and AI Model Architecture", "Technology Stack, Algorithms, and Design Patterns"]
    assert len(project_plan("phase1", extra, 99)) == 10 and len(project_plan("phase1", extra, 2)) == 4
    assert len(project_plan("phase1", extra, None)) == 4                 # no choice: the Phase-I four
    for _, parts in project_plan("phase1", extra, 10)[4:]:
        assert all(p.about_project for p in parts)                       # extra chapters: project documents only


def test_chapters_question_and_reply():
    from apra.chat.assistant import APRAAssistant as Assistant
    from apra.schemas.plan import Intent
    a = Assistant.__new__(Assistant)
    a.pending = Intent(intent="project_report", request="report on APRA", topic="APRA")
    a.pending_question = "Your template 'apra_phase1' has 10 chapters: ..."
    assert a._resolve_pending("7").chapters == 7
    a.pending = Intent(intent="project_report", request="report on APRA", topic="APRA")
    assert a._resolve_pending("all").chapters == 99
    a.pending = Intent(intent="project_report", request="report on APRA", topic="APRA")
    assert a._resolve_pending("go ahead").chapters == 4
