"""Evidence data contracts (spec 7.3, 7.4, 9.5). Agents exchange these, never raw strings."""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from apra.schemas.common import Contract, clean_source_ids, idempotency_key, utc_now

FACT_CATEGORIES = ("objective", "problem", "methodology", "algorithms", "dataset",
                   "metrics", "results", "advantages", "limitations", "future_work")
FACT_SCOPES = ("this_paper", "related_work", "unclear")
FACT_STATUSES = ("proposed", "implemented", "evaluated", "background", "unclear")


class SourceRecord(BaseModel):
    """One registered passage, exactly as stored in the source registry."""
    model_config = ConfigDict(frozen=True)

    source_id: str                 # run-local short id, e.g. S00012 (registry primary key)
    canonical_id: str              # SRC-DOC1A2B-P0005-C0012-SPAN01
    document_id: str
    filename: str
    page_number: int
    chunk_index: int
    text: str
    content_hash: str


class RetrievedPassage(BaseModel):
    """A search hit. Scores explain the ranking; they are NOT evidence of support."""
    model_config = ConfigDict(frozen=True)

    rank: int
    source_id: str
    canonical_id: str
    document_id: str
    filename: str
    page_number: int
    chunk_index: int
    section_heading: Optional[str] = None
    text: str
    vector_distance: Optional[float] = None      # cosine distance, lower = closer; None = not in dense pool
    keyword_score: Optional[float] = None         # BM25; None = not in keyword pool
    rerank_score: Optional[float] = None          # reserved for a reranker
    fused_score: float                            # reciprocal-rank fusion score
    retrieval_methods: List[str] = Field(default_factory=list)   # "dense", "bm25"


class EvidenceItem(Contract):
    """A registered passage as used in one project (spec 7.3)."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str
    canonical_id: str
    document_id: str
    project_id: str = "default"
    filename: str
    page_number: Optional[int] = None
    chunk_index: Optional[int] = None
    section_heading: Optional[str] = None
    text: str
    content_hash: str
    character_start: Optional[int] = None
    character_end: Optional[int] = None
    extraction_method: str = "pymupdf-sectioned-v1"
    retrieval_methods: List[str] = Field(default_factory=list)
    retrieval_score: Optional[float] = None
    created_at: str = Field(default_factory=utc_now)

    @classmethod
    def from_source(cls, rec: SourceRecord, project_id: str = "default", **kw) -> "EvidenceItem":
        return cls(source_id=rec.source_id, canonical_id=rec.canonical_id, document_id=rec.document_id,
                   project_id=project_id, filename=rec.filename, page_number=rec.page_number,
                   chunk_index=rec.chunk_index, text=rec.text, content_hash=rec.content_hash, **kw)

    @classmethod
    def from_passage(cls, hit: RetrievedPassage, content_hash: str, project_id: str = "default") -> "EvidenceItem":
        return cls(source_id=hit.source_id, canonical_id=hit.canonical_id, document_id=hit.document_id,
                   project_id=project_id, filename=hit.filename, page_number=hit.page_number,
                   chunk_index=hit.chunk_index, section_heading=hit.section_heading, text=hit.text,
                   content_hash=content_hash, retrieval_methods=list(hit.retrieval_methods),
                   retrieval_score=hit.fused_score)


class EvidenceRef(Contract):
    source_id: str
    page: int
    chunk: int
    quote: str = ""


class ExtractedFact(Contract):
    """One quote-verified fact in a paper dossier (output of extraction + build_dossier)."""
    category: str
    fact: str
    quote: str = ""
    scope: str = "unclear"
    evidence_status: str = "unclear"
    verification: str = ""                         # e.g. "exact_quote+numeric_support; status_reason=..."
    ids: List[str]
    supporting_quotes: List[str] = Field(default_factory=list)
    evidence: List[EvidenceRef] = Field(default_factory=list)
    page: int
    chunk: int
    filename: str

    @field_validator("ids")
    @classmethod
    def _ids(cls, v: List[str]) -> List[str]:
        v = clean_source_ids(v)
        if not v:
            raise ValueError("a fact must cite at least one source id")
        return v

    @field_validator("category")
    @classmethod
    def _category(cls, v: str) -> str:
        if v not in FACT_CATEGORIES:
            raise ValueError(f"unknown category {v!r}")
        return v

    @field_validator("scope")
    @classmethod
    def _scope(cls, v: str) -> str:
        if v not in FACT_SCOPES:
            raise ValueError(f"unknown scope {v!r}")
        return v

    @field_validator("evidence_status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in FACT_STATUSES:
            raise ValueError(f"unknown evidence_status {v!r}")
        return v


class ResearchFinding(Contract):
    """A statement APRA learned from the sources (spec 7.4)."""
    finding_id: str
    project_id: str = "default"
    topic: str = ""
    finding_type: str                              # fact category, or gap / comparison / ...
    statement: str
    source_ids: List[str]
    filenames: List[str] = Field(default_factory=list)
    reported_or_inferred: str = "reported"         # reported = stated by the paper; inferred = APRA's synthesis
    evidence_status: str = "unclear"               # proposed / implemented / evaluated / background / unclear
    limitations: List[str] = Field(default_factory=list)
    verification_status: str = "unverified"        # quote_verified / supported / ... / unverified

    @field_validator("source_ids")
    @classmethod
    def _ids(cls, v: List[str]) -> List[str]:
        return clean_source_ids(v)

    @field_validator("reported_or_inferred")
    @classmethod
    def _roi(cls, v: str) -> str:
        if v not in ("reported", "inferred"):
            raise ValueError("reported_or_inferred must be 'reported' or 'inferred'")
        return v

    @classmethod
    def from_fact(cls, fact: ExtractedFact, project_id: str = "default", topic: str = "") -> "ResearchFinding":
        """Facts whose quote and numbers were checked against the passage become quote_verified.

        quote_verified means: the quote is in the cited passage and the fact's numbers appear there.
        It does NOT mean the fact's wording is entailed by the quote - that is Stage D's check.
        """
        checked = fact.verification.startswith("exact_quote")
        return cls(finding_id="FND-" + idempotency_key(fact.filename, fact.category, fact.fact)[:12],
                   project_id=project_id, topic=topic, finding_type=fact.category, statement=fact.fact,
                   source_ids=fact.ids, filenames=[fact.filename], reported_or_inferred="reported",
                   evidence_status=fact.evidence_status,
                   verification_status="quote_verified" if checked else "unverified")
