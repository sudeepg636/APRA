"""Task contracts, results and progress events (spec 38.2 - 38.6).

The Orchestrator never trusts an agent saying "done". It creates a TaskContract that lists the
checks a task must pass, the agent returns a TaskResult with the outcome of each check, and
`derive_status` decides the real status from those results.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import Field, model_validator

from apra.schemas.common import (AgentName, CheckStatus, Contract, QualityMode, TaskStatus,
                                 idempotency_key, new_id, utc_now)

TRANSIENT_ERROR_CODES = {"provider_timeout", "provider_rate_limited", "network_error",
                         "ollama_unavailable", "model_truncated", "schema_format_error"}


class ModelProfile(Contract):
    """Which model ran a task, with every setting that changes its output (spec 38.3, 39.4)."""
    role: str
    model: str
    reasoning: bool
    context_tokens: int
    hardware_profile: str

    @classmethod
    def current(cls, role: str) -> "ModelProfile":
        from apra import config
        return cls(role=role, model=config.model_for(role), reasoning=config.settings.reasoning_enabled,
                   context_tokens=config.MODEL_CONTEXT, hardware_profile=config.HARDWARE_PROFILE)

    @property
    def signature(self) -> str:
        """Same format as llm_service.active_model_signature, used in cache keys."""
        return f"{self.model}|reasoning={int(self.reasoning)}|ctx={self.context_tokens}"


class TaskContract(Contract):
    """Created by the Orchestrator before a task runs (spec 38.2)."""
    task_id: str = Field(default_factory=lambda: new_id("TSK"))
    parent_task_id: Optional[str] = None
    request_id: str
    project_id: str = "default"
    agent_name: AgentName
    subroutine_name: str                           # e.g. "provider_search", "evidence_extraction"
    task_type: str
    input_artifact_ids: List[str] = Field(default_factory=list)
    dependency_task_ids: List[str] = Field(default_factory=list)
    expected_output_schema: Optional[str] = None   # contract class name, e.g. "ResearchReport"
    required_artifact_types: List[str] = Field(default_factory=list)
    completion_checks: List[str] = Field(default_factory=list)       # names of mandatory checks
    quality_thresholds: Dict[str, float] = Field(default_factory=dict)  # metric name -> minimum
    max_retries: int = Field(default=2, ge=0, le=10)
    timeout_seconds: Optional[int] = Field(default=None, gt=0)
    resource_profile: str = "B"
    quality_mode: QualityMode = QualityMode.DEEP
    reasoning_mode: bool = False
    created_at: str = Field(default_factory=utc_now)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    idempotency_key: str = ""
    checkpoint_ref: Optional[str] = None

    @model_validator(mode="after")
    def _key(self):
        if not self.idempotency_key:
            # Same work on the same inputs in the same modes -> same key (spec 38.6).
            object.__setattr__(self, "idempotency_key", idempotency_key(
                self.request_id, self.agent_name.value, self.subroutine_name, self.task_type,
                sorted(self.input_artifact_ids), self.quality_mode.value, self.reasoning_mode))
        if self.task_id in self.dependency_task_ids:
            raise ValueError("a task cannot depend on itself")
        return self


class ValidationCheck(Contract):
    name: str
    status: CheckStatus
    details: str = ""
    mandatory: bool = True


class ArtifactRef(Contract):
    """A pointer to stored output, never the output itself (spec 38.3)."""
    artifact_id: str
    artifact_type: str                             # report_markdown, pdf, dossier, source_ids, ...
    uri: str                                       # file path or db reference
    sha256: Optional[str] = None
    size_bytes: Optional[int] = Field(default=None, ge=0)


class TaskResult(Contract):
    """Returned by every agent task and significant subroutine (spec 38.3)."""
    task_id: str
    agent_name: AgentName
    subroutine_name: str
    status: TaskStatus
    artifacts: List[ArtifactRef] = Field(default_factory=list)
    metrics: Dict[str, Any] = Field(default_factory=dict)
    validation_results: List[ValidationCheck] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    error_code: Optional[str] = None
    retryable: bool = False
    retry_count: int = Field(default=0, ge=0)
    model_profile: Optional[ModelProfile] = None
    quality_mode: QualityMode = QualityMode.DEEP
    reasoning_mode: bool = False
    versions: Dict[str, str] = Field(default_factory=dict)   # prompt / schema / pipeline versions
    completion_evidence: Dict[str, Any] = Field(default_factory=dict)
    started_at: Optional[str] = None
    finished_at: str = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _consistent(self):
        failed = [c.name for c in self.validation_results if c.mandatory and c.status == CheckStatus.FAILED]
        if self.status == TaskStatus.COMPLETED and failed:
            raise ValueError(f"status=completed but mandatory checks failed: {failed}")
        if self.status == TaskStatus.COMPLETED and self.errors:
            raise ValueError("status=completed but errors were reported")
        if self.status == TaskStatus.FAILED and not (self.error_code or self.errors):
            raise ValueError("status=failed needs an error_code or an error message")
        if self.retryable and self.status not in (TaskStatus.FAILED, TaskStatus.PARTIAL):
            raise ValueError("only failed or partial tasks can be retryable")
        return self

    def check(self, name: str) -> Optional[ValidationCheck]:
        return next((c for c in self.validation_results if c.name == name), None)


def derive_status(contract: TaskContract, result: TaskResult) -> TaskStatus:
    """The Orchestrator's verdict, from the checks and metrics - not from the agent's claim.

    * any mandatory contract check failed          -> FAILED (or PARTIAL if artifacts exist)
    * a contract check missing or not_run           -> NEEDS_HUMAN_REVIEW
    * a quality threshold missed                    -> PARTIAL
    * a required artifact type missing              -> PARTIAL
    * otherwise the agent's own status is kept, but never upgraded to COMPLETED.
    """
    if result.task_id != contract.task_id:
        raise ValueError(f"result {result.task_id} does not belong to task {contract.task_id}")
    if result.status in (TaskStatus.FAILED, TaskStatus.BLOCKED, TaskStatus.QUEUED, TaskStatus.RUNNING):
        return result.status

    by_name = {c.name: c for c in result.validation_results}
    failed = [n for n in contract.completion_checks if n in by_name and by_name[n].status == CheckStatus.FAILED]
    failed += [c.name for c in result.validation_results
               if c.mandatory and c.status == CheckStatus.FAILED and c.name not in failed]
    if failed:
        return TaskStatus.PARTIAL if result.artifacts else TaskStatus.FAILED

    unchecked = [n for n in contract.completion_checks
                 if n not in by_name or by_name[n].status == CheckStatus.NOT_RUN]
    if unchecked:
        return TaskStatus.NEEDS_HUMAN_REVIEW

    for metric, minimum in contract.quality_thresholds.items():
        value = result.metrics.get(metric)
        if not isinstance(value, (int, float)) or value < minimum:
            return TaskStatus.PARTIAL

    have = {a.artifact_type for a in result.artifacts}
    if any(t not in have for t in contract.required_artifact_types):
        return TaskStatus.PARTIAL

    return result.status


def should_retry(contract: TaskContract, result: TaskResult) -> bool:
    """Bounded retries, transient errors only (spec 38.6). Never changes model or modes."""
    if result.retry_count >= contract.max_retries:
        return False
    return result.retryable or (result.error_code in TRANSIENT_ERROR_CODES)


class ProgressEvent(Contract):
    """Emitted by long-running subroutines (spec 38.5)."""
    task_id: str
    subtask_id: Optional[str] = None
    agent_name: AgentName
    operation: str                                 # e.g. "evidence_extraction"
    status: TaskStatus
    progress_current: int = Field(default=0, ge=0)
    progress_total: Optional[int] = Field(default=None, ge=0)
    progress_unit: str = "items"
    started_at: str = Field(default_factory=utc_now)
    finished_at: Optional[str] = None
    artifact_refs: List[str] = Field(default_factory=list)
    metrics: Dict[str, Any] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _bounds(self):
        if self.progress_total is not None and self.progress_current > self.progress_total:
            raise ValueError("progress_current exceeds progress_total")
        return self
