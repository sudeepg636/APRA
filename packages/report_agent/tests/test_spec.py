import json, pytest
from pathlib import Path
from pydantic import ValidationError
from report_agent import load_spec, load_preset
from report_agent.spec import ReportSpec

ROOT = Path(__file__).resolve().parent.parent

def test_sample_spec_validates():
    spec = load_spec(ROOT / "examples/packet_sniffing.spec.json")
    assert spec.meta.title == "Packet Sniffing with Anomaly Detection"
    assert len(spec.meta.students) == 4

def test_preset_loads():
    p = load_preset("vtu_mini_project")
    assert p["fonts"]["body"] == "Times New Roman"
    assert p["styles"]["body"]["line_spacing"] == 1.5

def test_bad_table_rejected():
    d = json.loads((ROOT / "examples/packet_sniffing.spec.json").read_text())
    d["sections"][3]["blocks"][0]["rows"][0] = ["only one cell"]
    with pytest.raises(ValidationError):
        ReportSpec.model_validate(d)

def test_duplicate_ids_rejected():
    d = json.loads((ROOT / "examples/packet_sniffing.spec.json").read_text())
    d["sections"][3]["blocks"][0]["id"] = "fig_flow"
    with pytest.raises(ValidationError):
        ReportSpec.model_validate(d)

def test_bad_color_rejected():
    d = json.loads((ROOT / "examples/packet_sniffing.spec.json").read_text())
    d["sections"][0]["blocks"][0]["style"] = {"color": "red"}
    with pytest.raises(ValidationError):
        ReportSpec.model_validate(d)
