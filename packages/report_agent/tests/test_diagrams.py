"""Flowchart helper tests need nothing; render tests skip when mmdc / dot / a browser are missing."""
import shutil
from pathlib import Path
import pytest
from report_agent import load_spec
from report_agent.spec import Diagram
from report_agent.flowchart import steps_to_mermaid, parse_steps, FlowchartError
from report_agent.diagrams import DiagramRenderer, find_mmdc, find_dot, iter_diagrams
from report_agent.export import export_all
from report_agent.drafting import build_report, draft_flowchart, _validate_steps

ROOT = Path(__file__).resolve().parent.parent

def test_renderer_paths_are_absolute(tmp_path, monkeypatch):
    """Regression: `export jobs\\x` (relative) gave PNG paths the DOCX renderer re-resolved against the job folder,
    so every diagram became a placeholder even though the PNG existed."""
    monkeypatch.chdir(tmp_path)
    r = DiagramRenderer("jobs/x/out/diagrams")
    assert r.cache_dir.is_absolute() and r.cache_dir == (tmp_path / "jobs/x/out/diagrams").resolve()

# ---------- flowchart.py (pure python) ----------
def test_steps_basic_chain_and_shapes():
    m = steps_to_mermaid(["Start", "Capture packets", "Anomaly? yes->Raise alert, no->Capture packets", "Raise alert", "End"])
    assert m.startswith("flowchart TD")
    assert 'n0(["Start"])' in m and 'n2{"Anomaly?"}' in m and 'n4(["End"])' in m
    assert "n2 -->|Yes| n3" in m and "n2 -->|No| n1" in m          # loop back to an earlier step
    assert "n3 --> n4" in m

def test_steps_semicolon_string_and_missing_branch_goes_to_next():
    m = steps_to_mermaid("Start; Capture; Anomaly? yes->Alert; Log event; End")
    assert "-->|Yes|" in m and "-->|No| n3" in m                    # 'No' falls through to 'Log event'
    assert 'n5["Alert"]' in m and "n5 --> n4" in m                  # unlisted target created, linked to End

def test_branch_on_separate_lines_and_numeric_target():
    m = steps_to_mermaid(["Start", "Read input", "Valid?", "yes->Process", "no->2", "Process", "End"])
    assert "n2 -->|No| n1" in m                                     # "2" = step number 2 (Read input)

def test_labels_are_escaped():
    m = steps_to_mermaid(['Start', 'Parse "raw" [data] & <tags>', 'End'])
    assert '"' not in m.split("\n")[2].split('["')[1].rstrip(']"') and "&" not in m and "<tags>" not in m
    assert "and" in m

def test_errors():
    with pytest.raises(FlowchartError): steps_to_mermaid(["Only one"])
    with pytest.raises(FlowchartError): parse_steps(["Start", "yes->Somewhere"])

def test_diagram_needs_source_or_steps():
    with pytest.raises(ValueError): Diagram(id="x", caption="c")
    assert Diagram(id="x", caption="c", steps=["Start", "A", "End"]).effective_source()[0] == "mermaid"

# ---------- drafting (fake LLM) ----------
def test_validate_steps_adds_start_end_and_rejects_short():
    assert _validate_steps({"steps": ["Read", "Work", "Check", "Save"]})["steps"][0] == "Start"
    with pytest.raises(ValueError): _validate_steps({"steps": ["a", "b"]})

def test_draft_flowchart_and_build_report_integration():
    class Fake:
        def chat_json(self, system, user, schema, validate=None, retries=2):
            if "steps" in schema.get("required", []):
                d = {"steps": ["Start", "Capture", "Anomaly? yes->Alert, no->Capture", "Alert", "End"]}
            elif "abstract" in schema.get("required", []):
                d = {"abstract": "word " * 30}
            else:
                d = {"paragraphs": ["The proposed system analyses captured packets in real time. " * 4], "bullets": []}
            return validate(d) if validate else d
    d = draft_flowchart(Fake(), "brief", "FLOWCHART")
    assert d.steps[0] == "Start" and d.effective_source()[1].startswith("flowchart")
    meta = load_spec(ROOT / "examples/packet_sniffing.spec.json").meta
    spec = build_report(Fake(), meta, "brief", on_progress=lambda *_: None)
    assert len(list(iter_diagrams(spec))) == 1
    spec2 = build_report(Fake(), meta, "brief", on_progress=lambda *_: None, diagrams=False)
    assert len(list(iter_diagrams(spec2))) == 0

