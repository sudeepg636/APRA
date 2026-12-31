"""Claim and VerificationResult (spec 7.5, 8.4, 15.4, 38.4)."""
from __future__ import annotations

from enum import Enum
import re
from typing import Dict, List, Optional

from pydantic import Field, field_validator, model_validator

from apra.schemas.common import (CheckStatus, Contract, SupportStatus, VerificationMethod,
                                 clean_source_ids, idempotency_key, new_id, utc_now)

_COMPARATIVE_RE = re.compile(
    r"\b(more|less|fewer|higher|lower|better|worse|faster|slower|outperform\w*|exceed\w*|"
    r"compared (to|with)|than|versus|vs\.?|superior|inferior|improv\w+ over)\b", re.I)


def _has_number(text: str) -> bool:
    from apra.utils.text import numbers_in
    return bool(numbers_in(text))


class Claim(Contract):
    """One atomic statement that a report wants to make (spec 8.4: split compound sentences)."""
    claim_id: str = ""
    text: str
    claim_type: str = "factual"                    # factual | numerical | comparative | interpretive
    source_ids: List[str] = Field(default_factory=list)
    paper_ids: List[str] = Field(default_factory=list)   # document ids the claim is about
    quote: str = ""                                # verbatim text the claim says it relies on
    claimed_page: Optional[int] = None             # page the report shows next to the claim
    category: str = ""                             # fact category / report section
    is_numerical: bool = False
    is_comparative: bool = False

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = re.sub(r"\s+", " ", v).strip()
        if not v:
            raise ValueError("claim text is empty")
        return v

    @field_validator("source_ids")
    @classmethod
    def _ids(cls, v: List[str]) -> List[str]:
        return clean_source_ids(v)

    @model_validator(mode="after")
    def _derive(self):
        # Flags are derived from the text by code: the LLM cannot switch off the stricter checks.
        object.__setattr__(self, "is_numerical", self.is_numerical or _has_number(self.text))
        object.__setattr__(self, "is_comparative",
                           self.is_comparative or bool(_COMPARATIVE_RE.search(self.text)))
        if not self.claim_id:
            object.__setattr__(self, "claim_id", "CLM-" + idempotency_key(self.text, self.source_ids)[:12])
        if self.claim_type == "factual" and self.is_numerical:
            object.__setattr__(self, "claim_type", "numerical")
        elif self.claim_type == "factual" and self.is_comparative:
            object.__setattr__(self, "claim_type", "comparative")
        return self


class VerificationResult(Contract):
    claim_id: str
    status: SupportStatus
    method: VerificationMethod
    source_ids_checked: List[str] = Field(default_factory=list)
    evidence_excerpts: List[str] = Field(default_factory=list)
    explanation: str = ""
    score: Optional[float] = None                  # NLI entailment (uncalibrated, not a probability of truth)
    checks: Dict[str, CheckStatus] = Field(default_factory=dict)   # named deterministic checks
    critical_failures: List[str] = Field(default_factory=list)     # reasons that block any report gate
    requires_manual_review: bool = False
    verifier_version: str = ""
    checked_at: str = Field(default_factory=utc_now)

    @field_validator("source_ids_checked")
    @classmethod
    def _ids(cls, v: List[str]) -> List[str]:
        return clean_source_ids(v)

    @model_validator(mode="after")
    def _rules(self):
        positive = self.status in (SupportStatus.SUPPORTED, SupportStatus.PARTIALLY_SUPPORTED)
        if positive and not self.source_ids_checked:
            raise ValueError("a supported verdict must name the source ids it checked")
        if positive and not self.evidence_excerpts:
            raise ValueError("a supported verdict must keep the evidence excerpt it relied on")
        if self.status in (SupportStatus.CONTRADICTED, SupportStatus.PARTIALLY_SUPPORTED):
            object.__setattr__(self, "requires_manual_review", True)
        return self

    @property
    def counts_as_verified(self) -> bool:
        """Only fully supported claims may appear as verified facts (spec 38.4)."""
        return self.status == SupportStatus.SUPPORTED and not self.critical_failures


class EvidenceGate(str, Enum):
    """Report-level evidence classification (spec 15.3)."""
    VERIFIED_DRAFT = "VERIFIED_DRAFT"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    REJECTED = "REJECTED"


class CitationAudit(Contract):
    """Claim-level audit of one report (spec 5.4 outputs, 38.4 Citation and Evidence Agent).

    `audit_completed` says whether the audit *ran*; `gate` says whether the *evidence* passed.
    The two are never merged (Phase 7 exit criterion).
    """
    audit_id: str = Field(default_factory=lambda: new_id("AUD"))
    subject: str = ""                              # report file or description
    verifier_version: str
    audit_completed: bool
    claims_total: int = 0
    claims_rendered: int = 0                       # claims presented as facts in the output
    status_counts: Dict[str, int] = Field(default_factory=dict)
    method_counts: Dict[str, int] = Field(default_factory=dict)
    critical_failures: List[str] = Field(default_factory=list)
    review_items: List[str] = Field(default_factory=list)
    source_inconsistencies: List[str] = Field(default_factory=list)
    withheld_claims: List[str] = Field(default_factory=list)   # not shown as facts, with reason
    gate: EvidenceGate
    gate_reasons: List[str] = Field(default_factory=list)
    results: List[VerificationResult] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _gate_rules(self):
        if self.gate == EvidenceGate.VERIFIED_DRAFT and (self.critical_failures or not self.audit_completed):
            raise ValueError("VERIFIED_DRAFT is impossible with critical failures or an incomplete audit")
        return self
