"""What the Papers and Reports pages show: read from the library and outputs folders, nothing stored twice."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from apra import config

MAX_UPLOAD = 200 * 1024 * 1024            # one PDF
CHECKS = {"qa.md": "Quality check", "evidence_trace.md": "Evidence trace", "similarity_check.md": "Similarity check",
          "analysis.md": "Analysis"}
_entries: dict = {}                       # (filename, size) -> bibliography fields; page 1 is read once per run


def _json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _when(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")


def _entry(pdf: Path) -> dict:
    key = (pdf.name, pdf.stat().st_size)
    if key not in _entries:
        try:
            from apra.reports.bibliography import read_entry
            e = read_entry(pdf.name, str(pdf))
            _entries[key] = {"title": e.title, "authors": list(e.authors), "year": e.year, "venue": e.venue}
        except Exception:                 # noqa: BLE001 - an unreadable first page still lists the file
            _entries[key] = {"title": "", "authors": [], "year": "", "venue": ""}
    return _entries[key]


def papers() -> List[dict]:
    """Every PDF in the papers folder, with its index status from the manifest."""
    out = []
    for pdf in sorted(config.PAPERS_DIR.glob("*.pdf"), key=lambda p: p.name.lower()):
        m = _json(config.LIBRARY_DIR / "manifests" / f"{pdf.name}.manifest.json")
        indexed = m.get("status") == "indexed" and m.get("file_size") == pdf.stat().st_size
        out.append({"file": pdf.name, **_entry(pdf), "pages": m.get("page_count"), "chunks": m.get("chunks"),
                    "status": "indexed" if indexed else ("failed" if m.get("status") == "failed" else "new"),
                    "added": _when(pdf), "path": str(pdf)})
    return out


def save_upload(name: str, data: bytes) -> str:
    """A PDF from the browser into the papers folder; returns the name it was saved under."""
    name = Path(name.replace("\\", "/")).name                    # never a path the browser chose
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .")
    if not name.lower().endswith(".pdf") or not data.startswith(b"%PDF"):
        raise ValueError(f"{name or 'That file'} is not a PDF.")
    if len(data) > MAX_UPLOAD:
        raise ValueError(f"{name} is larger than {MAX_UPLOAD // 1024 // 1024} MB.")
    config.PAPERS_DIR.mkdir(parents=True, exist_ok=True)
    dest = config.PAPERS_DIR / name
    stem, n = dest.stem, 2
    while dest.exists() and dest.read_bytes() != data:            # same name, different paper: keep both
        dest = config.PAPERS_DIR / f"{stem}_{n}.pdf"
        n += 1
    dest.write_bytes(data)
    return dest.name


def _title(stem: str) -> str:
    t = stem.replace("_", " ").strip()
    return t[:1].upper() + t[1:] if t.isupper() or t.islower() else t


def reports() -> List[dict]:
    """Newest first: each report folder (the document and its checks) and each note or analysis file."""
    out = []
    root = config.REPORTS_DIR
    for d in (p for p in root.glob("*") if p.is_dir()) if root.exists() else ():
        docs = sorted(d.glob("*.docx")) or sorted(f for f in d.glob("*.md") if f.name not in CHECKS)
        if not docs:
            continue
        main, info = docs[0], _json(d / "report_info.json")
        files = {ext: str(main.with_suffix("." + ext)) for ext in ("docx", "pdf", "md")
                 if main.with_suffix("." + ext).exists()}
        out.append({"id": d.name, "editable": (d / "report_spec.json").exists(),
                    "title": info.get("title") or _title(main.stem), "type": info.get("document_type") or "Report",
                    "when": _when(main), "files": files, "folder": str(d),
                    "slides": [{"name": "Slides" + (f" ({m.group(1)})" if (m := re.search(r"_slides_(\w+)$", p.stem))
                                                    else ""), "path": str(p)} for p in sorted(d.glob("*_slides*.pptx"))],
                    "checks": [{"name": label, "path": str(d / f)} for f, label in CHECKS.items() if (d / f).exists()]})
    for folder, kind in ((root, "Analysis"), (config.OUTPUT_DIR / "notes", "Note")):
        for f in (folder.glob("*.md") if folder.exists() else ()):
            out.append({"title": _title(re.sub(r"_?\d{8}_\d{6}$|_?\d{4}-\d{2}-\d{2}_\d{4}$", "", f.stem)),
                        "type": kind, "when": _when(f), "files": {"md": str(f)}, "folder": str(folder), "checks": []})
    return sorted(out, key=lambda r: r["when"], reverse=True)


def readable(path: str, roots: Optional[List[Path]] = None, folders: bool = False) -> Optional[Path]:
    """A file the UI may send or show: only inside the outputs, papers or run-log folders (folders too, if asked)."""
    roots = roots or [config.OUTPUT_DIR, config.PAPERS_DIR, config.DATA_DIR / "runs"]
    try:
        p = Path(path)
        p = (p if p.is_absolute() else config.PAPERS_DIR / p).resolve()     # a bare name is a paper
    except (OSError, ValueError):
        return None
    for r in roots:
        try:
            p.relative_to(r.resolve())
            return p if p.is_file() or (folders and p.is_dir()) else None
        except ValueError:
            continue
    return None


# ---------- memory (the same store the chat uses; the user's own id) ----------
def memories() -> List[dict]:
    from apra.memory.store import store
    return [{"id": m.id, "kind": m.kind, "text": m.text, "project": m.project, "status": m.status,
             "source": m.cite(), "updated": m.updated_at, "edited": len(m.history)}
            for m in store().items(config.USER_ID)]


def remember(text: str) -> dict:
    from apra.tools.memory import user_memory
    if not text.strip():
        raise ValueError("Type what APRA should remember.")
    return user_memory.remember(config.USER_ID, text.strip())


def edit_memory(item_id: int, text: str) -> None:
    from apra.memory.store import store
    if not text.strip():
        raise ValueError("A memory cannot be empty. Delete it instead.")
    if store().correct(config.USER_ID, item_id, text.strip()) is None:
        raise ValueError("That memory no longer exists.")


def delete_memory(item_id: int) -> None:
    from apra.memory.store import store
    if not store().delete(config.USER_ID, item_id):
        raise ValueError("That memory no longer exists.")
