"""Stage 7 - tiny local HTTP service (standard library only) so ANY app can use the report agent.

    python -m report_agent.cli serve --jobs jobs --port 8765

    POST /reports                  {"meta": {...}, "brief": "...", "facts": {...}, "references": [...], "formats": ["docx","pdf"],
                                    "template": "<saved name>"  OR  "template_docx": {"filename": "x.docx", "data_base64": "..."},
                                    "images": [IMAGE, ...]}
                                   -> 202 {"id": "...", "template": "<name>"}        (starts in the background)
    GET  /reports/<id>             -> {"status": queued|running|done|needs_attention|interrupted|failed|idle, "progress": {...}, ...}
    POST /reports/<id>/resume      -> continue after a stop
    POST /reports/<id>/edit        {"instruction": "expand the objectives"}
    GET  /reports/<id>/images      -> [{"id", "kind", "caption", "placed_in" | "group", ...}]
    POST /reports/<id>/images      {"images": [IMAGE, ...]}   -> 202, adds them and re-exports (no model needed)
    DELETE /reports/<id>/images/<image id>                     -> 202, removes it and re-exports
    GET  /reports/<id>/files       -> ["x.docx", "x.pdf", ...]
    GET  /reports/<id>/files/<name>   download
    GET  /templates                -> built-in presets + saved templates
    POST /templates                {"filename": "x.docx", "data_base64": "...", "name": "optional", "overwrite": false}
                                   -> 201 {name, detected, notes, chapters, ...}   (analysed + saved for later reports)
    GET  /health

    IMAGE = {"filename": "login.png", "data_base64": "...", "kind": "screenshot"|"gallery",
             "caption": "Login page", "section": "results", "group": "PROJECT EXPO"}

Design: ONE worker thread (a local model does one thing at a time; requests queue up). Binds to 127.0.0.1 by default.
If you bind elsewhere, pass --token and send  Authorization: Bearer <token>.
"""
from __future__ import annotations
import base64, binascii, hmac, json, mimetypes, queue, re, shutil, tempfile, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .agent import Job, AgentError, DETAIL
from .api import generate_report, edit_report, report_status, list_images, _add_image_specs
from .images import check_image, ImageError, ACCEPTED as IMAGE_EXTS
from .llm import LLMError, OllamaLLM
from .templates import save_template, list_templates, use_template, get_template, TemplateError

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
FORMATS = {"docx", "pdf", "md", "html"}
MAX_BODY = 1_000_000                 # plain JSON requests
MAX_UPLOAD = 60_000_000              # requests that carry a .docx or pictures (base64)
MAX_DRAIN = 200_000_000              # read & discard up to this much before answering 413, so the client sees the error

def _filename(name, exts: set[str]) -> str:
    n = Path(str(name or "")).name
    n = re.sub(r"[^A-Za-z0-9._ -]+", "_", n).strip(" .")[:80]
    if not n or Path(n).suffix.lower() not in exts:
        raise BadRequest(f"file name must end with one of {', '.join(sorted(exts))}")
    return n

def _decode(b64) -> bytes:
    if not isinstance(b64, str) or not b64:
        raise BadRequest("'data_base64' is required")
    try:
        return base64.b64decode(b64.split(",", 1)[-1] if b64.startswith("data:") else b64, validate=True)
    except (binascii.Error, ValueError):
        raise BadRequest("'data_base64' is not valid base64")

class BadRequest(Exception):
    def __init__(self, msg, code=400): super().__init__(msg); self.code = code

