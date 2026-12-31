"""Stage 6 - natural-language edits, designed for a 4B model.

The model never edits text or calls free-form tools. It only fills ONE small, enum-constrained form (EditAction).
Python validates every field, resolves the target heading, and performs the change. Anything unclear becomes a
question back to the user, never a guess.
"""
from __future__ import annotations
from typing import Literal, Optional
from pydantic import BaseModel, Field, ValidationError
from .agent import Job, Task, slug, DEFAULT_WORDS, MAX_WORDS
from . import drafting as D
from .spec import TextStyle

STYLE_KEYS = ["body", "chapter", "h1", "h2", "h3", "caption", "table", "code"]

class EditAction(BaseModel):
    action: Literal["rewrite_section", "expand_section", "shorten_section", "add_flowchart",
                    "add_table", "set_style", "unknown"]
    target: str = ""                       # a section heading, e.g. "OBJECTIVES"
    note: str = ""                         # extra instruction for rewrite_section
    columns: list[str] = Field(default_factory=list, max_length=8)    # add_table
    caption: str = ""                      # add_table: what the table is, e.g. "Hardware requirements"
    rows: int = Field(5, ge=3, le=10)
    style_key: Literal["body", "chapter", "h1", "h2", "h3", "caption", "table", "code"] = "body"
    font: str = ""
    size_pt: float = 0
    line_spacing: float = 0
    align: Literal["", "left", "center", "right", "justify"] = ""
    bold: Optional[bool] = None

ROUTER_SYSTEM = ("You convert one instruction about a report into a single JSON action. "
                 "Pick the action from the allowed list. Copy the section heading EXACTLY from the list given. "
                 "Use action 'unknown' if the instruction does not match any action.")

def _schema() -> dict:
    s = EditAction.model_json_schema()
    s["required"] = ["action"]
    return s

class EditResult:
    def __init__(self, message: str, changed: bool = False, ok: bool = True):
        self.message, self.changed, self.ok = message, changed, ok

def set_style(job: Job, key: str, font: str = "", size_pt: float = 0, line_spacing: float = 0,
              align: str = "", bold: bool | None = None) -> EditResult:
    """Deterministic style change -> spec.style_overrides (beats the preset, loses to per-block styles)."""
    if key not in STYLE_KEYS:
        return EditResult(f"Unknown style '{key}'. Choose one of: {', '.join(STYLE_KEYS)}", ok=False)
    patch: dict = {}
    if font: patch["font"] = font.strip()
    if size_pt:
        if not 6 <= size_pt <= 36: return EditResult("Font size must be between 6 and 36 pt.", ok=False)
        patch["size_pt"] = float(size_pt)
    if line_spacing:
        if not 0.8 <= line_spacing <= 3: return EditResult("Line spacing must be between 0.8 and 3.", ok=False)
        patch["line_spacing"] = float(line_spacing)
    if align: patch["align"] = align
    if bold is not None: patch["bold"] = bold
    if not patch:
        return EditResult("Nothing to change: give a font, size, line spacing, alignment or bold.", ok=False)
    TextStyle.model_validate(patch)
    job.data.setdefault("style_overrides", {}).setdefault(key, {}).update(patch)
    job.save(); job.assemble_and_save()
    return EditResult("Style '%s' set: %s" % (key, ", ".join(f"{k}={v}" for k, v in patch.items())), True)

def _add_after(job: Job, anchor: Task, new: Task) -> None:
    tasks = job.tasks()
    last = max(i for i, t in enumerate(tasks) if t.chapter_idx == anchor.chapter_idx and t.heading == anchor.heading)
    tasks.insert(last + 1, new)
    job._store_tasks(tasks)

