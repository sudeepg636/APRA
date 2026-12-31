"""Merge duplicate hits, rank with transparent signals, apply the user's criteria (spec 33.3).

Score (0-1) = weighted mix of: key words in the title, key words in the abstract, meaning similarity
(embeddings, when available), recency and citations. Every part is stored and shown as a reason.
"""
from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Callable, Dict, List, Optional, Sequence

from pydantic import Field

from apra.schemas.common import Contract
from apra.schemas.documents import (CandidatePaper, DiscoveredWork, PdfLocation, ScreeningDecision, normalize_doi,
                                    normalize_title)

WEIGHTS = {"title": 0.30, "abstract": 0.20, "meaning": 0.30, "recency": 0.10, "citations": 0.10}
INCLUDE_MIN = 0.35
# provider order when two records disagree: published metadata first, then the preprint server
_TRUST = {"crossref": 0, "openalex": 1, "semantic_scholar": 2, "arxiv": 3}


class Criteria(Contract):
    from_year: Optional[int] = None
    to_year: Optional[int] = None
    open_access_only: bool = False
    exclude_terms: List[str] = Field(default_factory=list)
    shortlist_size: int = Field(default=8, ge=1, le=30)


# ------------------------------------------------------------------ merging
def arxiv_id_of(c: CandidatePaper) -> Optional[str]:
    if c.provider == "arxiv":
        return c.provider_id
    for v in (c.doi or "", c.pdf_url or "", c.landing_url or ""):
        m = re.search(r"(?:arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)(\d{4}\.\d{4,5})", v, re.I)
        if m:
            return m.group(1)
    return None


def _keys(c: CandidatePaper) -> List[str]:
    keys = []
    if c.doi and not c.doi.startswith("10.48550/"):   # arXiv's own DOI: use the arXiv id instead
        keys.append(f"doi:{c.doi}")
    a = arxiv_id_of(c)
    if a:
        keys.append(f"arxiv:{a}")
    keys.append(f"title:{normalize_title(c.title)}")
    return keys


def merge(candidates: Sequence[CandidatePaper]) -> List[DiscoveredWork]:
    """Group hits that share a DOI, an arXiv id or a normalized title (preprint and published version of
    one paper are one work here, with both PDF locations kept)."""
    groups: List[List[CandidatePaper]] = []
    index: Dict[str, int] = {}
    for c in candidates:
        ks = _keys(c)
        hit = next((index[k] for k in ks if k in index), None)
        if hit is None:
            groups.append([c])
            hit = len(groups) - 1
        else:
            groups[hit].append(c)
        for k in ks:
            index.setdefault(k, hit)
    return [_merge_group(g) for g in groups]


def _merge_group(g: List[CandidatePaper]) -> DiscoveredWork:
    g = sorted(g, key=lambda c: _TRUST.get(c.provider, 9))
    first = g[0]
    doi = next((c.doi for c in g if c.doi and not c.doi.startswith("10.48550/")), None) or \
        next((c.doi for c in g if c.doi), None)
    arxiv = next((a for a in (arxiv_id_of(c) for c in g) if a), None)
    locs: List[PdfLocation] = []
    for c in sorted(g, key=lambda c: 0 if c.provider == "arxiv" else 1):   # arXiv PDFs download most reliably
        if c.pdf_url and c.pdf_url not in (x.url for x in locs):
            locs.append(PdfLocation(provider=c.provider, url=c.pdf_url, license=c.license,
                                    version="preprint" if c.provider == "arxiv" else None))
    providers = list(dict.fromkeys(c.provider for c in g))
    key = f"doi:{doi}" if doi and not doi.startswith("10.48550/") else f"arxiv:{arxiv}" if arxiv \
        else f"title:{normalize_title(first.title)}"
    years = [c.publication_year for c in g if c.publication_year]
    return DiscoveredWork(
        key=key, title=max((c.title for c in g), key=lambda t: (not t.isupper(), len(t))),
        authors=max((c.authors for c in g), key=len), publication_year=min(years) if years else None,
        venue=next((c.venue for c in g if c.venue and c.venue != "arXiv"), None) or first.venue,
        doi=doi, arxiv_id=arxiv, abstract=max((c.abstract or "" for c in g), key=len) or None,
        citation_count=max((c.citation_count for c in g if c.citation_count is not None), default=None),
        work_type=first.work_type, landing_url=next((c.landing_url for c in g if c.landing_url), None),
        is_open_access=any(c.is_open_access for c in g) or bool(locs), pdf_locations=locs, providers=providers,
        provider_ids={c.provider: c.provider_id for c in g}, queries=list(dict.fromkeys(c.query for c in g)))


