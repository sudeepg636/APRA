import hashlib

import pytest

from apra.tools.evidence.provenance import (assign_source_ids, canonical_source_id, chunk_vector_id,
                                            document_id_for)


def test_canonical_id_is_deterministic_and_formatted():
    sid = canonical_source_id("Packetsniffing.pdf", 5, 12)
    assert sid == canonical_source_id("Packetsniffing.pdf", 5, 12)
    assert sid.startswith("SRC-DOC") and sid.endswith("-P0005-C0012-SPAN01")
    assert document_id_for("a.pdf") != document_id_for("b.pdf")


def test_chunk_vector_id_matches_prototype_formula():
    # Must stay identical or the existing Chroma index would be re-embedded.
    assert chunk_vector_id("x.pdf", 3, 7) == hashlib.md5(b"x.pdf_3_7").hexdigest()


def test_assign_source_ids_is_stable_across_calls(tmp_apra):
    chunks = [("First passage text about packet capture.", {"page": 1, "chunk": 0}),
              ("Second passage text about anomaly detection.", {"page": 2, "chunk": 0})]
    records1, smap = assign_source_ids("paper.pdf", chunks)
    records2, _ = assign_source_ids("paper.pdf", chunks)
    assert [r["source_id"] for r in records1] == [r["source_id"] for r in records2]
    first = smap[records1[0]["source_id"]]
    assert first["filename"] == "paper.pdf" and first["page"] == 1
    assert first["canonical_id"] == canonical_source_id("paper.pdf", 1, 0)


def test_sync_retires_changed_chunks_but_keeps_unchanged(tmp_apra):
    from apra.storage.evidence_store import get_evidence_store
    store = get_evidence_store()
    old = store.sync_document_sources("p.pdf", [("keep me", {"page": 1, "chunk": 0}),
                                                ("change me", {"page": 1, "chunk": 1})])
    new = store.sync_document_sources("p.pdf", [("keep me", {"page": 1, "chunk": 0}),
                                                ("changed!", {"page": 1, "chunk": 1})])
    assert old[0]["source_id"] == new[0]["source_id"]
    assert old[1]["source_id"] != new[1]["source_id"]
    assert len(store.get_sources_by_filename("p.pdf")) == 2


def test_extraction_cache_round_trip(tmp_apra):
    from apra.storage.evidence_store import get_evidence_store
    store = get_evidence_store()
    rec = store.register_sources("p.pdf", [("text", {"page": 1, "chunk": 0})])[0]
    assert store.get_extraction(rec["source_id"], "m", "v1") is None
    store.save_extraction(rec["source_id"], "m", "v1", '{"facts": []}')
    assert store.get_extraction(rec["source_id"], "m", "v1") == '{"facts": []}'
    with pytest.raises(KeyError):
        store.save_extraction("S99999", "m", "v1", "{}")