# ---------- rendering (needs the tools) ----------
def _mermaid_works(tmp_path):
    if not find_mmdc(): return False
    r = DiagramRenderer(tmp_path / "probe")
    return r.render(Diagram(id="probe", caption="c", source="flowchart TD\n A-->B")) is not None

@pytest.fixture(scope="module")
def mermaid_ok(tmp_path_factory):
    ok = _mermaid_works(tmp_path_factory.mktemp("probe"))
    if not ok: pytest.skip("mmdc or its browser is not available")

def test_graphviz_render_cache_and_trim(tmp_path):
    if not find_dot(): pytest.skip("dot not installed")
    from PIL import Image
    d = Diagram(id="g", caption="c", engine="graphviz", source="digraph{rankdir=LR; A->B->C}")
    r = DiagramRenderer(tmp_path)
    png = r.render(d)
    assert png and Image.open(png).width > 300 and not r.warnings
    mtime = Path(png).stat().st_mtime_ns
    assert DiagramRenderer(tmp_path).render(d) == png and Path(png).stat().st_mtime_ns == mtime   # cache hit

def test_graphviz_syntax_error_fails_soft(tmp_path):
    if not find_dot(): pytest.skip("dot not installed")
    r = DiagramRenderer(tmp_path)
    assert r.render(Diagram(id="bad", caption="c", engine="graphviz", source="digraph { A -> }")) is None
    assert "not rendered" in r.warnings[0] and not list(tmp_path.glob("*.png"))

def test_mermaid_steps_render(tmp_path, mermaid_ok):
    r = DiagramRenderer(tmp_path)
    png = r.render(Diagram(id="m", caption="c", steps=["Start", "A", "B?", "yes->End"]))
    assert png and Path(png).stat().st_size > 2000

def test_mermaid_syntax_error_fails_soft(tmp_path, mermaid_ok):
    r = DiagramRenderer(tmp_path)
    assert r.render(Diagram(id="bad", caption="c", source="flowchart TD\n A[[[ --> ")) is None
    assert r.warnings

def test_missing_tool_is_a_warning_not_a_crash(tmp_path):
    r = DiagramRenderer(tmp_path)
    r.mmdc = r.dot = None
    assert r.render(Diagram(id="x", caption="c", source="flowchart TD\n A-->B")) is None
    assert "not found" in r.warnings[0]
    assert r.render(Diagram(id="y", caption="c", engine="graphviz", source="digraph{A->B}")) is None

def test_export_embeds_diagram_in_every_format(tmp_path, mermaid_ok):
    spec = load_spec(ROOT / "examples/packet_sniffing.spec.json")
    made, warnings = export_all(spec, tmp_path, ["docx", "md", "html"], base_dir=ROOT)
    assert not [w for w in warnings if "diagram" in w], warnings
    assert "![Figure 2.1" in made["md"].read_text(encoding="utf8") and "```mermaid" not in made["md"].read_text(encoding="utf8")
    assert "data:image/png;base64" in made["html"].read_text(encoding="utf8")
    from docx import Document
    assert len(Document(str(made["docx"])).inline_shapes) >= 1

def test_export_without_diagrams_keeps_placeholders(tmp_path):
    spec = load_spec(ROOT / "examples/packet_sniffing.spec.json")
    made, warnings = export_all(spec, tmp_path, ["md"], base_dir=ROOT, diagrams=False)
    assert "```mermaid" in made["md"].read_text(encoding="utf8")

def test_tall_diagram_is_height_capped_in_docx(tmp_path, mermaid_ok):
    from docx import Document
    from docx.shared import Cm
    spec = load_spec(ROOT / "examples/packet_sniffing.spec.json")
    made, _ = export_all(spec, tmp_path, ["docx"], base_dir=ROOT)
    for s in Document(str(made["docx"])).inline_shapes:
        assert s.height <= Cm(17.2)

def test_mmdc_rejecting_an_optional_flag_is_retried(tmp_path, mermaid_ok):
    import os, stat, sys
    if sys.platform == "win32": pytest.skip("uses a bash shim")
    shim = tmp_path / "mmdc_shim.sh"
    shim.write_text('#!/bin/bash\nfor a in "$@"; do [ "$a" = "-w" ] && { echo "error: unknown option \'-w\'" >&2; exit 1; }; done\nexec "%s" "$@"\n' % find_mmdc())
    shim.chmod(shim.stat().st_mode | stat.S_IEXEC)
    r = DiagramRenderer(tmp_path / "o", mmdc=str(shim))
    assert r.render(Diagram(id="m", caption="c", steps=["Start", "A", "End"])) and not r.warnings