# ------------------------------------------------------------------ ranking
def _coverage(terms: Sequence[str], text: str) -> float:
    if not terms or not text:
        return 0.0
    low = text.lower()

    def hit(term: str) -> bool:               # 'ai|artificial intelligence': either form counts
        for alt in term.split("|"):
            if len(alt) <= 4:                 # short words whole: 'red' must not match 'reduce'
                pat = rf"\b{re.escape(alt)}\b"
            else:                             # longer ones by stem: 'generation' ~ 'generative'
                pat = rf"\b{re.escape(alt[:max(5, len(alt) - 2)])}"
            if re.search(pat.replace(r"\-", "[- ]"), low):   # 'human-in-the-loop' ~ 'human in the loop'
                return True
        return False
    return sum(1 for t in terms if hit(t)) / len(terms)


def _cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def rank(works: List[DiscoveredWork], terms: Sequence[str], topic: str, criteria: Criteria,
         embed: Optional[Callable[[str], list]] = None, now_year: Optional[int] = None) -> List[DiscoveredWork]:
    now_year = now_year or datetime.now().year
    topic_vec = None
    if embed is not None:
        try:
            topic_vec = embed(topic)
        except Exception:                          # noqa: BLE001 - meaning similarity is optional
            topic_vec = None
    out = []
    for w in works:
        parts = {"title": _coverage(terms, w.title), "abstract": _coverage(terms, w.abstract or "")}
        if topic_vec is not None:
            try:
                parts["meaning"] = max(0.0, (_cosine(topic_vec, embed(f"{w.title}. {(w.abstract or '')[:600]}"))
                                             - 0.2) / 0.6)
                parts["meaning"] = min(1.0, parts["meaning"])
            except Exception:                      # noqa: BLE001
                pass
        age = now_year - w.publication_year if w.publication_year else 10
        parts["recency"] = max(0.0, min(1.0, 1 - (age - 2) / 13))
        parts["citations"] = min(1.0, math.log10((w.citation_count or 0) + 1) / 3.5)
        total_w = sum(WEIGHTS[k] for k in parts)
        score = sum(WEIGHTS[k] * v for k, v in parts.items()) / total_w
        w = w.model_copy(update={"score": round(score, 3), "score_parts": {k: round(v, 2) for k, v in parts.items()}})
        out.append(w.model_copy(update={"decision": screen(w, criteria, terms)}))
    return sorted(out, key=lambda w: (w.decision.include, w.score), reverse=True)


def screen(w: DiscoveredWork, c: Criteria, terms: Sequence[str]) -> ScreeningDecision:
    reasons: List[str] = []
    crit = []
    if c.from_year:
        crit.append(f"from {c.from_year}")
    if c.to_year:
        crit.append(f"until {c.to_year}")
    if c.open_access_only:
        crit.append("open access only")
    crit += [f"excluding '{t}'" for t in c.exclude_terms]
    exclude = None
    text = f"{w.title} {w.abstract or ''}".lower()
    if c.from_year and w.publication_year and w.publication_year < c.from_year:
        exclude = f"published {w.publication_year}, before {c.from_year}"
    elif c.to_year and w.publication_year and w.publication_year > c.to_year:
        exclude = f"published {w.publication_year}, after {c.to_year}"
    elif c.open_access_only and not w.pdf_locations and not w.in_library:
        exclude = "no open-access PDF (you asked for open access only)"
    elif any(re.search(rf"\b{re.escape(t.lower())}", text) for t in c.exclude_terms):
        exclude = "mentions an excluded term: " + ", ".join(t for t in c.exclude_terms
                                                           if re.search(rf"\b{re.escape(t.lower())}", text))
    elif w.score_parts.get("title", 0) == 0 and w.score_parts.get("abstract", 0) < 0.5 and \
            w.score_parts.get("meaning", 0) < 0.5:
        exclude = "title and abstract share few of the topic's key words"
    elif w.score < INCLUDE_MIN and w.score_parts.get("meaning", 0) < 0.6:   # same meaning, other words: keep
        exclude = f"low relevance score {w.score:.2f} (needs {INCLUDE_MIN})"
    if exclude:
        return ScreeningDecision(dedup_key=w.key, include=False, score=w.score, reasons=[exclude], criteria=crit)
    p = w.score_parts
    if terms:
        reasons.append(f"title has {round(p['title'] * len(terms))}/{len(terms)} key words")
        if w.abstract:
            reasons.append(f"abstract has {round(p['abstract'] * len(terms))}/{len(terms)}")
    if "meaning" in p:
        reasons.append(f"meaning match {p['meaning']:.2f}")
    if w.citation_count:
        reasons.append("cited once" if w.citation_count == 1 else f"cited {w.citation_count:,} times")
    reasons.append("open-access PDF" if w.pdf_locations else "no free PDF found (metadata only)")
    return ScreeningDecision(dedup_key=w.key, include=True, score=w.score, reasons=reasons, criteria=crit)
