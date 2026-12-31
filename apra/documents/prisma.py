"""PRISMA 2020 counts for a systematic review, read from APRA's own discovery logs (Stage G).

Which searches belong to a review: every saved discovery run that downloaded one of the included papers,
plus the runs on the same topic. Papers that reached the library some other way (the user's own PDFs) are
'identified via other methods', as PRISMA 2020 asks. Nothing is estimated: every count is read from a log.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Optional

_STOP = {"a", "an", "the", "of", "on", "in", "for", "and", "or", "with", "to", "by", "via", "review", "survey",
         "systematic", "literature", "paper", "papers", "study", "studies", "research"}


_NAMES = {"arxiv": "arXiv", "openalex": "OpenAlex", "semantic_scholar": "Semantic Scholar", "crossref": "Crossref",
          "core": "CORE", "pubmed": "PubMed", "europe_pmc": "Europe PMC", "dblp": "DBLP"}


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _STOP and len(w) > 1}


def _reason(text: str) -> str:
    """'low relevance score 0.27 (needs 0.35)' -> 'low relevance score'."""
    t = re.sub(r"\s*\(.*?\)", "", text or "").strip()
    return re.sub(r"\s+\d+(\.\d+)?$", "", t).strip() or "other"


def load_runs(folder: Path) -> List[dict]:
    runs = []
    for f in sorted(folder.glob("DSC-*.json")):
        if f.name.endswith(".acquisition.json"):
            continue
        try:
            run = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        acq = f.with_name(f.stem + ".acquisition.json")
        try:
            run["_acquired"] = json.loads(acq.read_text(encoding="utf-8")) if acq.exists() else []
        except (OSError, ValueError):
            run["_acquired"] = []
        runs.append(run)
    return runs


def prisma_counts(papers: Iterable[str], topic: str = "", runs: Optional[List[dict]] = None,
                  folder: Optional[Path] = None) -> Optional[Dict[str, object]]:
    """The PRISMA numbers for the papers in a review, or None when no saved search relates to them."""
    papers = list(papers)
    if runs is None:
        from apra import config
        runs = load_runs(folder or (config.LIBRARY_DIR / "discovery"))
    want = _words(topic)
    chosen = []
    for r in runs:
        got = {a.get("filename") for a in r.get("_acquired", []) if a.get("filename")}
        same_topic = bool(want) and len(want & _words(r.get("topic", ""))) / len(want) >= 0.6
        if got & set(papers) or same_topic:
            chosen.append(r)
    if not chosen:
        return None
    works: Dict[str, dict] = {}
    for r in chosen:
        for w in r.get("works", []):
            works.setdefault(w["key"], w)
    identified = sum(p.get("count") or 0 for r in chosen for p in r.get("provider_results", []))
    excluded = [w for w in works.values() if w.get("decision") and not w["decision"].get("include")]
    passed = [w for w in works.values() if w.get("decision") and w["decision"].get("include")]
    shortlist = list(dict.fromkeys(k for r in chosen for k in r.get("shortlist", [])))
    acquired = [a for r in chosen for a in r.get("_acquired", [])]
    retrieved = [a for a in acquired if a.get("status") in ("downloaded", "already_in_library")]
    from_search = sorted({a["filename"] for a in retrieved if a.get("filename") in papers})
    reasons = Counter(_reason(w["decision"]["reasons"][0]) for w in excluded if w["decision"].get("reasons"))
    return {
        "runs": [r.get("run_id", "") for r in chosen],
        "topics": list(dict.fromkeys(r.get("topic", "") for r in chosen)),
        "sources": sorted({_NAMES.get(p["provider"], p["provider"]) for r in chosen
                           for p in r.get("provider_results", []) if (p.get("count") or 0) > 0}),
        "queries": list(dict.fromkeys(q for r in chosen for q in r.get("strategy", {}).get("queries", []))),
        "dates": sorted({(r.get("created_at") or "")[:10] for r in chosen if r.get("created_at")}),
        "identified": identified,
        "duplicates_removed": max(0, identified - len(works)),
        "screened": len(works),
        "excluded": len(excluded),
        "exclusion_reasons": reasons.most_common(3),
        "passed_screening": len(passed),
        "shortlisted": len(shortlist),
        "sought": len(acquired),
        "not_retrieved": len(acquired) - len(retrieved),
        "retrieved": len(retrieved),
        "retrieved_not_included": len({a.get("filename") for a in retrieved} - set(papers)),
        "included_from_search": len(from_search),
        "other_sources": len(papers) - len(from_search),
        "included": len(papers),
    }
