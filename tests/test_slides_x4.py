"""Stage X4: slides from a report, filled into the ppt-master templates (apra_review, apra_final)."""
import json
from pathlib import Path
import re

import pytest
from PIL import Image

pptx = pytest.importorskip("pptx")

# the .pptx slide templates are not shipped in the public repo: add your own to run these
_SLIDE_DIR = Path(__file__).resolve().parent.parent / "packages/report_agent/templates/slides"
pytestmark = pytest.mark.skipif(not any(_SLIDE_DIR.glob("*/exports/*_template_preview.pptx")),
                                reason="slide templates are not shipped in the public repo")

from apra.agents.coordinator import MAKE_SLIDES          # noqa: E402
from apra.reports import bibliography, slides           # noqa: E402

SPEC = {
    "preset": "no_such_preset",
    "meta": {"title": "Test Project", "course_code": "BIC685", "course_name": "Major Project Phase - I",
             "branch_full": "Computer Science and Engineering", "academic_year": "2026-27",
             "institution": "Test College", "students": [{"name": "A Student", "usn": "1XX001"}],
             "guide": {"name": "Dr. Guide", "designation": "Professor", "department": "CSE"},
             "hod": {"name": "Dr. Head", "designation": "Professor & HoD"}},
    "sections": [
        {"id": "a", "kind": "abstract", "title": "ABSTRACT",
         "blocks": [{"type": "paragraph", "text": "First sentence here. Second sentence here."}]},
        {"id": "c1", "kind": "chapter", "title": "INTRODUCTION", "blocks": [
            {"type": "heading", "level": 1, "text": "PROBLEM STATEMENT"},
            {"type": "paragraph", "text": "Research takes too long. More text follows."},
            {"type": "list", "items": [[{"text": "Speed: "}, {"text": "faster search"}], "Plain item"]},
            {"type": "heading", "level": 1, "text": "SYSTEM ARCHITECTURE"},
            {"type": "paragraph", "text": "Three layers. More."},
            {"type": "diagram", "id": "fig_x_1", "caption": "Block diagram"},
            {"type": "heading", "level": 1, "text": "SUMMARY"},
            {"type": "paragraph", "text": "Never on a slide."}]},
        {"id": "c2", "kind": "chapter", "title": "LITERATURE SURVEY", "blocks": [
            {"type": "heading", "level": 1, "text": "COMPARATIVE ANALYSIS"},
            {"type": "table", "caption": "Literature survey summary matrix",
             "header": ["Ref", "Paper", "Methodology", "Key Findings", "Limitations"],
             "rows": [["[1]", "p1", "Dense retrieval", "Better", "Needs GPUs"],
                      ["[2]", "p2", "Sparse retrieval", "Fast", "Misses synonyms"]]},
            {"type": "table", "caption": "Research gaps",
             "header": ["#", "Identified Research Gap", "Ref", "How the Proposed System Addresses It"],
             "rows": [["1", "GPU cost", "[1]", "Runs on a laptop with a 4b model"],
                      ["2", "Synonyms", "[2]", "Not addressed in this project."]]},
            {"type": "heading", "level": 1, "text": "TOOLS USED"},
            {"type": "table", "caption": "Tools", "header": ["Tool", "Use"],
             "rows": [[f"T{i}", f"use {i}"] for i in range(11)]}]},
    ],
    "references": [],
}


@pytest.fixture
def report(tmp_path, monkeypatch):
    (tmp_path / "report_spec.json").write_text(json.dumps(SPEC), encoding="utf-8")
    (tmp_path / "research_report.json").write_text(json.dumps({"papers": ["p1.pdf", "p2.pdf"]}), encoding="utf-8")
    (tmp_path / "diagrams").mkdir()
    Image.new("RGB", (400, 200), "white").save(tmp_path / "diagrams" / "fig_x_1-abc.png")
    (tmp_path / "Test_Project.docx").write_bytes(b"")
    monkeypatch.setattr(bibliography, "references", lambda papers: [
        bibliography.BibEntry(filename="p1.pdf", title="Dense Paper", authors=["Ann Lee", "Bo Chan", "Cy Dee"], year="2020"),
        bibliography.BibEntry(filename="p2.pdf", title="Sparse Paper", authors=["Dan Roe"], year="2019")])
    return tmp_path


def _texts(slide):
    return [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]


