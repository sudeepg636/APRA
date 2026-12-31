"""Coordinator output (spec 5.1): the user's intent, and the plan the Orchestrator executes.

Intent      - what one chat message asks for (one of INTENTS), rewritten as a standalone request.
PlanStep    - one task: which agent, which subroutine, its parameters and dependencies.
ResearchPlan- the request, the steps, what a good result must contain, and how long it may take.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import Field, model_validator

from apra.schemas.common import AgentName, Contract, new_id, utc_now
from apra.schemas.request import ResearchRequest

# research tasks go to the Orchestrator; the rest are handled by the tool-using chat agent
RESEARCH_INTENTS = ("paper_question", "summarize_paper", "compare_papers", "literature_survey",
                    "project_report", "research_gaps", "analyse_papers", "write_document")
CHAT_INTENTS = ("chat", "report_edit", "memory", "web_search", "ingest", "list_papers", "help", "file", "project", "discover",
                "similarity_check", "make_slides")
INTENTS = RESEARCH_INTENTS + CHAT_INTENTS + ("unsupported",)
IntentName = Literal["paper_question", "summarize_paper", "compare_papers", "literature_survey", "project_report",
                     "research_gaps", "analyse_papers", "write_document", "chat", "report_edit", "memory", "web_search", "ingest", "list_papers",
                     "help", "file", "project", "discover", "similarity_check", "make_slides", "unsupported"]


class Intent(Contract):
    intent: IntentName
    request: str                                   # standalone version of the user's message
    papers: List[str] = Field(default_factory=list)   # indexed filenames the message refers to
    topic: str = ""
    brief: str = ""                                # project brief, when the message carries one
    outline: Literal["phase1", "full"] = "phase1"
    chapters: Optional[int] = None                 # project reports: how many chapters the user chose (4-10)
    draft_brief: str = ""                          # APRA's drafted brief, waiting for the user's 'ok' or changes
    brief_drafted: bool = False                    # the brief is APRA's draft the user approved
    method: Literal["rules", "llm", "fallback", "clarification", "screen", "examples"] = "rules"   # screen: prompt
    # screening; examples: apra/chat/intent_match.py
    choices: List[str] = Field(default_factory=list)   # two intents about as likely: the assistant asks which
    confidence: float = Field(default=1.0, ge=0, le=1)
    # report requests
    documents: List[str] = Field(default_factory=list)      # the author's project documents (paths)
    image_folder: str = ""                                    # pictures to caption and place in the report
    detail_changes: Dict[str, Any] = Field(default_factory=dict)   # front matter the user stated, e.g. coordinator
    excluded_papers: List[str] = Field(default_factory=list)  # indexed papers not about the topic
    continue_anyway: bool = False                             # user chose to go on despite a warning
    doc_type: str = ""                                        # write_document: apra/documents/types.py key
    diagrams: bool = True                                     # reports: draw generated diagrams (the report setup)
    template: str = ""                                        # reports: saved layout (report_setup.templates); "" = default

    @property
    def is_research(self) -> bool:
        return self.intent in RESEARCH_INTENTS


class PlanStep(Contract):
    step_id: str                                   # "s1", "s2" ... stable inside one plan
    agent: AgentName
    subroutine: str                                # registry key, e.g. "search", "compose_answer"
    description: str                               # shown to the user
    params: Dict[str, Any] = Field(default_factory=dict)
    depends_on: List[str] = Field(default_factory=list)
    completion_checks: List[str] = Field(default_factory=list)
    max_retries: int = Field(default=1, ge=0, le=3)
    on_partial: Optional[Literal["expand_retrieval"]] = None   # bounded recovery the Orchestrator may add


class ResearchPlan(Contract):
    plan_id: str = Field(default_factory=lambda: new_id("PLN"))
    request: ResearchRequest
    intent: Intent
    steps: List[PlanStep]
    acceptance_criteria: List[str] = Field(default_factory=list)
    deliverable: str = ""
    estimated_minutes: float = 0.5
    max_recovery_rounds: int = Field(default=1, ge=0, le=2)
    created_at: str = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _dag(self):
        ids = [s.step_id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate step ids")
        seen: set = set()
        for s in self.steps:                       # steps are listed in a valid execution order
            missing = [d for d in s.depends_on if d not in seen]
            if missing:
                raise ValueError(f"step {s.step_id} depends on {missing}, which do not come before it")
            seen.add(s.step_id)
        if not self.steps:
            raise ValueError("a plan needs at least one step")
        return self

    def describe(self) -> str:
        lines = [f"Plan ({self.intent.intent.replace('_', ' ')}): {self.deliverable}"]
        lines += [f"  {i}. [{s.agent.value}] {s.description}" for i, s in enumerate(self.steps, 1)]
        if self.estimated_minutes >= 1:
            lines.append(f"  Estimated time: about {self.estimated_minutes:.0f} min")
        return "\n".join(lines)