def apply_edit(job: Job, llm, instruction: str, on_event=None) -> EditResult:
    heads = [t.heading for t in job.tasks() if t.kind == "section"]
    user = (f"Allowed actions: rewrite_section, expand_section, shorten_section, add_flowchart, add_table, set_style, unknown.\n"
            f"Section headings: {' | '.join(heads)}\n"
            f"Style keys: body (normal text), chapter (chapter titles), h1 (section headings), h2, h3, caption, table, code.\n"
            f"For add_table: put the column names in 'columns' and a short title in 'caption'.\n\n"
            f"Instruction: {instruction}")
    try:
        raw = llm.chat_json(ROUTER_SYSTEM, user, _schema(), lambda d: EditAction.model_validate(d).model_dump())
        act = EditAction.model_validate(raw)
    except (ValidationError, Exception) as e:
        return EditResult(f"I could not understand that instruction ({str(e)[:80]}). Try: \"expand the objectives\", "
                          f"\"set body text to 11pt Arial\", \"add a flowchart to system architecture\", "
                          f"\"add a table of tools with columns Tool, Version, Use to technologies used\".", ok=False)
    if act.action == "unknown":
        return EditResult("That does not match an edit I can do. I can rewrite, expand or shorten a section, add a flowchart "
                          "or a table, or change fonts, sizes, spacing and alignment.", ok=False)
    if act.action == "set_style":
        return set_style(job, act.style_key, act.font, act.size_pt, act.line_spacing, act.align, act.bold)

    task, cands = job.find_task(act.target)
    if task is None:
        names = ", ".join(c.heading for c in cands) or ", ".join(heads[:8])
        return EditResult(f"Which section do you mean? Matches: {names}", ok=False)
    if task.kind == "abstract" and act.action in ("add_flowchart", "add_table"):
        return EditResult("The abstract can only be rewritten, expanded or shortened.", ok=False)

    if act.action in ("rewrite_section", "expand_section", "shorten_section"):
        words = task.words
        if act.action == "expand_section": words = int(task.words * 1.5)
        if act.action == "shorten_section": words = max(60, int(task.words * 0.6))
        note = act.note or {"rewrite_section": task.note, "expand_section": "Add more detail and explanation.",
                            "shorten_section": "Be concise."}[act.action]
        job.redo(task, llm, note=note, words=words, on_event=on_event)
        ok = job.is_done(task)
        return EditResult(f"'{task.heading}' {'rewritten' if ok else 'could not be regenerated, the previous text was kept'}"
                          f" (~{words} words).", ok, ok)
    if act.action == "add_flowchart":
        if any(t.kind == "flowchart" and t.heading == task.heading for t in job.tasks()):
            return EditResult(f"'{task.heading}' already has a flowchart. Use \"rewrite\" on it to redraw.", ok=False)
        new = Task(f"{task.id}-flow", "flowchart", task.chapter_idx, task.chapter, task.heading)
        _add_after(job, task, new)
        job.run(llm, on_event, only={new.id})
        return EditResult(f"Flowchart added under '{task.heading}'." if job.is_done(new) else "Flowchart could not be generated.",
                          job.is_done(new), job.is_done(new))
    if act.action == "add_table":
        key = D.table_key(task.heading)
        cols = [c.strip() for c in act.columns if c.strip()]
        if key and not cols:                               # the built-in TEST CASES table
            if any(t.kind == "table" and t.key == key and t.heading == task.heading for t in job.tasks()):
                return EditResult(f"'{task.heading}' already has a test-case table.", ok=False)
            new = Task(f"{task.id}-table", "table", task.chapter_idx, task.chapter, task.heading, key=key)
            _add_after(job, task, new)
        else:
            if len(cols) < 2:
                return EditResult("Which columns should the table have? For example: add a table of hardware "
                                  "requirements with columns Component, Specification, Purpose to system requirements.",
                                  ok=False)
            from .agent import AgentError
            try:
                new = job.add_generated_table(task.heading, act.caption or act.note or task.heading.title(), cols,
                                              act.rows)
            except AgentError as e:
                return EditResult(str(e), ok=False)
        job.run(llm, on_event, only={new.id})
        ok = job.is_done(new)
        return EditResult(f"Table added under '{task.heading}' (written by the model: check every cell)." if ok
                          else "The table could not be generated.", ok, ok)
    return EditResult("Unhandled action.", ok=False)
