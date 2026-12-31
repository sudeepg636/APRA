"""Stage I2: the web UI server - pages, state, the streamed answer with a Run/Cancel question, and its guards."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from apra.web import server


class FakeChat:
    thread_id = "t"
    model = ""

    def set_model(self, m):
        self.model = m

    def history(self, n):
        return [("user", "hi"), ("assistant", "hello")]


class FakeBot:
    mode = "auto"
    pending = pending_discovery = last = last_question = None

    def __init__(self):
        self.chat = FakeChat()

    def set_mode(self, m):
        self.mode = m
        return f"mode {m}"

    def ask(self, text, confirm, on_event):
        on_event("intent", SimpleNamespace(intent="paper_question", method="rules"))
        on_event("start", {"step_id": "s1", "agent": "retrieval", "description": "search"})
        if text == "slow":                      # a run with several steps; Stop lands between them
            for i in range(50):
                threading.Event().wait(0.05)
                on_event("done", {"step_id": f"s{i}", "status": "completed", "seconds": 0, "details": ""})
        if text == "long" and not confirm(SimpleNamespace(estimated_minutes=3)):
            return SimpleNamespace(answer="Cancelled.", route="cancelled")
        on_event("done", {"step_id": "s1", "status": "completed", "seconds": 1, "details": ""})
        return SimpleNamespace(answer=f"**answer** to {text} [1]", route="orchestrator")


@pytest.fixture
def ui(tmp_apra, monkeypatch):
    monkeypatch.setattr(server.config, "OUTPUT_DIR", tmp_apra / "outputs")
    monkeypatch.setattr(server.config, "REPORTS_DIR", tmp_apra / "outputs" / "reports")
    monkeypatch.setattr(server.config, "LIBRARY_DIR", tmp_apra / "library")
    monkeypatch.setattr(server.config, "PAPERS_DIR", tmp_apra / "library" / "papers")
    (tmp_apra / "outputs" / "reports").mkdir(parents=True)
    app = server.App(FakeBot())
    app.sessions.start("S-1")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(app))
    monkeypatch.setattr(server, "PORT", httpd.server_port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", app, tmp_apra
    httpd.shutdown()
    httpd.server_close()


def call(url, body=None, headers=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers=h)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode()


def test_pages_and_state(ui):
    base, _, _ = ui
    assert "<title>APRA</title>" in call(base + "/")
    assert "data-theme" in call(base + "/style.css") and "markdown" in call(base + "/app.js")
    state = json.loads(call(base + "/api/state"))
    assert state["session"] == "S-1" and state["history"][1] == {"role": "assistant", "text": "hello"}


def test_answer_streams_agent_events_and_run_question(ui):
    base, _, _ = ui
    events = [json.loads(x) for x in call(base + "/api/ask", {"text": "what is RAG"}).splitlines()]
    # "phase" at once (user, 2026-12-09: the dropdown said only "Thinking" until the first agent step)
    assert [e["kind"] for e in events] == ["phase", "intent", "start", "done", "answer"]
    assert events[-1]["text"].startswith("**answer**")
    req = urllib.request.Request(base + "/api/ask", data=b'{"text": "long"}',
                                 headers={"Content-Type": "application/json"})
    events = []
    with urllib.request.urlopen(req, timeout=10) as r:   # read as the page does; press Run when asked
        for line in r:
            events.append(json.loads(line))
            if events[-1]["kind"] == "confirm":
                call(base + "/api/confirm", {"run": True})
    assert events[3] == {"kind": "confirm", "minutes": 3} and events[-1]["route"] == "orchestrator"


def test_guards(ui):
    base, _, tmp = ui
    with pytest.raises(urllib.error.HTTPError) as e:      # another website cannot drive APRA
        call(base + "/api/ask", {"text": "x"}, {"Origin": "http://evil.example"})
    assert e.value.code == 403
    with pytest.raises(urllib.error.HTTPError) as e:      # only files under outputs/ can be downloaded
        call(base + "/api/file?path=" + str(tmp / "memory.sqlite"))
    assert e.value.code == 404
    (tmp / "outputs" / "r.md").write_text("report", encoding="utf-8")
    assert call(base + "/api/file?path=" + str(tmp / "outputs" / "r.md")) == "report"
    with pytest.raises(urllib.error.HTTPError):
        call(base + "/../apra/config.py")


def upload(base, name, data):
    req = urllib.request.Request(base + "/api/papers/upload", data=data,
                                 headers={"Content-Type": "application/pdf", "X-Filename": name})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def test_papers_upload_list_and_open(ui):
    base, _, tmp = ui
    assert upload(base, "..%2F..%2Fevil.pdf", b"%PDF-1.4 fake") == {"saved": "evil.pdf"}   # name only, no path
    assert (tmp / "library" / "papers" / "evil.pdf").exists() and not (tmp / "evil.pdf").exists()
    with pytest.raises(urllib.error.HTTPError) as e:
        upload(base, "notes.pdf", b"MZ not a pdf")
    assert e.value.code == 400
    papers = json.loads(call(base + "/api/papers"))
    assert [(p["file"], p["status"]) for p in papers] == [("evil.pdf", "new")]
    assert call(base + "/api/file?inline=1&path=" + papers[0]["path"]).startswith("%PDF")
    assert call(base + "/api/file?inline=1&path=evil.pdf").startswith("%PDF")    # source cards cite a bare name
    (tmp / "library" / "secret.pdf").write_bytes(b"%PDF secret")
    with pytest.raises(urllib.error.HTTPError) as e:
        call(base + "/api/file?path=..%2Fsecret.pdf")
    assert e.value.code in (403, 404)


def test_reports_list_folders_and_notes(ui):
    base, _, tmp = ui
    d = tmp / "outputs" / "reports" / "RPT-1"
    d.mkdir()
    for f in ("Packet_Sniffing.docx", "Packet_Sniffing.md", "qa.md"):
        (d / f).write_text("# x", encoding="utf-8")
    (tmp / "outputs" / "reports" / "comparison_20261205_110049.md").write_text("# c", encoding="utf-8")
    reports = {r["title"]: r for r in json.loads(call(base + "/api/reports"))}
    assert set(reports) == {"Packet Sniffing", "Comparison"}
    r = reports["Packet Sniffing"]
    assert set(r["files"]) == {"docx", "md"} and r["checks"][0]["name"] == "Quality check"
    assert reports["Comparison"]["type"] == "Analysis"
    assert r["editable"] is False and r["id"] == d.name          # no report_spec.json: read only


def test_memory_page_add_edit_delete(ui, monkeypatch):
    base, _, _ = ui
    monkeypatch.setattr(server.config, "USER_ID", "u")
    saved = json.loads(call(base + "/api/memory/add", {"text": "my guide is Dr. Meena R"}))
    mems = json.loads(call(base + "/api/memory"))
    assert [(m["id"], m["kind"]) for m in mems] == [(saved["id"], saved["kind"])]
    call(base + "/api/memory/edit", {"id": saved["id"], "text": "My guide is Dr. Asha K."})
    m = json.loads(call(base + "/api/memory"))[0]
    assert m["text"] == "My guide is Dr. Asha K." and m["edited"] == 1
    for path, body in (("/api/memory/edit", {"id": saved["id"], "text": " "}), ("/api/memory/delete", {"id": "x"})):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(base + path, body)
        assert e.value.code == 400
    call(base + "/api/memory/delete", {"id": saved["id"]})
    assert json.loads(call(base + "/api/memory")) == []


def test_deep_fast_and_reasoning_switches(ui, monkeypatch):
    base, _, _ = ui
    monkeypatch.setattr(server.config.settings, "quality_mode", "DEEP")
    monkeypatch.setattr(server.config.settings, "reasoning_enabled", False)
    assert json.loads(call(base + "/api/settings", {"quality": "FAST", "reasoning": True})) == \
        {"quality": "FAST", "reasoning": True}
    assert server.config.settings.quality_mode == "FAST" and server.config.settings.reasoning_enabled
    call(base + "/api/settings", {"quality": "TURBO", "reasoning": "yes"})       # ignored, not stored
    state = json.loads(call(base + "/api/state"))
    assert (state["quality"], state["reasoning"]) == ("FAST", True)


def test_models_switch_checks_capabilities_and_is_remembered(ui, monkeypatch):
    base, app, _ = ui
    monkeypatch.setattr(server, "installed_models", lambda: [
        {"name": "qwen3.5:9b", "size_gb": 6.6, "params": "9B", "capabilities": ["completion", "tools", "vision"]},
        {"name": "all-minilm:latest", "size_gb": 0, "params": "23M", "capabilities": ["embedding"]}])
    monkeypatch.setitem(server.config.MODEL_REGISTRY, "chat", "qwen3.5:4b")
    roles = {r["role"]: r for r in json.loads(call(base + "/api/models"))["roles"]}
    assert roles["chat"]["model"] == "qwen3.5:4b" and roles["chat"]["needs"] == "tools"
    call(base + "/api/models", {"role": "chat", "model": "qwen3.5:9b"})
    assert server.config.MODEL_REGISTRY["chat"] == "qwen3.5:9b" and app.bot.chat.model == "qwen3.5:9b"
    assert server.load_prefs()["models"] == {"chat": "qwen3.5:9b"}
    for body in ({"role": "chat", "model": "all-minilm:latest"}, {"role": "chat", "model": "llama9:70b"},
                 {"role": "nli", "model": "qwen3.5:9b"}):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(base + "/api/models", body)
        assert e.value.code == 400
    events = [json.loads(x) for x in call(base + "/api/ask", {"text": "what is RAG"}).splitlines()]
    assert events[-1]["suggestions"] == ["Explain it step by step", "Save this answer to a file"]


def test_paths_in_answers_open_and_show_in_folder(ui, monkeypatch):
    base, _, tmp = ui
    shown = []
    monkeypatch.setattr(server, "reveal", shown.append)
    pdf = tmp / "library" / "papers" / "a.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.4 x")
    call(base + "/api/reveal", {"path": str(pdf)})
    call(base + "/api/reveal", {"path": str(pdf.parent)})            # a folder opens in the file manager
    assert shown == [pdf.resolve(), pdf.parent.resolve()]
    for outside in (str(tmp), "C:\\Windows\\System32\\notepad.exe", str(pdf.parent / ".." / ".." / "x")):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(base + "/api/reveal", {"path": outside})
        assert e.value.code == 404
    assert len(shown) == 2


def test_stop_ends_the_answer_and_the_next_question_runs(ui):
    base, app, _ = ui
    got = []
    t = threading.Thread(target=lambda: got.append(call(base + "/api/ask", {"text": "slow"})))
    t.start()
    threading.Event().wait(0.4)
    call(base + "/api/stop", {})
    t.join(10)
    kinds = [json.loads(x)["kind"] for x in got[0].splitlines()]
    assert kinds[-1] == "stopped" and "answer" not in kinds
    events = [json.loads(x) for x in call(base + "/api/ask", {"text": "next"}).splitlines()]
    assert events[-1]["kind"] == "answer"                     # Stop does not stick to the next question


def test_remove_a_paper_moves_the_pdf_and_drops_it_from_the_index(ui, monkeypatch):
    base, _, tmp = ui
    from apra.tools.retrieval import indexing
    gone = {}

    class Coll:
        def delete(self, where):
            gone["vectors"] = where

    class Store:
        def sync_document_sources(self, name, chunks):
            gone["sources"] = (name, list(chunks))
    monkeypatch.setattr(indexing, "get_collection", Coll)
    monkeypatch.setattr(indexing, "get_evidence_store", Store)
    monkeypatch.setattr(server.config, "LIBRARY_DIR", tmp / "library")
    upload(base, "old.pdf", b"%PDF-1.4 old")
    out = json.loads(call(base + "/api/papers/delete", {"file": "../old.pdf"}))   # a name only, never a path
    assert gone == {"vectors": {"filename": "old.pdf"}, "sources": ("old.pdf", [])}
    assert (tmp / "library" / "removed_papers" / "old.pdf").exists() and out["papers"] == []
    with pytest.raises(urllib.error.HTTPError) as e:
        call(base + "/api/papers/delete", {"file": "never.pdf"})
    assert e.value.code == 400
