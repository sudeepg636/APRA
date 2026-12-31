"""Stage 1 - Report spec.

The spec is the single source of truth. Claude fills it in; the renderers
(DOCX / PDF / MD / HTML) only ever read it. Nothing here knows about Word.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Annotated, Literal, Optional, Union
from pydantic import BaseModel, Field, model_validator

Align = Literal["left", "center", "right", "justify"]

# ---------- style (every field optional: overrides the preset) ----------
class TextStyle(BaseModel):
    font: Optional[str] = None
    size_pt: Optional[float] = None
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    underline: Optional[bool] = None
    color: Optional[str] = Field(None, pattern=r"^[0-9A-Fa-f]{6}$")  # hex, no '#'
    align: Optional[Align] = None
    line_spacing: Optional[float] = None
    space_before_pt: Optional[float] = None
    space_after_pt: Optional[float] = None
    first_line_indent_cm: Optional[float] = None
    left_indent_cm: Optional[float] = None
    tab_stops_cm: Optional[list[float]] = None    # left-aligned tab stops (front-matter "Name<TAB>USN" lines)
    all_caps: Optional[bool] = None
    small_caps: Optional[bool] = None

class Border(BaseModel):
    style: Literal["none", "single", "double", "dashed", "dotted"] = "single"
    width_pt: float = 0.75
    color: str = "000000"

# ---------- inline text ----------
class Run(BaseModel):
    text: str
    style: Optional[TextStyle] = None
    superscript: bool = False
    subscript: bool = False

RichText = Union[str, list[Run]]   # plain string, or styled runs

# ---------- blocks ----------
class Heading(BaseModel):
    type: Literal["heading"] = "heading"
    level: int = Field(ge=1, le=4)
    text: str
    numbered: bool = True            # renderer auto-numbers 1.1, 1.1.1 ...
    style: Optional[TextStyle] = None
    in_toc: bool = True

class Paragraph(BaseModel):
    type: Literal["paragraph"] = "paragraph"
    text: RichText
    style: Optional[TextStyle] = None
    border: Optional[Border] = None

class ListBlock(BaseModel):
    type: Literal["list"] = "list"
    ordered: bool = False
    items: list[RichText]
    style: Optional[TextStyle] = None

class TableBlock(BaseModel):
    type: Literal["table"] = "table"
    id: str                                   # for cross-refs: {{ref:tbl_tests}}
    caption: Optional[str] = None
    caption_position: Literal["above", "below"] = "above"
    header: list[str]
    rows: list[list[str]]
    col_widths_pct: Optional[list[float]] = None
    col_align: Optional[list[Align]] = None
    header_bg: Optional[str] = "D9D9D9"
    borders: Border = Border()
    style: Optional[TextStyle] = None

    @model_validator(mode="after")
    def _shape(self):
        n = len(self.header)
        for i, r in enumerate(self.rows):
            if len(r) != n:
                raise ValueError(f"table '{self.id}' row {i} has {len(r)} cells, header has {n}")
        for name in ("col_widths_pct", "col_align"):
            v = getattr(self, name)
            if v is not None and len(v) != n:
                raise ValueError(f"table '{self.id}': {name} needs {n} entries")
        return self

class Figure(BaseModel):
    type: Literal["figure"] = "figure"
    id: str
    caption: str
    path: Optional[str] = None                # existing image
    width_cm: float = 14.0
    align: Align = "center"
    border: Optional[Border] = None

class Diagram(BaseModel):
    """Rendered to a PNG in Stage 4, then handled like a Figure.

    Give EITHER `source` (raw mermaid / graphviz text) OR `steps` (a plain step list that
    flowchart.py turns into valid mermaid - the safe route for small local models)."""
    type: Literal["diagram"] = "diagram"
    id: str
    caption: str
    engine: Literal["mermaid", "graphviz"] = "mermaid"
    source: str = ""
    steps: Optional[list[str]] = None      # ["Start", "Capture packets", "Anomaly? yes->Raise alert; no->Capture packets", "End"]
    direction: Literal["TD", "LR"] = "TD"  # used with `steps`
    width_cm: float = 14.0

    @model_validator(mode="after")
    def _need_source_or_steps(self):
        if not self.source.strip() and not self.steps:
            raise ValueError(f"diagram '{self.id}' needs either 'source' or 'steps'")
        return self

    def effective_source(self) -> tuple[str, str]:
        """(engine, source). `steps` always means mermaid flowchart."""
        if self.steps:
            from .flowchart import steps_to_mermaid
            return "mermaid", steps_to_mermaid(self.steps, self.direction)
        return self.engine, self.source

class ImageBlock(BaseModel):
    """An image with no caption and no number (logos, emblems)."""
    type: Literal["image"] = "image"
    path: str
    width_cm: float = 5.0
    align: Align = "center"
    space_after_pt: float = 6
    space_before_pt: float = 0

class GalleryItem(BaseModel):
    path: str
    caption: str = ""                          # short line under the photo, numbered as a figure

class Gallery(BaseModel):
    """Photos in a grid (project gallery: reviews, expo, team, hardware). Each photo is a figure (Figure G.1 ...)
    in the list of figures."""
    type: Literal["gallery"] = "gallery"
    title: Optional[str] = None                # group label, e.g. "PROJECT EXPO"
    items: list[GalleryItem] = Field(min_length=1)
    columns: int = Field(2, ge=1, le=3)
    max_height_cm: float = 8.0                 # per photo, so a row of portrait photos stays on one page

class Signer(BaseModel):
    label: str = ""                            # "Sign. of Guide"
    name: str
    designation: str = ""
    department: str = ""

class SignatureBlock(BaseModel):
    """Signature lines side by side: a rule above each, label + name + designation below."""
    type: Literal["signatures"] = "signatures"
    signers: list[Signer] = Field(min_length=1, max_length=4)

class CodeBlock(BaseModel):
    type: Literal["code"] = "code"
    language: str = "text"
    code: str
    caption: Optional[str] = None

class Equation(BaseModel):
    type: Literal["equation"] = "equation"
    latex: str
    number: bool = True

class PageBreak(BaseModel):
    type: Literal["page_break"] = "page_break"

class Spacer(BaseModel):
    type: Literal["spacer"] = "spacer"
    lines: int = 1

Block = Annotated[
    Union[Heading, Paragraph, ListBlock, TableBlock, Figure, Diagram,
          ImageBlock, Gallery, SignatureBlock, CodeBlock, Equation, PageBreak, Spacer],
    Field(discriminator="type"),
]

# ---------- structure ----------
class Section(BaseModel):
    """A top-level unit: front-matter page, chapter, references, appendix..."""
    id: str
    kind: Literal["cover", "certificate", "declaration", "acknowledgement",
                  "abstract", "toc", "list_of_figures", "list_of_tables",
                  "chapter", "references", "appendix", "gallery", "custom"]
    title: Optional[str] = None               # "INTRODUCTION"; renderer adds "CHAPTER I"
    page_numbering: Literal["roman", "arabic", "none"] = "arabic"
    restart_numbering: bool = False
    new_page: bool = True
    show_title: bool = True                         # False: the section's own blocks place the title (certificate: logo first)
    layout: Literal["normal", "cover"] = "normal"   # "cover" = the preset's tight cover margins (own Word section)
    columns: int = Field(1, ge=1, le=3)             # text columns (IEEE papers: 2); a change is a continuous break
    blocks: list[Block] = []

class Student(BaseModel):
    name: str
    usn: str

class Guide(BaseModel):
    name: str
    designation: str = "Assistant Professor"
    department: str = ""

class Meta(BaseModel):
    title: str
    subtitle: Optional[str] = None
    document_type: str = "Project Report"      # "Mini Project Report"
    course_code: Optional[str] = None          # BIC586
    course_name: Optional[str] = None
    degree: str = "Bachelor of Engineering"
    branch: str = ""
    branch_full: Optional[str] = None          # "Computer Science and Engineering - (Internet of Things & ...)"
    semester: Optional[str] = None
    academic_year: str = ""
    university: str = "Visvesvaraya Technological University"
    university_address: str = "Jnana Sangama, Belagavi - 590018"
    institution: str = ""
    institution_approval: str = "Approved by AICTE New Delhi | Affiliated to VTU, Belagavi,"
    institution_address: str = ""              # "Virgo Nagar, Bengaluru - 560049"
    department: str = ""
    place: str = ""
    students: list[Student] = []
    guide: Optional[Guide] = None
    hod: Optional[Guide] = None
    principal: Optional[str] = None
    coordinator: Optional[Guide] = None        # project coordinator (acknowledgement in some templates)
    logo_university: Optional[str] = None
    logo_college: Optional[str] = None

class ReportSpec(BaseModel):
    spec_version: Literal["1.0"] = "1.0"
    preset: str = "vtu_mini_project"           # presets/<name>.json or a saved template (templates/saved/<name>/)
    template_docx: Optional[str] = None        # optional .docx to clone styles from
    meta: Meta
    style_overrides: dict[str, TextStyle] = {}  # keys: body, h1, h2, h3, caption, table
    sections: list[Section]
    references: list[str] = []                  # IEEE-formatted strings
    output_formats: list[Literal["docx", "pdf", "md", "html"]] = ["docx", "pdf"]
    auto_front_matter: bool = False             # True: generate cover, certificate, declaration, acknowledgement, index (frontmatter.py)
    front_matter_text: dict[str, str] = {}      # optional overrides, e.g. {"acknowledgement": "paragraph 1\n\nparagraph 2"}
    page_overrides: dict = {}                   # merged over the preset's "page", e.g. {"border": {"style": "nil"}}

    @model_validator(mode="after")
    def _unique_ids(self):
        seen: set[str] = set()
        for s in self.sections:
            if s.id in seen:
                raise ValueError(f"duplicate section id '{s.id}'")
            seen.add(s.id)
            for b in s.blocks:
                bid = getattr(b, "id", None)
                if bid:
                    if bid in seen:
                        raise ValueError(f"duplicate block id '{bid}'")
                    seen.add(bid)
        return self

def load_spec(path: str | Path) -> ReportSpec:
    return ReportSpec.model_validate(json.loads(Path(path).read_text(encoding="utf8")))

def export_json_schema(path: str | Path) -> None:
    Path(path).write_text(json.dumps(ReportSpec.model_json_schema(), indent=2), encoding="utf8")
