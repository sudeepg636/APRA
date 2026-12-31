"""Retrieval Agent - topic-led discovery and acquisition (spec Phase 2, section 33).

discover(topic)  -> queries -> providers (in parallel) -> merge duplicates -> mark papers already held
                 -> rank + screen with reasons -> shortlist. Saved as research_library/discovery/<run>.json.
acquire(run, picks) -> only after the user approved the picks: download permitted open-access PDFs,
                 keep metadata-only records for the rest, then the caller indexes the new PDFs.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional, Sequence

from pydantic import Field

from apra import config
from apra.schemas.common import Contract, new_id, utc_now
from apra.schemas.documents import DiscoveredWork, ProviderSearchResult
from apra.tools.acquisition import library
from apra.tools.acquisition.pdf_downloader import DownloadResult, acquire as acquire_one
from apra.tools.discovery.providers import DEFAULT_PROVIDERS, PROVIDERS
from apra.tools.discovery.query_planner import SearchStrategy, plan_queries
from apra.tools.discovery.screening import Criteria, merge, rank

PER_QUERY = 10


class DiscoveryRun(Contract):
    run_id: str = Field(default_factory=lambda: new_id("DSC"))
    topic: str
    criteria: Criteria
    strategy: SearchStrategy
    provider_results: List[dict] = Field(default_factory=list)   # provider, query, status, count, error
    works: List[DiscoveredWork] = Field(default_factory=list)    # every merged work, ranked, with decisions
    shortlist: List[str] = Field(default_factory=list)            # keys, in the order shown to the user
    created_at: str = Field(default_factory=utc_now)

    def shortlisted(self) -> List[DiscoveredWork]:
        by = {w.key: w for w in self.works}
        return [by[k] for k in self.shortlist if k in by]

    def save(self) -> None:
        d = config.LIBRARY_DIR / "discovery"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{self.run_id}.json").write_text(self.model_dump_json(indent=2), encoding="utf-8")


def _embedder() -> Optional[Callable[[str], list]]:
    try:
        from apra.services.embedding_service import generate_embedding
        cache: Dict[str, list] = {}

        def embed(text: str) -> list:
            if text not in cache:
                cache[text] = generate_embedding(text)
            return cache[text]
        embed("test")
        return embed
    except Exception:                              # noqa: BLE001 - Ollama off: rank on key words only
        return None


def discover(topic: str, criteria: Optional[Criteria] = None, llm=None, providers: Sequence[str] = DEFAULT_PROVIDERS,
             search: Optional[Dict[str, Callable[..., ProviderSearchResult]]] = None, embed="auto",
             log: Callable[..., None] = print, save: bool = True) -> DiscoveryRun:
    criteria = criteria or Criteria()
    strategy = plan_queries(topic, llm=llm, log=log)
    log(f"Search queries: {'; '.join(strategy.queries)}")
    search = search or PROVIDERS
    jobs = [(p, q) for q in strategy.queries for p in providers if p in search]
    log(f"Searching {', '.join(p for p in providers if p in search)} ({len(jobs)} searches)...")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda j: search[j[0]](j[1], PER_QUERY, criteria.from_year,
                                                      criteria.open_access_only), jobs))
    summary = [{"provider": r.provider, "query": r.query, "status": r.status, "count": r.result_count,
                "error": r.error} for r in results]
    for prov in dict.fromkeys(p for p, _ in jobs):
        rs = [r for r in results if r.provider == prov]
        ok = sum(r.result_count for r in rs)
        bad = {r.status for r in rs if r.status in ("error", "rate_limited")}
        log(f"  {prov}: {ok} results" + (f" ({', '.join(sorted(bad))} on {sum(r.status in bad for r in rs)} "
                                          f"of {len(rs)} searches)" if bad else ""))
    candidates = [c for r in results for c in r.candidates]
    works = library.mark_held(merge(candidates))
    log(f"{len(candidates)} hits -> {len(works)} distinct papers; ranking...")
    emb = _embedder() if embed == "auto" else embed
    works = rank(works, strategy.key_terms, strategy.phrase, criteria, embed=emb)
    shortlist = [w.key for w in works if w.decision and w.decision.include][:criteria.shortlist_size]
    run = DiscoveryRun(topic=strategy.topic, criteria=criteria, strategy=strategy, provider_results=summary,
                       works=works, shortlist=shortlist)
    if save:
        run.save()
    return run


def acquire(run: DiscoveryRun, picks: Sequence[int], log: Callable[..., None] = print,
            fetch=None) -> List[DownloadResult]:
    """picks are 1-based positions in the shortlist the user approved."""
    chosen = [run.shortlisted()[i - 1] for i in picks if 1 <= i <= len(run.shortlist)]
    out = []
    for n, w in enumerate(chosen, 1):
        log(f"[{n}/{len(chosen)}] {w.title[:70]}...")
        out.append(acquire_one(w, topic=run.topic, fetch=fetch))
    for w in run.shortlisted():                    # shown but not chosen: remembered as candidates only
        if w not in chosen:
            library.save_record(library.record_for(w, "candidate"), run.topic)
    log_path = config.LIBRARY_DIR / "discovery" / f"{run.run_id}.acquisition.json"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps([r.model_dump() for r in out], indent=2), encoding="utf-8")
    return out
