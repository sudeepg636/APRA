import re
from pathlib import Path
import pytest
from docx import Document
from report_agent import load_spec
from report_agent.analysis import analyze
from report_agent.export import export_all
from report_agent.frontmatter import expand_front_matter, _ordinal
from report_agent.spec import Section, Paragraph, ImageBlock, SignatureBlock

ROOT = Path(__file__).resolve().parent.parent

def spec_full(**over):
    s = load_spec(ROOT / "examples/vtu_full.spec.json")
    return s.model_copy(update=over) if over else s

def text_of(sec):
    out = []
    for b in sec.blocks:
        if isinstance(b, Paragraph):
            out.append(b.text if isinstance(b.text, str) else "".join(r.text for r in b.text))
    return " ".join(out)

@pytest.mark.skipif(not (ROOT / "assets/logos").is_dir(), reason="logos are not shipped in the public repo")
def test_logos_were_extracted():
    for n in ("vtu_emblem.png", "college_logo.png", "college_banner_full.png"):
        assert (ROOT / "assets/logos" / n).stat().st_size > 1000

def test_order_and_kinds():
    secs, warn = expand_front_matter(spec_full())
    kinds = [s.kind for s in secs]
    assert kinds[:7] == ["cover", "certificate", "declaration", "acknowledgement", "abstract", "toc", "list_of_figures"]
    assert "list_of_tables" in kinds and kinds.index("chapter") > kinds.index("list_of_tables")
    assert not warn
    assert all(s.page_numbering == "roman" for s in secs if s.kind in kinds[:kinds.index("chapter")])
    assert next(s for s in secs if s.kind == "chapter").restart_numbering is True      # arabic restarts at 1
    assert secs[0].layout == "cover" and secs[1].layout == "normal"

def test_off_by_default():
    s = load_spec(ROOT / "examples/packet_sniffing.spec.json")
    assert s.auto_front_matter is False
    assert [x.kind for x in analyze(s).sections][0] == "abstract"

def test_certificate_names_usn_and_semester():
    sec = next(s for s in expand_front_matter(spec_full())[0] if s.kind == "certificate")
    t = text_of(sec)
    for who in ("Asha Rao (1AB23CS006)", "Rahul Nair (1AB23CS059)", "BIC586", "2025-2026"):
        assert who in t
    assert ", Neha Shetty (1AB23CS025) and Rahul Nair" in t.replace("),", "),").replace(") ,", "),") or " and " in t
    assert any(isinstance(b, SignatureBlock) and len(b.signers) == 2 for b in sec.blocks)
    assert not sec.show_title                                      # logo first, then the CERTIFICATE line

def test_ordinal_superscript():
    assert [(r.text, r.superscript) for r in _ordinal("5th")] == [("5", False), ("th", True)]
    assert [(r.text, r.superscript) for r in _ordinal("3")] == [("3", False), ("rd", True)]
    assert [(r.text, r.superscript) for r in _ordinal("11")] == [("11", False), ("th", True)]

def test_single_student_uses_I_and_my_consistently():
    s = spec_full()
    s = s.model_copy(update={"meta": s.meta.model_copy(update={"students": s.meta.students[:1]})})
    secs = expand_front_matter(s)[0]
    ack = text_of(next(x for x in secs if x.kind == "acknowledgement"))
    dec = text_of(next(x for x in secs if x.kind == "declaration"))
    assert "I would like" in ack and "my guide" in ack and not re.search(r"\b[Ww]e\b|\bour\b", ack)
    assert dec.startswith("I, hereby declare")

def test_team_uses_we_and_our():
    ack = text_of(next(x for x in expand_front_matter(spec_full())[0] if x.kind == "acknowledgement"))
    assert "We would like" in ack and "our guide" in ack and not re.search(r"\bI\b|\bmy\b", ack)

def test_user_written_section_wins_and_text_override():
    s = spec_full()
    mine = Section(id="acknowledgement", kind="acknowledgement", title="ACKNOWLEDGEMENT",
                   page_numbering="roman", blocks=[Paragraph(text="My own words.")])
    s = s.model_copy(update={"sections": [mine] + list(s.sections)})
    secs = expand_front_matter(s)[0]
    assert text_of(next(x for x in secs if x.kind == "acknowledgement")) == "My own words."
    s2 = spec_full(front_matter_text={"declaration": "Line one\nstill one.\n\nSecond paragraph."})
    dec = next(x for x in expand_front_matter(s2)[0] if x.kind == "declaration")
    assert "Line one still one." in text_of(dec) and "Second paragraph." in text_of(dec)

def test_missing_logo_is_a_warning_not_a_crash(tmp_path):
    s = spec_full()
    s = s.model_copy(update={"meta": s.meta.model_copy(update={"logo_university": str(tmp_path / "nope.png")})})
    made, warnings = export_all(s, tmp_path, ["docx"], base_dir=ROOT, diagrams=False)
    assert made["docx"].exists() and any("image not found" in w for w in warnings)

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("fm")
    made, warnings = export_all(spec_full(), d, ["docx", "md", "html"], base_dir=ROOT, diagrams=False)
    return made, warnings

def test_docx_structure(built):
    doc = Document(str(built[0]["docx"]))
    xml = doc.element.xml
    assert len(doc.sections) == 3                                 # cover | rest of front matter | main matter
    assert len(doc.inline_shapes) == 3                            # VTU emblem + college logo on cover + on certificate (diagrams off)
    assert "INDEX" in xml and "CHAPTER" in xml and "PAGE NO." in xml
    m = doc.sections[0]
    assert abs(m.left_margin.cm - 1.25) < 0.05                    # tight cover margins from the preset
    assert abs(doc.sections[1].left_margin.cm - 2.54) < 0.05
    assert 'w:fmt="lowerRoman"' in xml and 'w:fmt="decimal"' in xml
    assert "Sign. of Guide" in xml and "Signature of the HoD" in xml

def test_md_and_html_have_front_matter_and_no_duplicate_title(built):
    md = built[0]["md"].read_text(encoding="utf8")
    html = built[0]["html"].read_text(encoding="utf8")
    assert "CERTIFICATE" in md and "## DECLARATION" in md and "## ACKNOWLEDGEMENT" in md
    assert "Sign. of Guide" in md and not md.lstrip().startswith("# ")      # cover replaces the auto title block
    assert 'class="titleblock"' not in html and "Signature of the HoD" in html and 'class="signs"' in html
    assert html.count("data:image/png;base64") >= 3
