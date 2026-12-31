"""Report tools for the main chat assistant: write a report, then change it by asking in chat.

Each tool is a thin wrapper around apra.reports.report_editor / the Report Generation Agent; the
tools only pass short arguments, Python does the editing, and every change can be undone.
"report_id" may be "latest" (the most recent report), a report id (RPT-...) or part of its title.
"""
from __future__ import annotations

from langchain_core.tools import tool

from apra.reports.report_editor import DETAIL_FIELDS, EditError, ReportEditor, list_reports


def _run(fn, *args, **kwargs) -> str:
    try:
        return fn(*args, **kwargs)
    except EditError as e:
        return f"Not changed: {e}"
    except Exception as e:      # noqa: BLE001 - the chat must keep going and say what happened
        return f"Not changed, error: {type(e).__name__}: {str(e)[:300]}"


@tool
def write_report(title: str, project_brief: str = "", report_kind: str = "project",
                 chapters: str = "phase1") -> str:
    """
    Write a new report (DOCX + PDF) from the indexed research papers. Takes a few minutes.
    report_kind: "project" (the user's own project; project_brief is required: what it is, how it
    works, tools used) or "survey" (a literature survey of the topic; no brief needed).
    chapters: "phase1" (Introduction, Literature Survey, Requirements, System Design) or "full"
    (adds Implementation, Testing, Conclusion). Copy the user's brief word for word.
    """
    from apra.agents.report_generation import ReportGenerationAgent
    from apra.schemas import ResearchRequest, TaskType

    def go() -> str:
        kind = TaskType.PROJECT_REPORT if report_kind.strip().lower().startswith("proj") else TaskType.LITERATURE_REVIEW
        req = ResearchRequest.from_settings(title.strip(), kind)
        report, result = ReportGenerationAgent().write(req, brief=project_brief if kind == TaskType.PROJECT_REPORT
                                                       else "", outline="full" if chapters.strip() == "full" else "phase1")
        failed = [c.name for c in result.validation_results if c.status.value == "failed"]
        return (f"Report {report.report_id} written ({result.status.value}). Files: "
                + ", ".join(a.uri for a in result.artifacts if a.artifact_type in ("docx", "pdf"))
                + (f". Failed checks: {failed}" if failed else ". All document checks passed."))
    return _run(go)


@tool
def list_my_reports() -> str:
    """List the most recent generated reports with their ids and titles."""
    reps = list_reports(10)
    return "\n".join(f"{r['id']} | {r['title']} | {r['modified']}" for r in reps) or "No reports yet."


@tool
def show_report_outline(report_id: str = "latest") -> str:
    """
    Show a report's chapters, sections, figures, tables and front-matter details (guide, HoD,
    students). Use this first when the user wants to change a report, to get the exact section names.
    """
    return _run(lambda: ReportEditor(report_id).outline())


@tool
def change_report_details(detail: str, new_value: str, report_id: str = "latest") -> str:
    """
    Change a front-matter detail of a report (cover, certificate ...) and re-render it.
    detail is one of: title, guide, guide_designation, hod, principal, coordinator,
    coordinator_designation, students, academic_year, institution, department, branch, course_code, place.
    For a person, new_value may be "Name, Designation". students format: "Name USN; Name USN".
    """
    return _run(lambda: ReportEditor(report_id).set_detail(detail, new_value))


@tool
def save_details_for_future_reports(report_id: str = "latest") -> str:
    """
    Use this report's front-matter details (guide, HoD, students, college ...) for all future reports.
    Only call it when the user explicitly asks to keep or save these details for future reports.
    """
    return _run(lambda: ReportEditor(report_id).save_profile())


@tool
def add_report_diagram(section: str, description: str, diagram_type: str = "flowchart",
                       report_id: str = "latest", caption: str = "") -> str:
    """
    Draw a new diagram and add it at the end of a report section.
    diagram_type: "flowchart" (a process, step by step), "architecture" (layers and components) or
    "block" (block / data-flow diagram). description says what to draw, e.g. "how a packet is
    classified as normal or attack". section is a section name from show_report_outline.
    """
    return _run(lambda: ReportEditor(report_id).add_diagram(section, description, diagram_type, caption))


@tool
def add_report_image(section: str, image_path: str, caption: str, report_id: str = "latest") -> str:
    """Add an image file (screenshot, photo, PNG/JPG) with a caption at the end of a report section."""
    return _run(lambda: ReportEditor(report_id).add_image(section, image_path, caption))


@tool
def rewrite_report_section(section: str, instruction: str, report_id: str = "latest") -> str:
    """
    Rewrite the text of one report section following the user's instruction, e.g. "make it longer",
    "explain the CIC-IDS2017 dataset in more detail", "make it simpler". Figures and tables of the
    section are kept. New numbers or citations that were not in the section are refused.
    """
    return _run(lambda: ReportEditor(report_id).rewrite_section(section, instruction))


@tool
def add_report_section(after_section: str, heading: str, instruction: str, report_id: str = "latest") -> str:
    """Write a new section with the given heading and insert it after an existing section."""
    return _run(lambda: ReportEditor(report_id).add_section(after_section, heading, instruction))


@tool
def remove_from_report(section: str, item: str = "", report_id: str = "latest") -> str:
    """
    Remove something from a report. item = words from the caption of a figure, diagram or table in
    that section; leave item empty to remove the whole section.
    """
    return _run(lambda: ReportEditor(report_id).remove(section, item))


@tool
def undo_report_change(report_id: str = "latest") -> str:
    """Undo the last change made to a report (restores the previous version and re-renders it)."""
    return _run(lambda: ReportEditor(report_id).undo())


REPORT_TOOLS = [write_report, list_my_reports, show_report_outline, change_report_details,
                save_details_for_future_reports, add_report_diagram, add_report_image, rewrite_report_section,
                add_report_section, remove_from_report, undo_report_change]

REPORT_RULES = f"""
REPORT RULES:

- write_report writes a new report from the indexed papers (a few minutes). A project report
  needs the user's project brief; copy it exactly. Ask for it if missing.
- To change an existing report, call the matching tool directly. Pass the section name as the
  user said it (e.g. "Scope of the Project", "System Design"); if it does not match, the tool
  answers with the valid section names - then call the tool again with the right one.
  * guide, HoD, principal, students, title, year ... -> change_report_details
    (details: {", ".join(DETAIL_FIELDS)})
  * keep those details for future reports (only if the user asks) -> save_details_for_future_reports
  * new flowchart / architecture / block diagram -> add_report_diagram
  * a screenshot or picture file -> add_report_image
  * longer, shorter, simpler, more detail -> rewrite_report_section
  * a new section -> add_report_section
  * delete a figure, table or section -> remove_from_report
  * "undo", "revert" -> undo_report_change
  * "what is in my report", "show sections" -> show_report_outline
- Use report_id "latest" unless the user names another report.
- Report back exactly what the tool returned, including file paths and anything "Not changed".
- Never claim a report was changed unless the tool says so.
"""
