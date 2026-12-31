import zipfile, re, shutil
from pathlib import Path
import pytest
from docx import Document
from docx.oxml.ns import qn
from report_agent import load_spec
from report_agent.build import build_docx, find_soffice

ROOT = Path(__file__).resolve().parent.parent

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("o") / "r.docx"
    spec = load_spec(ROOT / "examples/showcase.spec.json")
    path, warnings = build_docx(spec, out, base_dir=ROOT)
    return path, warnings

def xml(path):
    return zipfile.ZipFile(path).read("word/document.xml").decode("utf8")

def test_page_border_on_every_section(built):
    d = Document(built[0])
    assert len(d.sections) == 2                     # roman front matter + arabic main matter
    for s in d.sections:
        assert s._sectPr.find(qn("w:pgBorders")) is not None

def test_page_number_formats(built):
    d = Document(built[0])
    f = [s._sectPr.find(qn("w:pgNumType")) for s in d.sections]
    assert f[0].get(qn("w:fmt")) == "lowerRoman"
    assert f[1].get(qn("w:fmt")) == "decimal" and f[1].get(qn("w:start")) == "1"

def test_header_only_in_main_matter(built):
    d = Document(built[0])
    assert d.sections[0].header.paragraphs[0].text.strip() == ""
    assert "PACKET SNIFFING" in d.sections[1].header.paragraphs[0].text

def test_real_heading_styles_and_chapter_labels(built):
    d = Document(built[0])
    h1 = [p.text for p in d.paragraphs if p.style.name == "Heading 1"]
    assert any("CHAPTER I" in t and "INTRODUCTION" in t for t in h1)
    h2 = [p.text for p in d.paragraphs if p.style.name == "Heading 2"]
    assert "1.1  INTRODUCTION" in h2

def test_captions_use_seq_fields(built):
    x = xml(built[0])
    assert len(re.findall(r"SEQ Figure", x)) == 2 and len(re.findall(r"SEQ Table", x)) == 1

def test_cross_references_resolved(built):
    x = xml(built[0])
    assert "{{ref" not in x and "Table 2.1" in x

def test_table_has_borders_and_header_shading(built):
    x = xml(built[0])
    assert "<w:tblBorders>" in x and 'w:fill="D9D9D9"' in x and "<w:tblHeader/>" in x

def test_ordered_lists_restart(built):
    nums = set(re.findall(r'<w:numId w:val="(\d+)"/>', xml(built[0])))
    assert len(nums) == 2                            # each numbered list gets its own w:num, so each restarts at 1

def test_missing_diagram_is_a_warning_not_a_crash(built):
    assert any("fig_flow" in w for w in built[1])

@pytest.mark.skipif(find_soffice() is None, reason="LibreOffice not installed")
def test_toc_page_numbers_filled(built):
    # the VTU preset renders the TOC as an INDEX table (Stage 5): chapter row = [roman][title][page]
    x = xml(built[0])
    row = re.findall(r"SYSTEM DESIGN AND MODELLING</w:t></w:r></w:p></w:tc><w:tc>.*?<w:t>(\d+)</w:t>", x, re.S)
    assert row and int(row[0]) >= 2