"""Small-model-friendly drafting pipeline.

Rule: the LLM never sees or writes the full ReportSpec. Python owns structure;
the model fills ONE small slot at a time (a heading's paragraphs, a table's rows,
the abstract...). Each call has a tiny prompt and a tiny JSON schema, which a 4B
model handles reliably.
"""
from __future__ import annotations
import re
from typing import Protocol
from .presets import load_preset
from .spec import ReportSpec, Meta, Section, Heading, Paragraph, ListBlock, Diagram
from .flowchart import steps_to_mermaid, FlowchartError

class LLM(Protocol):
    def chat_json(self, system: str, user: str, schema: dict, validate=None, retries: int = 2) -> dict: ...

SYSTEM = ("You write sections of an engineering college project report. Formal academic English, "
          "third person or 'the proposed system'. No markdown, no headings, no numbering inside text. "
          "Never invent citations, statistics or results. Stay on the given topic only.")

OUTLINE_SCHEMA = {"type": "object", "required": ["sections"],
                  "properties": {"sections": {"type": "array", "minItems": 2, "maxItems": 6,
                                              "items": {"type": "string"}}}}
SECTION_SCHEMA = {"type": "object", "required": ["paragraphs"],
                  "properties": {"paragraphs": {"type": "array", "minItems": 1, "maxItems": 4,
                                                "items": {"type": "string"}},
                                 "bullets": {"type": "array", "maxItems": 8, "items": {"type": "string"}}}}
ABSTRACT_SCHEMA = {"type": "object", "required": ["abstract"], "properties": {"abstract": {"type": "string"}}}

# Default section headings per VTU chapter (used when the model fails, or --no-llm-outline)
DEFAULT_OUTLINE = {
    "INTRODUCTION": ["INTRODUCTION", "NEED FOR THE PROJECT", "MOTIVATION", "OBJECTIVES"],
    "ANALYSIS AND SYSTEM REQUIREMENT": ["SYSTEM ANALYSIS", "SYSTEM REQUIREMENTS"],
    "SYSTEM DESIGN AND MODELLING": ["SYSTEM ARCHITECTURE", "FLOWCHART", "MODULE DESCRIPTION"],
    "IMPLEMENTATION": ["TECHNOLOGIES USED", "IMPLEMENTATION DETAILS"],
    "TESTING & RESULT": ["TESTING ENVIRONMENT", "TEST CASES", "RESULTS"],
    "CONCLUSION": ["CONCLUSION", "FUTURE SCOPE"],
    "SDG": ["SUSTAINABLE DEVELOPMENT GOALS MAPPING"],
}

_NON_LATIN = re.compile(r"[\u0400-\u04ff\u0590-\u06ff\u0900-\u097f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")

def _english_only(text: str) -> None:
    if _NON_LATIN.search(text):
        raise ValueError("answer must be in English only (no Chinese, Russian, Hindi or other scripts)")

def _clean(text: str) -> str:
    text = re.sub(r"[*#`_]{1,3}", "", text)          # stray markdown
    return re.sub(r"\s*\n\s*", " ", text).strip()   # the template's hard-line-break problem, fixed at source

def _validate_section(d: dict) -> dict:
    _english_only(" ".join(d.get("paragraphs", []) + d.get("bullets", [])))
    paras = [_clean(p) for p in d.get("paragraphs", []) if len(_clean(p).split()) >= 25]
    if not paras:
        raise ValueError("paragraphs must each have at least 25 words")
    return {"paragraphs": paras, "bullets": [_clean(b) for b in d.get("bullets", []) if _clean(b)]}

FACT_RULE = ("Use ONLY the facts given about the project. If a detail (a tool, number, result, dataset) is not given, "
             "describe it in general terms instead of inventing it. Quote a number only if it appears in the brief or facts.")

def _context(brief: str, facts: str = "") -> str:
    return f"Project brief: {brief}\n" + (f"Known facts: {facts}\n" if facts else "")

