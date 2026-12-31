"""ResearchReport (spec 7.6) and the report quality-gate state machine (spec 38.7)."""
from __future__ import annotations

from typing import Any, ClassVar, Dict, List, Literal

from pydantic import Field, field_validator, model_validator

from apra.schemas.common import CheckStatus, Contract, TaskType, clean_source_ids, new_id, utc_now


class ReportBlock(Contract):
    """One unit of report content. Every factual block carries its sources (spec 5.5, 8.3).

    provenance:
      reported  - a verified fact stated by one paper (claim_id + source_ids required)
      synthesis - APRA's combination of reported facts (e.g. a comparison table); cites its sources
      apra      - APRA's own text: status lines, coverage, method notes. Makes no claim about a paper.
      generated - LLM-written text. Any sentence citing a paper passed NLI against that paper's
                  verified facts (source_ids = those facts' sources); numbers come from the brief
                  or a verified fact. Uncited sentences are the writer's own framing, not findings.
    """
    kind: Literal["paragraph", "bullet", "numbered", "table", "note", "figure", "gallery"]
    # bullet / numbered: "Term: explanation" is rendered with the term in bold
    # gallery: photos (reviews, team) in a grid, not numbered; image_path + caption per block
    text: str = ""
    provenance: Literal["reported", "synthesis", "apra", "generated"] = "apra"
    claim_id: str = ""
    source_ids: List[str] = Field(default_factory=list)
    filename: str = ""                             # paper the block is about (reported blocks)
    pages: List[int] = Field(default_factory=list)
    caption: str = ""
    header: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    # figures: exactly one of an image file, flowchart steps, or diagram source (mermaid / graphviz)
    image_path: str = ""
    steps: List[str] = Field(default_factory=list)
    diagram_source: str = ""
    engine: Literal["mermaid", "graphviz"] = "mermaid"

    @field_validator("source_ids")
    @classmethod
    def _ids(cls, v: List[str]) -> List[str]:
        return clean_source_ids(v)

    @model_validator(mode="after")
    def _rules(self):
        if self.provenance == "reported" and not (self.claim_id and self.source_ids and self.filename):
            raise ValueError("a reported block needs claim_id, source_ids and filename")
        if self.kind == "figure":
            if not self.caption.strip():
                raise ValueError("a figure needs a caption")
            if sum(bool(x) for x in (self.image_path, self.steps, self.diagram_source)) != 1:
                raise ValueError("a figure needs exactly one of image_path, steps or diagram_source")
        elif self.kind == "table":
            if not self.header or any(len(r) != len(self.header) for r in self.rows):
                raise ValueError("table rows must match the header")
        elif self.kind == "gallery":
            if not self.image_path:
                raise ValueError("a gallery block needs image_path")
        elif not self.text.strip():
            raise ValueError(f"{self.kind} block has no text")
        return self


class ReportSection(Contract):
    heading: str
    level: int = Field(default=1, ge=1, le=3)      # 1 = chapter, 2-3 = headings inside it
    # front = abstract, list of abbreviations; appendix after references (audit, kept out of the document);
    # gallery = unnumbered photos (project reviews) after the references
    part: Literal["front", "body", "appendix", "gallery"] = "body"
    body_markdown: str = ""
    blocks: List[ReportBlock] = Field(default_factory=list)
    claim_ids: List[str] = Field(default_factory=list)
    source_ids: List[str] = Field(default_factory=list)

    @field_validator("source_ids")
    @classmethod
    def _ids(cls, v: List[str]) -> List[str]:
        return clean_source_ids(v)

    @model_validator(mode="after")
    def _collect(self):
        # claim/source lists are derived from the blocks so they can never drift apart
        for b in self.blocks:
            if b.claim_id and b.claim_id not in self.claim_ids:
                self.claim_ids.append(b.claim_id)
            for sid in b.source_ids:
                if sid not in self.source_ids:
                    self.source_ids.append(sid)
        return self


