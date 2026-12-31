"""Scholarly provider adapters (spec 33.6). Each returns a ProviderSearchResult, also when it fails.

  openalex          - works, abstracts, citations, open-access PDF locations (no key needed)
  arxiv             - preprints; every arXiv paper has a free PDF
  semantic_scholar  - optional: without an API key (SEMANTIC_SCHOLAR_API_KEY) it usually answers 429
  crossref          - DOI metadata; never used as a full-text source (its links are publisher pages)

Checked from this computer on 2026-12-07: OpenAlex, arXiv and Crossref answered; Semantic Scholar 429.
Endpoints and limits can change: they are module constants, not spread through the code.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Callable, Dict, List, Optional

from apra.schemas.common import FullTextState
from apra.schemas.documents import CandidatePaper, ProviderSearchResult
from apra.tools.discovery.http import RateLimited, _Spacing, env, fetch, fetch_json

OPENALEX_URL = "https://api.openalex.org/works"
ARXIV_URL = "https://export.arxiv.org/api/query"
S2_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
CROSSREF_URL = "https://api.crossref.org/works"
_ARXIV_SPACING = _Spacing(3.0)                     # arXiv API terms: one request every 3 seconds
_S2_SPACING = _Spacing(1.1)


def _result(provider: str, query: str, call: Callable[[], List[CandidatePaper]]) -> ProviderSearchResult:
    try:
        found = call()
    except RateLimited as e:
        return ProviderSearchResult(provider=provider, query=query, status="rate_limited", error=str(e))
    except Exception as e:                         # noqa: BLE001 - recorded, never raised (spec 38.4)
        return ProviderSearchResult(provider=provider, query=query, status="error",
                                    error=f"{type(e).__name__}: {str(e)[:160]}")
    return ProviderSearchResult(provider=provider, query=query, status="ok" if found else "empty",
                                result_count=len(found), candidates=found)


def _names(names) -> List[str]:
    """Real person names only: providers sometimes list '2026' or '' as an author."""
    return [n.strip() for n in names if n and re.search(r"[^\W\d_]{2}", n)][:12]


def _year(v) -> Optional[int]:
    m = re.search(r"\b(19|20)\d{2}\b", str(v or ""))
    return int(m.group(0)) if m else None


# ------------------------------------------------------------------ OpenAlex
def _abstract(inverted: Optional[dict]) -> Optional[str]:
    if not inverted:
        return None
    words = sorted((pos, w) for w, places in inverted.items() for pos in places)
    return " ".join(w for _, w in words) or None


def openalex_work(w: dict, query: str) -> Optional[CandidatePaper]:
    title = w.get("display_name") or w.get("title")
    if not title:
        return None
    oa = w.get("open_access") or {}
    best = w.get("best_oa_location") or {}
    primary = w.get("primary_location") or {}
    pdf = best.get("pdf_url") if oa.get("is_oa") else None
    ids = w.get("ids") or {}
    return CandidatePaper(
        provider="openalex", provider_id=str(w.get("id", "")).rsplit("/", 1)[-1] or title[:40], title=title,
        authors=_names(a.get("author", {}).get("display_name", "") for a in (w.get("authorships") or [])),
        publication_year=w.get("publication_year"), publication_date=w.get("publication_date"),
        venue=((primary.get("source") or {}).get("display_name")), doi=w.get("doi"),
        abstract=_abstract(w.get("abstract_inverted_index")),
        keywords=[k.get("display_name", "") for k in (w.get("keywords") or [])][:8],
        work_type=w.get("type"), citation_count=w.get("cited_by_count"), is_open_access=bool(oa.get("is_oa")),
        pdf_url=pdf if pdf and pdf.startswith("http") else None,
        landing_url=primary.get("landing_page_url") or oa.get("oa_url") or ids.get("doi"),
        license=best.get("license"), query=query,
        full_text_state=FullTextState.OPEN_ACCESS_LINK if pdf else FullTextState.ABSTRACT_ONLY
        if w.get("abstract_inverted_index") else FullTextState.METADATA_ONLY)


def search_openalex(query: str, limit: int = 10, from_year: Optional[int] = None,
                    oa_only: bool = False) -> ProviderSearchResult:
    filters = []
    if from_year:
        filters.append(f"from_publication_date:{from_year}-01-01")
    if oa_only:
        filters.append("is_oa:true")
    params = {"search": query, "per-page": limit,
              "select": "id,doi,display_name,publication_year,publication_date,authorships,primary_location,"
                        "best_oa_location,open_access,abstract_inverted_index,cited_by_count,type,keywords,ids"}
    if filters:
        params["filter"] = ",".join(filters)
    key = env("OPENALEX_API_KEY")
    if key:
        params["api_key"] = key

    def call():
        data = fetch_json(OPENALEX_URL, params)
        return [c for c in (openalex_work(w, query) for w in data.get("results", [])) if c]
    return _result("openalex", query, call)


# ------------------------------------------------------------------ arXiv
_A = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def arxiv_query(query: str) -> str:
    """'retrieval augmented generation' -> all:"retrieval augmented generation" (phrase);
    'dense retrieval AND question answering' -> all:"dense retrieval" AND all:"question answering"."""
    parts = [p.strip().strip('"') for p in re.split(r"\s+AND\s+", query) if p.strip()]
    if len(parts) == 1 and len(parts[0].split()) > 3:      # a long query: every key word, any order
        from apra.tools.discovery.query_planner import key_terms
        parts = [t.split("|")[0] for t in key_terms(parts[0])][:5] or parts   # 'ai|artificial ...' -> 'ai'
    return " AND ".join(f'all:"{p}"' if " " in p else f"all:{p}" for p in parts)


def parse_arxiv(xml_text: str, query: str) -> List[CandidatePaper]:
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall("a:entry", _A):
        abs_url = (e.findtext("a:id", "", _A) or "").strip()
        m = re.search(r"arxiv\.org/abs/([^\s]+?)(v\d+)?$", abs_url)
        if not m:
            continue
        aid = m.group(1)
        title = re.sub(r"\s+", " ", e.findtext("a:title", "", _A) or "").strip()
        if not title:
            continue
        pdf = next((ln.get("href") for ln in e.findall("a:link", _A) if ln.get("title") == "pdf"), None)
        out.append(CandidatePaper(
            provider="arxiv", provider_id=aid, title=title,
            authors=_names(a.findtext("a:name", "", _A) for a in e.findall("a:author", _A)),
            publication_year=_year(e.findtext("a:published", "", _A)),
            publication_date=(e.findtext("a:published", "", _A) or "")[:10] or None,
            venue=e.findtext("arxiv:journal_ref", None, _A) or "arXiv",
            doi=e.findtext("arxiv:doi", None, _A),
            abstract=re.sub(r"\s+", " ", e.findtext("a:summary", "", _A) or "").strip() or None,
            work_type="preprint", is_open_access=True,
            pdf_url=f"https://arxiv.org/pdf/{aid}" if pdf or aid else None,
            landing_url=f"https://arxiv.org/abs/{aid}", license="arXiv distribution licence (free to read)",
            query=query, full_text_state=FullTextState.OPEN_ACCESS_LINK))
    return out


def search_arxiv(query: str, limit: int = 10, from_year: Optional[int] = None,
                 oa_only: bool = False) -> ProviderSearchResult:
    q = arxiv_query(query)
    if from_year:
        q += f" AND submittedDate:[{from_year}01010000 TO 299912312359]"

    def call():
        xml = fetch(ARXIV_URL, {"search_query": q, "max_results": limit, "sortBy": "relevance"},
                    spacing=_ARXIV_SPACING).decode("utf-8")
        return parse_arxiv(xml, query)
    return _result("arxiv", query, call)


# ------------------------------------------------------------------ Semantic Scholar (optional)
def s2_paper(p: dict, query: str) -> Optional[CandidatePaper]:
    if not p.get("title"):
        return None
    ext = p.get("externalIds") or {}
    pdf = (p.get("openAccessPdf") or {}).get("url") or None
    return CandidatePaper(
        provider="semantic_scholar", provider_id=p.get("paperId") or p["title"][:40], title=p["title"],
        authors=_names(a.get("name", "") for a in (p.get("authors") or [])), publication_year=p.get("year"),
        venue=p.get("venue") or None, doi=ext.get("DOI"), abstract=p.get("abstract"),
        citation_count=p.get("citationCount"), is_open_access=bool(p.get("isOpenAccess")),
        pdf_url=pdf if pdf and pdf.startswith("http") else None,
        landing_url=f"https://www.semanticscholar.org/paper/{p.get('paperId')}" if p.get("paperId") else None,
        query=query, full_text_state=FullTextState.OPEN_ACCESS_LINK if pdf else FullTextState.ABSTRACT_ONLY
        if p.get("abstract") else FullTextState.METADATA_ONLY)


def search_semantic_scholar(query: str, limit: int = 10, from_year: Optional[int] = None,
                            oa_only: bool = False) -> ProviderSearchResult:
    params = {"query": query, "limit": limit,
              "fields": "title,year,externalIds,openAccessPdf,isOpenAccess,citationCount,abstract,authors,venue"}
    if from_year:
        params["year"] = f"{from_year}-"
    if oa_only:
        params["openAccessPdf"] = ""
    key = env("SEMANTIC_SCHOLAR_API_KEY")

    def call():
        data = fetch_json(S2_URL, params, retries=1 if not key else 2, headers={"x-api-key": key} if key else None,
                          spacing=_S2_SPACING)
        return [c for c in (s2_paper(p, query) for p in data.get("data") or []) if c]
    return _result("semantic_scholar", query, call)


# ------------------------------------------------------------------ Crossref (metadata only)
def crossref_item(it: dict, query: str) -> Optional[CandidatePaper]:
    title = " ".join(it.get("title") or []).strip()
    if not title:
        return None
    issued = ((it.get("issued") or {}).get("date-parts") or [[None]])[0]
    abstract = re.sub(r"<[^>]+>", " ", it.get("abstract") or "")
    return CandidatePaper(
        provider="crossref", provider_id=it.get("DOI") or title[:40], title=title,
        authors=_names(" ".join(x for x in (a.get("given"), a.get("family")) if x) for a in (it.get("author") or [])),
        publication_year=issued[0] if issued and issued[0] else None,
        venue=" ".join(it.get("container-title") or []) or None, doi=it.get("DOI"),
        abstract=re.sub(r"\s+", " ", abstract).strip() or None, work_type=it.get("type"),
        citation_count=it.get("is-referenced-by-count"), landing_url=it.get("URL"), query=query,
        license=((it.get("license") or [{}])[0]).get("URL"))


def search_crossref(query: str, limit: int = 10, from_year: Optional[int] = None,
                    oa_only: bool = False) -> ProviderSearchResult:
    params = {"query.bibliographic": query, "rows": limit,
              "select": "DOI,title,author,issued,container-title,abstract,type,is-referenced-by-count,URL,license"}
    if from_year:
        params["filter"] = f"from-pub-date:{from_year}"

    def call():
        data = fetch_json(CROSSREF_URL, params)
        return [c for c in (crossref_item(i, query) for i in (data.get("message") or {}).get("items", [])) if c]
    return _result("crossref", query, call)


PROVIDERS: Dict[str, Callable[..., ProviderSearchResult]] = {
    "openalex": search_openalex,
    "arxiv": search_arxiv,
    "semantic_scholar": search_semantic_scholar,
    "crossref": search_crossref,
}
# Crossref is off by default: it repeats OpenAlex's records without open-access locations or abstracts
DEFAULT_PROVIDERS = ("openalex", "arxiv", "semantic_scholar")
