"""Hybrid retrieval: dense (Chroma) + BM25, fused with reciprocal-rank fusion.

`hybrid_search` returns typed RetrievedPassage objects for agents.
`search_research_papers` is the text view of the same results for the chat tool.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Sequence

from apra import config

from apra.schemas.evidence import RetrievedPassage
from apra.services.embedding_service import generate_embedding
from apra.services.llm_service import format_ollama_error
from apra.storage.chroma_store import get_collection
from apra.storage.evidence_store import get_evidence_store
from apra.tools.evidence.provenance import canonical_source_id, document_id_for
from apra.tools.retrieval.keyword_search import bm25_rank, load_bm25

RRF_K = 60.0
CANDIDATE_POOL = 20


class NoIndexError(RuntimeError):
    """Nothing is indexed yet."""


def hybrid_search(query: str, top_k: int = 5,
                  filenames: Optional[Sequence[str]] = None) -> List[RetrievedPassage]:
    """Top passages for `query`, optionally restricted to some papers.

    Raises ValueError for an empty query, NoIndexError when nothing is indexed and
    RuntimeError when Ollama (embeddings) is unavailable.
    """
    if not query or not query.strip():
        raise ValueError("Empty search query.")
    collection = get_collection()
    if collection.count() == 0:
        raise NoIndexError("No research papers are indexed in ChromaDB yet.")
    allowed = set(filenames) if filenames else None

    index = load_bm25()
    dense_kwargs = {}
    rerank_on = os.getenv("APRA_RERANK", "1") != "0"
    pool = max(CANDIDATE_POOL, config.RERANK_POOL) if rerank_on else CANDIDATE_POOL
    if allowed:
        dense_kwargs["where"] = {"filename": {"$in": sorted(allowed)}}
    dense = collection.query(
        query_embeddings=[generate_embedding(query)],
        n_results=min(pool, collection.count()),
        include=["documents", "metadatas", "distances"],
        **dense_kwargs,
    )
    dense_ids = (dense.get("ids") or [[]])[0]
    dense_dist = dict(zip(dense_ids, (dense.get("distances") or [[]])[0]))

    if allowed:
        ranked = bm25_rank(query, len(index["ids"]))
        bm25 = [(s, i) for s, i in ranked
                if (index["metas"][i] or {}).get("filename") in allowed][:pool]
    else:
        bm25 = bm25_rank(query, pool)
    bm25_ids = [index["ids"][idx] for _, idx in bm25]
    bm25_score = {index["ids"][idx]: s for s, idx in bm25}

    fused: Dict[str, float] = {}
    for ranked_ids in (dense_ids, bm25_ids):
        for rank, cid in enumerate(ranked_ids, start=1):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank)

    order = sorted(fused, key=fused.get, reverse=True)
    reranked = rerank(query, order[:config.RERANK_POOL], index) if rerank_on else {}
    if reranked:
        order = sorted(order[:config.RERANK_POOL], key=reranked.get, reverse=True)
    best = order[: max(1, int(top_k))]
    store, out = get_evidence_store(), []
    for n, cid in enumerate(best, start=1):
        idx = index["pos"][cid]
        doc, meta = index["docs"][idx], index["metas"][idx] or {}
        filename = meta.get("filename", "Unknown")
        rec = store.register_sources(filename, [(doc, meta)])[0]
        page, chunk = int(meta.get("page", 0)), int(meta.get("chunk", 0))
        dist = dense_dist.get(cid)
        out.append(RetrievedPassage(
            rank=n,
            source_id=rec["source_id"],
            canonical_id=canonical_source_id(filename, page, chunk),
            document_id=document_id_for(filename),
            filename=filename,
            page_number=page,
            chunk_index=chunk,
            section_heading=meta.get("section_path") or None,
            text=doc,
            vector_distance=None if dist is None else float(dist),
            keyword_score=bm25_score.get(cid),
            rerank_score=reranked.get(cid),
            fused_score=fused[cid],
            retrieval_methods=[m for m, hit in (("dense", cid in dense_dist), ("bm25", cid in bm25_score)) if hit],
        ))
    return out


_reranker: dict = {}


def rerank(query: str, ids: List[str], index: dict) -> Dict[str, float]:
    """{chunk id: relevance} from the cross-encoder; {} when it cannot load (the fused order is kept)."""
    if not ids or _reranker.get("failed"):
        return {}
    try:
        if "model" not in _reranker:
            from sentence_transformers import CrossEncoder
            _reranker["model"] = CrossEncoder(config.RERANK_MODEL, device="cpu")
        docs = [index["docs"][index["pos"][c]][:2000] for c in ids]
        scores = _reranker["model"].predict([(query, d) for d in docs])
        return {c: float(sc) for c, sc in zip(ids, scores)}
    except Exception as e:                      # noqa: BLE001 - search must work without the reranker
        print(f"[reranker] unavailable ({str(e)[:120]}); using the fused order.")
        _reranker["failed"] = True
        return {}


def format_passages(passages: List[RetrievedPassage]) -> str:
    if not passages:
        return "No matching passages found."
    return "\n\n".join(
        f"RESULT {p.rank}\n"
        f"source_id: {p.source_id} ({p.canonical_id})\n"
        f"Paper: {p.filename} | Page: {p.page_number} | "
        f"Chunk: {p.chunk_index} | Section: {p.section_heading or 'n/a'}\n"
        f"vector_distance: {'n/a' if p.vector_distance is None else f'{p.vector_distance:.4f}'} | "
        f"keyword_score: {(p.keyword_score or 0.0):.3f} | fused_rrf: {p.fused_score:.4f}\n"
        f"Content:\n{p.text}"
        for p in passages
    )


def search_research_papers(query: str, top_k: int = 5) -> str:
    """Text view for the chat tool / CLI. Never raises."""
    if not query or not query.strip():
        return "Please enter a search question."
    try:
        return format_passages(hybrid_search(query, top_k))
    except NoIndexError:
        return "No research papers are indexed in ChromaDB yet. Run option 1 first."
    except Exception as error:
        return f"Research search failed:\n{format_ollama_error(error)}"
