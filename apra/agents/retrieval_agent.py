"""Agent 2 - Retrieval Agent (spec 5.2), the parts Stage F needs: search the local library and check
which papers are available. Discovery and download (Stage G) come later.

Results are typed passages with source ids made by Python; similarity scores explain the ranking and
are never treated as evidence of support.
"""
from __future__ import annotations

from typing import List, Optional, Sequence

from apra.schemas.evidence import RetrievedPassage

TOPIC_MAX_DISTANCE = 0.50     # between the measured groups (papers <= 0.473, chat >= 0.544)


class RetrievalAgent:
    def search(self, query: str, top_k: int = 6, papers: Optional[Sequence[str]] = None) -> List[RetrievedPassage]:
        from apra.tools.retrieval.hybrid_search import hybrid_search
        hits = hybrid_search(query, top_k=top_k, filenames=list(papers) or None if papers else None)
        # drop near-identical passages (overlapping chunks), keep order
        out, seen = [], set()
        for p in hits:
            key = (p.filename, p.page_number, p.text[:120])
            if key not in seen:
                seen.add(key)
                out.append(p)
        return out

    def covers(self, text: str) -> bool:
        """Does the library use this question's distinctive terms? (vocabulary only, no documents read)
        One long term in 2+ chunks ("promiscuous"), or two terms in 2+ chunks each."""
        import re
        from apra.tools.retrieval.keyword_search import load_bm25
        try:
            df = load_bm25()["df"]
        except Exception:                    # noqa: BLE001 - no index
            return False
        terms = {w for w in re.findall(r"[a-z][a-z0-9-]{4,}", text.lower())}
        hits = [w for w in terms if df.get(w, 0) >= 2]
        return any(len(w) >= 7 for w in hits) or len(hits) >= 2

    def closeness(self, text: str) -> float:
        """Cosine distance from the message to the nearest indexed passage (lower = closer).
        Measured: questions about the papers 0.11-0.47, general chat 0.54-0.87."""
        from apra.services.embedding_service import generate_embedding
        from apra.storage.chroma_store import get_collection
        res = get_collection().query(query_embeddings=[generate_embedding(text)], n_results=1, include=["distances"])
        d = (res.get("distances") or [[]])[0]
        return float(d[0]) if d else 1.0

    def on_topic(self, text: str) -> bool:
        return self.closeness(text) < TOPIC_MAX_DISTANCE

    _reps: dict = {}

    def relevance(self, topic: str, papers: Optional[Sequence[str]] = None) -> dict:
        """{filename: cosine similarity} between the topic and each paper (title + opening passages).
        Measured on this library: papers on the topic score 0.5-0.75, unrelated papers below 0.15."""
        import math
        from apra.reports.bibliography import references
        from apra.services.embedding_service import generate_embedding
        from apra.tools.retrieval.corpus import get_all_paper_chunks

        def cos(a, b):
            return sum(x * y for x, y in zip(a, b)) / math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
        papers = list(papers or self.library())
        for e in references([p for p in papers if p not in self._reps]):
            text = " ".join(t for t, _ in get_all_paper_chunks(e.filename)[:2])
            self._reps[e.filename] = generate_embedding(f"{e.title or e.filename}. {text}"[:1400])
        v = generate_embedding(topic)
        return {p: round(cos(v, self._reps[p]), 3) for p in papers}

    def library(self) -> List[str]:
        from apra.tools.retrieval.corpus import known_papers
        return known_papers()

    def check_library(self, papers: Sequence[str] = (), min_papers: int = 1) -> dict:
        lib = self.library()
        missing = [p for p in papers if p not in lib]
        scope = list(papers) if papers else lib
        return {"library": lib, "scope": [p for p in scope if p in lib], "missing": missing,
                "ok": not missing and len([p for p in scope if p in lib]) >= min_papers}
