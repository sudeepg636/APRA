"""PDF text extraction with page numbers and section paths (PyMuPDF)."""
from __future__ import annotations

from pathlib import Path
import re
from typing import List, Optional, Tuple
import unicodedata

import pymupdf

# PyMuPDF's layout parser prints "=== Document parser messages === / Warning: RapidOCR is missing" for every
# PDF. APRA does its own OCR (Tesseract, ocr_low_pages), so the notice is noise: send PyMuPDF's messages to
# the 'pymupdf' logger at DEBUG level (shown only when debug logging is switched on).
try:
    import logging as _logging
    pymupdf.set_messages(pylogging=True, pylogging_name="pymupdf", pylogging_level=_logging.DEBUG)
except Exception:  # noqa: BLE001 - older PyMuPDF: keep its default output
    pass

from apra import config
from apra.utils.text import norm

REFERENCES_HEADING = re.compile(
    r"^\s*(?:[IVX\d]+[.\s]+)?(references|bibliography)\s*$",
    re.IGNORECASE | re.MULTILINE,
)

# Sections never indexed as evidence.
SKIP_SECTION_RE = re.compile(
    r"\b(references|bibliography|acknowledg|appendix|supplementary)\b",
    re.IGNORECASE,
)

SECTION_ALIASES = {
    "methodology": ["method", "methodology", "approach", "design", "architecture"],
    "algorithms": ["method", "algorithm", "approach", "implementation"],
    "dataset": ["dataset", "data", "corpus", "testbed", "experimental setup"],
    "metrics": ["metric", "measurement", "evaluation"],
    "results": ["result", "evaluation", "experiment", "finding"],
    "objective": ["introduction", "objective", "aim", "motivation"],
    "problem": ["problem", "background", "motivation", "introduction"],
    "limitations": ["limitation", "discussion", "threat"],
    "future_work": ["future", "conclusion"],
}


def section_matches(section_path: List[str], target_category: str) -> bool:
    if not section_path:
        return False
    aliases = SECTION_ALIASES.get(target_category, [target_category])
    return any(alias in part.lower() for part in section_path for alias in aliases)


