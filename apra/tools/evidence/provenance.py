"""Deterministic identifiers and source registration (spec section 8).

Source IDs are created here, in Python, before any LLM call. The model may only
refer to IDs it was given; it never creates or repairs them.

Two ID forms exist today:
  * run-local short IDs  "S00012"  - EvidenceStore primary keys, used inside prompts
  * canonical IDs        "SRC-DOC1A2B-P0005-C0012-SPAN01" - stable, human-traceable
"""
from __future__ import annotations

import hashlib
from typing import Dict, List, Optional, Tuple

from apra.schemas.common import CANONICAL_ID_RE, SHORT_ID_RE   # single definition of the formats
from apra.schemas.evidence import SourceRecord
from apra.storage.evidence_store import get_evidence_store


class SourceResolutionError(LookupError):
    """A source id could not be resolved to exactly one stored passage."""


def chunk_vector_id(filename: str, page: int, chunk_index: int) -> str:
    """ChromaDB record id for one chunk (kept identical to the prototype)."""
    return hashlib.md5(f"{filename}_{page}_{chunk_index}".encode("utf-8")).hexdigest()


def document_id_for(filename: str) -> str:
    return "DOC" + hashlib.md5(filename.encode("utf-8")).hexdigest()[:4].upper()


def canonical_source_id(filename: str, page: int, chunk: int, span: int = 1) -> str:
    return f"SRC-{document_id_for(filename)}-P{int(page):04d}-C{int(chunk):04d}-SPAN{span:02d}"


def to_source_record(rec: dict) -> SourceRecord:
    """EvidenceStore row dict -> typed SourceRecord."""
    return SourceRecord(
        source_id=rec["source_id"],
        canonical_id=canonical_source_id(rec["filename"], rec["page"], rec["chunk"]),
        document_id=document_id_for(rec["filename"]),
        filename=rec["filename"],
        page_number=int(rec["page"]),
        chunk_index=int(rec["chunk"]),
        text=rec["text"],
        content_hash=rec["content_hash"],
    )


def resolve_source_id(source_id: str) -> SourceRecord:
    """Resolve a short (S00012) or canonical (SRC-...) id to the exact stored passage.

    This is the spec's get_source_span tool. It never guesses: unknown, ambiguous
    or tampered ids raise SourceResolutionError.
    """
    store = get_evidence_store()
    sid = (source_id or "").strip().strip("[]")
    rec: Optional[dict] = None

    if SHORT_ID_RE.match(sid):
        rec = store.get_source(sid)
    else:
        m = CANONICAL_ID_RE.match(sid)
        if not m:
            raise SourceResolutionError(f"Not a valid source id: {source_id!r}")
        doc_id, page, chunk = m.group(1), int(m.group(2)), int(m.group(3))
        matches = [fn for fn in store.list_stored_filenames() if document_id_for(fn) == doc_id]
        if len(matches) > 1:
            raise SourceResolutionError(f"{sid}: document id {doc_id} is ambiguous ({matches})")
        if matches:
            rec = store.find_source(matches[0], page, chunk)

    if rec is None:
        raise SourceResolutionError(f"Unknown source id: {sid}")
    if rec["content_hash"] != hashlib.sha256(rec["text"].encode("utf-8")).hexdigest():
        raise SourceResolutionError(f"{sid}: stored text does not match its content hash")
    return to_source_record(rec)


def assign_source_ids(filename: str, chunks) -> Tuple[List[dict], Dict[str, dict]]:
    """Register (text, metadata) chunks and return (records, source_map).

    source_map: short source_id -> filename/page/chunk/text/hash/document_id/canonical_id.
    Raises if a stored text no longer matches its stored hash (stale mapping).
    """
    records = get_evidence_store().register_sources(filename, chunks)
    source_map = {}
    for r in records:
        source_map[r["source_id"]] = {
            "filename": r["filename"],
            "page": r["page"],
            "chunk": r["chunk"],
            "text": r["text"],
            "content_hash": r["content_hash"],
            "document_id": document_id_for(r["filename"]),
            "canonical_id": canonical_source_id(r["filename"], r["page"], r["chunk"]),
        }

    for rec in records:
        sid = rec["source_id"]
        reg = source_map[sid]
        expected_hash = hashlib.sha256(reg["text"].encode("utf-8")).hexdigest()
        if reg["content_hash"] and reg["content_hash"] != expected_hash:
            raise RuntimeError(
                f"Stale source mapping for {sid}: content_hash mismatch. "
                f"Re-ingest {filename} before running comparison."
            )
    return records, source_map
