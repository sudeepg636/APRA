"""Stage S4: startup problems with fixes, and errors as one actionable line (traceback only in the log)."""
import httpx

from apra.cli import doctor


def test_explain_gives_a_fix_and_logs_the_traceback(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.config, "LOG_DIR", tmp_path)
    try:
        raise httpx.ConnectError("[WinError 10061] No connection could be made")
    except httpx.ConnectError as e:
        out = doctor.explain(e)
    assert out.startswith("Ollama is not running") and "Traceback" not in out
    assert "Traceback" in (tmp_path / "errors.log").read_text(encoding="utf-8")
    assert "ollama pull qwen3.5:4b" in doctor.explain(Exception('model "qwen3.5:4b" not found, try pulling it first'))
    assert "open in another program" in doctor.explain(PermissionError(13, "denied", "C:/r/report.docx"))
    assert "/new" in doctor.explain(ValueError("the prompt is longer than the context length"))
    assert doctor.explain(KeyError("x")).startswith("Something went wrong: KeyError")


def test_problems_lists_only_what_is_wrong():
    assert doctor.problems([("Ollama is running", True, "", True)]) == ""
    out = doctor.problems([("Ollama is running", False, "start the Ollama app", True),
                           ("Node.js (diagrams in reports)", False, "install Node", False),
                           ("internet", True, "", False)])
    assert "PROBLEM: Ollama is running - start the Ollama app" in out and "note: Node.js" in out
    assert "internet" not in out and "cannot answer" in out