def clean_pdf_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("­", "").replace("\x00", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n(?!\n)", " ", text)
    text = re.sub(r"\n{2,}", "\n\n", text)
    return re.sub(r" {2,}", " ", text).strip()


def _chunk_pages(meta, page_count: int) -> Tuple[Optional[int], Optional[int]]:
    """1-based (first, last) page of a PyMuPDF layout chunk, or (None, None) if unknown.

    PyMuPDF >= 2.2 exposes page_start/page_end (1-based). Older builds exposed a
    0-based `page`. Anything outside 1..page_count is treated as unknown.
    """
    start, end = getattr(meta, "page_start", None), getattr(meta, "page_end", None)
    if not isinstance(start, int):
        legacy = getattr(meta, "page", None)
        start = legacy + 1 if isinstance(legacy, int) else None
    if not isinstance(end, int):
        end = start
    if start is None or not (1 <= start <= page_count):
        return None, None
    end = min(max(end, start), page_count)
    return start, end


def _chunk_types(meta) -> List[str]:
    types = getattr(meta, "types", None)
    if isinstance(types, (list, tuple)):
        return [str(t) for t in types]
    single = getattr(meta, "type", None)
    return [str(single)] if single else []


def extract_pdf_sectioned(pdf_path) -> Tuple[List[dict], dict]:
    """Section-aware blocks via PyMuPDF layout chunks; falls back to page text.

    Returns (blocks, info). Each block: page, page_end, text, section_path, box_type.
    info["page_index"] holds normalised page texts so callers can place sub-chunks
    on the right page (see locate_page); it is not meant for persistence.
    """
    info = {"section_aware": False, "page_count": 0, "low_text_pages": [], "ocr_pages": [],
            "unknown_page_blocks": 0, "page_index": []}
    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception as e:
        print(f"[extract_pdf_sectioned] open failed for {Path(pdf_path).name}: {e}")
        return [], info
    info["page_count"] = doc.page_count
    page_texts = [page.get_text("text") for page in doc]
    low = [i for i, t in enumerate(page_texts, start=1) if len(clean_pdf_text(t)) < config.LOW_TEXT_PAGE_CHARS]
    ocr_text = ocr_low_pages(doc, low)                 # scanned pages: Tesseract
    for i, t in ocr_text.items():
        page_texts[i - 1] = t
    info["ocr_pages"] = sorted(ocr_text)
    info["low_text_pages"] = [i for i in low if i not in ocr_text]
    info["page_index"] = [norm(t) for t in page_texts]

    chunks: List[dict] = []
    try:
        for chunk in doc.to_chunks():
            meta = chunk.metadata
            types = _chunk_types(meta)
            if types and set(types) <= {"heading", "section-header"}:
                continue
            prose, tables = split_tables(chunk.text or "") if "table" in types else (chunk.text or "", [])
            text = re.sub(r"\s+", " ", prose).strip()
            if len(text) < 80 and not tables:
                continue
            first, last = _chunk_pages(meta, doc.page_count)
            page_known = first is not None
            if not page_known:
                # Search the whole document for it (locate_page) instead of guessing page 1.
                info["unknown_page_blocks"] += 1
                first, last = 1, doc.page_count
            block = {"page": first, "page_end": last, "text": text,
                     "section_path": list(getattr(meta, "section_path", []) or []),
                     "box_type": "+".join(dict.fromkeys(types)) or "text", "page_known": page_known}
            if len(text) >= 80:
                chunks.append(block)
            for t in tables:                   # one page per table piece, rows keep their own lines
                page = locate_page(t, block, info["page_index"])[0]
                chunks.append({**block, "page": page, "page_end": page, "text": t, "box_type": "table"})
        info["section_aware"] = True
        chunks = [c for c in chunks if not (c["page"] in ocr_text and c["page_end"] == c["page"])]
        chunks += [ocr_block(i, t) for i, t in sorted(ocr_text.items())]
        chunks.sort(key=lambda c: (c["page"], c["page_end"]))
    except (AttributeError, TypeError) as e:
        print(f"[extract_pdf_sectioned] to_chunks unavailable ({e}); using page text.")
        chunks = []
        for page_number, raw in enumerate(page_texts, start=1):
            text = re.sub(r"\s+", " ", raw).strip()
            if len(text) < 80:
                continue
            chunks.append({"page": page_number, "page_end": page_number, "text": text,
                           "section_path": [], "box_type": "ocr" if page_number in ocr_text else "text",
                           "page_known": True})
    doc.close()
    return chunks, info


_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_RULE = re.compile(r"^\s*\|(\s*:?-{3,}:?\s*\|)+\s*$")
_TABLE_CAPTION = re.compile(r"^\W*(table|tab\.)\s*[A-Z\d]+\b", re.IGNORECASE)


def _table_line(line: str) -> str:
    line = re.sub(r"<br\s*/?>", " ", line).replace("**", "")
    return re.sub(r"[ \t]+", " ", line).strip()


def split_tables(text: str, size: Optional[int] = None) -> Tuple[str, List[str]]:
    """(prose, table pieces) of a layout chunk. PyMuPDF writes a table as Markdown '|...|' rows; each
    table becomes pieces of at most `size` chars, every piece led by the table's caption and header row."""
    size = size or config.CHUNK_SIZE
    lines = text.splitlines()
    runs, run = [], []
    for i, line in enumerate(lines + [""]):
        if _TABLE_ROW.match(line):
            run.append(i)
            continue
        if len(run) >= 2:                      # one '|' line alone is not a table
            runs.append(run)
        run = []
    in_table = {i for r in runs for i in r}
    prose = [i for i in range(len(lines)) if i not in in_table]
    captions = [i for i in prose if _TABLE_CAPTION.match(lines[i])]
    pieces = []
    for k, r in enumerate(runs):
        cap = captions[k] if len(captions) == len(runs) else max((c for c in captions if c < r[0]), default=None)
        caption = _table_line(lines[cap])[:200] if cap is not None else ""
        rows = [_table_line(lines[i]) for i in r]
        head = rows[:2] if _TABLE_RULE.match(rows[1]) else rows[:1]
        top = "\n".join(([caption] if caption else []) + head)
        groups, cur = [], []
        for row in rows[len(head):]:
            if cur and len(top) + sum(len(x) + 1 for x in cur + [row]) > size:
                groups.append(cur)
                cur = []
            cur.append(row)
        groups.append(cur)
        # shortcut: one row longer than `size` stays whole; the embedder cuts its tail (safe_embed_input).
        pieces += ["\n".join([top] + g) for g in ([g for g in groups if g] or [[]])]
    return "\n".join(lines[i] for i in prose), pieces


def ocr_low_pages(doc, pages: List[int]) -> dict:
    """{page: text} for the low-text pages Tesseract reads as prose (figure pages are left out)."""
    from apra.tools.documents import ocr
    if not pages or not ocr.available():
        return {}
    out = {}
    for i in pages:
        t = ocr.ocr_page(doc[i - 1])
        if ocr.looks_like_text(t):
            out[i] = t
    if out:
        print(f"[ocr] read {len(out)} scanned page(s) with Tesseract: {sorted(out)}")
    return out


def ocr_block(page: int, text: str) -> dict:
    return {"page": page, "page_end": page, "text": re.sub(r"\s+", " ", clean_pdf_text(text)).strip(),
            "section_path": [], "box_type": "ocr", "page_known": True}


PROBE_WORDS = 6
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[#*])")


def split_block_by_page(block: dict, page_index: List[str]) -> List[Tuple[int, str]]:
    """Split a block that spans several pages into consecutive (page, text) segments.

    Each sentence is located on a page; sentences too short to locate stay with the
    page of the sentence before them. Single-page blocks come back unchanged.
    """
    first = int(block.get("page", 1))
    last = int(block.get("page_end", first))
    if last <= first or not page_index:
        return [(first, block["text"])]
    segments: List[Tuple[int, List[str]]] = []
    current = first
    for sentence in _SENTENCE_SPLIT.split(block["text"]):
        page, verified = locate_page(sentence, {"page": current, "page_end": last}, page_index)
        if verified:
            current = page
        if segments and segments[-1][0] == current:
            segments[-1][1].append(sentence)
        else:
            segments.append((current, [sentence]))
    return [(page, " ".join(parts)) for page, parts in segments]


def locate_page(text: str, block: dict, page_index: List[str]) -> Tuple[int, bool]:
    """Which page of `block` (page..page_end) this sub-chunk's text is on.

    Votes with overlapping 6-word windows of the normalised text against the
    normalised page texts. Returns (page, verified). Unverified -> block's first page.
    """
    first = int(block.get("page", 1))
    last = int(block.get("page_end", first))
    if not page_index:
        return first, False
    words = norm(text).split()
    if len(words) < PROBE_WORDS:
        # Short text (e.g. a heading): accept only an unambiguous whole-phrase match.
        phrase = " ".join(words)
        hits = [p for p in range(first, last + 1)
                if len(words) >= 2 and p - 1 < len(page_index) and phrase in page_index[p - 1]]
        return (hits[0], True) if len(hits) == 1 else (first, False)
    votes = {}
    for start in range(0, len(words) - PROBE_WORDS + 1, PROBE_WORDS):
        probe = " ".join(words[start:start + PROBE_WORDS])
        for page in range(first, last + 1):
            if page - 1 < len(page_index) and probe in page_index[page - 1]:
                votes[page] = votes.get(page, 0) + 1
    if not votes:
        return first, False
    return max(votes, key=lambda p: (votes[p], -p)), True


def extract_pdf_text(pdf_path: Path) -> Tuple[List[dict], dict]:
    """Page-level extraction; stops at the reference list. Fallback path only."""
    pages, in_references = [], False
    info = {"page_count": 0, "low_text_pages": [], "ocr_pages": [], "references_start_page": None}
    try:
        with pymupdf.open(str(pdf_path)) as document:
            info["page_count"] = document.page_count
            for page_number, page in enumerate(document, start=1):
                if in_references:
                    break
                raw = page.get_text("text")
                box = "text"
                if len(clean_pdf_text(raw)) < config.LOW_TEXT_PAGE_CHARS:
                    read = ocr_low_pages(document, [page_number])
                    if read:
                        raw, box = read[page_number], "ocr"
                        info["ocr_pages"].append(page_number)
                match = REFERENCES_HEADING.search(raw)
                if match:
                    raw = raw[: match.start()]
                    in_references = True
                    info["references_start_page"] = page_number
                text = clean_pdf_text(raw)
                if len(text) < config.LOW_TEXT_PAGE_CHARS:
                    info["low_text_pages"].append(page_number)
                if text:
                    pages.append({"page": page_number, "text": text,
                                  "section_path": [], "box_type": box})
    except Exception as error:
        print(f"Error reading {pdf_path.name}: {error}")
    return pages, info
