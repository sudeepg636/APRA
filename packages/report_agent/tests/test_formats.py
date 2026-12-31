import re
from html.parser import HTMLParser
from pathlib import Path
import pytest
from report_agent import load_spec
from report_agent.export import export_all
from report_agent.build import find_soffice

ROOT = Path(__file__).resolve().parent.parent

@pytest.fixture(scope="module")
def out(tmp_path_factory):
    d = tmp_path_factory.mktemp("exp")
    spec = load_spec(ROOT / "examples/showcase.spec.json")
    made, warnings = export_all(spec, d, ["docx", "md", "html"], base_dir=ROOT, diagrams=False)
    return made, warnings

def test_all_requested_formats_written(out):
    assert set(out[0]) == {"docx", "md", "html"}
    assert all(p.exists() and p.stat().st_size > 1000 for p in out[0].values())

def test_markdown_structure(out):
    md = out[0]["md"].read_text(encoding="utf8")
    assert "## CHAPTER I: INTRODUCTION" in md and "### 1.1 INTRODUCTION" in md
    assert "| ID | Scenario | Expected | Result |" in md and "| :---: | :--- |" in md
    assert "*Figure 1.1: System architecture*" in md or "Figure 1.1: System architecture" in md
    assert "```python" in md and "```mermaid" in md          # diagram falls back to mermaid source
    assert "{{ref" not in md and "See Table 2.1 and Figure 1.1" in md

def test_markdown_image_path_relative(out):
    md = out[0]["md"].read_text(encoding="utf8")
    m = re.search(r"!\[[^\]]*\]\(([^)]+)\)", md)
    assert m and not m.group(1).startswith("/") and ":" not in m.group(1)[:3]

def test_html_is_wellformed_and_self_contained(out):
    h = out[0]["html"].read_text(encoding="utf8")
    class P(HTMLParser):
        ids = []
        def handle_starttag(self, t, a): self.ids += [v for k, v in a if k == "id"]
    p = P(); p.feed(h)
    assert len(p.ids) == len(set(p.ids))                      # unique anchors
    assert "data:image/png;base64," in h                      # image embedded, no external files
    assert "<caption>Table 2.1: Test cases</caption>" in h
    assert "prefers-color-scheme" in h and "@page" in h

def test_html_toc_links_resolve(out):
    h = out[0]["html"].read_text(encoding="utf8")
    ids = set(re.findall(r'id="([^"]+)"', h))
    links = re.findall(r'class="toc".*?</ul>', h, re.S)
    hrefs = [x for blk in links for x in re.findall(r'href="#([^"]+)"', blk)]
    missing = [x for x in hrefs if x not in ids]
    assert hrefs and not missing, missing

def test_html_escapes_user_text(tmp_path):
    spec = load_spec(ROOT / "examples/showcase.spec.json")
    spec.sections[0].blocks[0].text = "<script>alert(1)</script> & more"
    made, _ = export_all(spec, tmp_path, ["html"], base_dir=ROOT)
    h = made["html"].read_text(encoding="utf8")
    assert "<script>alert" not in h and "&lt;script&gt;" in h

@pytest.mark.skipif(find_soffice() is None, reason="LibreOffice not installed")
def test_pdf_export(tmp_path):
    spec = load_spec(ROOT / "examples/showcase.spec.json")
    made, _ = export_all(spec, tmp_path, ["pdf"], base_dir=ROOT)
    assert made["pdf"].read_bytes()[:4] == b"%PDF"
    assert not (tmp_path / (made["pdf"].stem + ".docx")).exists()   # docx was only an intermediate
