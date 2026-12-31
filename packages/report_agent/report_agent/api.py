"""Stage 7 - the one import your app needs.

    from report_agent.api import generate_report

    result = generate_report(
        "jobs/apra",
        meta={...}, brief="APRA is ...", facts={"technologies": ["Python", "Ollama"]},
        on_progress=lambda e: print(e["n"], "/", e["total"], e["label"]),
    )
    print(result.files)      # {'docx': Path(...), 'pdf': Path(...)}
    print(result.errors)     # review problems you should look at

Calling it again with the same folder RESUMES (after a crash, Ctrl+C, closed laptop...). It never raises for a
single bad section; it reports it in `result`. It does raise AgentError / LLMError for things you must fix
(missing Ollama, missing meta, job folder already exists with different inputs).
"""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping
from .agent import Job, AgentError
from .llm import OllamaLLM, LLMError
from .review import review, render_review, refine as _refine
from .spec import Meta

__all__ = ["generate_report", "edit_report", "report_status", "set_references", "add_images", "remove_image",
           "list_images", "save_template", "list_templates", "ReportResult", "AgentError", "LLMError", "TemplateError"]

from .templates import save_template, list_templates, use_template, TemplateError   # noqa: E402  (re-exported)

Progress = Callable[[dict], None]

@dataclass
class ReportResult:
    job_dir: Path
    files: dict[str, Path] = field(default_factory=dict)
    done: int = 0
    total: int = 0
    failed: list[str] = field(default_factory=list)          # task ids that could not be generated
    issues: list[dict] = field(default_factory=list)         # {"level","where","msg"} from the review
    warnings: list[str] = field(default_factory=list)        # export warnings (diagram tool missing, ...)
    interrupted: bool = False

    @property
    def errors(self) -> list[dict]:
        return [i for i in self.issues if i["level"] == "error"]

    @property
    def complete(self) -> bool:
        return not self.interrupted and not self.failed and self.done >= self.total

    def to_dict(self) -> dict:
        return {"job_dir": str(self.job_dir), "files": {k: str(v) for k, v in self.files.items()},
                "done": self.done, "total": self.total, "failed": self.failed, "issues": self.issues,
                "warnings": self.warnings, "interrupted": self.interrupted, "complete": self.complete}

def _meta(m) -> Meta:
    return m if isinstance(m, Meta) else Meta.model_validate(m)

def _progress(cb: Progress | None):
    """Turn the agent's positional events into one plain dict, so callers never depend on internals."""
    if cb is None:
        return None
    def emit(event, t=None, *a):
        d: dict = {"event": event}
        if t is not None:
            d.update(task=t.id, label=t.label)
        if event == "start":
            d.update(n=a[0], total=a[1], eta=a[2])
        elif event == "done":
            d.update(seconds=a[0])
        elif event == "fail":
            d.update(error=a[0])
        cb(d)
    return emit

def _issues(job: Job) -> list[dict]:
    return [{"level": i.level, "where": i.where, "msg": i.msg} for i in review(job)]

def _llm(model: str | None, llm):
    if llm is not None:
        return llm
    m = OllamaLLM(model)
    m.check()                                                  # clear error now, not 20 failures later
    return m

def generate_report(job_dir: str | Path, meta: Meta | Mapping | None = None, brief: str | None = None,
                    facts: dict | None = None, references: list[str] | None = None, *,
                    model: str | None = None, detail: str = "normal", formats: list[str] | None = None,
                    outline_llm: bool = False, refine: bool = True, export: bool = True, diagrams: bool = True,
                    template: str | Path | None = None, images: list[dict] | None = None,
                    on_progress: Progress | None = None, llm=None) -> ReportResult:
    """Create (or resume) a report job, draft everything, review, auto-fix once, export.

    template: a saved template name, a built-in preset name, or a path to a .docx (saved automatically and reused
              next time). Its formatting AND chapter/section outline are used for the new report.
    images:   [{"path": "...", "kind": "screenshot"|"gallery", "caption": "...", "section": "results", "group": "EXPO"}]
    """
    p = Path(job_dir)
    if (p / "job.json").exists():
        if meta is not None or brief is not None or template is not None or images:
            raise AgentError(f"{p} already holds a report. Call generate_report('{p}') with no meta/brief/template/images "
                             f"to resume it (add pictures with add_images), or use a new folder.")
        job = Job(p)
    else:
        if meta is None or not brief:
            raise AgentError("meta and brief are required to start a new report")
        _check_image_specs(images or [])                    # before anything is written: a bad file = clean retry
        try:
            preset = use_template(template)
        except TemplateError as e:
            raise AgentError(str(e))
        job = Job.create(p, _meta(meta), brief, facts, references, preset=preset, detail=detail, formats=formats)
        if images:
            _add_image_specs(job, images)
    model_ = _llm(model, llm)
    job.ensure_plan(model_, outline_llm)
    cb = _progress(on_progress)
    out = job.run(model_, cb)
    st = job.status()
    res = ReportResult(job.path, done=st["done"], total=st["total"], failed=[t.id for t in st["failed"]],
                       interrupted=out["interrupted"])
    if res.interrupted:
        return res
    iss = review(job)
    if refine and any(i.task_id for i in iss if i.level != "info"):
        if _refine(job, model_, iss, cb):
            iss = review(job)
            st = job.status(); res.done, res.failed = st["done"], [t.id for t in st["failed"]]
    (job.path / "review.md").write_text(render_review(iss), encoding="utf8")
    res.issues = [{"level": i.level, "where": i.where, "msg": i.msg} for i in iss]
    if export:
        res.files, res.warnings = job.export(formats, diagrams)
    return res

