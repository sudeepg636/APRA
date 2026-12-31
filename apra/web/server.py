"""APRA web UI: python main.py ui  ->  http://127.0.0.1:8765

A small JSON API over the same APRAAssistant the chat CLI uses, plus the static pages in apra/web/static.
Standard library only (http.server). Local use: binds to 127.0.0.1 and refuses requests from other sites;
files are sent only from the outputs and papers folders.
"""
from __future__ import annotations

import json
import mimetypes
import os
import queue
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from apra import config
from apra.web import library

STATIC = Path(__file__).parent / "static"
HOST, PORT = "127.0.0.1", int(os.getenv("APRA_UI_PORT", "8765"))
CONFIRM_WAIT = 600                       # seconds a long run waits for Run / Cancel before it is cancelled
# the jobs a model can be chosen for on the Settings page, and what each needs from the model (Ollama capabilities)
ROLES = {"chat": ("General chat and tools", "tools"), "router": ("Understanding requests", "completion"),
         "document": ("Writing reports and answers", "completion"), "analysis": ("Comparing and analysing papers", "completion"),
         "extraction": ("Reading facts out of passages", "completion"), "vision": ("Describing pictures", "vision")}


def prefs_path():
    return config.DATA_DIR / "ui_settings.json"


def load_prefs() -> dict:
    try:
        return json.loads(prefs_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_prefs(**changes) -> None:
    p = load_prefs()
    for k, v in changes.items():
        p[k] = {**p.get(k, {}), **v} if isinstance(v, dict) else v
    prefs_path().parent.mkdir(parents=True, exist_ok=True)
    prefs_path().write_text(json.dumps(p, indent=2), encoding="utf-8")


def installed_models() -> list:
    """[{name, size_gb, params, capabilities}] from Ollama; [] when it is not running."""
    try:
        import ollama
        out = []
        for m in ollama.list().models:
            try:
                caps = list(getattr(ollama.show(m.model), "capabilities", None) or [])
            except Exception:              # noqa: BLE001 - an old Ollama without capabilities
                caps = []
            out.append({"name": m.model, "size_gb": round((m.size or 0) / 1e9, 1),
                        "params": getattr(m.details, "parameter_size", "") if m.details else "", "capabilities": caps})
        return out
    except Exception:                      # noqa: BLE001
        return []


from apra.services.stop import STOP, Stopped  # noqa: E402 - shared with the report writer

STOP_WAIT = 180                          # seconds a new question waits for a stopped run to reach its next step


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def save_template(filename: str, size: int, stream) -> tuple:
    """A Word template from Report Studio: measured and saved (report_agent.templates), then offered by name."""
    import tempfile
    from report_agent.templates import MAX_DOCX, TemplateError, use_template
    from apra.chat.report_setup import templates
    name = Path(filename).name
    if not name.lower().endswith(".docx"):
        stream.read(min(size, 1 << 20))
        return {"error": "Choose a Word .docx file."}, 400
    if size > MAX_DOCX:
        return {"error": "That file is too large."}, 413
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / name
        f.write_bytes(stream.read(size))
        try:
            saved = use_template(f, original_filename=name)
        except TemplateError as e:
            return {"error": str(e)}, 400
    say(f"Report Studio: saved the template {name} as '{saved}'")
    return {"name": saved, "templates": templates()}, 200


def say(*lines: str) -> None:
    """The terminal running `main.py ui` shows what happens, like `main.py chat` does."""
    print(*lines, sep="\n", flush=True)


def reveal(f: Path) -> None:
    """Open the file manager on f (selected) or inside the folder f, on this computer."""
    import subprocess
    import sys
    if os.name == "nt":
        subprocess.Popen(["explorer", f"/select,{f}"] if f.is_file() else ["explorer", str(f)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(f)] if f.is_file() else ["open", str(f)])
    else:
        subprocess.Popen(["xdg-open", str(f.parent if f.is_file() else f)])


def report_topic(turn) -> str:
    """What a 'Draft a report on ...' chip names: the topic, else the paper, else the question."""
    i = getattr(turn, "intent", None)
    if i is None or getattr(i, "intent", "") not in ("paper_question", "summarize_paper", "compare_papers",
                                                      "research_gaps", "analyse_papers"):
        return ""
    if getattr(i, "topic", "") and len(i.topic.split()) > 1:
        return i.topic
    return " and ".join(i.papers) if i.papers else i.request.rstrip("?. ")


def event_json(kind: str, obj) -> dict:
    """The Orchestrator / Coordinator events of the CLI, as plain JSON for the page."""
    if kind == "screen":
        return {"kind": kind, "text": obj.summary() if hasattr(obj, "summary") else str(obj)}
    if kind == "intent":
        return {"kind": kind, "intent": obj.intent, "method": obj.method}
    if kind == "plan":
        return {"kind": kind, "minutes": obj.estimated_minutes, "text": obj.describe(),
                "steps": [{"step_id": s.step_id, "agent": s.agent, "description": s.description} for s in obj.steps]}
    if isinstance(obj, dict):
        return {"kind": kind, **{k: (v if isinstance(v, (str, int, float, bool, type(None))) else str(v))
                                 for k, v in obj.items()}}
    return {"kind": kind, "text": str(obj)}


class App:
    """One assistant for the one local user; one question at a time (the models and the run store are shared)."""

    def __init__(self, bot=None):
        from apra.chat import sessions
        self.sessions = sessions
        saved = load_prefs()                 # choices made on the Settings page survive a restart
        for role, model in saved.get("models", {}).items():
            if role in ROLES:
                config.MODEL_REGISTRY[role] = model
        self.settings({k: saved[k] for k in ("quality", "reasoning") if k in saved}, remember=False)
        if bot is None:
            from apra.chat.agent import ChatAgent
            from apra.chat.assistant import APRAAssistant
            bot = APRAAssistant(chat=ChatAgent(thread_id=sessions.start(os.getenv("APRA_THREAD_ID") or None)))
        self.bot = bot
        self.stop = STOP                     # set by Stop; checked at every agent step and report part
        from apra.services.stop import install
        install()                            # ... and between the tokens of a model reply
        self.busy = threading.Lock()
        self.reply: "queue.Queue[bool]" = queue.Queue()

    # sessions ---------------------------------------------------------------------------------------------------
    def state(self) -> dict:
        s = self.sessions
        return {"session": s.CURRENT, "sessions": s.recent(30), "mode": self.bot.mode, **self.settings(),
                "busy": self.busy.locked(),                  # a reloaded page can still stop the run
                "history": [{"role": r, "text": t} for r, t in self.bot.chat.history(40)],
                "outputs": s.outputs()}

    @staticmethod
    def settings(changes: dict | None = None, remember: bool = True) -> dict:
        """Deep / Fast and reasoning: read by the agents when each task runs, so a change applies to the next one.
        The chat agent keeps reasoning off (qwen3.5's thinking filled its context: empty answers)."""
        st = config.settings
        if changes:
            if changes.get("quality") in ("DEEP", "FAST"):
                st.quality_mode = changes["quality"]
            if isinstance(changes.get("reasoning"), bool):
                st.reasoning_enabled = changes["reasoning"]
            if remember:
                save_prefs(quality=st.quality_mode, reasoning=st.reasoning_enabled)
                say(f"Settings: quality {st.quality_mode}, reasoning {'on' if st.reasoning_enabled else 'off'}.")
        return {"quality": st.quality_mode, "reasoning": st.reasoning_enabled}

    def models(self) -> dict:
        return {"installed": installed_models(), "embedding": config.EMBEDDING_MODEL,
                "roles": [{"role": r, "label": label, "needs": needs, "model": config.MODEL_REGISTRY.get(r, "")}
                          for r, (label, needs) in ROLES.items()]}

    def set_model(self, role: str, model: str) -> dict:
        if role not in ROLES:
            raise ValueError("Unknown job.")
        found = {m["name"]: m for m in installed_models()}
        if model not in found:
            raise ValueError(f"{model} is not installed in Ollama. Install it with: ollama pull {model}")
        needs = ROLES[role][1]
        if found[model]["capabilities"] and needs not in found[model]["capabilities"]:
            raise ValueError(f"{model} cannot do this job (it has no '{needs}' support).")
        config.MODEL_REGISTRY[role] = model
        say(f"Settings: {ROLES[role][0].lower()} now uses {model}.")
        if role == "chat":
            self.bot.chat.set_model(model)
        save_prefs(models={role: model})
        return self.models()

    def open(self, sid: str | None) -> dict:
        if sid and not self.sessions.find(sid):
            raise ValueError("No such session.")
        if sid and sid == self.bot.chat.thread_id:     # the same conversation: keep what is waiting for a reply
            return self.state()
        self.bot.chat.thread_id = self.sessions.start(sid or self.sessions.new_id())
        self.bot.pending = self.bot.pending_discovery = self.bot.last = self.bot.last_question = None
        self.bot.pending_setup = self.bot.pending_report_details = self.bot.pending_choice = None
        return self.state()

    def remove_paper(self, name: str) -> dict:
        """One job at a time: a paper is not taken out while a run may be reading it."""
        if not self.busy.acquire(blocking=False):
            return {"error": "APRA is busy with another job. Try again when it finishes."}
        try:
            from apra.tools.retrieval.indexing import remove_paper
            text = remove_paper(name)
            say("", text)
            return {"text": text, "papers": library.papers()}
        finally:
            self.busy.release()

    def ingest(self) -> dict:
        """Index the papers folder (new and changed PDFs only); one job at a time, like a question."""
        if not self.busy.acquire(blocking=False):
            return {"error": "APRA is busy with another job. Try again when it finishes."}
        try:
            say("", "Indexing the papers folder (from the browser)...")
            text = self.bot.ingest("index the papers")
            say(text)
            return {"text": text, "papers": library.papers()}
        finally:
            self.busy.release()

    # asking -------------------------------------------------------------------------------------------------------
    def report_options(self) -> dict:
        """What Report Studio offers: types, templates, the saved front-page names, a setup waiting in chat."""
        from apra.agents.report_generation import load_profile
        from apra.chat import report_setup as rs
        from apra.reports.slides import templates as slide_templates
        prof = load_profile()
        pending = self.bot.pending_setup
        return {"types": [{"code": c, "label": label, "intent": it, "doc": doc} for c, label, it, doc, _ in rs.TYPES],
                "templates": rs.templates(), "layout_intents": list(rs.LAYOUT_INTENTS),
                "slide_templates": slide_templates(),
                "profile": {"students": prof.get("students") or [], "guide": prof.get("guide") or {}},
                "pending": rs.to_form(pending) if pending is not None else None}

    def draft_brief(self, title: str) -> dict:
        if len(title.strip()) < 3:
            return {"error": "Give the report a title first."}
        if not self.busy.acquire(blocking=False):
            return {"error": "APRA is busy with another job. Try again when it finishes."}
        try:
            from apra.reports.brief_draft import draft_brief
            say(f"Report Studio: drafting a brief for '{title}'...")
            return {"brief": draft_brief(title.strip(), self.bot.coord.llm, log=lambda *a: None)}
        finally:
            self.busy.release()

    def ask(self, text: str, emit, report: dict | None = None, edit: str | None = None) -> None:
        """Runs the question; emit(dict) gets every event, then {"kind": "answer"} or {"kind": "error"}.
        report: Report Studio's answers - the report is set up already, chat routing is skipped.
        edit: a report folder name - the message is a change to that report (Report Studio's chat)."""
        from apra.cli.doctor import explain
        start = None
        if report is not None:
            from apra.chat.report_setup import from_form
            try:
                start = from_form(report, sorted(self.bot.coord.library()))
            except ValueError as e:
                emit({"kind": "error", "text": str(e)})
                return
        if not self.busy.acquire(blocking=False):
            # after Stop, the old run ends at its next step (a model call cannot be cut off): wait for it
            if not (self.stop.is_set() and self.busy.acquire(timeout=STOP_WAIT)):
                emit({"kind": "error", "text": "APRA is still working on the last message."})
                return
        self.stop.clear()
        try:
            while not self.reply.empty():
                self.reply.get_nowait()
            before = len(self.sessions.outputs())

            def confirm(plan) -> bool:
                say(f"  This takes about {plan.estimated_minutes:.0f} min: waiting for Run it / Cancel in the browser.")
                emit({"kind": "confirm", "minutes": plan.estimated_minutes})
                try:
                    return self.reply.get(timeout=CONFIRM_WAIT) and not self.stop.is_set()
                except queue.Empty:
                    return False
            self.sessions.name(text)
            from apra.cli.chat import _event as print_event

            def on_event(kind, obj):
                if self.stop.is_set():
                    raise Stopped()
                if kind == "screen":
                    say(f"  [Screening] {obj.summary() if hasattr(obj, 'summary') else obj}")
                else:
                    print_event(kind, obj)          # the same Coordinator / Orchestrator lines as main.py chat
                emit(event_json(kind, obj))
            say("", f"You: {text}")
            emit({"kind": "phase", "agent": "coordinator", "text": "Reading your message"})   # at once, not "Thinking"
            started = time.time()
            if edit:
                turn = self.bot.edit_report(edit, text, on_event=on_event)
            elif start is not None:
                turn = self.bot.ask(text, confirm=confirm, on_event=on_event, start=start)
            else:
                turn = self.bot.ask(text, confirm=confirm, on_event=on_event)
            if self.stop.is_set():                       # finished after Stop: the answer is not shown
                raise Stopped()
            say("", "========== APRA ==========", "", turn.answer, "",
                f"========================== ({turn.route}, {time.time() - started:.0f} s)")
            from apra.chat.suggest import suggestions
            made = self.sessions.outputs()[before:]
            emit({"kind": "answer", "text": turn.answer, "route": turn.route, "outputs": made,
                  "suggestions": suggestions(turn.route, getattr(getattr(turn, "intent", None), "intent", ""), turn.answer,
                                             made_files=bool(made), topic=report_topic(turn))})
        except Stopped:
            say("", "Stopped by the user.")
            emit({"kind": "stopped"})
        except Exception as e:          # noqa: BLE001 - the page shows the plain explanation
            say("", explain(e))
            emit({"kind": "error", "text": explain(e)})
        finally:
            self.busy.release()


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):          # quiet console
            pass

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def _local(self) -> bool:
            # another website in the browser must not drive APRA: same-origin only, JSON bodies only
            origin = self.headers.get("Origin")
            return origin in (None, f"http://{HOST}:{PORT}", f"http://localhost:{PORT}")

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/api/state":
                return self._json(app.state())
            if u.path == "/api/health":
                from apra.cli.doctor import checks
                return self._json([{"what": w, "ok": ok, "fix": fix, "required": req}
                                   for w, ok, fix, req in checks()])
            q = parse_qs(u.query)
            if u.path == "/api/papers":
                return self._json(library.papers())
            if u.path == "/api/reports":
                return self._json(library.reports())
            if u.path == "/api/models":
                return self._json(app.models())
            if u.path == "/api/report/detail":
                from apra.reports.report_editor import EditError, ReportEditor
                rid = Path(q.get("id", [""])[0]).name           # a folder name only, never a path
                try:
                    ed = ReportEditor(rid, log=lambda *a: None) if rid else None
                except EditError:
                    ed = None
                if ed is None or ed.dir.name != rid:
                    return self._json({"error": "That report is not there any more."}, 404)
                return self._json({"id": rid, "title": ed.data["meta"].get("title", ""),
                                   "sections": [{"level": lv, "text": t} for _, _, lv, t in ed.headings()],
                                   "items": [{k: i[k] for k in ("label", "kind", "caption")} for i in ed.items()],
                                   "fonts": ed.fonts()})
            if u.path == "/api/report/options":
                return self._json(app.report_options())
            if u.path == "/api/memory":
                return self._json(library.memories())
            if u.path == "/api/papers/search":
                from apra.cli.doctor import explain
                from apra.tools.retrieval.hybrid_search import hybrid_search
                try:
                    hits = hybrid_search(q.get("q", [""])[0], top_k=8)
                except Exception as e:      # noqa: BLE001 - empty query, nothing indexed, Ollama down
                    return self._json({"error": explain(e)}, 400)
                return self._json([{"file": h.filename, "page": h.page_number, "section": h.section_heading or "",
                                    "text": h.text} for h in hits])
            if u.path == "/api/file":
                f = library.readable(q.get("path", [""])[0])
                if not f:
                    return self._json({"error": "File not found."}, 404)
                how = "inline" if q.get("inline") else "attachment"
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if f.suffix.lower() in (".md", ".json", ".txt", ".log", ".jsonl"):
                    ctype = ("text/plain" if how == "inline" else "text/markdown" if f.suffix.lower() == ".md"
                             else "application/octet-stream") + "; charset=utf-8"   # inline: the browser shows it
                return self._send(200, f.read_bytes(), ctype, {"Content-Disposition": f'{how}; filename="{f.name}"'})
            name = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            f = (STATIC / name).resolve()
            if f.parent != STATIC.resolve() or not f.is_file():
                return self._send(404, b"Not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "text/plain"
            self._send(200, f.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text") else ""),
                       {"Cache-Control": "no-cache"})

        def do_POST(self):
            ctype = self.headers.get("Content-Type", "")
            path = urlparse(self.path).path
            size = int(self.headers.get("Content-Length", 0))
            if not self._local() or not (ctype.startswith("application/json") or
                                         (path == "/api/papers/upload" and ctype == "application/pdf") or
                                         (path == "/api/templates/upload" and ctype == DOCX)):
                if size <= 1 << 20:
                    self.rfile.read(size)      # unread bytes make Windows reset the connection: the 403 is lost
                self.close_connection = True
                return self._json({"error": "Refused."}, 403)
            if path == "/api/papers/upload":
                if size > library.MAX_UPLOAD:
                    return self._json({"error": "That file is too large."}, 413)
                try:
                    name = library.save_upload(unquote(self.headers.get("X-Filename", "")), self.rfile.read(size))
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                say(f"Added paper from the browser: {name}")
                return self._json({"saved": name})
            if path == "/api/templates/upload":
                return self._json(*save_template(unquote(self.headers.get("X-Filename", "")), size, self.rfile))
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except ValueError:
                return self._json({"error": "Bad request."}, 400)
            try:
                if path == "/api/session/new":
                    return self._json(app.open(None))
                if path == "/api/session/rename":
                    app.sessions.rename(str(body.get("title", "")), str(body.get("id") or "") or None)
                    return self._json(app.state())
                if path == "/api/session/open":
                    return self._json(app.open(str(body.get("id", ""))))
                if path == "/api/confirm":
                    app.reply.put(bool(body.get("run")))
                    return self._json({"ok": True})
                if path == "/api/memory/add":
                    return self._json(library.remember(str(body.get("text", ""))))
                if path == "/api/memory/edit":
                    library.edit_memory(int(body.get("id", 0)), str(body.get("text", "")))
                    return self._json({"ok": True})
                if path == "/api/memory/delete":
                    library.delete_memory(int(body.get("id", 0)))
                    return self._json({"ok": True})
                if path == "/api/papers/ingest":
                    r = app.ingest()
                    return self._json(r, 409 if "error" in r else 200)
                if path == "/api/models":
                    return self._json(app.set_model(str(body.get("role", "")), str(body.get("model", ""))))
                if path == "/api/papers/delete":
                    out = app.remove_paper(str(body.get("file", "")))
                    return self._json(out, 409 if "error" in out else 200)
                if path == "/api/report/brief":
                    out = app.draft_brief(str(body.get("title", "")))
                    return self._json(out, 409 if "error" in out else 200)
                if path == "/api/stop":
                    app.stop.set()
                    app.reply.put(False)                 # a waiting Run it? / Cancel question: Cancel
                    return self._json({"ok": True})
                if path == "/api/reveal":             # a path in an answer: show it in the file manager
                    f = library.readable(str(body.get("path", "")), folders=True)
                    if not f:
                        return self._json({"error": "That file is not in APRA's folders any more."}, 404)
                    reveal(f)
                    return self._json({"ok": True})
                if path == "/api/settings":
                    return self._json(app.settings(body))
                if path == "/api/mode":
                    return self._json({"text": app.bot.set_mode(body.get("mode")), "mode": app.bot.mode})
            except ValueError as e:                 # also int("x") from a bad id
                return self._json({"error": str(e) if "invalid literal" not in str(e) else "Bad request."}, 400)
            if path == "/api/ask":
                text = str(body.get("text", "")).strip()
                if not text:
                    return self._json({"error": "Type a message first."}, 400)
                report, edit = body.get("report"), Path(str(body.get("edit") or "")).name
                return self._stream(text, report if isinstance(report, dict) else None, edit or None)
            self._json({"error": "Not found."}, 404)

        def _stream(self, text: str, report: dict | None = None, edit: str | None = None) -> None:
            """Newline-delimited JSON, one event per line, while the assistant works."""
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            def emit(ev: dict) -> None:
                try:
                    self.wfile.write((json.dumps(ev) + "\n").encode("utf-8"))
                    self.wfile.flush()
                except OSError:                # the page was closed; the run itself carries on
                    pass
            app.ask(text, emit, report, edit)
            self.close_connection = True

    return Handler


class Server(ThreadingHTTPServer):
    # Windows lets a second socket with SO_REUSEADDR share the port: a second `main.py ui` would start silently
    # while the first (maybe older) one keeps answering. Without it the second start fails and says so.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def main() -> None:
    import sys
    for stream in (sys.stdout, sys.stderr):         # a character the Windows console cannot show must not stop APRA
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    config.ensure_dirs()
    from apra.cli.doctor import checks, problems
    found = problems(checks())
    if found:
        print(found)
    url = f"http://{HOST}:{PORT}"
    try:
        server = Server((HOST, PORT), None)
    except OSError:
        print(f"APRA is already running at {url} - open that, or stop the other one (Ctrl+C in its window) "
              f"and start again. Another port: set APRA_UI_PORT.")
        return
    app = App()
    server.RequestHandlerClass = make_handler(app)
    print(f"APRA is running at {url}  (Ctrl+C stops it). What you ask in the browser is shown here too.")
    if os.getenv("APRA_UI_NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("APRA stopped.")
    finally:
        server.server_close()
        app.bot.close()


if __name__ == "__main__":
    main()
