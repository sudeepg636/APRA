"""OCR for pages without a text layer (user, 2026-12-07: "tesseract ocr").

PyMuPDF has Tesseract built in; it only needs Tesseract's language data (tessdata), which the Windows
installer (winget install UB-Mannheim.TesseractOCR) puts in C:\\Program Files\\Tesseract-OCR\\tessdata.
Set APRA_TESSDATA (or TESSDATA_PREFIX) for another location, APRA_OCR=0 to turn OCR off.

Only pages with almost no text are OCR'd, and the result is kept only when it reads like prose: a figure
page OCR'd gives axis labels and numbers, which would be junk evidence.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

OCR_DPI = 300
OCR_LANG = os.getenv("APRA_OCR_LANG", "eng")
MIN_OCR_CHARS = 200            # less than this from a whole page: a figure or a blank page
MIN_WORD_SHARE = 0.6           # share of tokens that are real words (letters, 2+ long)

_CANDIDATES = [os.getenv("APRA_TESSDATA"), os.getenv("TESSDATA_PREFIX"),
               r"C:\Program Files\Tesseract-OCR\tessdata", r"C:\Program Files (x86)\Tesseract-OCR\tessdata",
               "/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
               "/usr/local/share/tessdata", "/opt/homebrew/share/tessdata"]


@lru_cache(maxsize=1)
def tessdata() -> Optional[str]:
    """The tessdata folder holding <lang>.traineddata, or None (OCR unavailable)."""
    if os.getenv("APRA_OCR", "1") == "0":
        return None
    for c in _CANDIDATES:
        if c and (Path(c) / f"{OCR_LANG.split('+')[0]}.traineddata").is_file():
            return str(Path(c))
    return None


def available() -> bool:
    return tessdata() is not None


def looks_like_text(text: str) -> bool:
    """Prose, not the labels and numbers of a figure."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if len(t) < MIN_OCR_CHARS:
        return False
    tokens = t.split()
    words = [w for w in tokens if re.fullmatch(r"[A-Za-z][A-Za-z'\-]+[.,;:!?)]*", w)]
    return len(words) / max(1, len(tokens)) >= MIN_WORD_SHARE


def ocr_page(page, dpi: int = OCR_DPI) -> str:
    """The text of one PyMuPDF page read by Tesseract ('' when OCR is unavailable or fails)."""
    td = tessdata()
    if td is None:
        return ""
    try:
        tp = page.get_textpage_ocr(language=OCR_LANG, dpi=dpi, full=True, tessdata=td)
        return page.get_text("text", textpage=tp) or ""
    except Exception as e:                    # noqa: BLE001 - one bad page must not stop the whole PDF
        print(f"[ocr] page {page.number + 1}: {str(e)[:120]}")
        return ""


def ocr_image(path: Path) -> str:
    """Text in a picture (PNG/JPG screenshot): the image as a one-page PDF, then OCR."""
    if not available():
        return ""
    import pymupdf
    try:
        with pymupdf.open(str(path)) as img:
            pdf = pymupdf.open("pdf", img.convert_to_pdf())
        text = ocr_page(pdf[0], dpi=200)
        pdf.close()
        return text
    except Exception as e:                    # noqa: BLE001
        print(f"[ocr] {Path(path).name}: {str(e)[:120]}")
        return ""
