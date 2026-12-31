"""Documents and discovery contracts.

  * SourceDocument      (spec 7.2)  - a paper/page APRA holds or knows about
  * CandidatePaper      (spec 33.2) - a search hit from a scholarly provider, not yet accepted
  * ProviderSearchResult (spec 38.4) - what one provider search returned, even when zero hits
  * ScreeningDecision   (spec 38.4) - include/exclude with a recorded reason
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from pydantic import Field, field_validator, model_validator

from apra.schemas.common import Contract, FullTextState, utc_now

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def normalize_doi(value: Optional[str]) -> Optional[str]:
    """'https://doi.org/10.1/ABC' -> '10.1/abc'. Deterministic, no LLM (spec 39.4)."""
    if not value:
        return None
    v = value.strip().lower()
    v = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", v)
    return v if _DOI_RE.match(v) else None


def normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", title.lower())).strip()


class SourceDocument(Contract):
    document_id: str
    source_type: str = "local_pdf"                 # local_pdf | web_page | academic_record
    title: Optional[str] = None
    filename: Optional[str] = None
    canonical_url: Optional[str] = None
    doi: Optional[str] = None
    authors: List[str] = Field(default_factory=list)
    publication_year: Optional[int] = None
    page_count: Optional[int] = None
    full_text_available: bool = False
    extraction_status: str = "unknown"            # manifest status: indexed, no_extractable_text, failed, ...
    file_sha256: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("doi")
    @classmethod
    def _norm_doi(cls, v: Optional[str]) -> Optional[str]:
        return normalize_doi(v) if v else None

    @classmethod
    def from_manifest(cls, manifest: dict) -> "SourceDocument":
        """Build from an ingestion manifest (research_library/manifests/*.manifest.json)."""
        from apra.tools.evidence.provenance import document_id_for
        fn = manifest["filename"]
        keep = ("chunks", "low_text_pages", "ocr_pages", "pages_without_indexed_text", "chunks_page_unverified",
                "extraction_version", "embedding_model", "indexed_at", "warnings")
        return cls(
            document_id=document_id_for(fn),
            filename=fn,
            title=manifest.get("title"),
            page_count=manifest.get("page_count"),
            full_text_available=manifest.get("status") in ("indexed", "reused_stored_sources"),
            extraction_status=manifest.get("status", "unknown"),
            file_sha256=manifest.get("file_sha256"),
            metadata={k: manifest[k] for k in keep if k in manifest},
        )


class CandidatePaper(Contract):
    """One scholarly search hit. A candidate is NOT accepted as relevant or good (spec 33.1)."""
    provider: str                                  # arxiv | semantic_scholar | openalex | crossref
    provider_id: str                               # provider's own id
    title: str
    authors: List[str] = Field(default_factory=list)
    publication_year: Optional[int] = None
    publication_date: Optional[str] = None
    venue: Optional[str] = None                    # journal / conference / preprint server
    doi: Optional[str] = None
    abstract: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)
    work_type: Optional[str] = None
    citation_count: Optional[int] = None
    is_open_access: Optional[bool] = None
    pdf_url: Optional[str] = None                  # lawful open-access location only
    landing_url: Optional[str] = None
    license: Optional[str] = None
    query: str                                     # exact query that found it (reproducibility)
    retrieved_at: str = Field(default_factory=utc_now)
    full_text_state: FullTextState = FullTextState.METADATA_ONLY

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, v: str) -> str:
        v = re.sub(r"\s+", " ", v).strip()
        if not v:
            raise ValueError("candidate title is empty")
        return v

    @field_validator("doi")
    @classmethod
    def _norm_doi(cls, v: Optional[str]) -> Optional[str]:
        return normalize_doi(v) if v else None

    @property
    def normalized_title(self) -> str:
        return normalize_title(self.title)

    @property
    def dedup_key(self) -> str:
        """DOI when known, else normalized title + year (spec 33.5)."""
        return f"doi:{self.doi}" if self.doi else f"title:{self.normalized_title}|{self.publication_year or ''}"

    @model_validator(mode="after")
    def _downloaded_needs_url(self):
        if self.full_text_state in (FullTextState.DOWNLOADED, FullTextState.OPEN_ACCESS_LINK) and not self.pdf_url:
            raise ValueError(f"full_text_state={self.full_text_state.value} requires pdf_url")
        return self


class ProviderSearchResult(Contract):
    """One provider query, recorded even when it fails or finds nothing (spec 38.4)."""
    provider: str
    query: str
    status: str                                    # ok | empty | error | rate_limited
    result_count: int = 0
    exhausted: bool = True                         # no further pages available
    error: Optional[str] = None
    candidates: List[CandidatePaper] = Field(default_factory=list)
    searched_at: str = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _consistent(self):
        if self.status == "error" and not self.error:
            raise ValueError("status=error needs an error message")
        if self.result_count < len(self.candidates):
            raise ValueError("result_count is smaller than the number of candidates returned")
        return self


class ScreeningDecision(Contract):
    dedup_key: str
    include: bool
    score: Optional[float] = None
    reasons: List[str]                             # why included / excluded - required
    criteria: List[str] = Field(default_factory=list)
    reviewer: str = "auto"                         # auto | llm | human

    @field_validator("reasons")
    @classmethod
    def _need_reason(cls, v: List[str]) -> List[str]:
        v = [r.strip() for r in v if r and r.strip()]
        if not v:
            raise ValueError("a screening decision must record at least one reason")
        return v


class PdfLocation(Contract):
    """One place a paper's full text may legally be fetched from, and who said so."""
    provider: str
    url: str
    license: Optional[str] = None
    version: Optional[str] = None                  # preprint | accepted | published, when the provider says


class DiscoveredWork(Contract):
    """One paper after merging the providers' duplicate hits (spec 33.3, 33.5). Provenance is kept:
    every provider id, every query that found it and every open-access location."""
    key: str                                       # dedup key (doi:..., arxiv:..., title:...)
    title: str
    authors: List[str] = Field(default_factory=list)
    publication_year: Optional[int] = None
    venue: Optional[str] = None
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    abstract: Optional[str] = None
    citation_count: Optional[int] = None
    work_type: Optional[str] = None
    landing_url: Optional[str] = None
    is_open_access: bool = False
    pdf_locations: List[PdfLocation] = Field(default_factory=list)
    providers: List[str] = Field(default_factory=list)
    provider_ids: Dict[str, str] = Field(default_factory=dict)
    queries: List[str] = Field(default_factory=list)
    score: float = 0.0
    score_parts: Dict[str, float] = Field(default_factory=dict)
    decision: Optional[ScreeningDecision] = None
    in_library: Optional[str] = None               # filename already held in research_library/papers

    @field_validator("doi")
    @classmethod
    def _norm_doi(cls, v: Optional[str]) -> Optional[str]:
        return normalize_doi(v) if v else None

    @property
    def full_text_state(self) -> FullTextState:
        if self.in_library:
            return FullTextState.DOWNLOADED
        if self.pdf_locations:
            return FullTextState.OPEN_ACCESS_LINK
        return FullTextState.ABSTRACT_ONLY if self.abstract else FullTextState.METADATA_ONLY
