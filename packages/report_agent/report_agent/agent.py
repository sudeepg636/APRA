"""Stage 6 - the agent: plan -> draft one slot at a time -> review -> refine -> export. Fully resumable.

Why this shape (for a 4B local model):
  * The PLAN is data (job.json). Python decides the structure; the model only fills one small slot per call.
  * Every finished slot is written to drafts/<id>.json the moment it completes (atomic write). A crash, Ctrl+C,
    a closed laptop or a slow run costs at most ONE slot. Re-running `write` skips everything already done.
  * spec.json is re-assembled after every slot, so it is always a valid, renderable report.
  * One bad slot never kills the run: it is logged, replaced by a visible placeholder, and reported.
"""
from __future__ import annotations
import datetime as _dt, difflib, json, os, re, tempfile, time
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Callable
from .presets import load_preset
from .spec import (ReportSpec, Meta, Section, Heading, Paragraph, ListBlock, Diagram, TableBlock)
from . import drafting as D

JOB_VERSION = 1
DETAIL = {"short": 0.7, "normal": 1.0, "long": 1.5}
WORDS = {"INTRODUCTION": 200, "NEED FOR THE PROJECT": 170, "MOTIVATION": 140, "OBJECTIVES": 110,
         "SYSTEM ANALYSIS": 180, "SYSTEM REQUIREMENTS": 140, "SYSTEM ARCHITECTURE": 180, "FLOWCHART": 90,
         "MODULE DESCRIPTION": 200, "TECHNOLOGIES USED": 160, "IMPLEMENTATION DETAILS": 220,
         "TESTING ENVIRONMENT": 120, "TEST CASES": 70, "RESULTS": 160, "CONCLUSION": 150, "FUTURE SCOPE": 130,
         "SUSTAINABLE DEVELOPMENT GOALS MAPPING": 150}
DEFAULT_WORDS = 150
MAX_WORDS = 320

def slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:40] or "x"

def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", t.lower()).strip()