def draft_section(llm: LLM, brief: str, chapter: str, heading: str, words: int = 150,
                  facts: str = "", avoid: list[str] | None = None, note: str = "") -> dict:
    user = (f"{_context(brief, facts)}\nChapter: {chapter}\nSection heading: {heading}\n\n"
            f"Write about {words} words for this section as 1-3 paragraphs. "
            f"Add 'bullets' only if a list is natural for this heading (else leave empty).\n{FACT_RULE}")
    if avoid:
        user += f"\nThese headings are written elsewhere, do not repeat their content: {', '.join(avoid)}."
    if note:
        user += f"\nExtra instruction from the author: {note}"
    return llm.chat_json(SYSTEM, user, SECTION_SCHEMA, _validate_section)

FLOW_SCHEMA = {"type": "object", "required": ["steps"],
               "properties": {"steps": {"type": "array", "minItems": 4, "maxItems": 12,
                                        "items": {"type": "string"}}}}

def _validate_steps(d: dict) -> dict:
    _english_only(" ".join(d.get("steps", [])))
    steps = [re.sub(r"[*#`]", "", x).strip() for x in d.get("steps", []) if x and x.strip()]
    steps = [x for x in steps if len(x) <= 90]
    if len(steps) < 4:
        raise ValueError("give 4 to 12 short steps (each under 90 characters)")
    if steps[0].lower().strip(" .") not in ("start", "begin"):
        steps.insert(0, "Start")
    if steps[-1].lower().strip(" .") not in ("end", "stop", "finish"):
        steps.append("End")
    try:
        steps_to_mermaid(steps)                      # parse check: the model gets the error message on retry
    except FlowchartError as e:
        raise ValueError(str(e))
    return {"steps": steps}

def draft_flowchart(llm: LLM, brief: str, heading: str, diagram_id: str = "fig_flow",
                    caption: str | None = None, facts: str = "") -> Diagram:
    """The model writes a plain step list; flowchart.py turns it into valid mermaid (small models can't)."""
    user = (f"{_context(brief, facts)}\nSection: {heading}\n\n"
            "List the steps of the system's main process as a flowchart, in order, one short step per item "
            "(2-6 words). First item 'Start', last item 'End'. For a decision write a question and its branches, "
            "for example: 'Anomaly detected? yes->Raise alert, no->Capture packets'. "
            "Branch targets must be the exact text of another step.")
    d = llm.chat_json(SYSTEM, user, FLOW_SCHEMA, _validate_steps)
    return Diagram(id=diagram_id, caption=caption or "System flowchart", steps=d["steps"])

def draft_outline(llm: LLM, brief: str, chapter: str) -> list[str]:
    try:
        d = llm.chat_json(SYSTEM, f"Project brief: {brief}\n\nList 3-5 section headings (short, UPPERCASE) "
                                  f"for the chapter '{chapter}'.", OUTLINE_SCHEMA)
        heads = [h.strip().upper() for h in d["sections"] if h.strip()]
        return heads or DEFAULT_OUTLINE.get(chapter, [chapter])
    except Exception:
        return DEFAULT_OUTLINE.get(chapter, [chapter])

def _validate_abstract(d: dict) -> dict:
    _english_only(d.get("abstract", ""))
    text = _clean(d.get("abstract", ""))
    if len(text.split()) < 25:
        raise ValueError("abstract must be at least 25 words")
    return {"abstract": text}

def draft_abstract(llm: LLM, brief: str, facts: str = "") -> str:
    d = llm.chat_json(SYSTEM, f"{_context(brief, facts)}\nWrite a 150-200 word abstract as ONE paragraph. {FACT_RULE}",
                      ABSTRACT_SCHEMA, _validate_abstract)
    return d["abstract"]

# ---- tables the model fills (only the columns it can know; IDs and real results are never invented)
TABLE_SCHEMA = {"type": "object", "required": ["rows"],
                "properties": {"rows": {"type": "array", "minItems": 3, "maxItems": 10,
                                        "items": {"type": "array", "minItems": 2, "maxItems": 4,
                                                  "items": {"type": "string"}}}}}
