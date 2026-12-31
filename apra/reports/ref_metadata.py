"""Stage S6: checked reference metadata (authors, year, venue, volume, pages, DOI) for papers APRA did not
download itself, so references are not just a title read off page 1.

Order: a DOI printed in the paper -> Crossref; an arXiv id (file name or text) -> OpenAlex; otherwise a title
search on Crossref and OpenAlex. A record is used only when its title matches the paper's own title (page 1);
anything else is ignored, never guessed. Results, and misses, are cached in
research_library/reference_metadata.json: each paper is looked up once; reports work offline afterwards.
Sends only the paper's title / DOI / arXiv id (generic User-Agent, no user data).
"""
from __future__ import annotations

import difflib
import json
import re
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from apra import config

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>,;]+[^\s\"<>,;.)\]])", re.I)
ARXIV_RE = re.compile(r"(?:arxiv[:\s]*|^)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
MATCH = 0.9                 # title similarity needed to accept a record
RETRY_MISS_DAYS = 30


def cache_path() -> Path:
    return config.LIBRARY_DIR / "reference_metadata.json"


def _load() -> dict:
    try:
        return json.loads(cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(cache: dict) -> None:
    cache_path().parent.mkdir(parents=True, exist_ok=True)
    cache_path().write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")


def _norm(t: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (t or "").lower()))


def same_title(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    # page 1 may add or drop a subtitle: compare the shorter with the start of the longer
    short, long_ = sorted((a, b), key=len)
    return difflib.SequenceMatcher(None, short, long_[:len(short) + 3]).ratio() >= MATCH and len(short) >= 0.5 * len(long_)


def _crossref(it: dict) -> dict:
    issued = ((it.get("issued") or {}).get("date-parts") or [[None]])[0]
    return {"title": " ".join(it.get("title") or []).strip(),
            "authors": [" ".join(x for x in (a.get("given"), a.get("family")) if x) for a in it.get("author") or []
                        if a.get("family")],
            "year": str(issued[0]) if issued and issued[0] else "",
            "venue": " ".join(it.get("container-title") or []).strip(), "volume": it.get("volume") or "",
            "issue": it.get("issue") or "", "pages": (it.get("page") or "").replace("-", "–"),
            "doi": it.get("DOI") or "", "source": "Crossref"}


def _openalex(w: dict) -> dict:
    b = w.get("biblio") or {}
    pages = "–".join(p for p in (b.get("first_page"), b.get("last_page")) if p)
    doi = (w.get("doi") or "").replace("https://doi.org/", "")
    venue = ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
    m = re.search(r"10\.48550/arxiv\.(\S+)", doi, re.I)
    if m:
        venue = f"arXiv:{m.group(1)}"
    return {"title": w.get("display_name") or w.get("title") or "",
            "authors": [(a.get("author") or {}).get("display_name", "") for a in w.get("authorships") or []],
            "year": str(w.get("publication_year") or ""), "venue": venue, "volume": b.get("volume") or "",
            "issue": b.get("issue") or "", "pages": pages, "doi": doi, "source": "OpenAlex"}


def _fetch(url: str, params: Optional[dict] = None) -> dict:
    from apra.tools.discovery.http import fetch_json
    return fetch_json(url, params, timeout=12, retries=1)


def find(title: str, text: str = "", filename: str = "", fetch: Callable = _fetch) -> Optional[dict]:
    """The checked record for a paper, or None. title: as read from page 1; text: its first pages."""
    tries = []
    doi = DOI_RE.search(text or "")
    if doi:
        d = doi.group(1).rstrip(".")
        tries.append(lambda: [_crossref(fetch("https://api.crossref.org/works/" + urllib.parse.quote(d))["message"])])
    arx = ARXIV_RE.search(Path(filename).stem) or ARXIV_RE.search(text or "")
    if arx:
        a = arx.group(1)
        tries.append(lambda: [_openalex(fetch(f"https://api.openalex.org/works/doi:10.48550/arxiv.{a}"))])
    if title:
        tries.append(lambda: [_crossref(i) for i in (fetch("https://api.crossref.org/works", {
            "query.bibliographic": title, "rows": 3,
            "select": "DOI,title,author,issued,container-title,volume,issue,page"})["message"].get("items") or [])])
        tries.append(lambda: [_openalex(w) for w in fetch("https://api.openalex.org/works", {
            "search": title, "per-page": 3}).get("results") or []])
    for attempt in tries:
        try:
            for rec in attempt():
                # a DOI / arXiv id printed in the paper identifies it; a title search must match the title
                if rec.get("title") and rec.get("authors") and (not title or same_title(title, rec["title"])):
                    return rec
        except Exception:                      # noqa: BLE001 - offline / not found: the next way, then page 1
            continue
    return None


def lookup(filename: str, title: str, text: str = "", fetch: Callable = _fetch) -> Optional[dict]:
    """Cached find(): a hit is kept; a miss is retried after RETRY_MISS_DAYS."""
    cache = _load()
    got = cache.get(filename)
    if got and (got.get("title") or datetime.now() - datetime.fromisoformat(got["checked"])
                < timedelta(days=RETRY_MISS_DAYS)):
        return got if got.get("title") else None
    rec = find(title, text, filename, fetch)
    cache[filename] = dict(rec or {}, checked=datetime.now().isoformat(timespec="seconds"))
    try:
        _save(cache)
    except OSError:
        pass
    return rec
