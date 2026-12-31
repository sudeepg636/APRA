"""Shared building blocks for every APRA data contract (spec 7, 38).

Rules that apply to all contracts:
  * Models reject unknown fields (`extra="forbid"`): a typo in an agent's output is an error,
    not a silently dropped value.
  * IDs are made by Python (`new_id`, `idempotency_key`), never by an LLM.
  * Source IDs must have a valid *format* here; whether they exist is checked at run time
    by `apra.tools.evidence.provenance.resolve_source_id`.
  * Timestamps are UTC ISO-8601 strings.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import re
import uuid
from typing import Any, List

from pydantic import BaseModel, ConfigDict

# ------------------------------------------------------------------ source id formats (spec 8.1)
CANONICAL_ID_RE = re.compile(r"^SRC-(DOC[0-9A-F]{4})-P(\d{4,})-C(\d{4,})-SPAN(\d{2})$")
SHORT_ID_RE = re.compile(r"^S\d{4,}$")


def is_source_id(value: str) -> bool:
    return bool(SHORT_ID_RE.match(value) or CANONICAL_ID_RE.match(value))


def clean_source_ids(values: List[str]) -> List[str]:
    """Strip brackets/whitespace, drop duplicates (order kept), reject malformed ids."""
    out: List[str] = []
    for raw in values:
        sid = str(raw).strip().strip("[]").strip()
        if not is_source_id(sid):
            raise ValueError(f"malformed source id: {raw!r}")
        if sid not in out:
            out.append(sid)
    return out


# ------------------------------------------------------------------ ids and time
def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    """Random, sortable-enough id such as REQ-20261206-3f9a1c2b."""
    return f"{prefix}-{datetime.now(timezone.utc):%Y%m%d}-{uuid.uuid4().hex[:8]}"


def idempotency_key(*parts: Any) -> str:
    """Same inputs -> same key, so a retried task never repeats its side effects (spec 38.6)."""
    payload = json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


# ------------------------------------------------------------------ base model
class Contract(BaseModel):
    """Base class: unknown fields are errors, values are re-validated on assignment."""
    model_config = ConfigDict(extra="forbid", validate_assignment=True, use_enum_values=False)


# ------------------------------------------------------------------ enums
class QualityMode(str, Enum):
    FAST = "FAST"
    DEEP = "DEEP"


class TaskType(str, Enum):
    """What the user asked for (spec 10)."""
    SUMMARY = "single_paper_summary"
    COMPARISON = "multi_paper_comparison"
    LITERATURE_REVIEW = "literature_review"        # survey report on a topic (no project of the user's)
    PROJECT_REPORT = "project_report"              # the user's project, literature survey from verified papers
    GAP_ANALYSIS = "research_gap_analysis"
    EXPERIMENT_PLAN = "experiment_plan"
    RESEARCH_ANALYSIS = "research_analysis"        # themes, comparison, contradictions, gaps, experiments (I1)
    RESEARCH_DOCUMENT = "research_document"        # I1 document types: paper, executive summary, ... (apra/documents)
    DISCOVERY = "topic_discovery"
    QUESTION = "question_answering"
    ASSISTANT_ACTION = "assistant_action"          # one chat action (edit, slides, ingest...) as a one-step plan


class SupportStatus(str, Enum):
    """Claim verification outcome (spec 38.4, Citation and Evidence Agent)."""
    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    UNSUPPORTED = "unsupported"
    CONTRADICTED = "contradicted"
    NOT_VERIFIABLE = "not_verifiable"


class VerificationMethod(str, Enum):
    """Who decided: these must never be mixed up in a report (spec 38.4)."""
    DETERMINISTIC = "deterministic"      # ids, pages, hashes, numbers checked by code
    NLI_MODEL = "nli_model"              # DeBERTa entailment
    LLM_AUDIT = "llm_audit"              # AI-assisted semantic check
    HUMAN = "human"


class TaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    BLOCKED = "blocked"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


class CheckStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"


class FullTextState(str, Enum):
    """Retrieval Agent full-text state for one work (spec 38.4)."""
    DOWNLOADED = "downloaded"
    OPEN_ACCESS_LINK = "open_access_link"
    ABSTRACT_ONLY = "abstract_only"
    METADATA_ONLY = "metadata_only"
    UNAVAILABLE = "unavailable"
    REJECTED = "rejected"


class AgentName(str, Enum):
    COORDINATOR = "coordinator"
    RETRIEVAL = "retrieval"
    ORCHESTRATOR = "orchestrator"
    CITATION = "citation"
    REPORT = "report"