@pytest.mark.parametrize("template", ["apra_review", "apra_final"])
def test_deck_from_report(report, template):
    out = slides.build(report, template)
    assert out.exists() and out.parent == report
    deck = pptx.Presentation(str(out))
    names = [s.slide_layout.name for s in deck.slides]
    assert names[0] == slides.COVER and names[1] == slides.AGENDA and names[-1] == slides.END
    assert names == [slides.COVER, slides.AGENDA, slides.BULLETS, slides.LIT, slides.BULLETS_FIG, slides.TABLE,
                     slides.REFS, slides.END]           # the review outline; sections the report lacks: no slide
    intro, tools = deck.slides[2], deck.slides[5]
    assert any(t.title() == "Introduction" for t in _texts(intro)) and any("Speed: faster search" in t for t in _texts(intro))
    assert not any("Never on a slide" in t for s in deck.slides for t in _texts(s))
    assert len(next(sh.table for sh in tools.shapes if sh.has_table).rows) == slides.TABLE_ROWS + 1
    for s in deck.slides:
        assert not any("{{" in t for t in _texts(s)), s.slide_layout.name
        assert all(ph.has_text_frame and ph.text_frame.text or not ph.has_text_frame
                   for ph in s.placeholders), "an unfilled placeholder was left on " + s.slide_layout.name
    lit = deck.slides[names.index(slides.LIT)]
    table = next(sh.table for sh in lit.shapes if sh.has_table)
    cols = json.loads((slides.config.SLIDE_TEMPLATES_DIR / template / "fill.json").read_text())["lit_columns"]
    assert [c.text for c in table.rows[0].cells] == cols
    row1 = {h: table.cell(1, i).text for i, h in enumerate(cols)}
    assert "Dense Paper" in row1.values() and "Lee et al." in row1.values() and "2020" in row1.values()
    assert "Dense retrieval" in row1.values() and "Needs GPUs" in row1.values()
    assert "Runs on a laptop with a 4b model" in row1.values()
    row2 = [table.cell(2, i).text for i in range(len(cols))]
    assert row2[cols.index(next(c for c in cols if "mprove" in c))] == ""   # 'Not addressed': blank, no '—'
    assert "—" not in row2
    fig = deck.slides[names.index(slides.BULLETS_FIG)]
    assert any(sh.shape_type == 13 or getattr(sh, "image", None) for sh in fig.shapes if hasattr(sh, "shape_type"))
    assert any(t.startswith("Figure 1.1 – Block diagram") for t in _texts(fig))
    assert any("Three layers." in t for t in _texts(fig))
    cover = " | ".join(_texts(deck.slides[0]))
    assert "BIC685 – Major Project Phase - I" in cover and "1XX001" in cover


def test_title_case_and_template_choice():
    assert slides._case("AIM OF THE PROJECT", "title") == "Aim of the Project"
    assert slides._case("USE CASE IDENTIFICATION", "title") == "Use Case Identification"
    assert slides._case("RAG MODULE DESIGN", "title") == "RAG Module Design"
    assert slides._case("Already Mixed", "upper") == "ALREADY MIXED"
    assert slides.pick_template("make slides using apra_final") == "apra_final"
    assert slides.pick_template("make slides in the final template") == "apra_final"
    assert slides.pick_template("make slides for my final review") == slides.config.DEFAULT_SLIDE_TEMPLATE


def test_whole_points_first():
    spec = {"meta": {}, "sections": [{"kind": "chapter", "title": "Intro", "blocks": [
        {"type": "heading", "level": 1, "text": "Problem Statement"},
        {"type": "list", "items": ["x" * 300] + [f"short {i}" for i in range(6)]}]}]}
    deck = slides.plan(spec, [], Path("."), {}, lambda layout, idx: (100, 20))
    assert deck[2]["bullets"][1] == [f"short {i}" for i in range(slides.MAX_BULLETS)]


def test_pack_keeps_order_and_budget():
    chunks = slides._pack(["x" * 50] * 7, (100, 3))
    assert [len(c) for c in chunks] == [3, 3, 1]


@pytest.mark.parametrize("msg", ["make slides from my report", "create a ppt of the latest report using apra_final",
                                 "generate a presentation for my project", "Make slides using apra_review",
                                 "slides for my report please", "convert the report to powerpoint"])
def test_slide_requests_route(msg):
    assert re.search(MAKE_SLIDES, msg, re.I)


@pytest.mark.parametrize("msg", ["I need help with my presentation skills", "what is a slide rule",
                                 "change the caption of figure 2.1 to Students presenting"])
def test_other_messages_do_not(msg):
    assert not re.search(MAKE_SLIDES, msg, re.I)


def test_open_slide_issues_fixed():
    """User's open issues (2026-12-09): points cut with '…', 'A and S' authors, '—' cells."""
    from apra.reports.slides import _point, _surname
    long = ("The current academic research landscape suffers from a critical inability to maintain source-level "
            "traceability within automated research tools used by students")
    p = _point(long, 130)
    assert p.endswith("traceability.") and "…" not in p and len(p) <= 130
    assert _point("short point", 130) == "short point"
    assert [_surname(n) for n in ("Hemachithambaram B A", "Pooja D Pandit", "Mathew J. Walter", "Lewis, Patrick")] \
        == ["Hemachithambaram", "Pandit", "Walter", "Lewis"]
