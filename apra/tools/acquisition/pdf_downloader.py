"""Compliant PDF download (spec 33.4).

Only open-access locations a provider reported (arXiv, OpenAlex best open-access location, Semantic
Scholar openAccessPdf) are tried; nothing behind a login or paywall. A response must be a real PDF
(starts with %PDF-, opens, has pages) under the size limit. Files are never overwritten: the same
bytes are reused, different bytes get a new name. Every download is recorded with its source URL,
licence, retrieval time and SHA-256.
"""
from __future__ import annotations

import hashlib
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, List, Optional

from pydantic import Field

from apra import config
from apra.schemas.common import Contract, utc_now
from apra.schemas.documents import DiscoveredWork, PdfLocation
from apra.tools.acquisition import library
from apra.tools.discovery.http import USER_AGENT

MAX_BYTES = 60 * 1024 * 1024
TIMEOUT_S = 60
PERMITTED_PROVIDERS = ("arxiv", "openalex", "semantic_scholar")


class DownloadResult(Contract):
    key: str
    title: str
    status: str            # downloaded | already_in_library | metadata_only | failed
    filename: Optional[str] = None
    source_url: Optional[str] = None
    sha256: Optional[str] = None
    bytes: Optional[int] = None
    license: Optional[str] = None
    attempts: list = Field(default_factory=list)  # [url, outcome] for each location tried


def permitted(loc: PdfLocation) -> Optional[str]:
    """None when the location may be fetched, else why not."""
    if loc.provider not in PERMITTED_PROVIDERS:
        return f"{loc.provider} is not an open-access source"
    if not loc.url.lower().startswith("https://") and not loc.url.lower().startswith("http://arxiv.org/"):
        return "not an https link"
    return None


def safe_name(work: DiscoveredWork) -> str:
    if work.arxiv_id:
        return f"{work.arxiv_id}.pdf"
    first = re.sub(r"[^A-Za-z]", "", (work.authors[0].split()[-1] if work.authors and work.authors[0].split()
                                      else "")) or "paper"
    words = re.findall(r"[A-Za-z0-9]+", work.title)[:6]
    return f"{first}{work.publication_year or ''}_{'_'.join(words)}"[:80] + ".pdf"


