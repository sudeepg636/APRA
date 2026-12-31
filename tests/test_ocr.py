"""OCR of scanned pages (user, 2026-12-07: "tesseract ocr"). Offline; the last test needs Tesseract installed."""
import pymupdf
import pytest

from apra.tools.documents import ocr
from apra.tools.documents.pdf_loader import extract_pdf_sectioned, extract_pdf_text

PROSE = ("Retrieval augmented language models fetch passages from a large corpus and condition the answer on "
         "them. The retriever is trained jointly with the reader so that useful documents score higher. ") * 2


def _scanned_pdf(path, pages=2, dpi=110):
    """Pages that are pictures of text, plus one ordinary text page."""
    src = pymupdf.open()
    for _ in range(pages):
        p = src.new_page()
        p.insert_textbox(pymupdf.Rect(60, 60, 540, 760), PROSE * 2, fontsize=12)
    doc = pymupdf.open()
    for i in range(pages):
        pix = src[i].get_pixmap(dpi=dpi)
        p = doc.new_page()
        p.insert_image(p.rect, pixmap=pix)
    t = doc.new_page()
    t.insert_textbox(pymupdf.Rect(60, 60, 540, 760), "An ordinary page with a text layer. " * 12, fontsize=12)
    doc.save(path)
    return path


def test_prose_check():
    assert ocr.looks_like_text(PROSE)
    assert not ocr.looks_like_text("Figure 3 0.2 0.4 0.6 0.8 1.0 acc 12 14 16 " * 6)   # labels and numbers
    assert not ocr.looks_like_text("Short caption")


def test_scanned_pages_become_ocr_passages(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "ocr_page", lambda page, dpi=300: PROSE if page.number < 2 else "")
    pdf = _scanned_pdf(tmp_path / "scan.pdf")
    blocks, info = extract_pdf_sectioned(pdf)
    assert info["ocr_pages"] == [1, 2] and info["low_text_pages"] == []
    ocr_blocks = [b for b in blocks if b["box_type"] == "ocr"]
    assert [b["page"] for b in ocr_blocks] == [1, 2] and ocr_blocks[0]["text"].startswith("Retrieval augmented")
    assert any(b["page"] == 3 and b["box_type"] != "ocr" for b in blocks)
    pages, info2 = extract_pdf_text(pdf)
    assert info2["ocr_pages"] == [1, 2] and pages[0]["box_type"] == "ocr"


def test_without_tesseract_pages_stay_low_text(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "tessdata", lambda: None)
    blocks, info = extract_pdf_sectioned(_scanned_pdf(tmp_path / "scan.pdf"))
    assert info["ocr_pages"] == [] and info["low_text_pages"] == [1, 2]


@pytest.mark.skipif(not ocr.available(), reason="Tesseract not installed")
def test_real_tesseract_reads_a_scan(tmp_path):
    blocks, info = extract_pdf_sectioned(_scanned_pdf(tmp_path / "scan.pdf", pages=1, dpi=150))
    assert info["ocr_pages"] == [1]
    text = next(b["text"] for b in blocks if b["box_type"] == "ocr").lower()
    assert "retriever is trained jointly" in text
