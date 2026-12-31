"""Stage G acquisition policy: only open-access locations, real PDFs, checksums, no overwrite, no re-download."""
import json
import urllib.error

import pytest

from apra import config
from apra.schemas.documents import DiscoveredWork, PdfLocation


@pytest.fixture
def lib(tmp_apra, monkeypatch):
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_apra / "library")
    monkeypatch.setattr(config, "PAPERS_DIR", tmp_apra / "library" / "papers")
    (tmp_apra / "library" / "papers").mkdir(parents=True)
    return tmp_apra / "library"


def pdf_bytes(text="A paper") -> bytes:
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def work(**kw):
    base = dict(key="doi:10.1/x", title="Active Retrieval Augmented Generation", authors=["Zhengbao Jiang"],
                publication_year=2023, doi="10.1/x", abstract="We study...",
                pdf_locations=[PdfLocation(provider="openalex", url="https://aclanthology.org/a.pdf", license="cc-by")])
    base.update(kw)
    return DiscoveredWork(**base)


def test_download_records_checksum_licence_and_manifest(lib):
    from apra.tools.acquisition import library
    from apra.tools.acquisition.pdf_downloader import acquire
    data = pdf_bytes()
    r = acquire(work(), topic="rag", fetch=lambda url, mx: (data, "application/pdf"))
    assert r.status == "downloaded" and r.filename == "Jiang2023_Active_Retrieval_Augmented_Generation.pdf"
    assert (config.PAPERS_DIR / r.filename).read_bytes() == data and len(r.sha256) == 64
    [rec] = library.load_catalog()
    assert rec["status"] == "downloaded" and rec["license"] == "cc-by" and rec["topics"] == ["rag"]
    assert rec["source_url"] == "https://aclanthology.org/a.pdf" and rec["sha256"] == r.sha256
    [m] = json.loads(library.manifest_path().read_text(encoding="utf-8"))
    assert m["sha256"] == r.sha256 and m["downloaded_at"]


def test_second_request_reuses_the_file(lib):
    from apra.tools.acquisition.pdf_downloader import acquire
    calls = []
    fetch = lambda url, mx: calls.append(url) or (pdf_bytes(), "application/pdf")   # noqa: E731
    first = acquire(work(), fetch=fetch)
    again = acquire(work(), fetch=fetch)
    assert first.status == "downloaded" and again.status == "already_in_library" and len(calls) == 1
    assert again.filename == first.filename


def test_same_bytes_under_another_record_are_not_stored_twice(lib):
    from apra.tools.acquisition.pdf_downloader import acquire
    data = pdf_bytes()
    acquire(work(), fetch=lambda u, m: (data, "application/pdf"))
    r = acquire(work(key="doi:10.1/y", doi="10.1/y", title="Same file, different record"),
                fetch=lambda u, m: (data, "application/pdf"))
    assert r.status == "already_in_library" and len(list(config.PAPERS_DIR.glob("*.pdf"))) == 1


def test_different_file_with_same_name_is_not_overwritten(lib):
    from apra.tools.acquisition.pdf_downloader import acquire
    (config.PAPERS_DIR / "Jiang2023_Active_Retrieval_Augmented_Generation.pdf").write_bytes(pdf_bytes("other"))
    r = acquire(work(title="Active Retrieval Augmented Generation"),
                fetch=lambda u, m: (pdf_bytes("new"), "application/pdf"))
    assert r.filename == "Jiang2023_Active_Retrieval_Augmented_Generation_v2.pdf"


def test_html_landing_page_is_rejected_and_kept_as_record(lib):
    from apra.tools.acquisition import library
    from apra.tools.acquisition.pdf_downloader import acquire
    r = acquire(work(), fetch=lambda u, m: (b"<!DOCTYPE html><html>Sign in</html>", "text/html"))
    assert r.status == "failed" and "web page, not a PDF" in r.attempts[0][1]
    assert not list(config.PAPERS_DIR.glob("*.pdf"))
    assert library.load_catalog()[0]["status"] == "full_text_unavailable"


def test_falls_back_to_next_location_after_http_error(lib):
    from apra.tools.acquisition.pdf_downloader import acquire
    w = work(pdf_locations=[PdfLocation(provider="openalex", url="https://pub.org/a.pdf"),
                            PdfLocation(provider="arxiv", url="https://arxiv.org/pdf/2305.06983")])

    def fetch(url, mx):
        if "pub.org" in url:
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
        return pdf_bytes(), "application/pdf"
    r = acquire(w, fetch=fetch)
    assert r.status == "downloaded" and r.source_url.startswith("https://arxiv.org") and r.attempts[0][1] == "HTTP 403"


