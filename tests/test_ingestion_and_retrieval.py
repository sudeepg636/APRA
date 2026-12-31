"""Ingestion, page provenance, manifests and typed hybrid search - offline (fake embeddings)."""
import hashlib
import json
import re

import pymupdf
import pytest

PAGE_TEXT = {
    1: ("Packet capture architecture. The proposed sniffer captures packets from the local network "
        "interface using libpcap and writes them into a ring buffer for later inspection by analysts. "
        "The buffer keeps the most recent traffic so that short bursts are never lost."),
    2: ("Anomaly detection method. An isolation forest model scores every captured flow and flags "
        "flows whose anomaly score exceeds a tuned threshold as suspicious network behaviour. "
        "The threshold was tuned on a validation week of campus traffic."),
    3: ("Evaluation results. We evaluated the detector on a campus network and measured a detection "
        "accuracy of 97.5 percent across 1200 captured flows during the evaluation period. "
        "False alarms were mostly caused by backup traffic at night."),
}


def make_pdf(path, pages):
    doc = pymupdf.open()
    for number in sorted(pages):
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(72, 72, 520, 760), pages[number], fontsize=11)
    doc.save(str(path))
    doc.close()


def fake_embedding(text):
    vec = [0.0] * 64
    for word in re.findall(r"[a-z]+", text.lower()):
        vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % 64] += 1.0
    return vec


@pytest.fixture
def index_env(tmp_apra, monkeypatch):
    from apra import config
    from apra.storage import chroma_store
    from apra.tools.retrieval import hybrid_search, indexing, keyword_search

    for name, sub in (("CHROMA_DIR", "chroma"), ("PAPERS_DIR", "papers"), ("MANIFEST_DIR", "manifests")):
        monkeypatch.setattr(config, name, tmp_apra / sub)
        (tmp_apra / sub).mkdir()
    chroma_store.get_collection.cache_clear()
    monkeypatch.setattr(keyword_search, "_BM25", {"count": -1})
    monkeypatch.setattr(indexing, "generate_embedding", fake_embedding)
    monkeypatch.setattr(hybrid_search, "generate_embedding", fake_embedding)
    yield tmp_apra
    chroma_store.get_collection.cache_clear()


def _chroma_rows(filename):
    from apra.storage.chroma_store import get_collection
    got = get_collection().get(where={"filename": filename}, include=["documents", "metadatas"])
    return list(zip(got["ids"], got["documents"], got["metadatas"]))


def test_chunks_get_their_real_page_and_unique_ids(index_env):
    from apra import config
    from apra.tools.retrieval.indexing import index_pdf, load_manifest
    pdf = config.PAPERS_DIR / "paper.pdf"
    make_pdf(pdf, PAGE_TEXT)

    index_pdf(pdf)
    rows = _chroma_rows("paper.pdf")
    assert rows and len({r[0] for r in rows}) == len(rows)
    for _, text, meta in rows:
        # Every chunk's full text must come from exactly the page it is labelled with.
        assert text in PAGE_TEXT[meta["page"]], (text, meta)
        assert meta["page_verified"] is True
    assert {m["page"] for _, _, m in rows} == {1, 2, 3}

    manifest = load_manifest("paper.pdf")
    assert manifest["status"] == "indexed" and manifest["page_count"] == 3
    assert manifest["file_sha256"] == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert manifest["chunks_page_unverified"] == 0 and manifest["pages_without_indexed_text"] == []


def test_reindex_is_idempotent(index_env):
    from apra import config
    from apra.tools.retrieval.indexing import index_pdf
    pdf = config.PAPERS_DIR / "paper.pdf"
    make_pdf(pdf, PAGE_TEXT)
    index_pdf(pdf)
    before = _chroma_rows("paper.pdf")
    second = index_pdf(pdf)
    assert "new/changed embeddings: 0" in second and "stale removed: 0" in second
    assert _chroma_rows("paper.pdf") == before


def test_malformed_and_missing_pdfs_are_reported_not_crashed(index_env):
    from apra import config
    from apra.tools.retrieval.indexing import index_pdf, ingest_pdfs, load_manifest
    bad = config.PAPERS_DIR / "broken.pdf"
    bad.write_bytes(b"this is not a pdf at all")
    assert "No extractable text" in index_pdf(bad)
    assert load_manifest("broken.pdf")["status"] == "no_extractable_text"

    assert "No extractable text" in index_pdf(config.PAPERS_DIR / "gone.pdf")
    assert load_manifest("gone.pdf")["status"] == "file_missing"
    assert "broken.pdf" in ingest_pdfs()


def test_ingest_failure_is_recorded_as_retryable(index_env, monkeypatch):
    from apra import config
    from apra.tools.retrieval import indexing

    def down(_text):
        raise RuntimeError("Cannot connect to the Ollama server.")
    monkeypatch.setattr(indexing, "generate_embedding", down)
    make_pdf(config.PAPERS_DIR / "paper.pdf", PAGE_TEXT)
    assert "Failed to process paper.pdf" in indexing.ingest_pdfs()
    manifest = indexing.load_manifest("paper.pdf")
    assert manifest["status"] == "failed" and manifest["retryable"] is True