TABLE_TASKS = {
    "TEST CASES": {"caption": "Test cases", "header": ["Test ID", "Test Scenario", "Expected Result", "Status"],
                   "model_cols": ["Test Scenario", "Expected Result"], "id_prefix": "TC", "blank_last": True,
                   "n_rows": 6, "col_widths_pct": [12, 38, 36, 14], "col_align": ["center", "left", "left", "center"]},
}

def table_key(heading: str) -> str | None:
    h = heading.upper()
    return next((k for k in TABLE_TASKS if k in h), None)

def draft_table(llm: LLM, brief: str, heading: str, model_cols: list[str], n_rows: int = 6,
                facts: str = "", purpose: str = "", note: str = "") -> list[list[str]]:
    """purpose='' = the TEST CASES table; otherwise a user-defined table ('Hardware requirements')."""
    n = len(model_cols)
    schema = {"type": "object", "required": ["rows"],
              "properties": {"rows": {"type": "array", "minItems": 2, "maxItems": 12,
                                      "items": {"type": "array", "minItems": n, "maxItems": n,
                                                "items": {"type": "string"}}}}} if purpose else TABLE_SCHEMA
    min_rows = 2 if purpose else 3
    def validate(d: dict) -> dict:
        rows = []
        for r in d.get("rows", []):
            r = [_clean(c)[:140] for c in r][:len(model_cols)]
            if len(r) == len(model_cols) and all(c.strip() for c in r):
                rows.append(r)
        _english_only(" ".join(" ".join(r) for r in rows))
        if len(rows) < min_rows:
            raise ValueError(f"need at least {min_rows} rows, each with exactly {len(model_cols)} non-empty cells")
        return {"rows": rows[:12]}
    what = (f"The table is: {purpose}. Fill it with content that is true for this project. "
            if purpose else "Describe what should be tested, not results. ")
    user = (f"{_context(brief, facts)}\nSection: {heading}\n\nGive {n_rows} rows for a table with columns: "
            f"{', '.join(model_cols)}. Each row is a list of {len(model_cols)} short strings (under 15 words each). "
            f"{what}{FACT_RULE}" + (f"\nExtra instruction from the author: {note}" if note else ""))
    return llm.chat_json(SYSTEM, user, schema, validate)["rows"]

def build_report(llm: LLM, meta: Meta, brief: str, preset: str = "vtu_mini_project",
                 use_llm_outline: bool = False, on_progress=print, diagrams: bool = True,
                 front_matter: bool = True) -> ReportSpec:
    """Assemble a full ReportSpec section by section. Each step is independent, so a crash
    or a slow model only costs one call; pass the partial spec back to resume (Stage 6)."""
    p = load_preset(preset)
    sections = [Section(id="abstract", kind="abstract", title="ABSTRACT", page_numbering="roman",
                        blocks=[Paragraph(text=draft_abstract(llm, brief))])]
    for i, chapter in enumerate(p["standard_chapters"], 1):
        on_progress(f"Chapter {i}/{len(p['standard_chapters'])}: {chapter}")
        heads = draft_outline(llm, brief, chapter) if use_llm_outline else DEFAULT_OUTLINE.get(chapter, [chapter])
        blocks = []
        for h in heads:
            on_progress(f"   - {h}")
            d = draft_section(llm, brief, chapter, h)
            blocks.append(Heading(level=1, text=h))
            blocks += [Paragraph(text=t) for t in d["paragraphs"]]
            if d["bullets"]:
                blocks.append(ListBlock(items=d["bullets"]))
            if diagrams and "FLOWCHART" in h.upper():
                try:
                    blocks.append(draft_flowchart(llm, brief, h, f"fig_flow_{i}"))
                except Exception as e:                 # a missing diagram must never kill the report
                    on_progress(f"     (flowchart skipped: {e})")
        sections.append(Section(id=f"ch{i}", kind="chapter", title=chapter, page_numbering="arabic",
                                restart_numbering=(i == 1), blocks=blocks))
    return ReportSpec(preset=preset, meta=meta, sections=sections, auto_front_matter=front_matter)