def test_only_open_access_providers_and_https(lib):
    from apra.tools.acquisition.pdf_downloader import acquire, permitted
    assert permitted(PdfLocation(provider="crossref", url="https://publisher.com/a.pdf"))
    assert permitted(PdfLocation(provider="openalex", url="http://insecure.org/a.pdf"))
    assert permitted(PdfLocation(provider="arxiv", url="https://arxiv.org/pdf/1")) is None
    called = []
    r = acquire(work(pdf_locations=[PdfLocation(provider="crossref", url="https://publisher.com/a.pdf")]),
                fetch=lambda u, m: called.append(u))
    assert r.status == "failed" and not called and "not an open-access source" in r.attempts[0][1]


def test_no_free_pdf_is_saved_as_abstract_record(lib):
    from apra.tools.acquisition import library
    from apra.tools.acquisition.pdf_downloader import acquire
    r = acquire(work(pdf_locations=[]), topic="rag")
    assert r.status == "metadata_only" and library.load_catalog()[0]["status"] == "abstract_only"


def test_oversized_and_broken_files_rejected():
    from apra.tools.acquisition.pdf_downloader import validate_pdf
    assert validate_pdf(pdf_bytes()) is None
    assert "not a PDF" in validate_pdf(b"PK\x03\x04zip")
    assert "does not open" in validate_pdf(b"%PDF-1.4 garbage")


def test_held_by_title_on_first_page(lib):
    from apra.tools.acquisition.library import held_file
    (config.PAPERS_DIR / "1000.pdf").write_bytes(pdf_bytes("Dense Passage Retrieval for Open-Domain Question "
                                                          "Answering\nVladimir Karpukhin"))
    w = work(key="doi:10.18653/v1/2020.emnlp-main.550", title="Dense Passage Retrieval for Open-Domain Question "
             "Answering", doi="10.18653/v1/2020.emnlp-main.550")
    assert held_file(w) == "1000.pdf"


def test_article_page_and_other_copies(lib, tmp_path):
    """User, 2026-12-09 ('the downloads may not be working sometimes'): DOI links opened the article page
    (FlowTransformer, IEEE Access), ScienceDirect answered 403. Now: the page's citation_pdf_url is followed,
    then other free copies (every OpenAlex location, an arXiv preprint) are tried."""
    from apra.tools.acquisition.pdf_downloader import acquire, pdf_link_in_page
    pdf = pdf_bytes()

    def _http_error(url, code):
        raise urllib.error.HTTPError(url, code, "Forbidden", {}, None)
    page = b'<html><head><meta name="citation_pdf_url" content="/content/paper.pdf"></head></html>'
    assert pdf_link_in_page(page, "https://pub.example/article/1") == "https://pub.example/content/paper.pdf"

    def fetch(url, max_bytes):
        return {"https://doi.org/10.1/x": (page, "text/html"),
                "https://doi.org/content/paper.pdf": (pdf, "application/pdf"),
                "https://arxiv.org/pdf/2401.00001": (pdf, "application/pdf")}.get(url) or _http_error(url, 403)

    w = DiscoveredWork(key="doi:10.1/x", title="A Paper", doi="10.1/x",
                       pdf_locations=[PdfLocation(provider="semantic_scholar", url="https://doi.org/10.1/x")])
    r = acquire(w, papers_dir=tmp_path / "a", fetch=fetch, lookup=lambda w: [])
    assert r.status == "downloaded" and r.source_url == "https://doi.org/content/paper.pdf"
    blocked = DiscoveredWork(key="doi:10.1/y", title="Blocked Paper", doi="10.1/y", pdf_locations=[
        PdfLocation(provider="openalex", url="https://www.sciencedirect.com/x/pdf")])
    found = [PdfLocation(provider="arxiv", url="https://arxiv.org/pdf/2401.00001", version="preprint")]
    r = acquire(blocked, papers_dir=tmp_path / "b", fetch=fetch, lookup=lambda w: found)
    assert r.status == "downloaded" and "arxiv" in r.source_url and r.attempts[0][1] == "HTTP 403"
    none = DiscoveredWork(key="doi:10.1/z", title="No Copy", doi="10.1/z")
    assert acquire(none, papers_dir=tmp_path / "c", fetch=fetch, lookup=lambda w: []).status == "metadata_only"
