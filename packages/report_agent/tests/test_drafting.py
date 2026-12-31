"""Runs with NO model: a fake LLM stands in, so tests are fast and offline."""
from pathlib import Path
from report_agent import load_spec
from report_agent.drafting import build_report, _validate_section, draft_section
import pytest

ROOT = Path(__file__).resolve().parent.parent
LONG = "The proposed system captures network packets and analyses their features to detect abnormal behaviour in real time. " * 2

class FakeLLM:
    def chat_json(self, system, user, schema, validate=None, retries=2):
        d = ({"abstract": LONG} if "abstract" in schema.get("required", [])
             else {"paragraphs": [LONG + "\n**x**"], "bullets": ["one", "two"]})
        return validate(d) if validate else d

def test_build_report_with_fake_llm():
    meta = load_spec(ROOT / "examples/packet_sniffing.spec.json").meta
    spec = build_report(FakeLLM(), meta, "A tool that sniffs packets and flags anomalies.", on_progress=lambda *_: None)
    assert [s.title for s in spec.sections if s.kind == "chapter"][0] == "INTRODUCTION"
    assert len([s for s in spec.sections if s.kind == "chapter"]) == 7

def test_short_paragraph_rejected_and_markdown_stripped():
    with pytest.raises(ValueError):
        _validate_section({"paragraphs": ["too short"]})
    out = _validate_section({"paragraphs": ["**bold** " + "word " * 30]})
    assert "*" not in out["paragraphs"][0]

def test_retry_on_bad_output():
    class Flaky:
        n = 0
        def chat_json(self, s, u, schema, validate=None, retries=2):
            return validate({"paragraphs": ["short"]})
    with pytest.raises(ValueError):
        draft_section(Flaky(), "b", "c", "h")

def test_build_report_turns_on_front_matter():
    from report_agent.analysis import analyze
    meta = load_spec(ROOT / "examples/packet_sniffing.spec.json").meta
    spec = build_report(FakeLLM(), meta, "brief", on_progress=lambda *_: None)
    assert spec.auto_front_matter and [s.kind for s in analyze(spec).sections][:4] == [
        "cover", "certificate", "declaration", "acknowledgement"]
    assert not build_report(FakeLLM(), meta, "brief", on_progress=lambda *_: None, front_matter=False).auto_front_matter
