"""ResearchReport -> report_agent ReportSpec -> DOCX / PDF / MD / HTML (spec 5.5, 37).

The APRA Report Agent decides WHAT the report says; packages/report_agent decides HOW the
document is formatted (preset or the user's saved .docx template). Nothing here formats Word
directly.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from apra.reports.citation_style import cell_style, paragraph_style
from apra.reports.grounded_writer import CITE_RE
from apra.schemas.report import ReportBlock, ResearchReport

DOCUMENT_TYPES = {"project_report": "Project Report", "literature_review": "Literature Survey Report",
                  "research_document": "Research Document"}


def _ra():
    try:
        import report_agent  # noqa: F401
        from report_agent import spec as ra_spec
        return ra_spec
    except ImportError as e:      # pragma: no cover - depends on the install
        raise RuntimeError("report_agent is not installed: run  pip install -e packages\\report_agent") from e


def document_blocks(blocks: List[ReportBlock]) -> List[ReportBlock]:
    """The blocks that go into the delivered document: no APRA notes, IEEE citations."""
    return [b for b in blocks if b.kind != "note"]


def doc_text(b: ReportBlock, n_papers: int) -> str:
    return paragraph_style(b.text, n_papers)


def doc_cell(text: str) -> str:
    return text.strip() if CITE_RE.fullmatch(text.strip()) else cell_style(text)


def _blocks(blocks: List[ReportBlock], table_prefix: str, counter: List[int], n_papers: int = 0,
            clean: bool = True) -> list:
    S = _ra()
    out: list = []
    items: list = []                        # consecutive list items of one kind
    state = {"ordered": False}
    photos: list = []
    text = (lambda b: doc_text(b, n_papers)) if clean else (lambda b: b.text)
    cell = doc_cell if clean else (lambda c: c)

    def flush():
        if items:
            out.append(S.ListBlock(items=list(items), ordered=state["ordered"]))
            items.clear()
        if photos:
            out.append(S.Gallery(items=list(photos), columns=2))
            photos.clear()

    for b in (document_blocks(blocks) if clean else blocks):
        if b.kind in ("bullet", "numbered"):
            ordered = b.kind == "numbered"
            if items and ordered != state["ordered"] or photos:
                flush()
            state["ordered"] = ordered
            items.append(rich_item(text(b), S))
            continue
        if b.kind == "gallery":
            if items:
                out.append(S.ListBlock(items=list(items), ordered=state["ordered"]))
                items.clear()
            photos.append(S.GalleryItem(path=b.image_path, caption=b.caption))
            continue
        flush()
        if b.kind == "paragraph":
            out.append(S.Paragraph(text=text(b)))
        elif b.kind == "note":
            out.append(S.Paragraph(text=b.text, style=S.TextStyle(italic=True)))
        elif b.kind == "figure":
            counter[0] += 1
            fid = f"fig_{table_prefix}_{counter[0]}"
            if b.image_path:
                out.append(S.Figure(id=fid, caption=b.caption, path=b.image_path, width_cm=14.0))
            elif b.steps:
                out.append(S.Diagram(id=fid, caption=b.caption, steps=list(b.steps), width_cm=11.0))
            else:
                out.append(S.Diagram(id=fid, caption=b.caption, engine=b.engine, source=b.diagram_source,
                                     width_cm=15.0))
        elif b.kind == "table":
            counter[0] += 1
            n = len(b.header)
            widths = _widths(b.header)
            rows = [[cell(c) for c in r] for r in b.rows] or [["—"] * n]
            out.append(S.TableBlock(id=f"tbl_{table_prefix}_{counter[0]}", caption=b.caption or None,
                                    header=b.header, rows=rows,
                                    col_widths_pct=widths, col_align=["left"] * n,
                                    style=S.TextStyle(size_pt=9 if n >= 4 else 10)))
    flush()
    return out


_LEAD_IN = re.compile(r"^([A-Z][^:]{1,48}):\s+(\S.*)$", re.S)


def rich_item(t: str, S):
    """"Term: explanation" -> bold term + plain explanation (VTU style list items)."""
    m = _LEAD_IN.match(t.strip())
    if not m or len(m.group(1).split()) > 7:
        return t
    return [S.Run(text=m.group(1) + ": ", style=S.TextStyle(bold=True)), S.Run(text=m.group(2))]


def _widths(header: List[str]) -> List[float]:
    """Narrow columns for refs/pages/counts, the rest share the width."""
    narrow = {"Ref": 7, "Page": 7, "Pages": 8, "Failed": 9, "Facts": 8, "Passages": 12, "Status": 13,
              "Value(s)": 13, "Processed": 14, "Aspect": 13, "#": 6, "FR#": 9, "NFR#": 10, "Priority": 12,
              "Paper": 20}
    n = len(header)
    fixed = [narrow.get(h) for h in header]
    n_free = sum(w is None for w in fixed)
    if n_free == 0:
        return [round(100 / n, 2)] * n
    free_w = (100 - sum(w for w in fixed if w)) / n_free
    return [round(w if w else free_w, 2) for w in fixed]


def to_report_spec(report: ResearchReport, preset: str = "vtu_mini_project", meta: Optional[dict] = None,
                   references: Optional[List[str]] = None, clean: bool = True, layout: Optional[dict] = None):
    """clean (default): the delivered document - IEEE citations, no APRA notes, no audit appendices
    (those go to evidence_trace.md), template front matter (cover, certificate, ...) when meta names
    the students. clean=False keeps every tag and appendix (debugging).
    layout (Stage I1 documents): {"title_block": [lines under the title], "toc": False, "page_breaks": False,
    "columns": 2 (everything after the title), "ieee_abstract": True ('Abstract—...' run-in paragraph),
    "index_terms": [...], "title_style" / "line_style": {TextStyle}}; reports leave it out and keep their
    front matter, contents page and one chapter per page."""
    layout = layout or {}
    S = _ra()
    try:                                     # section headings in capitals unless the template's h1 says otherwise
        from report_agent.presets import load_preset
        styles = load_preset(preset).get("styles", {})
        caps = styles.get("h1", {}).get("all_caps", True)
        chapter_caps = styles.get("chapter", {}).get("all_caps", True)     # IEEE: small caps on 'Related Work'
    except Exception:                        # noqa: BLE001
        caps = chapter_caps = True
    meta = {"title": report.title,
            "document_type": DOCUMENT_TYPES.get(report.report_type.value, "Research Report"),
            "academic_year": str(datetime.now().year), **(meta or {})}
    n = len(report.papers)
    front, after_toc, body, back, gallery = [], [], [], [], []
    counter = [0]
    chapter = None
    for i, sec in enumerate(report.sections):
        if sec.part == "front":
            target = after_toc if sec.heading.lower().startswith("list of") else front
            target.append(S.Section(id=f"front{i}", kind="abstract" if target is front else "custom",
                                    title=sec.heading.upper(), page_numbering="roman",
                                    blocks=_blocks(sec.blocks, f"f{i}", counter, n, clean)))
        elif sec.part == "gallery":
            gallery.append(S.Section(id=f"gallery{i}", kind="gallery", title=sec.heading.upper(),
                                     blocks=_blocks(sec.blocks, f"g{i}", counter, n, clean)))
        elif sec.part == "appendix":
            if clean:
                continue
            back.append(S.Section(id=f"appendix{i}", kind="appendix",
                                  title=f"APPENDIX {chr(65 + len(back))}: {sec.heading.upper()}",
                                  blocks=_blocks(sec.blocks, f"a{i}", counter, n, clean)))
        elif sec.level == 1 or chapter is None:
            chapter = S.Section(id=f"ch{i}", kind="chapter",
                                title=sec.heading.upper() if chapter_caps else sec.heading,
                                restart_numbering=not body, new_page=layout.get("page_breaks", True) or not body,
                                blocks=_blocks(sec.blocks, f"c{i}", counter, n, clean))
            body.append(chapter)
        else:
            if not in_document(report, i, clean):
                continue                                  # a section left with nothing to show
            blocks = _blocks(sec.blocks, f"c{i}", counter, n, clean)
            title = sec.heading if (sec.level >= 3 or not caps) else sec.heading.upper()
            chapter.blocks.append(S.Heading(level=sec.level - 1, text=title))
            chapter.blocks.extend(blocks)
    refs = [S.Section(id="references", kind="references", title="REFERENCES" if chapter_caps else "References",
                      new_page=layout.get("page_breaks", True))] if references else []
    toc = [S.Section(id="toc", kind="toc", title="CONTENTS", page_numbering="roman")] if layout.get("toc", True) else []
    if "title_block" in layout:               # documents: the title on page 1 instead of a cover
        look = {"size_pt": 18, "bold": True, "align": "center", "space_after_pt": 6, **layout.get("title_style", {})}
        under = {"size_pt": 11, "italic": True, "align": "center", "space_after_pt": 2, **layout.get("line_style", {})}
        lines = [S.Paragraph(text=report.title, style=S.TextStyle(**look))]
        lines += [S.Paragraph(text=t, style=S.TextStyle(**under)) for t in layout["title_block"] if t]
        if layout.get("ieee_abstract"):
            front = [_ieee_abstract(S, f, layout.get("index_terms") or []) for f in front]
        pages = "roman" if toc else "arabic"      # with a contents page the front matter counts i, ii, ...
        front = [S.Section(id="title", kind="custom", title="", show_title=False, page_numbering=pages,
                           new_page=False, blocks=lines)] + [
            f.model_copy(update={"new_page": False, "page_numbering": pages}) for f in front]
        if body and not toc:
            body[0] = body[0].model_copy(update={"new_page": False, "restart_numbering": False})
        if layout.get("columns", 1) > 1:          # IEEE: the title spans the page, the rest runs in columns
            cols = layout["columns"]
            front = front[:1] + [f.model_copy(update={"columns": cols}) for f in front[1:]]
            body = [b.model_copy(update={"columns": cols}) for b in body]
            refs = [r.model_copy(update={"columns": cols}) for r in refs]
    sections = front + toc + after_toc + body + refs + gallery + back
    auto = bool(clean and meta.get("students"))
    return S.ReportSpec(preset=preset, meta=S.Meta(**meta), sections=sections,
                        references=references or [], auto_front_matter=auto,
                        output_formats=["docx", "pdf"])


def _ieee_abstract(S, section, index_terms: List[str]):
    """The abstract as IEEE prints it: no heading, a bold 9 pt run-in paragraph 'Abstract—...', then
    'Index Terms—...'. Other front sections pass through unchanged."""
    if section.kind != "abstract" or not section.title.lower().startswith("abstract"):
        return section
    text = " ".join(b.text if isinstance(b.text, str) else "".join(r.text for r in b.text)
                    for b in section.blocks if isinstance(b, S.Paragraph)).strip()
    look = S.TextStyle(size_pt=9, bold=True)
    para = S.TextStyle(align="justify", space_after_pt=4, first_line_indent_cm=0.35)
    blocks = [S.Paragraph(text=[S.Run(text="Abstract—", style=S.TextStyle(size_pt=9, bold=True, italic=True)),
                                S.Run(text=text, style=look)], style=para)]
    if index_terms:
        blocks.append(S.Paragraph(text=[S.Run(text="Index Terms—", style=S.TextStyle(size_pt=9, bold=True,
                                                                                         italic=True)),
                                        S.Run(text=", ".join(index_terms), style=look)],
                                  style=S.TextStyle(align="justify", space_after_pt=8, first_line_indent_cm=0.35)))
    return section.model_copy(update={"kind": "custom", "show_title": False, "title": "", "blocks": blocks})


def in_document(report: ResearchReport, i: int, clean: bool = True) -> bool:
    """Whether section i appears in the delivered document (same rule as to_report_spec)."""
    sec = report.sections[i]
    if not clean:
        return True
    if sec.part == "appendix":
        return False
    return sec.level == 1 or bool(document_blocks(sec.blocks)) or _has_children(report, i)


def _has_children(report: ResearchReport, i: int) -> bool:
    lvl = report.sections[i].level
    nxt = report.sections[i + 1] if i + 1 < len(report.sections) else None
    return bool(nxt and nxt.part == "body" and nxt.level > lvl)


def evidence_trace_markdown(report: ResearchReport, references: List[str]) -> str:
    """Everything kept out of the document: each paragraph with its sentence-level citations
    [n, p. x], APRA's notes, and the audit sections (evidence status, verification, register)."""
    L = [f"# Evidence trace: {report.title}", "",
         "This file is not part of the report. It shows, for every paragraph of the report, the source "
         "page behind each sentence ([n, p. x] = reference n, page x), the notes APRA kept out of the "
         "document, and the verification audit.", "", "## References", ""]
    L += [f"[{i}] {r}" for i, r in enumerate(references, 1)] + [""]
    for sec in report.sections:
        L += ["#" * min(sec.level + 1, 4) + " " + sec.heading + (" (audit)" if sec.part == "appendix" else ""), ""]
        for b in sec.blocks:
            if b.kind == "table":
                L += [f"*Table: {b.caption}* ({b.provenance})", "",
                      "| " + " | ".join(b.header) + " |", "|" + "---|" * len(b.header)]
                L += ["| " + " | ".join(c.replace("|", "/").replace("\n", " ") for c in r) + " |" for r in b.rows]
                L.append("")
            elif b.kind in ("figure", "gallery"):
                L += [f"*{'Figure' if b.kind == 'figure' else 'Photo'}: {b.caption}* ({b.provenance})", ""]
            else:
                tag = {"note": "NOTE (not in document)", "generated": "checked LLM text",
                       "reported": "verified fact", "apra": "APRA", "synthesis": "synthesis"}
                label = tag["note"] if b.kind == "note" else tag.get(b.provenance, b.provenance)
                L += [f"- *{label}*: {b.text}", ""]
    return "\n".join(L)


def export_report(report: ResearchReport, out_dir: Path, formats: List[str], preset: str = "vtu_mini_project",
                  meta: Optional[dict] = None, references: Optional[List[str]] = None,
                  diagrams: bool = True, clean: bool = True,
                  layout: Optional[dict] = None) -> Tuple[Dict[str, Path], List[str], object]:
    from report_agent.export import export_all, safe_stem
    spec = to_report_spec(report, preset, meta, references, clean, layout)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report_spec.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    files, warnings = export_all(spec, out_dir, formats=formats, base_dir=out_dir,
                                 stem=safe_stem(report.title), diagrams=diagrams)
    return files, warnings, spec
