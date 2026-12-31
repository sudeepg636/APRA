import json
from pathlib import Path
import pytest
from report_agent import load_spec
from report_agent import api
from report_agent.api import generate_report, edit_report, report_status, set_references, AgentError, LLMError
from test_agent import Fake, BRIEF

ROOT = Path(__file__).resolve().parent.parent

@pytest.fixture
def meta():
    return load_spec(ROOT / "examples/vtu_full.spec.json").meta

def run(path, **kw):
    kw.setdefault("llm", Fake()); kw.setdefault("formats", ["md"]); kw.setdefault("diagrams", False)
    return generate_report(path, **kw)

def test_generate_report_end_to_end_and_json_safe(tmp_path, meta):
    events = []
    r = run(tmp_path / "j", meta=meta.model_dump(), brief=BRIEF, facts={"technologies": ["Python"]}, on_progress=events.append)
    assert r.complete and r.done == r.total and r.files["md"].exists()
    assert events[0]["event"] == "start" and {"n", "total", "label", "task"} <= set(events[0])
    assert {e["event"] for e in events} == {"start", "done"}
    json.dumps(r.to_dict())                                          # an app can serialise the result directly
    assert any(i["level"] == "warn" for i in r.issues) and (tmp_path / "j" / "review.md").exists()

def test_resume_after_interruption(tmp_path, meta):
    r1 = run(tmp_path / "j", meta=meta, brief=BRIEF, llm=Fake(interrupt_after=4))
    assert r1.interrupted and not r1.files and not r1.complete and r1.done == 4
    f = Fake(); r2 = run(tmp_path / "j", llm=f)
    assert r2.complete and len(f.calls) == r2.total - 4              # nothing is generated twice

def test_new_vs_existing_job_rules(tmp_path, meta):
    run(tmp_path / "j", meta=meta, brief=BRIEF)
    with pytest.raises(AgentError, match="already holds a report"): run(tmp_path / "j", meta=meta, brief=BRIEF)
    with pytest.raises(AgentError, match="required"): run(tmp_path / "new")
    with pytest.raises(AgentError, match="required"): run(tmp_path / "new2", meta=meta)

def test_bad_section_is_reported_not_raised_and_files_still_exported(tmp_path, meta):
    r = run(tmp_path / "j", meta=meta, brief=BRIEF, llm=Fake(fail_on=["OBJECTIVES"]), refine=False)
    assert not r.complete and r.failed == ["c1-objectives"] and r.files["md"].exists()
    assert r.errors and "not generated" in r.errors[0]["msg"]

def test_missing_ollama_is_a_clear_error(tmp_path, meta, monkeypatch):
    class Down:
        def __init__(self, *a, **k): pass
        def check(self): raise LLMError("Ollama not reachable at http://localhost:11434")
    monkeypatch.setattr(api, "OllamaLLM", Down)
    with pytest.raises(LLMError, match="not reachable"):
        generate_report(tmp_path / "j", meta=meta, brief=BRIEF, formats=["md"])
    assert not (tmp_path / "j" / "drafts").exists() or not list((tmp_path / "j" / "drafts").glob("*.json"))

def test_edit_report_style_and_questions(tmp_path, meta):
    run(tmp_path / "j", meta=meta, brief=BRIEF, formats=["docx"])
    ok = edit_report(tmp_path / "j", "body 11pt arial", llm=Fake(action={"action": "set_style", "style_key": "body", "size_pt": 11, "font": "Arial"}),
                     formats=["docx"], diagrams=False)
    assert ok["ok"] and Path(ok["files"]["docx"]).exists()
    ask = edit_report(tmp_path / "j", "rewrite system", llm=Fake(action={"action": "rewrite_section", "target": "system"}),
                      formats=["docx"], diagrams=False)
    assert not ask["ok"] and "Which section" in ask["message"] and ask["files"] == {}     # no needless re-export

def test_status_and_references(tmp_path, meta):
    run(tmp_path / "j", meta=meta, brief=BRIEF)
    s = report_status(tmp_path / "j")
    assert s["done"] == s["total"] and s["failed"] == [] and any(n.endswith(".md") for n in s["exported"])
    assert set_references(tmp_path / "j", ["A. B, \"T,\" J., 2020.", "A. B, \"T,\" J., 2020.", "  "]) == 1      # dedupes + ignores blanks
    assert set_references(tmp_path / "j", ["C. D, \"U,\" J., 2021."]) == 2
    assert set_references(tmp_path / "j", ["only"], replace=True) == 1
    assert load_spec(tmp_path / "j" / "spec.json").references == ["only"]