class ReportService:
    def __init__(self, jobs_root: str | Path, model: str | None = None, llm_factory=None):
        self.root = Path(jobs_root); self.root.mkdir(parents=True, exist_ok=True)
        self.model, self.llm_factory = model, llm_factory
        self.state: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self.worker = threading.Thread(target=self._loop, daemon=True, name="report-worker")
        self.worker.start()

    # ------------------------------------------------------------ public
    def create(self, body: dict) -> str:
        if not isinstance(body.get("meta"), dict) or not body["meta"].get("title"):
            raise BadRequest("'meta' with at least a 'title' is required")
        brief = body.get("brief")
        if not isinstance(brief, str) or len(brief.split()) < 15:
            raise BadRequest("'brief' must be a description of at least ~15 words")
        formats = body.get("formats") or ["docx", "pdf"]
        if not isinstance(formats, list) or not set(formats) <= FORMATS:
            raise BadRequest(f"'formats' must be a list drawn from {sorted(FORMATS)}")
        if body.get("detail", "normal") not in DETAIL:
            raise BadRequest(f"'detail' must be one of {sorted(DETAIL)}")
        if not isinstance(body.get("diagrams", True), bool):
            raise BadRequest("'diagrams' must be true or false")
        rid = body.get("id") or re.sub(r"[^a-z0-9]+", "-", body["meta"]["title"].lower()).strip("-")[:40] + "-" + str(int(time.time()) % 100000)
        if not ID_RE.match(rid):
            raise BadRequest("'id' may only contain letters, digits, - and _ (max 64)")
        if (self.root / rid / "job.json").exists():
            raise BadRequest(f"report '{rid}' already exists (use /resume)", 409)
        template = self._template_choice(body)
        images = self._stage_images(body.get("images"), rid) if body.get("images") else []
        try:
            self._enqueue("new", rid, {"meta": body["meta"], "brief": brief, "facts": body.get("facts") or {},
                                        "references": body.get("references") or [], "formats": formats,
                                        "detail": body.get("detail", "normal"),
                                        "diagrams": body.get("diagrams", True), "template": template,
                                        "images": images})
        except BaseException:
            self._unstage(images); raise
        return rid, template

    @staticmethod
    def _unstage(images: list[dict]) -> None:
        for d in {i.get("_stage") for i in images or [] if i.get("_stage")}:
            shutil.rmtree(d, ignore_errors=True)

    # ---- templates
    def _template_choice(self, body: dict) -> str:
        """'template' = a saved/built-in name; 'template_docx' = an uploaded file, saved now (or reused if identical)."""
        up = body.get("template_docx")
        if up is not None:
            if not isinstance(up, dict): raise BadRequest("'template_docx' must be {\"filename\", \"data_base64\"}")
            name = _filename(up.get("filename") or "template.docx", {".docx"})
            with tempfile.TemporaryDirectory(dir=self._uploads()) as d:
                p = Path(d) / name
                p.write_bytes(_decode(up.get("data_base64")))
                try:
                    return use_template(p, original_filename=name)
                except TemplateError as e:
                    raise BadRequest(str(e))
        t = body.get("template")
        if t is None: return use_template(None)
        if not isinstance(t, str) or t.lower().endswith(".docx"):
            raise BadRequest("'template' must be a template name (upload a file with 'template_docx')")
        try:
            get_template(t)
        except TemplateError as e:
            raise BadRequest(str(e), 404)
        return t

    def save_template(self, body: dict) -> dict:
        name = _filename(body.get("filename") or "template.docx", {".docx"})
        if body.get("name") is not None and not isinstance(body.get("name"), str):
            raise BadRequest("'name' must be a string")
        with tempfile.TemporaryDirectory(dir=self._uploads()) as d:
            p = Path(d) / name
            p.write_bytes(_decode(body.get("data_base64")))
            try:
                with self.lock:                                   # two uploads with the same name can't interleave
                    return save_template(p, body.get("name"), overwrite=bool(body.get("overwrite")), original_filename=name)
            except TemplateError as e:
                raise BadRequest(str(e), 409 if "already exists" in str(e) else 400)

    # ---- images
    def _uploads(self) -> Path:
        d = self.root / ".uploads"; d.mkdir(exist_ok=True); return d

    def _stage_images(self, imgs, rid: str) -> list[dict]:
        """Decode + validate every picture BEFORE queueing, so a bad file is a 400 now, not a failed job later."""
        if not isinstance(imgs, list) or not imgs or len(imgs) > 200:
            raise BadRequest("'images' must be a list of 1-200 images")
        stage = Path(tempfile.mkdtemp(dir=self._uploads(), prefix=f"{rid}-"))
        out = []
        try:
            for k, im in enumerate(imgs):
                if not isinstance(im, dict): raise BadRequest("each image must be an object")
                kind = im.get("kind", "screenshot")
                if kind not in Job.IMAGE_KINDS: raise BadRequest(f"image kind must be one of {list(Job.IMAGE_KINDS)}")
                for f in ("caption", "section", "group"):
                    if im.get(f) is not None and not isinstance(im[f], str): raise BadRequest(f"image '{f}' must be a string")
                p = stage / f"{k:03d}-{_filename(im.get('filename'), IMAGE_EXTS)}"
                p.write_bytes(_decode(im.get("data_base64")))
                try:
                    check_image(p)
                except ImageError as e:
                    raise BadRequest(f"image {k + 1}: {e}".replace(p.name, im.get("filename", p.name)))
                out.append({"path": str(p), "kind": kind, "caption": (im.get("caption") or "")[:200],
                            "section": im.get("section") or None, "group": (im.get("group") or "")[:80] or None,
                            "_stage": str(stage)})
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True); raise
        return out

    def add_images(self, rid: str, body: dict) -> None:
        self._require(rid)
        if not (self.root / rid / "job.json").exists(): raise BadRequest("report is not created yet; try again shortly", 409)
        staged = self._stage_images(body.get("images"), rid)
        try:
            self._enqueue("images", rid, {"images": staged})
        except BaseException:
            self._unstage(staged); raise

    def images(self, rid: str) -> list[dict]:
        self._require(rid)
        return [{k: v for k, v in i.items() if k != "section_id"} for i in list_images(self.root / rid)]

    def remove_image(self, rid: str, image_id: str) -> None:
        self._require(rid)
        if not re.fullmatch(r"img\d{1,6}", image_id or ""): raise BadRequest("bad image id")
        if image_id not in {i["id"] for i in Job(self.root / rid).images()}: raise BadRequest("no such image", 404)
        self._enqueue("remove_image", rid, {"image_id": image_id})

    def resume(self, rid: str) -> None:
        self._require(rid); self._enqueue("resume", rid, {})

    def edit(self, rid: str, instruction) -> None:
        if not isinstance(instruction, str) or not instruction.strip():
            raise BadRequest("'instruction' is required")
        self._require(rid); self._enqueue("edit", rid, {"instruction": instruction.strip()[:500]})

    def get(self, rid: str) -> dict:
        self._require(rid)
        with self.lock:
            st = dict(self.state.get(rid, {"status": "idle"}))
        try:
            st["job"] = report_status(self.root / rid)
        except AgentError:
            st["job"] = None                                   # queued but job.json not written yet
        st["id"] = rid
        return st

    def list(self) -> list[dict]:
        ids = sorted({p.parent.name for p in self.root.glob("*/job.json")} | set(self.state))
        out = []
        for i in ids:
            g = self.get(i)
            out.append({"id": i, "status": g["status"], "title": (g.get("job") or {}).get("title"),
                        "done": (g.get("job") or {}).get("done"), "total": (g.get("job") or {}).get("total")})
        return out

    def files(self, rid: str) -> list[str]:
        self._require(rid)
        d = self.root / rid / "out"
        return sorted(p.name for p in d.iterdir() if p.is_file()) if d.exists() else []

    def file_path(self, rid: str, name: str) -> Path | None:
        """Only names that really exist in out/ are served: path tricks like ../ can never match."""
        return (self.root / rid / "out" / name) if name in self.files(rid) else None

    def close(self) -> None:
        self._stop.set(); self.q.put(None)

    # ------------------------------------------------------------ internals
    def _require(self, rid: str) -> None:
        if not ID_RE.match(rid or ""):
            raise BadRequest("bad report id")
        if not (self.root / rid / "job.json").exists() and rid not in self.state:
            raise BadRequest("no such report", 404)

    def _enqueue(self, kind: str, rid: str, payload: dict) -> None:
        with self.lock:
            if self.state.get(rid, {}).get("status") in ("queued", "running"):
                raise BadRequest(f"report '{rid}' is already {self.state[rid]['status']}", 409)
            self.state[rid] = {"status": "queued", "progress": None, "result": None, "error": None, "message": None}
        self.q.put((kind, rid, payload))

    def _set(self, rid: str, **kw) -> None:
        with self.lock:
            self.state.setdefault(rid, {}).update(kw)

    def _progress(self, rid: str, e: dict) -> None:
        """Keep n / total / label from the last 'start' while adding the latest event, so a client polling
        between sections still sees 'section 7 of 24' and not a bare 'done'."""
        if e["event"] not in ("start", "done", "fail"):
            return
        with self.lock:
            cur = dict(self.state.setdefault(rid, {}).get("progress") or {})
            cur.update(e)
            self.state[rid]["progress"] = cur

    def _loop(self) -> None:
        while not self._stop.is_set():
            item = self.q.get()
            if item is None:
                break
            kind, rid, payload = item
            self._set(rid, status="running", error=None)
            final: dict = {}
            try:
                prog = lambda e, rid=rid: self._progress(rid, e)
                path = self.root / rid
                if kind in ("images", "remove_image"):        # no model involved: add/remove, then re-export
                    job = Job(path)
                    if kind == "images":
                        added = _add_image_specs(job, payload["images"])
                        msg = f"added {len(added)} image(s): " + ", ".join(a["id"] for a in added)
                    else:
                        job.remove_image(payload["image_id"]); msg = f"removed {payload['image_id']}"
                    files, warnings = job.export(None, True)
                    final = dict(status="done", message=msg,
                                 result={"files": {k: str(v) for k, v in files.items()}, "warnings": warnings})
                else:
                    llm = self.llm_factory() if self.llm_factory else None
                    if kind == "edit":
                        r = edit_report(path, payload["instruction"], model=self.model, llm=llm, on_progress=prog)
                        final = dict(status="done" if r["ok"] else "needs_attention", message=r["message"], result=r)
                    else:
                        kw = payload if kind == "new" else {}
                        res = generate_report(path, model=self.model, llm=llm, on_progress=prog, **kw)
                        status = "interrupted" if res.interrupted else "done" if res.complete else "needs_attention"
                        final = dict(status=status, result=res.to_dict())
            except (LLMError, AgentError) as e:
                final = dict(status="failed", error=str(e))
            except Exception as e:                              # never let the worker thread die
                final = dict(status="failed", error=f"internal error: {type(e).__name__}: {e}")
            finally:
                # clean up staged uploads BEFORE publishing the status: a client that sees "done" sees a finished job
                self._unstage(payload.get("images"))
                self._set(rid, **(final or dict(status="failed", error="interrupted")))