def test_typed_hybrid_search_filters_and_resolves(index_env):
    from apra import config
    from apra.tools.evidence.provenance import resolve_source_id
    from apra.tools.retrieval.hybrid_search import hybrid_search
    from apra.tools.retrieval.indexing import index_pdf
    make_pdf(config.PAPERS_DIR / "a.pdf", PAGE_TEXT)
    make_pdf(config.PAPERS_DIR / "b.pdf", {1: "Graph neural networks classify encrypted traffic flows. " * 4})
    index_pdf(config.PAPERS_DIR / "a.pdf")
    index_pdf(config.PAPERS_DIR / "b.pdf")

    hits = hybrid_search("isolation forest anomaly score threshold", top_k=3)
    assert hits[0].filename == "a.pdf" and hits[0].page_number == 2
    assert "bm25" in hits[0].retrieval_methods and hits[0].fused_score > 0

    only_b = hybrid_search("isolation forest anomaly score", top_k=5, filenames=["b.pdf"])
    assert only_b and {h.filename for h in only_b} == {"b.pdf"}

    top = hits[0]
    for sid in (top.source_id, top.canonical_id, f"[{top.canonical_id}]"):
        rec = resolve_source_id(sid)
        assert (rec.filename, rec.page_number, rec.text) == ("a.pdf", 2, top.text)


def test_search_reports_empty_index_and_ollama_down(index_env, monkeypatch):
    from apra import config
    from apra.tools.retrieval import hybrid_search as hs
    from apra.tools.retrieval.indexing import index_pdf
    assert "No research papers are indexed" in hs.search_research_papers("anything")
    assert hs.search_research_papers("   ") == "Please enter a search question."

    make_pdf(config.PAPERS_DIR / "a.pdf", PAGE_TEXT)
    index_pdf(config.PAPERS_DIR / "a.pdf")

    def down(_text):
        raise RuntimeError("Cannot connect to the Ollama server. Start Ollama")
    monkeypatch.setattr(hs, "generate_embedding", down)
    out = hs.search_research_papers("isolation forest")
    assert out.startswith("Research search failed") and "Cannot connect" in out


def test_resolver_rejects_unknown_malformed_and_tampered(tmp_apra):
    import sqlite3
    from apra import config
    from apra.storage.evidence_store import get_evidence_store
    from apra.tools.evidence.provenance import SourceResolutionError, resolve_source_id
    rec = get_evidence_store().register_sources("p.pdf", [("original passage text", {"page": 4, "chunk": 1})])[0]
    assert resolve_source_id(rec["source_id"]).page_number == 4

    for bad in ("S99999", "SRC-DOCFFFF-P0001-C0001-SPAN01", "hello", ""):
        with pytest.raises(SourceResolutionError):
            resolve_source_id(bad)

    with sqlite3.connect(config.EVIDENCE_DB_PATH) as con:
        con.execute("UPDATE sources SET source_text='edited' WHERE source_pk=?", (rec["source_pk"],))
    with pytest.raises(SourceResolutionError, match="content hash"):
        resolve_source_id(rec["source_id"])


def test_moved_chunk_keeps_cached_extraction(tmp_apra):
    from apra.storage.evidence_store import get_evidence_store
    store = get_evidence_store()
    old = store.sync_document_sources("p.pdf", [("same text", {"page": 1, "chunk": 0})])[0]
    store.save_extraction(old["source_id"], "m", "v", '{"facts": [], "rejected": 0}')

    new = store.sync_document_sources("p.pdf", [("same text", {"page": 3, "chunk": 0})])[0]
    assert new["source_id"] != old["source_id"] and new["page"] == 3
    assert store.last_sync_carried_extractions == 1
    assert json.loads(store.get_extraction(new["source_id"], "m", "v")) == {"facts": [], "rejected": 0}
    assert store.get_source(old["source_id"]) is None


def test_reranker_reorders_and_falls_back(index_env, monkeypatch):
    from apra import config
    from apra.tools.retrieval import hybrid_search as hs
    from apra.tools.retrieval.indexing import index_pdf
    make_pdf(config.PAPERS_DIR / "a.pdf", PAGE_TEXT)
    make_pdf(config.PAPERS_DIR / "b.pdf", {1: "Graph neural networks classify encrypted traffic flows. " * 4})
    index_pdf(config.PAPERS_DIR / "a.pdf")
    index_pdf(config.PAPERS_DIR / "b.pdf")
    q = "isolation forest anomaly score threshold"
    assert hs.hybrid_search(q, top_k=3)[0].filename == "a.pdf"          # fused order without the reranker

    class Fake:                                                         # prefers the graph passage
        def predict(self, pairs):
            return [5.0 if "Graph neural" in d else 0.1 for _, d in pairs]
    monkeypatch.setenv("APRA_RERANK", "1")
    monkeypatch.setattr(hs, "_reranker", {"model": Fake()})
    hits = hs.hybrid_search(q, top_k=3)
    assert hits[0].filename == "b.pdf" and hits[0].rerank_score == 5.0

    class Broken:
        def predict(self, pairs):
            raise OSError("model files missing")
    monkeypatch.setattr(hs, "_reranker", {"model": Broken()})
    assert hs.hybrid_search(q, top_k=3)[0].filename == "a.pdf"           # search still works, fused order
    assert hs._reranker["failed"]
