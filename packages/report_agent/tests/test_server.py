import json, threading, time, urllib.error, urllib.request
from pathlib import Path
import pytest
from report_agent import load_spec
from report_agent.server import ReportService, make_server, serve
from test_agent import Fake, BRIEF

ROOT = Path(__file__).resolve().parent.parent
META = load_spec(ROOT / "examples/vtu_full.spec.json").meta.model_dump()
BODY = {"meta": META, "brief": BRIEF, "formats": ["md", "docx"], "diagrams": False}
ACTION = {"v": None}

@pytest.fixture
def api(tmp_path):
    svc = ReportService(tmp_path / "jobs", llm_factory=lambda: Fake(action=ACTION["v"]))
    srv = make_server(svc, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield base, svc
    srv.shutdown(); srv.server_close(); svc.close()

def call(base, method, path, body=None, headers=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
            return r.status, (json.loads(b) if r.headers.get_content_type() == "application/json" else b)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")

def wait(base, rid, until=("done", "needs_attention", "failed", "interrupted"), t=60):
    end = time.time() + t
    while time.time() < end:
        _, s = call(base, "GET", f"/reports/{rid}")
        if s["status"] in until: return s
        time.sleep(0.05)
    raise AssertionError("timed out: " + str(s))

def test_full_http_flow(api):
    base, _ = api
    assert call(base, "GET", "/health")[1]["ok"]
    code, r = call(base, "POST", "/reports", BODY); rid = r["id"]
    assert code == 202
    s = wait(base, rid)
    assert s["status"] == "done" and s["result"]["complete"] and s["job"]["done"] == s["job"]["total"]
    assert s["progress"]["total"] == s["job"]["total"]
    _, files = call(base, "GET", f"/reports/{rid}/files")
    assert any(f.endswith(".docx") for f in files) and any(f.endswith(".md") for f in files)
    docx = next(f for f in files if f.endswith(".docx"))
    code, data = call(base, "GET", f"/reports/{rid}/files/{docx}")
    assert code == 200 and data[:2] == b"PK"                                  # a real zip/docx came back
    assert [x["id"] for x in call(base, "GET", "/reports")[1]] == [rid]

def test_edit_and_resume_over_http(api):
    base, _ = api
    rid = call(base, "POST", "/reports", BODY)[1]["id"]; wait(base, rid)
    ACTION["v"] = {"action": "set_style", "style_key": "body", "size_pt": 11, "font": "Arial"}
    assert call(base, "POST", f"/reports/{rid}/edit", {"instruction": "body 11pt arial"})[0] == 202
    s = wait(base, rid); assert s["status"] == "done" and "Style 'body'" in s["message"]
    ACTION["v"] = {"action": "rewrite_section", "target": "system"}
    call(base, "POST", f"/reports/{rid}/edit", {"instruction": "rewrite system"})
    s = wait(base, rid); assert s["status"] == "needs_attention" and "Which section" in s["message"]
    assert call(base, "POST", f"/reports/{rid}/resume")[0] == 202; assert wait(base, rid)["status"] == "done"

def test_validation_errors(api):
    base, _ = api
    bad = [({"brief": BRIEF}, 400), ({"meta": {"title": "x"}, "brief": "too short"}, 400),
           ({**BODY, "formats": ["exe"]}, 400), ({**BODY, "detail": "huge"}, 400),
           ({**BODY, "id": "../evil"}, 400), ({**BODY, "diagrams": "yes"}, 400)]
    for body, code in bad:
        assert call(base, "POST", "/reports", body)[0] == code, body
    assert call(base, "POST", "/reports", raw=b"{not json")[0] == 400
    assert call(base, "POST", "/reports", raw=b"[1,2]")[0] == 400
    assert call(base, "GET", "/reports/nope")[0] == 404
    assert call(base, "GET", "/reports/bad%20id")[0] == 400
    assert call(base, "GET", "/nothing")[0] == 404
    import report_agent.server as S
    old = S.MAX_UPLOAD; S.MAX_UPLOAD = 1_000_000
    try:
        assert call(base, "POST", "/reports", raw=b"x" * 1_100_000)[0] == 413
    finally:
        S.MAX_UPLOAD = old

def test_templates_and_images_over_http(api, tmp_path, monkeypatch):
    import base64, io
    from PIL import Image
    from test_templates_images import custom_docx
    monkeypatch.setenv("REPORT_TEMPLATES", str(tmp_path / "lib"))
    base, _ = api
    b64 = lambda p: base64.b64encode(Path(p).read_bytes()).decode()
    def img(color):
        buf = io.BytesIO(); Image.new("RGB", (300, 200), color).save(buf, "PNG"); return base64.b64encode(buf.getvalue()).decode()
    doc = custom_docx(tmp_path / "Format.docx")
    code, t = call(base, "POST", "/templates", {"filename": "Format.docx", "data_base64": b64(doc)})
    assert code == 201 and t["name"] == "format" and t["chapters"] == ["LITERATURE SURVEY", "METHODOLOGY"]
    assert call(base, "POST", "/templates", {"filename": "Format.docx", "data_base64": b64(doc)})[0] == 409
    assert any(x["name"] == "format" for x in call(base, "GET", "/templates")[1])
    assert call(base, "POST", "/reports", {**BODY, "template": "nope"})[0] == 404
    assert call(base, "POST", "/reports", {**BODY, "images": [{"filename": "a.png", "data_base64": base64.b64encode(b"zz").decode()}]})[0] == 400
    assert call(base, "POST", "/reports", {**BODY, "images": [{"filename": "a.exe", "data_base64": img("red")}]})[0] == 400
    code, r = call(base, "POST", "/reports", {**BODY, "template": "format",
                                               "images": [{"filename": "login.png", "data_base64": img("red")},
                                                          {"filename": "expo.png", "data_base64": img("blue"), "kind": "gallery"}]})
    assert code == 202 and r["template"] == "format"
    rid = r["id"]; assert wait(base, rid)["status"] == "done"
    imgs = call(base, "GET", f"/reports/{rid}/images")[1]
    assert [(i["kind"], i["caption"]) for i in imgs] == [("screenshot", "Login"), ("gallery", "Expo")]
    assert call(base, "POST", f"/reports/{rid}/images", {"images": [{"filename": "more.png", "data_base64": img("green"), "caption": "More"}]})[0] == 202
    assert wait(base, rid)["status"] == "done" and len(call(base, "GET", f"/reports/{rid}/images")[1]) == 3
    assert call(base, "DELETE", f"/reports/{rid}/images/img1")[0] == 202
    s = wait(base, rid); assert s["status"] == "done" and "removed img1" in s["message"]
    assert call(base, "DELETE", f"/reports/{rid}/images/img99")[0] == 404
    assert call(base, "DELETE", f"/reports/{rid}/images/..%2Fjob.json")[0] == 400
    assert not list((tmp_path / "jobs" / ".uploads").iterdir())                   # staged uploads cleaned up
    # a .docx uploaded with the report itself is saved automatically, and reused when sent again
    code, r2 = call(base, "POST", "/reports", {**BODY, "template_docx": {"filename": "Format.docx", "data_base64": b64(doc)}})
    assert code == 202 and r2["template"] == "format"
    wait(base, r2["id"])

def test_duplicate_id_and_concurrent_request_conflict(api):
    base, _ = api
    rid = call(base, "POST", "/reports", {**BODY, "id": "one"})[1]["id"]
    assert call(base, "POST", "/reports", {**BODY, "id": "one"})[0] in (400, 409)
    wait(base, rid)
    assert call(base, "POST", "/reports", {**BODY, "id": "one"})[0] == 409

def test_files_cannot_escape_the_output_folder(api):
    base, svc = api
    rid = call(base, "POST", "/reports", BODY)[1]["id"]; wait(base, rid)
    for name in ("job.json", "..%2Fjob.json", "..%2F..%2Fjobs", "%2e%2e%2fspec.json", "spec.json", "drafts"):
        code, _ = call(base, "GET", f"/reports/{rid}/files/{name}")
        assert code == 404, name

def test_failure_is_reported_not_crashed(api):
    base, svc = api
    svc.llm_factory = lambda: Fake(down=True)
    rid = call(base, "POST", "/reports", BODY)[1]["id"]
    s = wait(base, rid)
    assert s["status"] == "failed" and "Cannot reach Ollama" in s["error"]
    svc.llm_factory = lambda: Fake()                                           # worker survived; retry works
    call(base, "POST", f"/reports/{rid}/resume"); assert wait(base, rid)["status"] == "done"

def test_bearer_token(tmp_path):
    svc = ReportService(tmp_path / "j", llm_factory=lambda: Fake())
    srv = make_server(svc, "127.0.0.1", 0, token="s3cret")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert call(base, "GET", "/reports")[0] == 401
        assert call(base, "GET", "/reports", headers={"Authorization": "Bearer wrong"})[0] == 401
        assert call(base, "GET", "/reports", headers={"Authorization": "Bearer s3cret"})[0] == 200
    finally:
        srv.shutdown(); srv.server_close(); svc.close()

def test_refuses_public_bind_without_token(tmp_path):
    with pytest.raises(SystemExit, match="token"): serve(str(tmp_path), host="0.0.0.0", port=0)
