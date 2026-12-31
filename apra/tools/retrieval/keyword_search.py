"""In-memory BM25 over the Chroma collection (rebuilt when the chunk count changes)."""
from __future__ import annotations

import math
from typing import Dict, List, Tuple

from apra.storage.chroma_store import get_collection
from apra.utils.text import tokenize

_BM25: dict = {"count": -1}
_PAGE = 400


def load_bm25() -> dict:
    collection = get_collection()
    n = collection.count()
    if _BM25.get("count") == n:
        return _BM25
    ids, docs, metas, offset = [], [], [], 0
    while True:
        res = collection.get(include=["documents", "metadatas"], limit=_PAGE, offset=offset)
        batch = res.get("documents") or []
        ids += res.get("ids") or []
        docs += batch
        metas += res.get("metadatas") or []
        if len(batch) < _PAGE:
            break
        offset += _PAGE

    tfs, df = [], {}
    for doc in docs:
        tf: Dict[str, int] = {}
        for w in tokenize(doc):
            tf[w] = tf.get(w, 0) + 1
        tfs.append(tf)
        for w in tf:
            df[w] = df.get(w, 0) + 1

    lens = [sum(tf.values()) for tf in tfs]
    _BM25.update(count=n, ids=ids, docs=docs, metas=metas, tfs=tfs, lens=lens, df=df,
                 avgdl=(sum(lens) / max(len(lens), 1)) or 1.0,
                 pos={cid: i for i, cid in enumerate(ids)})
    return _BM25


def bm25_rank(query: str, limit: int = 20, k1: float = 1.5, b: float = 0.75) -> List[Tuple[float, int]]:
    """[(score, index into _BM25 arrays)], best first."""
    index = load_bm25()
    terms, n_docs, scored = tokenize(query), len(index["tfs"]), []
    for idx, tf in enumerate(index["tfs"]):
        score = 0.0
        for w in terms:
            if w in tf:
                df = index["df"][w]
                idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
                score += idf * tf[w] * (k1 + 1.0) / (
                    tf[w] + k1 * (1.0 - b + b * index["lens"][idx] / index["avgdl"]))
        if score > 0:
            scored.append((score, idx))
    scored.sort(reverse=True)
    return scored[:limit]