# ---------------------------------------------------------------- HTTP
def make_handler(svc: ReportService, token: str | None):
    class H(BaseHTTPRequestHandler):
        server_version = "ReportAgent/1"
        def log_message(self, *a): pass

        def _send(self, code: int, obj) -> None:
            b = json.dumps(obj, ensure_ascii=False).encode("utf8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        def _auth(self) -> None:
            if token and not hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {token}"):
                raise BadRequest("missing or wrong bearer token", 401)

        def _body(self, limit: int = MAX_BODY) -> dict:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise BadRequest("bad Content-Length")
            if n > limit:
                # Read (and drop) what the client is sending before answering; replying mid-upload makes many
                # clients see a reset connection instead of the 413.
                self.close_connection = True
                left = min(n, MAX_DRAIN)
                while left > 0:
                    chunk = self.rfile.read(min(65536, left))
                    if not chunk: break
                    left -= len(chunk)
                raise BadRequest(f"request too large (max {limit // 1_000_000} MB)", 413)
            if n == 0: return {}
            try:
                d = json.loads(self.rfile.read(n))
            except json.JSONDecodeError:
                raise BadRequest("body must be valid JSON")
            if not isinstance(d, dict): raise BadRequest("body must be a JSON object")
            return d

        def _route(self, method: str) -> None:
            try:
                self._auth()
                parts = [urllib.parse.unquote(x) for x in urllib.parse.urlparse(self.path).path.strip("/").split("/") if x]
                if parts == ["health"] and method == "GET":
                    ok, why = True, None
                    if svc.llm_factory is None:
                        try: OllamaLLM(svc.model).check()
                        except LLMError as e: ok, why = False, str(e)
                    return self._send(200, {"ok": True, "model_ready": ok, "detail": why})
                if parts == ["templates"]:
                    if method == "GET": return self._send(200, list_templates())
                    if method == "POST": return self._send(201, svc.save_template(self._body(MAX_UPLOAD)))
                if parts == ["reports"]:
                    if method == "GET": return self._send(200, svc.list())
                    if method == "POST":
                        rid, tpl = svc.create(self._body(MAX_UPLOAD))
                        return self._send(202, {"id": rid, "template": tpl})
                if len(parts) >= 2 and parts[0] == "reports":
                    rid = parts[1]
                    if len(parts) == 2 and method == "GET": return self._send(200, svc.get(rid))
                    if parts[2:] == ["images"] and method == "GET": return self._send(200, svc.images(rid))
                    if parts[2:] == ["images"] and method == "POST":
                        svc.add_images(rid, self._body(MAX_UPLOAD)); return self._send(202, {"id": rid})
                    if len(parts) == 4 and parts[2] == "images" and method == "DELETE":
                        svc.remove_image(rid, parts[3]); return self._send(202, {"id": rid})
                    if parts[2:] == ["resume"] and method == "POST": svc.resume(rid); return self._send(202, {"id": rid})
                    if parts[2:] == ["edit"] and method == "POST":
                        svc.edit(rid, self._body().get("instruction")); return self._send(202, {"id": rid})
                    if parts[2:] == ["files"] and method == "GET": return self._send(200, svc.files(rid))
                    if len(parts) == 4 and parts[2] == "files" and method == "GET":
                        p = svc.file_path(rid, parts[3])
                        if p is None: raise BadRequest("no such file", 404)
                        data = p.read_bytes()
                        self.send_response(200)
                        self.send_header("Content-Type", mimetypes.guess_type(p.name)[0] or "application/octet-stream")
                        self.send_header("Content-Disposition", f'attachment; filename="{p.name}"')
                        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data); return
                raise BadRequest("not found", 404)
            except BadRequest as e:
                self._send(e.code, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": f"internal error: {type(e).__name__}"})

        def do_GET(self): self._route("GET")
        def do_POST(self): self._route("POST")
        def do_DELETE(self): self._route("DELETE")
    return H

def make_server(svc: ReportService, host: str = "127.0.0.1", port: int = 8765, token: str | None = None):
    return ThreadingHTTPServer((host, port), make_handler(svc, token))

def serve(jobs: str = "jobs", host: str = "127.0.0.1", port: int = 8765, model: str | None = None,
          token: str | None = None) -> None:
    if host not in ("127.0.0.1", "localhost", "::1") and not token:
        raise SystemExit("Refusing to listen on a non-local address without --token.")
    svc = ReportService(jobs, model)
    srv = make_server(svc, host, port, token)
    print(f"Report agent listening on http://{host}:{port}  (jobs in {Path(jobs).resolve()})  Ctrl+C to stop")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        svc.close(); srv.server_close()
