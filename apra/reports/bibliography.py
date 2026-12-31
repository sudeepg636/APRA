"""IEEE-style reference entries read from each paper's own first page (spec 5.5: never invented).

Title = the largest text on the top half of page 1; authors = the short name lines right under it
(before the first affiliation/e-mail line); venue and year = a journal/conference header line, when
there is one. Anything not found is left out, never guessed. The entry is marked "auto" so the
audit file can ask the author to check it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from apra.tools.retrieval.indexing import load_manifest

_AFFIL = re.compile(r"(dept|department|university|college|institute|school|faculty|laborator|@|abstract|"
                    r"india|usa|kingdom|arabia|china|e-?mail|www\.|http)", re.I)
_VENUE = re.compile(r"(journal|conference|proceedings|transactions|symposium|workshop|letters|review|ijet|ieee|acm)",
                    re.I)
_YEAR = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
# a student report / thesis cover: its biggest text is the university, not a title, so it gets no entry
_COVER = re.compile(r"(?i)partial fulfil+ment|\b(bachelor|master|doctor) of (engineering|technology|science|philosophy)|"
                    r"\b(major|mini) project\b|project phase|under the guidance of|dissertation submitted|"
                    r"thesis submitted|project report submitted")


def initials(name: str) -> str:
    """'Patrick Lewis' -> 'P. Lewis', 'Mathew J. Walter' -> 'M. J. Walter' (IEEE); one-word names unchanged."""
    parts = name.replace(".", ". ").split()
    if len(parts) < 2 or len(parts[-1].rstrip(".")) <= 2:   # 'Hemachithambaram B A': already initials last
        return name
    given = " ".join(p[0].upper() + "." if p[0].isalpha() else p for p in parts[:-1])
    return f"{given} {parts[-1]}"


@dataclass
class BibEntry:
    filename: str
    title: str = ""
    authors: List[str] = field(default_factory=list)
    venue: str = ""
    year: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    doi: str = ""
    source: str = "page 1"                 # Crossref / OpenAlex / discovery / page 1 (read off the PDF: check it)

    def ieee(self) -> str:
        """IEEE: A. B. Author, C. Author, and D. Author, "Title," Venue, vol. 1, no. 2, pp. 3-4, 2020,
        doi: ... (more than six authors: the first one et al.)."""
        title = self.title or Path(self.filename).stem.replace("_", " ")
        a = [initials(x) for x in self.authors]
        if len(a) > 6:
            who = f"{a[0]} et al., "
        elif len(a) > 2:
            who = ", ".join(a[:-1]) + ", and " + a[-1] + ", "
        else:
            who = " and ".join(a) + ", " if a else ""
        venue = re.sub(r"\s*\(CERN European Organization for Nuclear Research\)", "", self.venue)
        tail = ", ".join(x for x in (venue, f"vol. {self.volume}" if self.volume else "",
                                     f"no. {self.issue}" if self.issue else "",
                                     (f"pp. {self.pages}" if "–" in self.pages else f"p. {self.pages}") if self.pages else "",
                                     self.year) if x)
        doi = f", doi: {self.doi}" if self.doi and "arxiv" not in self.doi.lower() else ""
        return (f"{who}“{title},” {tail}{doi}." if tail else f"{who}“{title}.”" if not doi
                else f"{who}“{title},”{doi[1:]}.")


def _clean(t: str) -> str:
    t = re.sub(r"\s+", " ", t).strip().strip(",;")
    return t.title() if t.isupper() and len(t) > 4 else t


def _lines(page) -> list:
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            spans = [s for s in ln["spans"] if s["text"].strip()]
            if spans:
                out.append((round(max(s["size"] for s in spans), 1), ln["bbox"][1],
                            " ".join(s["text"] for s in spans).strip()))
    return sorted(out, key=lambda x: x[1])


_STAMP = re.compile(r"^\s*arXiv:\s*\d{4}\.\d{4,5}", re.I)   # the rotated arXiv margin stamp is the largest text


def _from_catalog(filename: str) -> Optional[BibEntry]:
    """Bibliographic data recorded when APRA discovered and downloaded the paper (OpenAlex / arXiv / S2)."""
    try:
        from apra.tools.acquisition.library import load_catalog
        rec = next((r for r in load_catalog() if r.get("filename") == filename and r.get("title")), None)
    except Exception:
        return None
    if not rec:
        return None
    return BibEntry(filename=filename, title=_clean(str(rec["title"])), authors=[str(a) for a in rec.get("authors") or []],
                    venue=str(rec.get("venue") or ""), year=str(rec.get("year") or ""),
                    doi=str(rec.get("doi") or "").replace("https://doi.org/", ""), source="discovery")


def _checked(e: BibEntry, text: str) -> BibEntry:
    """The page-1 entry replaced by a Crossref / OpenAlex record whose title matches (S6), when one exists."""
    import os
    if os.getenv("APRA_REF_LOOKUP", "1") != "1":
        return e
    from apra.reports.ref_metadata import lookup
    rec = lookup(e.filename, e.title, text)
    if not rec:
        return e
    return BibEntry(filename=e.filename, title=_clean(rec["title"]), authors=rec["authors"], venue=rec["venue"],
                    year=rec["year"], volume=str(rec["volume"]), issue=str(rec["issue"]), pages=rec["pages"],
                    doi=rec["doi"], source=rec["source"])


def read_entry(filename: str, path: Optional[str] = None) -> BibEntry:
    known = _from_catalog(filename)
    if known:
        checked = _checked(known, f"doi {known.doi}" if known.doi else "")
        return checked if checked.source != known.source else known
    e = BibEntry(filename=filename)
    if path is None:
        path = (load_manifest(filename) or {}).get("source_path")
    if not path or not Path(path).exists():
        return _checked(e, "")
    try:
        import pymupdf as fitz
    except ImportError:                     # older PyMuPDF
        import fitz  # type: ignore
    try:
        doc = fitz.open(path)
        page = doc[0]
        text = " ".join(doc[i].get_text() for i in range(min(2, len(doc))))
        if _COVER.search(page.get_text()):
            return BibEntry(filename=filename, source="report")      # file name stands in; no online lookup
        half = page.rect.height / 2
        lines = [x for x in _lines(page) if x[1] < half and not _STAMP.match(x[2])]
    except Exception:
        return _checked(e, "")
    if not lines:
        return _checked(e, text)
    top = max(x[0] for x in lines)
    idx = [i for i, x in enumerate(lines) if x[0] >= top - 0.5]
    title_lines = []
    for i in range(idx[0], len(lines)):                 # the title may wrap over adjacent lines
        if lines[i][0] >= top - 0.5:
            title_lines.append(lines[i][2])
        else:
            break
    e.title = _clean(" ".join(title_lines))
    end = idx[0] + len(title_lines)
    for size, _, t in lines[end:end + 8]:                # authors: short name lines under the title
        if _AFFIL.search(t) or len(t) > 60:
            break
        for name in re.split(r",\s*|\s+and\s+|;", t):
            name = re.sub(r"[\d\*†‡]+$", "", _clean(name)).strip()
            if 1 <= len(name.split()) <= 5 and re.fullmatch(r"[A-Za-z.\-' ]+", name):
                e.authors.append(name)
    for _, _, t in lines[:idx[0]]:                       # header lines above the title
        if not e.venue and _VENUE.search(t) and not t.lower().startswith("http"):
            e.venue = re.sub(r"\s*[–-]\s*[A-Z]{3,}$", "", _clean(t))
        m = _YEAR.search(t)
        if m and not e.year:
            e.year = m.group(1)
    return _checked(e, text)


def references(papers: List[str]) -> List[BibEntry]:
    return [read_entry(fn) for fn in papers]
