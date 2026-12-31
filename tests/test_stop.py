"""Stop while a report is written: no more model calls (user 2026-12-09: Report Studio had no working Stop)."""
import pytest

from apra.reports.grounded_writer import GroundedWriter
from apra.services.stop import STOP, Stopped


def test_writer_stops_before_the_next_model_call():
    calls = []
    w = GroundedWriter.__new__(GroundedWriter)
    w.kind, w.cache_dir = "report", None
    w.llm = type("L", (), {"chat_json": lambda self, *a: calls.append(a) or {"sentences": []}})()
    STOP.set()
    try:
        with pytest.raises(Stopped):
            w._ask("write a part")
    finally:
        STOP.clear()
    assert calls == []


def test_stop_cuts_a_model_reply_off(monkeypatch):
    """Open issue (2026-12-09): Stop waited for the model call in progress (up to ~30 s). Replies stream now and
    the connection is dropped at the next chunk (live: 0.8 s APRA client, 0.04 s chat model)."""
    import io
    import json as _json
    import pytest as _pytest
    from report_agent import llm as L
    from apra.services.stop import STOP, StopOnToken, Stopped, install
    chunks = [_json.dumps({"message": {"content": w}, "done": False}).encode() + b"\n" for w in ("one ", "two ")]
    chunks.append(_json.dumps({"message": {"content": "three"}, "done": True}).encode() + b"\n")

    class Reply(io.BytesIO):
        def __iter__(self):
            for c in chunks:
                yield c
                if c.startswith(b'{"message": {"content": "one'):
                    STOP.set()                    # the user presses Stop while the model answers
    monkeypatch.setattr(L.urllib.request, "urlopen", lambda req, timeout=None: Reply())
    monkeypatch.setattr(L, "CANCEL", None)
    install()
    try:
        with _pytest.raises(L.Cancelled):
            L.OllamaLLM("m").chat("s", "u")
        STOP.clear()
        monkeypatch.setattr(L.urllib.request, "urlopen", lambda req, timeout=None: io.BytesIO(b"".join(chunks)))
        assert L.OllamaLLM("m").chat("s", "u") == "one two three"       # not stopped: the whole reply
        STOP.set()
        with _pytest.raises(Stopped):
            StopOnToken().on_llm_new_token("x")
    finally:
        STOP.clear()