def _get(url: str, max_bytes: int):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/pdf,*/*;q=0.5"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        size = int(r.headers.get("Content-Length") or 0)
        if size > max_bytes:
            raise ValueError(f"file is {size // 1048576} MB, over the {max_bytes // 1048576} MB limit")
        data = r.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError(f"file is over the {max_bytes // 1048576} MB limit")
        return data, (r.headers.get("Content-Type") or "").lower()


def validate_pdf(data: bytes) -> Optional[str]:
    """None when the bytes are a usable PDF, else the problem."""
    if not data.lstrip()[:5] == b"%PDF-":
        head = data[:400].lower()
        if b"<html" in head or b"<!doctype" in head:
            return "the link opened a web page, not a PDF (the publisher may need a browser or login)"
        return "not a PDF file"
    try:
        import pymupdf
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.page_count < 1:
                return "the PDF has no pages"
    except Exception as e:                         # noqa: BLE001
        return f"the PDF does not open ({str(e)[:60]})"
    return None


# the PDF link publishers put in an article page for indexers (Google Scholar's citation_* tags)
_PDF_META = [re.compile(r"""<meta[^>]+name=["']citation_pdf_url["'][^>]*content=["']([^"']+)""", re.I),
             re.compile(r"""<meta[^>]+content=["']([^"']+)["'][^>]*name=["']citation_pdf_url["']""", re.I),
             re.compile(r"""<link[^>]+type=["']application/pdf["'][^>]*href=["']([^"']+)""", re.I)]


def pdf_link_in_page(html: bytes, base_url: str) -> Optional[str]:
    """A DOI link that opened the article's web page: the page's own PDF link, if it has one."""
    import urllib.parse
    text = html[:400_000].decode("utf-8", "ignore")
    for rx in _PDF_META:
        m = rx.search(text)
        if m:
            return urllib.parse.urljoin(base_url, m.group(1).replace("&amp;", "&"))
    return None


def _same_title(a: str, b: str) -> bool:
    n = lambda t: re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()
    return bool(n(a)) and n(a) == n(b)


def other_copies(work: DiscoveredWork) -> List[PdfLocation]:
    """When the reported links fail: every free location OpenAlex knows for the DOI (repositories, PubMed
    Central, preprints - not only its 'best' one), then an arXiv preprint with the same title."""
    import os
    if os.getenv("APRA_REF_LOOKUP") == "0":           # offline (tests): no OpenAlex / arXiv calls
        return []
    from apra.tools.discovery.http import fetch, fetch_json
    from apra.tools.discovery.providers import ARXIV_URL, OPENALEX_URL, parse_arxiv
    out: List[PdfLocation] = []
    if work.doi:
        try:
            d = fetch_json(f"{OPENALEX_URL}/doi:{work.doi}", {"select": "locations"}, retries=1)
            out += [PdfLocation(provider="openalex", url=l["pdf_url"], license=l.get("license"),
                                version=l.get("version"))
                    for l in d.get("locations") or [] if l.get("is_oa") and str(l.get("pdf_url") or "").startswith("http")]
        except Exception:                          # noqa: BLE001 - one source down: try the next
            pass
    if work.title and not work.arxiv_id:
        try:
            title = re.sub(r"[\"\\]", " ", work.title)
            xml = fetch(ARXIV_URL, {"search_query": f'ti:"{title}"', "max_results": 3}, retries=1).decode("utf-8")
            out += [PdfLocation(provider="arxiv", url=c.pdf_url, version="preprint")
                    for c in parse_arxiv(xml, title) if c.pdf_url and _same_title(c.title, work.title)]
        except Exception:                          # noqa: BLE001
            pass
    return out


def _store(data: bytes, name: str, papers_dir: Path) -> tuple:
    """(filename, reused?) - identical bytes reuse the file; different bytes never overwrite."""
    sha = hashlib.sha256(data).hexdigest()
    papers_dir.mkdir(parents=True, exist_ok=True)
    for p in papers_dir.glob("*.pdf"):
        if p.stat().st_size == len(data) and hashlib.sha256(p.read_bytes()).hexdigest() == sha:
            return p.name, True, sha
    dest = papers_dir / name
    n = 2
    while dest.exists():
        dest = papers_dir / f"{Path(name).stem}_v{n}.pdf"
        n += 1
    dest.write_bytes(data)
    return dest.name, False, sha


def acquire(work: DiscoveredWork, topic: str = "", papers_dir: Optional[Path] = None, fetch=None,
            max_bytes: int = MAX_BYTES, lookup: Optional[Callable[[DiscoveredWork], List[PdfLocation]]] = None
            ) -> DownloadResult:
    """The reported open-access links first (following an article page to its PDF link); when none works,
    other free copies (lookup, default other_copies)."""
    papers_dir = papers_dir or config.PAPERS_DIR
    fetch = fetch or _get
    held = work.in_library or library.held_file(work, papers_dir)
    if held:
        library.save_record(library.record_for(work, "downloaded", filename=held), topic)
        return DownloadResult(key=work.key, title=work.title, status="already_in_library", filename=held)
    attempts = []

    def get(url: str):
        """(pdf bytes, the url they came from) or None; every try is recorded in attempts."""
        try:
            data, _ = fetch(url, max_bytes)
        except urllib.error.HTTPError as e:
            attempts.append([url, f"HTTP {e.code}"])
            return None
        except Exception as e:                     # noqa: BLE001
            attempts.append([url, str(e)[:100]])
            return None
        problem = validate_pdf(data)
        if problem and "web page" in problem:      # an article page: its own PDF link
            link = pdf_link_in_page(data, url)
            if link and link != url and all(link != a[0] for a in attempts):
                attempts.append([url, "article page; following its PDF link"])
                return get(link)
        if problem:
            attempts.append([url, problem])
            return None
        return data, url

    locs, tried = list(work.pdf_locations), set()
    searched = False
    while True:
        loc = next((l for l in locs if l.url not in tried), None)
        if loc is None:
            if searched:
                break
            searched = True                        # the reported links failed: look for another copy
            locs += (lookup or other_copies)(work)
            continue
        tried.add(loc.url)
        why = permitted(loc)
        if why:
            attempts.append([loc.url, f"skipped: {why}"])
            continue
        got = get(loc.url)
        if got is None:
            continue
        data, url = got
        loc = loc.model_copy(update={"url": url})          # the PDF itself, also when found via its article page
        filename, reused, sha = _store(data, safe_name(work), papers_dir)
        info = {"filename": filename, "sha256": sha, "bytes": len(data), "source_url": loc.url,
                "license": loc.license, "version": loc.version, "downloaded_at": utc_now()}
        library.save_record(library.record_for(work, "downloaded", **info), topic)
        if not reused:
            library.add_manifest_entry({"key": work.key, "title": work.title, "doi": work.doi,
                                        "arxiv_id": work.arxiv_id, **info, "status": "downloaded"})
        attempts.append([loc.url, "ok"])
        return DownloadResult(key=work.key, title=work.title, status="already_in_library" if reused else
                              "downloaded", filename=filename, source_url=loc.url, sha256=sha, bytes=len(data),
                              license=loc.license, attempts=attempts)
    status = "failed" if attempts else "metadata_only"     # nothing tried: no free copy anywhere
    library.save_record(library.record_for(work, "abstract_only" if work.abstract else "metadata_only")
                        if status == "metadata_only" else
                        library.record_for(work, "full_text_unavailable", last_attempts=attempts), topic)
    return DownloadResult(key=work.key, title=work.title, status=status, attempts=attempts)