def edit_report(job_dir: str | Path, instruction: str, *, model: str | None = None, llm=None,
                export: bool = True, formats: list[str] | None = None, diagrams: bool = True,
                on_progress: Progress | None = None) -> dict:
    """Plain-English edit ('expand the objectives', 'set body text to 11pt Arial').
    Returns {"ok", "message", "files", "warnings"}. ok=False + a question/explanation when it needs clarification."""
    from .edit import apply_edit
    job = Job(job_dir)
    job.ensure_plan()
    r = apply_edit(job, _llm(model, llm), instruction, _progress(on_progress))
    files, warnings = ({}, [])
    if r.changed and export:
        files, warnings = job.export(formats, diagrams)
    return {"ok": r.ok, "message": r.message, "files": {k: str(v) for k, v in files.items()}, "warnings": warnings}

def report_status(job_dir: str | Path) -> dict:
    job = Job(job_dir)
    s = job.status()
    return {"title": job.meta.title, "done": s["done"], "total": s["total"],
            "failed": [{"id": t.id, "error": job.last_error(t)} for t in s["failed"]],
            "pending": [t.id for t in s["pending"]], "model_seconds": round(s["seconds"]),
            "exported": sorted(p.name for p in (job.path / "out").glob("*") if p.is_file()) if (job.path / "out").exists() else []}

def _check_image_specs(images: list[dict]) -> None:
    from .images import check_image, ImageError
    for im in images:
        if not isinstance(im, Mapping) or not im.get("path"):
            raise AgentError("each image needs at least a 'path'")
        if im.get("kind", "screenshot") not in Job.IMAGE_KINDS:
            raise AgentError(f"image kind must be one of {', '.join(Job.IMAGE_KINDS)}")
        try:
            check_image(im["path"])
        except ImageError as e:
            raise AgentError(str(e))

def _add_image_specs(job: Job, images: list[dict]) -> list[dict]:
    """Group the image dicts by (kind, section, group) so each group is one all-or-nothing add."""
    added = []
    groups: dict[tuple, list[dict]] = {}
    for im in images:
        if not isinstance(im, Mapping) or not im.get("path"):
            raise AgentError("each image needs at least a 'path'")
        groups.setdefault((im.get("kind", "screenshot"), im.get("section") or None, im.get("group") or None), []).append(im)
    for (kind, section, group), ims in groups.items():
        added += job.add_images([i["path"] for i in ims], kind, [i.get("caption") or "" for i in ims], section, group)
    return added

def add_images(job_dir: str | Path, paths: list[str | Path], kind: str = "screenshot", captions: list[str] | None = None,
               section: str | None = None, group: str | None = None, *, export: bool = True,
               formats: list[str] | None = None, diagrams: bool = True) -> dict:
    """Add project screenshots (numbered figures in a chapter; default = the results section) or gallery photos
    (grid in PROJECT GALLERY). No model needed. Returns {"added": [...], "files": {...}, "warnings": [...]}."""
    job = Job(job_dir)
    added = job.add_images(paths, kind, captions, section, group)
    files, warnings = job.export(formats, diagrams) if export else ({}, [])
    return {"added": added, "files": {k: str(v) for k, v in files.items()}, "warnings": warnings}

def remove_image(job_dir: str | Path, image_id: str, *, export: bool = True, formats: list[str] | None = None,
                 diagrams: bool = True) -> dict:
    job = Job(job_dir)
    if not job.remove_image(image_id):
        raise AgentError(f"no image '{image_id}'")
    files, warnings = job.export(formats, diagrams) if export else ({}, [])
    return {"removed": image_id, "files": {k: str(v) for k, v in files.items()}, "warnings": warnings}

def list_images(job_dir: str | Path) -> list[dict]:
    job = Job(job_dir)
    out = []
    for im in job.images():
        d = dict(im)
        if im["kind"] == "screenshot":
            t = job._target_for(im) if job.data["plan"] else None
            d["placed_in"] = t.heading if t else "(decided when the report is planned)"
        out.append(d)
    return out

def set_references(job_dir: str | Path, references: list[str], replace: bool = False) -> int:
    """Store YOUR real references (IEEE strings). The model never writes these."""
    job = Job(job_dir)
    refs = [] if replace else list(job.data.get("references", []))
    for r in (x.strip() for x in references):
        if r and r not in refs:
            refs.append(r)
    job.data["references"] = refs
    job.save(); job.assemble_and_save()
    return len(refs)