def write_json_atomic(path: Path, obj) -> None:
    """Write to a temp file in the same folder, then rename. A crash can never leave half a file."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp): os.unlink(tmp)
        raise

@dataclass
class Task:
    id: str
    kind: str                  # abstract | section | flowchart | table
    chapter_idx: int
    chapter: str
    heading: str
    words: int = DEFAULT_WORDS
    note: str = ""             # author instruction, kept so a later full run doesn't lose it
    key: str = ""              # table preset key
    hint: str = ""             # from the template: sub-topics this section had there
    columns: list = field(default_factory=list)   # custom model-written table: the user's column names
    caption: str = ""          # custom table caption
    n_rows: int = 0            # custom table: rows to ask for

    @property
    def label(self) -> str:
        return "ABSTRACT" if self.kind == "abstract" else f"{self.heading} ({self.kind})" if self.kind != "section" else self.heading

class AgentError(RuntimeError):
    pass

class Job:
    """A report-in-progress living in one folder."""
    def __init__(self, path: str | Path):
        self.path = Path(path)
        f = self.path / "job.json"
        if not f.exists():
            raise AgentError(f"No job found at {self.path} (run `new` first)")
        self.data = json.loads(f.read_text(encoding="utf8"))

    # ---------------------------------------------------------------- create / save
    @classmethod
    def create(cls, path: str | Path, meta: Meta, brief: str, facts: dict | None = None,
               references: list[str] | None = None, preset: str = "vtu_mini_project",
               detail: str = "normal", formats: list[str] | None = None) -> "Job":
        path = Path(path)
        if (path / "job.json").exists():
            raise AgentError(f"{path} already has a job. Use another folder or delete it.")
        try:
            load_preset(preset)
        except FileNotFoundError as e:
            raise AgentError(str(e))
        data = {"version": JOB_VERSION, "created": _dt.datetime.now().isoformat(timespec="seconds"),
                "preset": preset, "meta": meta.model_dump(), "brief": brief.strip(), "facts": facts or {},
                "references": references or [], "style_overrides": {}, "front_matter_text": {},
                "formats": formats or ["docx", "pdf"], "detail": detail, "plan": [], "images": []}
        write_json_atomic(path / "job.json", data)
        return cls(path)

    def save(self) -> None:
        write_json_atomic(self.path / "job.json", self.data)

    # ---------------------------------------------------------------- inputs
    @property
    def meta(self) -> Meta:
        return Meta.model_validate(self.data["meta"])

    def brief_for_prompt(self, max_words: int = 300) -> str:
        w = self.data["brief"].split()
        return " ".join(w[:max_words])

    def facts_text(self) -> str:
        """Compact 'known facts' line included in every prompt (<=120 words)."""
        f, parts = self.data.get("facts", {}), []
        for key, label in (("technologies", "Technologies"), ("features", "Key features"),
                           ("hardware", "Hardware/software"), ("results", "Results provided by the team")):
            v = f.get(key)
            if v:
                parts.append(f"{label}: " + (", ".join(v) if isinstance(v, list) else str(v)))
        return " | ".join(parts)[:900]

    # ---------------------------------------------------------------- plan
    def tasks(self) -> list[Task]:
        return [Task(**t) for t in self.data["plan"]]

    def _store_tasks(self, tasks: list[Task]) -> None:
        self.data["plan"] = [asdict(t) for t in tasks]
        self.save()

    def ensure_plan(self, llm=None, use_llm_outline: bool = False) -> list[Task]:
        """Create the plan once. It is frozen in job.json, so resuming never changes the structure."""
        if self.data["plan"]:
            return self.tasks()
        p = load_preset(self.data["preset"])
        mult = DETAIL.get(self.data.get("detail", "normal"), 1.0)
        tasks = [Task("abstract", "abstract", 0, "ABSTRACT", "ABSTRACT", int(170 * mult))]
        used: set[str] = {"abstract"}
        def uid(base: str) -> str:
            i, cand = 2, base
            while cand in used: cand = f"{base}-{i}"; i += 1
            used.add(cand); return cand
        outline, subtopics = p.get("outline") or {}, p.get("subtopics") or {}
        for ci, chapter in enumerate(p["standard_chapters"], 1):
            if use_llm_outline and llm is not None:
                heads = D.draft_outline(llm, self.brief_for_prompt(), chapter)
            else:                                         # the chosen template's own sections come first
                heads = outline.get(chapter) or D.DEFAULT_OUTLINE.get(chapter, [chapter])
            for h in heads:
                words = min(MAX_WORDS, int(WORDS.get(h.upper(), DEFAULT_WORDS) * mult))
                sid = uid(f"c{ci}-{slug(h)}")
                subs = subtopics.get(f"{chapter}|{h}") or []
                hint = ("Cover these sub-topics, in this order: " + "; ".join(subs) + ".") if subs else ""
                tasks.append(Task(sid, "section", ci, chapter, h, words, hint=hint))
                if "FLOWCHART" in h.upper():
                    tasks.append(Task(uid(sid + "-flow"), "flowchart", ci, chapter, h))
                tk = D.table_key(h)
                if tk:
                    tasks.append(Task(uid(sid + "-table"), "table", ci, chapter, h, key=tk))
        self._store_tasks(tasks)
        return tasks

    def find_task(self, query: str) -> tuple[Task | None, list[Task]]:
        """Resolve an id or a fuzzy heading ('objectives', 'test case') -> (task, candidates)."""
        tasks = self.tasks()
        for t in tasks:
            if t.id == query:
                return t, []
        q = norm(query)
        secs = [t for t in tasks if t.kind in ("section", "abstract")]
        exact = [t for t in secs if norm(t.heading) == q]
        if len(exact) == 1: return exact[0], []
        scored = []
        for t in secs:
            h = norm(t.heading)
            score = difflib.SequenceMatcher(None, q, h).ratio()
            if q and (q in h or h in q): score = max(score, 0.85)
            scored.append((score, t))
        scored.sort(key=lambda x: -x[0])
        good = [t for sc, t in scored if sc >= 0.6]
        if len(good) == 1 or (good and scored[0][0] - (scored[1][0] if len(scored) > 1 else 0) >= 0.15):
            return good[0], []
        return None, good[:4]

    # ---------------------------------------------------------------- drafts on disk
    def _dpath(self, t: Task | str) -> Path:
        return self.path / "drafts" / f"{t.id if isinstance(t, Task) else t}.json"

    def _epath(self, t: Task) -> Path:
        return self.path / "drafts" / f"{t.id}.error.json"

    def load_draft(self, t: Task) -> dict | None:
        p = self._dpath(t)
        if not p.exists(): return None
        try:
            d = json.loads(p.read_text(encoding="utf8"))
            return d if d.get("ok") else None
        except (json.JSONDecodeError, OSError):
            return None                                   # corrupt file = not done; it will simply be redone

    def is_done(self, t: Task) -> bool:
        return self.load_draft(t) is not None

    def last_error(self, t: Task) -> str | None:
        p = self._epath(t)
        if p.exists() and not self.is_done(t):
            try: return json.loads(p.read_text(encoding="utf8")).get("error")
            except Exception: return "unknown error"
        return None

    def save_draft(self, t: Task, result: dict, seconds: float, model: str) -> None:
        d = self._dpath(t)
        if d.exists():                                    # keep one previous version so a bad rewrite can be undone
            d.replace(d.with_suffix(".prev.json"))
        write_json_atomic(d, {"id": t.id, "ok": True, "result": result, "seconds": round(seconds, 1), "model": model,
                              "ts": _dt.datetime.now().isoformat(timespec="seconds")})
        e = self._epath(t)
        if e.exists(): e.unlink()

    def save_error(self, t: Task, err: Exception) -> None:
        write_json_atomic(self._epath(t), {"id": t.id, "error": f"{type(err).__name__}: {err}"[:500],
                                           "ts": _dt.datetime.now().isoformat(timespec="seconds")})

    def status(self) -> dict:
        tasks = self.tasks()
        done = [t for t in tasks if self.is_done(t)]
        failed = [t for t in tasks if self.last_error(t)]
        return {"total": len(tasks), "done": len(done), "failed": failed,
                "pending": [t for t in tasks if t not in done and t not in failed],
                "seconds": sum((self.load_draft(t) or {}).get("seconds", 0) for t in done)}

    # ---------------------------------------------------------------- doing the work
    def execute(self, t: Task, llm) -> dict:
        brief, facts = self.brief_for_prompt(), self.facts_text()
        if t.kind == "abstract":
            return {"paragraphs": [D.draft_abstract(llm, brief, facts)], "bullets": []}
        if t.kind == "section":
            covered = [x.heading for x in self.tasks()
                       if x.chapter_idx == t.chapter_idx and x.kind == "section" and x.id != t.id and self.is_done(x)]
            note = " ".join(x for x in (t.hint, t.note) if x)
            return D.draft_section(llm, brief, t.chapter, t.heading, t.words, facts, covered, note)
        if t.kind == "flowchart":
            d = D.draft_flowchart(llm, brief, t.heading, t.id, facts=facts)
            return {"steps": d.steps, "caption": d.caption}
        if t.kind == "table":
            if t.key == "custom":
                return {"rows": D.draft_table(llm, brief, t.heading, t.columns, t.n_rows or 5, facts,
                                              purpose=t.caption, note=t.note)}
            cfg = D.TABLE_TASKS[t.key]
            return {"rows": D.draft_table(llm, brief, t.heading, cfg["model_cols"], cfg["n_rows"], facts)}
        raise AgentError(f"unknown task kind {t.kind}")

    def run(self, llm, on_event: Callable[..., None] | None = None, only: set[str] | None = None) -> dict:
        """Do every slot that is not done yet. Returns {'done': n, 'failed': [Task], 'interrupted': bool}."""
        emit = on_event or (lambda *a, **k: None)
        tasks = [t for t in self.tasks() if only is None or t.id in only]
        todo = [t for t in tasks if not self.is_done(t)]
        model = getattr(llm, "model", "unknown")
        out = {"done": 0, "failed": [], "interrupted": False}
        times: list[float] = []
        base = len(tasks) - len(todo)
        for n, t in enumerate(todo, 1):
            eta = (sum(times) / len(times)) * (len(todo) - n + 1) if times else None
            emit("start", t, base + n, len(tasks), eta)
            t0 = time.time()
            try:
                result = self.execute(t, llm)
            except KeyboardInterrupt:
                out["interrupted"] = True
                emit("interrupted", t)
                break
            except Exception as e:
                self.save_error(t, e)
                out["failed"].append(t)
                emit("fail", t, str(e))
                if "Cannot reach Ollama" in str(e):       # server is down: failing every slot would be pointless
                    self.assemble_and_save()
                    raise
                continue
            sec = time.time() - t0
            self.save_draft(t, result, sec, model)
            times.append(sec); out["done"] += 1
            emit("done", t, sec)
            self.assemble_and_save()
        self.assemble_and_save()
        return out

    def redo(self, t: Task, llm, note: str | None = None, words: int | None = None, on_event=None) -> dict:
        """Regenerate one slot. `note` is remembered in the plan."""
        tasks = self.tasks()
        for x in tasks:
            if x.id == t.id:
                if note is not None: x.note = note
                if words: x.words = min(MAX_WORDS, words)
                t = x
        self._store_tasks(tasks)
        dp = self._dpath(t)
        prev = dp.with_suffix(".prev.json")
        if dp.exists(): dp.replace(prev)                 # run() treats "no draft" as not done
        try:
            out = self.run(llm, on_event, only={t.id})
        finally:                                          # a failed or interrupted redo must never lose the old text
            if not self.is_done(t) and prev.exists():
                prev.replace(dp)
                self.assemble_and_save()
        return out

    def undo(self, t: Task) -> bool:
        prev = self._dpath(t).with_suffix(".prev.json")
        if prev.exists():
            prev.replace(self._dpath(t)); self.assemble_and_save(); return True
        return False

    # ---------------------------------------------------------------- user images: screenshots + gallery
    IMAGE_KINDS = ("screenshot", "gallery")

    def images(self) -> list[dict]:
        return list(self.data.get("images", []))

    def _default_screenshot_target(self) -> Task | None:
        secs = [t for t in self.tasks() if t.kind == "section"]
        for pred in (lambda t: "RESULT" in t.heading.upper(),
                     lambda t: re.search(r"SCREENSHOT|SNAPSHOT|OUTPUT", t.heading.upper()),
                     lambda t: "RESULT" in t.chapter.upper(),
                     lambda t: "IMPLEMENTATION" in (t.heading + " " + t.chapter).upper()):
            hit = [t for t in secs if pred(t)]
            if hit:
                return hit[-1]                            # the last matching section: screenshots after the text
        return secs[-1] if secs else None

    def _target_for(self, img: dict) -> Task | None:
        tasks = {t.id: t for t in self.tasks()}
        if img.get("section_id") in tasks:
            return tasks[img["section_id"]]
        if img.get("section"):
            t, _ = self.find_task(img["section"])
            if t is not None and t.kind == "section":
                return t
        return self._default_screenshot_target()

    def add_images(self, paths: list[str | Path], kind: str = "screenshot", captions: list[str] | None = None,
                   section: str | None = None, group: str | None = None) -> list[dict]:
        """Copy images into the job (assets/) and remember where they go. No model call; re-export to see them.
        kind 'screenshot' -> numbered, captioned figures inside a chapter section (default: the results section);
        kind 'gallery'    -> photo grid in the PROJECT GALLERY section at the end, optionally under a group title."""
        from .images import import_image, caption_from_filename, slug as islug, ImageError
        if kind not in self.IMAGE_KINDS:
            raise AgentError(f"image kind must be one of {', '.join(self.IMAGE_KINDS)}")
        if not paths:
            raise AgentError("no image files given")
        if captions is not None and len(captions) not in (0, len(paths)):
            raise AgentError(f"{len(paths)} image(s) but {len(captions)} caption(s): give one caption per image or none")
        section_id = None
        if section and kind == "screenshot" and self.data["plan"]:
            t, cands = self.find_task(section)
            if t is None or t.kind != "section":
                raise AgentError(f"Which section should the screenshots go in? Did you mean: "
                                 f"{', '.join(x.heading for x in cands) or ', '.join(x.heading for x in self.tasks() if x.kind == 'section')}")
            section_id = t.id
        imgs = self.data.setdefault("images", [])
        used = {i["id"] for i in imgs}
        n = len(imgs) + 1
        added = []
        for k, src in enumerate(paths):
            while f"img{n}" in used: n += 1
            iid = f"img{n}"; used.add(iid)
            name = Path(src).name
            try:
                out = import_image(src, self.path / "assets", f"{iid}-{islug(Path(name).stem)}")
            except ImageError as e:
                for a in added:                                       # all or nothing
                    (self.path / a["file"]).unlink(missing_ok=True)
                raise AgentError(str(e))
            cap = (captions[k].strip() if captions else "") or caption_from_filename(name)
            entry = {"id": iid, "kind": kind, "file": out.relative_to(self.path).as_posix(), "caption": cap,
                     "original": name}
            if kind == "screenshot":
                entry.update(section=section or "", section_id=section_id or "")
            else:
                entry["group"] = (group or "").strip()
            added.append(entry)
        imgs.extend(added)
        self.save(); self.assemble_and_save()
        return added

    def update_image(self, image_id: str, caption: str | None = None, section: str | None = None,
                     group: str | None = None) -> dict:
        img = next((i for i in self.data.get("images", []) if i["id"] == image_id), None)
        if img is None:
            raise AgentError(f"no image '{image_id}' (see `images list`)")
        if caption is not None: img["caption"] = caption.strip()
        if group is not None and img["kind"] == "gallery": img["group"] = group.strip()
        if section is not None and img["kind"] == "screenshot":
            t, cands = self.find_task(section)
            if t is None or t.kind != "section":
                raise AgentError("Which section? " + ", ".join(x.heading for x in cands))
            img.update(section=section, section_id=t.id)
        self.save(); self.assemble_and_save()
        return img

    def remove_image(self, image_id: str) -> bool:
        imgs = self.data.get("images", [])
        img = next((i for i in imgs if i["id"] == image_id), None)
        if img is None:
            return False
        imgs.remove(img)
        f = (self.path / img["file"]).resolve()
        if f.is_relative_to((self.path / "assets").resolve()):
            f.unlink(missing_ok=True)
        self.save(); self.assemble_and_save()
        return True

    # ---------------------------------------------------------------- custom tables
    MAX_COLS = 8

    def _section_task(self, section: str) -> Task:
        self.ensure_plan()                                # tables need a heading to sit under
        t, cands = self.find_task(section or "")
        if t is None or t.kind != "section":
            names = ", ".join(x.heading for x in cands) or ", ".join(x.heading for x in self.tasks() if x.kind == "section")
            raise AgentError(f"Which section should the table go in? Choose from: {names}")
        return t

    @staticmethod
    def _clean_cols(header: list[str]) -> list[str]:
        cols = [str(c).strip() for c in header]
        if len(cols) < 2 or any(not c for c in cols):
            raise AgentError("a table needs at least 2 named columns")
        if len(cols) > Job.MAX_COLS:
            raise AgentError(f"at most {Job.MAX_COLS} columns fit on an A4 page")
        return cols

    def add_table_data(self, section: str, caption: str, header: list[str], rows: list[list[str]]) -> dict:
        """YOUR table, exactly as given (from a CSV or typed in). No model involved."""
        t = self._section_task(section)
        cols = self._clean_cols(header)
        clean = []
        for i, r in enumerate(rows, 1):
            r = ["" if c is None else str(c).strip() for c in r]
            while r and not r[-1] and len(r) > len(cols): r.pop()        # trailing empty CSV cells
            if not any(r): continue                                       # blank line
            if len(r) > len(cols):
                raise AgentError(f"row {i} has {len(r)} cells but the table has {len(cols)} columns")
            clean.append(r + [""] * (len(cols) - len(r)))
        if not clean:
            raise AgentError("the table has no rows")
        if not caption.strip():
            raise AgentError("give the table a caption, e.g. \"Hardware requirements\"")
        tabs = self.data.setdefault("tables", [])
        used = {x["id"] for x in tabs}; n = len(tabs) + 1
        while f"tab{n}" in used: n += 1
        entry = {"id": f"tab{n}", "section": t.heading, "section_id": t.id, "caption": caption.strip(),
                 "header": cols, "rows": clean}
        tabs.append(entry)
        self.save(); self.assemble_and_save()
        return entry

    def add_generated_table(self, section: str, caption: str, columns: list[str], n_rows: int = 5,
                            note: str = "") -> Task:
        """A table the MODEL fills (you choose columns + caption). Runs on the next `write`/`run`; flagged in review."""
        t = self._section_task(section)
        cols = self._clean_cols(columns)
        if not caption.strip():
            raise AgentError("give the table a caption, e.g. \"Hardware requirements\"")
        tasks = self.tasks()
        ids = {x.id for x in tasks}
        base = f"{t.id}-tbl-{slug(caption)[:20]}"; tid, i = base, 2
        while tid in ids: tid = f"{base}-{i}"; i += 1
        new = Task(tid, "table", t.chapter_idx, t.chapter, t.heading, key="custom", columns=cols,
                   caption=caption.strip(), n_rows=max(2, min(12, n_rows)), note=note)
        last = max(k for k, x in enumerate(tasks) if x.chapter_idx == t.chapter_idx and x.heading == t.heading)
        tasks.insert(last + 1, new)
        self._store_tasks(tasks)
        return new

    def tables(self) -> list[dict]:
        out = [{"id": x["id"], "source": "your data", "section": x["section"], "caption": x["caption"],
                "columns": x["header"], "rows": len(x["rows"])} for x in self.data.get("tables", [])]
        for t in self.tasks():
            if t.kind == "table":
                d = self.load_draft(t)
                out.append({"id": t.id, "source": "model" if t.key == "custom" else "model (test cases)",
                            "section": t.heading, "caption": t.caption or D.TABLE_TASKS.get(t.key, {}).get("caption", ""),
                            "columns": t.columns or D.TABLE_TASKS.get(t.key, {}).get("header", []),
                            "rows": len(d["result"]["rows"]) if d else "not generated yet"})
        return out

    def remove_table(self, table_id: str) -> bool:
        tabs = self.data.get("tables", [])
        hit = next((x for x in tabs if x["id"] == table_id), None)
        if hit:
            tabs.remove(hit)
        else:
            tasks = self.tasks()
            t = next((x for x in tasks if x.id == table_id and x.kind == "table"), None)
            if t is None:
                return False
            self._store_tasks([x for x in tasks if x.id != table_id])
            for p in (self._dpath(t), self._dpath(t).with_suffix(".prev.json"), self._epath(t)):
                if p.exists(): p.unlink()
        self.save(); self.assemble_and_save()
        return True

    def _screenshot_blocks(self, shots: list[dict]) -> list:
        """A one-line lead-in that references the figures, then the figures themselves."""
        from .spec import Figure, Border
        figs = [Figure(id=f"fig_{s['id']}", caption=s["caption"] or "Screenshot of the system", path=s["file"],
                       width_cm=14.0, border=Border(width_pt=0.5, color="808080")) for s in shots]
        refs = [f"{{{{ref:{f.id}}}}}" for f in figs]
        if len(figs) == 1:
            c = figs[0].caption
            lead = f"{refs[0]} shows the {c[:1].lower() + c[1:] if c[1:2].islower() else c}."
        elif len(figs) == 2:
            lead = f"Screenshots of the working system are shown in {refs[0]} and {refs[1]}."
        else:
            lead = f"Screenshots of the working system are shown in {refs[0]} to {refs[-1]}."
        return [Paragraph(text=lead), *figs]

    def _gallery_section(self) -> Section | None:
        from .spec import Gallery, GalleryItem
        photos = [i for i in self.data.get("images", []) if i["kind"] == "gallery"]
        if not photos:
            return None
        groups: dict[str, list[dict]] = {}
        for ph in photos:
            groups.setdefault(ph.get("group", ""), []).append(ph)
        blocks = [Gallery(title=g or None, columns=2, items=[GalleryItem(path=p["file"], caption=p["caption"]) for p in ps])
                  for g, ps in groups.items()]
        title = load_preset(self.data["preset"]).get("gallery_title") or "PROJECT GALLERY"
        return Section(id="gallery", kind="gallery", title=title, page_numbering="arabic", blocks=blocks)

    # ---------------------------------------------------------------- assemble the spec from drafts
    def _table_block(self, t: Task, rows: list[list[str]], n: int) -> TableBlock:
        if t.key == "custom":
            return TableBlock(id=f"tbl_{slug(t.id).replace('-', '_')}", caption=t.caption or t.heading.title(),
                              header=list(t.columns), rows=[list(r) for r in rows])
        cfg = D.TABLE_TASKS[t.key]
        full = []
        for i, r in enumerate(rows, 1):
            full.append([f"{cfg['id_prefix']}{i:02d}", *r] + (["—"] if cfg.get("blank_last") else []))
        return TableBlock(id=f"tbl_c{t.chapter_idx}_{n}", caption=cfg["caption"], header=cfg["header"], rows=full,
                          col_widths_pct=cfg.get("col_widths_pct"), col_align=cfg.get("col_align"))

    def assemble(self) -> ReportSpec:
        tasks = self.tasks()
        sections: list[Section] = []
        ab = next((t for t in tasks if t.kind == "abstract"), None)
        if ab:
            d = self.load_draft(ab)
            paras = d["result"]["paragraphs"] if d else ["[ABSTRACT NOT GENERATED YET]"]
            sections.append(Section(id="abstract", kind="abstract", title="ABSTRACT", page_numbering="roman",
                                    blocks=[Paragraph(text=x) for x in paras]))
        chapters: dict[int, list[Task]] = {}
        for t in tasks:
            if t.kind != "abstract": chapters.setdefault(t.chapter_idx, []).append(t)
        ntab = 0
        shots: dict[str, list[dict]] = {}
        for img in self.data.get("images", []):
            if img["kind"] == "screenshot":
                tgt = self._target_for(img)
                if tgt is not None:
                    shots.setdefault(tgt.id, []).append(img)
        user_tables: dict[str, list[dict]] = {}
        all_ids = {t.id for t in tasks}
        for ut in self.data.get("tables", []):
            tid = ut.get("section_id") if ut.get("section_id") in all_ids else None
            if tid is None:                                   # plan changed: find the heading again by name
                t2, _ = self.find_task(ut.get("section", ""))
                tid = t2.id if t2 is not None and t2.kind == "section" else None
            if tid: user_tables.setdefault(tid, []).append(ut)
        for ci in sorted(chapters):
            blocks: list = []
            pending: list = []                            # screenshots go after everything under their heading
            for t in chapters[ci]:
                d = self.load_draft(t)
                if t.kind == "section":
                    blocks += pending
                    pending = []
                    for ut in user_tables.get(t.id, []):              # your tables, then screenshots
                        ntab += 1
                        pending.append(TableBlock(id=f"tbl_{ut['id']}", caption=ut["caption"], header=ut["header"],
                                                  rows=ut["rows"]))
                    if t.id in shots: pending += self._screenshot_blocks(shots[t.id])
                    blocks.append(Heading(level=1, text=t.heading))
                    if not d:
                        blocks.append(Paragraph(text=f"[NOT GENERATED: {t.heading}]"))
                        continue
                    blocks += [Paragraph(text=x) for x in d["result"]["paragraphs"]]
                    if d["result"].get("bullets"):
                        blocks.append(ListBlock(items=d["result"]["bullets"]))
                elif t.kind == "flowchart" and d:
                    blocks.append(Diagram(id=f"fig_{slug(t.id).replace('-', '_')}",
                                          caption=d["result"].get("caption") or "System flowchart", steps=d["result"]["steps"]))
                elif t.kind == "table" and d:
                    ntab += 1
                    blocks.append(self._table_block(t, d["result"]["rows"], ntab))
            blocks += pending
            sections.append(Section(id=f"ch{ci}", kind="chapter", title=chapters[ci][0].chapter,
                                    page_numbering="arabic", restart_numbering=(ci == min(chapters)), blocks=blocks))
        gallery = self._gallery_section()
        if gallery:
            if self.data.get("references"):               # template order: references, (appendix), gallery
                heading = load_preset(self.data["preset"]).get("references", {}).get("heading", "REFERENCES")
                sections.append(Section(id="references", kind="references", title=heading, page_numbering="arabic"))
            sections.append(gallery)
        return ReportSpec(preset=self.data["preset"], meta=self.meta, sections=sections,
                          references=self.data.get("references", []),
                          style_overrides=self.data.get("style_overrides", {}),
                          front_matter_text=self.data.get("front_matter_text", {}),
                          output_formats=self.data.get("formats", ["docx", "pdf"]), auto_front_matter=True)

    def assemble_and_save(self) -> ReportSpec:
        spec = self.assemble()
        write_json_atomic(self.path / "spec.json", json.loads(spec.model_dump_json(exclude_none=True)))
        return spec

    # ---------------------------------------------------------------- export
    def export(self, formats: list[str] | None = None, diagrams: bool = True):
        from .export import export_all
        spec = self.assemble_and_save()
        return export_all(spec, self.path / "out", formats or self.data.get("formats"),
                          base_dir=self.path, diagrams=diagrams)
