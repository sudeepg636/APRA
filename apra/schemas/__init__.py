"""Shared Pydantic data contracts (Stage C). Every agent hands work over in one of these.

    from apra.schemas import ResearchRequest, TaskContract, TaskResult, derive_status

`python -m apra.schemas` writes the JSON Schema of every contract to docs/schemas/.
"""
from apra.schemas.claims import CitationAudit, Claim, EvidenceGate, VerificationResult
from apra.schemas.common import (AgentName, CheckStatus, FullTextState, QualityMode, SupportStatus,
                                 TaskStatus, TaskType, VerificationMethod, idempotency_key, new_id,
                                 utc_now)
from apra.schemas.coverage import PaperCoverage
from apra.schemas.documents import (CandidatePaper, DiscoveredWork, PdfLocation, ProviderSearchResult, ScreeningDecision,
                                    SourceDocument)
from apra.schemas.evidence import (EvidenceItem, EvidenceRef, ExtractedFact, ResearchFinding,
                                   RetrievedPassage, SourceRecord)
from apra.schemas.report import QualityGates, ReportSection, ResearchReport
from apra.schemas.request import ResearchRequest
from apra.schemas.tasks import (ArtifactRef, ModelProfile, ProgressEvent, TaskContract, TaskResult,
                                ValidationCheck, derive_status, should_retry)

CONTRACTS = [ResearchRequest, SourceDocument, CandidatePaper, ProviderSearchResult, ScreeningDecision,
             SourceRecord, RetrievedPassage, EvidenceItem, ExtractedFact, ResearchFinding, Claim,
             VerificationResult, CitationAudit, ResearchReport, PaperCoverage, TaskContract, TaskResult,
             ProgressEvent, ModelProfile]

__all__ = [c.__name__ for c in CONTRACTS] + [
    "AgentName", "CheckStatus", "FullTextState", "QualityMode", "SupportStatus", "TaskStatus",
    "TaskType", "VerificationMethod", "EvidenceGate", "EvidenceRef", "QualityGates", "ReportSection", "ArtifactRef",
    "ValidationCheck", "derive_status", "should_retry", "idempotency_key", "new_id", "utc_now",
    "CONTRACTS"]
