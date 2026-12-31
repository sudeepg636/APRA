"""The persistent research library catalogue (spec 33.5).

research_library/catalog.json                     one record per work: bibliographic data, provenance,
                                                  full-text status, file + SHA-256 when downloaded
research_library/downloaded_papers_manifest.json  one entry per downloaded file (spec 32 layout)

Papers are stored once and reused: a work is recognised as already held by DOI, arXiv id, file
checksum, an arXiv id in an existing filename (2005.11401.pdf) or its title on the PDF's first page.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Dict, List, Optional

from apra import config
from apra.schemas.common import utc_now
from apra.schemas.documents import DiscoveredWork, normalize_title

_LOCK = threading.Lock()


def catalog_path() -> Path:
    return config.LIBRARY_DIR / "catalog.json"


def manifest_path() -> Path:
    return config.LIBRARY_DIR / "downloaded_papers_manifest.json"


def _read(p: Path) -> list:
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def _write(p: Path, data: list) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def load_catalog() -> List[dict]:
    return _read(catalog_path())


def record_for(work: DiscoveredWork, status: str, **file_info) -> dict:
    return {"key": work.key, "title": work.title, "authors": work.authors, "year": work.publication_year,
            "venue": work.venue, "doi": work.doi, "arxiv_id": work.arxiv_id, "abstract": work.abstract,
            "landing_url": work.landing_url, "providers": work.providers, "provider_ids": work.provider_ids,
            "pdf_locations": [loc.model_dump() for loc in work.pdf_locations], "queries": work.queries,
            "status": status, "updated_at": utc_now(), **file_info}


def save_record(rec: dict, topic: str = "") -> dict:
    """Insert or update by key; never drops a filename or checksum already recorded."""
    with _LOCK:
        cat = load_catalog()
        old = next((r for r in cat if r.get("key") == rec["key"]), None)
        if old:
            keep = {k: old[k] for k in ("filename", "sha256", "bytes", "source_url", "license", "downloaded_at")
                    if old.get(k) and not rec.get(k)}
            if old.get("status") == "downloaded" and rec.get("status") != "downloaded":
                keep["status"] = "downloaded"
            topics = list(dict.fromkeys((old.get("topics") or []) + ([topic] if topic else [])))
            old.update({**rec, **keep, "topics": topics})
            rec = old
        else:
            rec = {**rec, "topics": [topic] if topic else [], "added_at": utc_now()}
            cat.append(rec)
        _write(catalog_path(), cat)
    return rec


def add_manifest_entry(entry: dict) -> None:
    with _LOCK:
        m = _read(manifest_path())
        m.append(entry)
        _write(manifest_path(), m)


# ------------------------------------------------------------------ already held?
_page1_cache: Dict[str, str] = {}


def _page1(pdf: Path) -> str:
    key = f"{pdf}:{pdf.stat().st_mtime_ns}"
    if key not in _page1_cache:
        try:
            import pymupdf
            with pymupdf.open(pdf) as doc:
                text = doc[0].get_text() if doc.page_count else ""
        except Exception:                          # noqa: BLE001
            text = ""
        _page1_cache[key] = normalize_title(text[:3000])
    return _page1_cache[key]


def held_file(work: DiscoveredWork, papers_dir: Optional[Path] = None) -> Optional[str]:
    """The filename in the papers folder that already is this work, if any."""
    papers_dir = papers_dir or config.PAPERS_DIR
    for r in load_catalog():
        if r.get("status") == "downloaded" and r.get("filename") and (papers_dir / r["filename"]).exists():
            if r.get("key") == work.key or (work.doi and r.get("doi") == work.doi) or \
                    (work.arxiv_id and r.get("arxiv_id") == work.arxiv_id):
                return r["filename"]
    if not papers_dir.exists():
        return None
    pdfs = sorted(papers_dir.glob("*.pdf"))
    if work.arxiv_id:
        for p in pdfs:
            if re.match(rf"{re.escape(work.arxiv_id)}(v\d+)?\b", p.stem):
                return p.name
    title = normalize_title(work.title)
    if len(title) >= 20:
        for p in pdfs:
            if title in _page1(p):
                return p.name
    return None


def mark_held(works: List[DiscoveredWork]) -> List[DiscoveredWork]:
    return [w.model_copy(update={"in_library": held_file(w)}) for w in works]


def collection_dir(topic: str) -> Path:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", topic).strip("_")[:100] or "topic"
    return config.LIBRARY_DIR / "collections" / slug


def link_into(filenames: List[str], folder: Path, papers_dir: Optional[Path] = None) -> List[str]:
    """Put the topic's papers in their own folder. Hard links on the same drive (one file on disk, two
    names: the papers folder stays the single indexed copy); a copy when linking is not possible."""
    import os
    import shutil
    papers_dir = papers_dir or config.PAPERS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    done = []
    for fn in dict.fromkeys(filenames):
        src, dest = papers_dir / fn, folder / fn
        if not src.exists():
            continue
        if not dest.exists():
            try:
                os.link(src, dest)
            except OSError:
                shutil.copy2(src, dest)
        done.append(fn)
    return done