class QualityGates(Contract):
    """Each gate is separate. Finishing execution is not the same as passing (spec 38.7)."""
    execution_completed: CheckStatus = CheckStatus.NOT_RUN
    artifact_complete: CheckStatus = CheckStatus.NOT_RUN
    content_quality_passed: CheckStatus = CheckStatus.NOT_RUN
    provenance_passed: CheckStatus = CheckStatus.NOT_RUN
    document_structure_passed: CheckStatus = CheckStatus.NOT_RUN
    visual_qa_passed: CheckStatus = CheckStatus.NOT_RUN
    human_approval: CheckStatus = CheckStatus.NOT_RUN

    # Gates that must pass for each output; visual QA / human approval are opt-in.
    MANDATORY: ClassVar[Dict[str, tuple]] = {
        "markdown": ("execution_completed", "artifact_complete", "content_quality_passed",
                     "provenance_passed"),
        "docx": ("execution_completed", "artifact_complete", "content_quality_passed",
                 "provenance_passed", "document_structure_passed"),
    }

    def release_ready(self, output_format: str = "markdown", extra: tuple = ()) -> bool:
        needed = self.MANDATORY.get(output_format, self.MANDATORY["markdown"]) + tuple(extra)
        return all(getattr(self, g) == CheckStatus.PASSED for g in needed)

    def blocking(self, output_format: str = "markdown", extra: tuple = ()) -> List[str]:
        needed = self.MANDATORY.get(output_format, self.MANDATORY["markdown"]) + tuple(extra)
        return [f"{g}={getattr(self, g).value}" for g in needed if getattr(self, g) != CheckStatus.PASSED]


class ResearchReport(Contract):
    report_id: str = Field(default_factory=lambda: new_id("RPT"))
    request_id: str
    project_id: str = "default"
    report_type: TaskType
    title: str
    papers: List[str] = Field(default_factory=list)   # filenames, in reference-list order ([1], [2], ...)
    sections: List[ReportSection] = Field(default_factory=list)
    source_ids_used: List[str] = Field(default_factory=list)
    evidence_gate: str = ""                        # CitationAudit gate for the content
    audit_id: str = ""
    verification_summary: Dict[str, Any] = Field(default_factory=dict)   # counts per SupportStatus
    coverage_summary: Dict[str, Any] = Field(default_factory=dict)       # PaperCoverage per paper
    gates: QualityGates = Field(default_factory=QualityGates)
    is_draft: bool = True                          # stays True until release_ready
    warnings: List[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now)
    output_paths: List[str] = Field(default_factory=list)

    @field_validator("source_ids_used")
    @classmethod
    def _ids(cls, v: List[str]) -> List[str]:
        return clean_source_ids(v)

    @model_validator(mode="after")
    def _sections_cite_known_sources(self):
        cited = {sid for s in self.sections for sid in s.source_ids}
        if not self.source_ids_used and cited:
            object.__setattr__(self, "source_ids_used", sorted(cited))   # derived, not trusted from outside
        missing = sorted(cited - set(self.source_ids_used))
        if missing:
            raise ValueError(f"sections cite ids not listed in source_ids_used: {missing[:5]}")
        unknown = sorted({b.filename for s in self.sections for b in s.blocks
                          if b.filename and b.filename not in self.papers})
        if unknown:
            raise ValueError(f"blocks refer to papers not in the report's paper list: {unknown}")
        return self

    def reported_blocks(self) -> List[ReportBlock]:
        return [b for s in self.sections for b in s.blocks if b.provenance == "reported"]

    def generated_blocks(self) -> List[ReportBlock]:
        return [b for s in self.sections for b in s.blocks if b.provenance == "generated"]

    def mark_release(self, output_format: str = "markdown") -> bool:
        """Clear the draft flag only when every mandatory gate passed (spec 38.7)."""
        ready = self.gates.release_ready(output_format)
        self.is_draft = not ready
        return ready
