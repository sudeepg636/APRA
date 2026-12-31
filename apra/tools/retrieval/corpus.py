"""Paper-level access to indexed chunks (Chroma first, SQLite source registry fallback)."""
from __future__ import annotations

from typing import List, Tuple

from apra import config
from apra.config import settings
from apra.storage.chroma_store import get_collection, indexed_filenames
from apra.storage.evidence_store import get_evidence_store


def known_papers() -> List[str]:
    """Every paper in the vector index or the source registry."""
    return sorted(set(indexed_filenames()) | set(get_evidence_store().list_stored_filenames()))


def list_indexed_pdfs() -> str:
    collection, store = get_collection(), get_evidence_store()
    metadatas = collection.get(include=["metadatas"]).get("metadatas") or []
    filenames = known_papers()
    if not filenames:
        return "No research papers found in ChromaDB or SQLite store."
    lines = []
    for fn in filenames:
        c_cnt = sum(1 for m in metadatas if m and m.get("filename") == fn)
        s_cnt = len(store.get_sources_by_filename(fn))
        lines.append(f"- {fn}: chroma={c_cnt} chunks | sqlite={s_cnt} stored sources")
    return f"Known papers: {len(filenames)}\n\n" + "\n".join(lines)


def get_all_paper_chunks(filename: str) -> List[Tuple[str, dict]]:
    collection = get_collection()
    all_chunks, page_size, offset = [], 400, 0
    while True:
        result = collection.get(where={"filename": filename}, include=["documents", "metadatas"],
                                limit=page_size, offset=offset)
        docs = result.get("documents") or []
        metas = result.get("metadatas") or []
        all_chunks.extend((doc, meta or {}) for doc, meta in zip(docs, metas) if doc)
        if len(docs) < page_size:
            break
        offset += page_size

    if not all_chunks:
        all_chunks = [
            (row["text"], {"filename": row["filename"], "page": int(row["page"]),
                           "chunk": int(row["chunk"]), "section_path": ""})
            for row in get_evidence_store().get_sources_by_filename(filename)
            if row.get("text")
        ]

    all_chunks.sort(key=lambda it: (int(it[1].get("page", 0)), int(it[1].get("chunk", 0))))
    return all_chunks


def select_distributed_chunks(chunks, count: int):
    """Evenly spaced sample across the paper (FAST mode)."""
    if len(chunks) <= count:
        return chunks
    if count <= 1:
        return [chunks[len(chunks) // 2]]
    idx = [round(i * (len(chunks) - 1) / (count - 1)) for i in range(count)]
    return [chunks[i] for i in sorted(set(idx))]


def get_chunks_for_current_mode(filename: str):
    """(chosen chunks, total chunks) according to settings.quality_mode."""
    all_chunks = get_all_paper_chunks(filename)
    chosen = (all_chunks if settings.quality_mode == "DEEP"
              else select_distributed_chunks(all_chunks, config.FAST_MAX_CHUNKS_PER_PAPER))
    return chosen, len(all_chunks)
