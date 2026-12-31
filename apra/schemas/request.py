"""ResearchRequest (spec 7.1): what the Coordinator hands to the Orchestrator."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import Field, field_validator

from apra.schemas.common import Contract, QualityMode, TaskType, new_id, utc_now


class ResearchRequest(Contract):
    request_id: str = Field(default_factory=lambda: new_id("REQ"))
    project_id: str = "default"
    user_question: str
    task_type: TaskType
    topic: Optional[str] = None                    # for topic-led discovery
    source_scope: List[str] = Field(default_factory=list)   # filenames / document ids; empty = whole library
    quality_mode: QualityMode = QualityMode.DEEP
    reasoning_mode: bool = False                   # independent of quality_mode (spec 34.4)
    local_only: bool = True
    required_deliverables: List[str] = Field(default_factory=list)   # e.g. ["markdown", "docx"]
    constraints: Dict[str, Any] = Field(default_factory=dict)        # e.g. {"year_from": 2018}
    acceptance_criteria: List[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now)

    @field_validator("user_question")
    @classmethod
    def _question_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("user_question is empty")
        return v

    @field_validator("source_scope", "required_deliverables", "acceptance_criteria")
    @classmethod
    def _strip_items(cls, v: List[str]) -> List[str]:
        return [s.strip() for s in v if s and s.strip()]

    @classmethod
    def from_settings(cls, user_question: str, task_type: TaskType, **kw) -> "ResearchRequest":
        """Take quality and reasoning mode from the user's current runtime settings."""
        from apra.config import settings
        kw.setdefault("quality_mode", QualityMode(settings.quality_mode))
        kw.setdefault("reasoning_mode", settings.reasoning_enabled)
        return cls(user_question=user_question, task_type=task_type, **kw)
