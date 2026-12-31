"""inspect_generated_document (spec 5.5 QA, 38.4 Report Generation Agent).

Re-opens the rendered DOCX and checks it against the ResearchReport it came from. Visual QA
(page overflow, clipped tables) needs someone or something to look at the rendered pages; it is
always reported as not_run here, never as passed.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Dict, List, Set, Tuple

from apra.schemas.common import CheckStatus
from apra.schemas.report import ResearchReport
from apra.schemas.tasks import ValidationCheck
from apra.utils.text import norm

_CITE_RE = re.compile(r"\[(\d+)(?:, pp?\. ([\d, ]+))?\]")
_PLACEHOLDER_RE = re.compile(r"\{\{|\}\}|\bTODO\b|lorem ipsum|\[\[|<placeholder>", re.I)


def docx_text(path: Path) -> Tuple[str, int, List[str]]:
    """(all text, number of tables, heading texts)."""
    from docx import Document
    doc = Document(str(path))
    parts, headings = [], []
    for p in doc.paragraphs:
        parts.append(p.text)
        if p.style is not None and p.style.name.lower().startswith(("heading", "title")):
            headings.append(p.text)
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts), len(doc.tables), headings


def allowed_citations(report: ResearchReport, source_map: dict) -> Set[Tuple[int, int]]:
    """(reference number, page) pairs that the report's evidence actually supports."""
    allowed = set()
    for sec in report.sections:
        for b in sec.blocks:
            for sid in b.source_ids:
                rec = source_map.get(sid)
                if rec and rec["filename"] in report.papers:
                    allowed.add((report.papers.index(rec["filename"]) + 1, int(rec["page"])))
    return allowed


_IEEE_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def check_ieee_citations(text: str, report: ResearchReport, source_map: dict) -> Tuple[CheckStatus, str]:
    """Delivered document: "[2]" / "[1, 3]" must name a reference whose evidence the report uses."""
    used = {r for r, _ in allowed_citations(report, source_map)}
    bad, n_cites = [], 0
    for m in _IEEE_RE.finditer(text):
        for r in (int(x) for x in m.group(1).split(",")):
            n_cites += 1
            if r not in used:
                bad.append(m.group(0))
    leftover = re.findall(r"\[\d+,\s*pp?\.\s*[\d, ]+\]", text)
    if bad or leftover:
        return CheckStatus.FAILED, (f"{len(bad)} citation(s) name a reference the report's evidence does not use: "
                                    f"{sorted(set(bad))[:5]}" if bad else f"page tags left in the document: {leftover[:3]}")
    if n_cites == 0 and report.reported_blocks():
        return CheckStatus.FAILED, "no citations found in the document"
    return CheckStatus.PASSED, f"{n_cites} citations, each to a reference whose evidence is used"


def check_citations(text: str, report: ResearchReport, source_map: dict) -> Tuple[CheckStatus, str]:
    allowed = allowed_citations(report, source_map)
    bad, n_cites = [], 0
    for m in _CITE_RE.finditer(text):
        ref = int(m.group(1))
        if ref < 1 or ref > len(report.papers):
            if m.group(2):           # "[7, p. 3]" with no reference 7 is a broken citation;
                bad.append(m.group(0))
            continue                 # a bare "[9]" inside a fact is the paper's own reference, not ours
        n_cites += 1
        for page in [int(p) for p in (m.group(2) or "").replace(" ", "").split(",") if p]:
            if (ref, page) not in allowed:
                bad.append(m.group(0))
    if bad:
        return CheckStatus.FAILED, f"{len(bad)} citation(s) do not match the evidence: {sorted(set(bad))[:5]}"
    if n_cites == 0 and report.reported_blocks():
        return CheckStatus.FAILED, "no citations found in the document"
    return CheckStatus.PASSED, f"{n_cites} citations resolve to a cited source page"


def inspect_docx(path: Path, report: ResearchReport, source_map: dict, clean: bool = True) -> List[ValidationCheck]:
    """clean: the document is the delivered version (IEEE citations, audit sections kept out of it)."""
    from apra.reports.docx_export import doc_text, document_blocks, in_document
    checks: List[ValidationCheck] = []
    try:
        text, n_tables, _ = docx_text(path)
    except Exception as e:      # noqa: BLE001 - any failure to reopen is the finding
        return [ValidationCheck(name="docx_reopens", status=CheckStatus.FAILED, details=str(e))]
    checks.append(ValidationCheck(name="docx_reopens", status=CheckStatus.PASSED,
                                  details=f"{path.stat().st_size} bytes"))
    flat = norm(text)
    n = len(report.papers)
    shown = [s for i, s in enumerate(report.sections) if in_document(report, i, clean)]
    blocks = [b for s in shown for b in (document_blocks(s.blocks) if clean else s.blocks)]
    as_doc = (lambda b: doc_text(b, n)) if clean else (lambda b: b.text)

    missing_heads = [s.heading for s in shown if norm(s.heading) not in flat]
    checks.append(ValidationCheck(name="headings_present",
                                  status=CheckStatus.FAILED if missing_heads else CheckStatus.PASSED,
                                  details=f"missing: {missing_heads[:5]}" if missing_heads else
                                  f"{len(shown)} headings found"))

    facts = [b for b in blocks if b.provenance == "reported" and b.kind != "table"]
    missing = [b.text for b in facts
               if norm(as_doc(b) if clean else b.text.rsplit(" [", 1)[0]) not in flat]
    checks.append(ValidationCheck(name="facts_present",
                                  status=CheckStatus.FAILED if missing else CheckStatus.PASSED,
                                  details=f"{len(missing)} of {len(facts)} missing, e.g. {missing[:2]}" if missing
                                  else f"all {len(facts)} presented facts found"))
    gen = [b for b in blocks if b.provenance == "generated" and b.kind in ("paragraph", "bullet", "numbered")]
    gen_missing = [b.text[:80] for b in gen if norm(as_doc(b)) not in flat]
    checks.append(ValidationCheck(name="generated_text_present",
                                  status=CheckStatus.FAILED if gen_missing or not gen else CheckStatus.PASSED,
                                  details=f"{len(gen_missing)} of {len(gen)} missing, e.g. {gen_missing[:1]}"
                                  if gen_missing else (f"all {len(gen)} checked paragraphs found" if gen
                                                       else "no generated text in the document")))
    if clean:
        leaked = [h for h in ("Evidence Register", "Verification Summary", "Evidence Status") if norm(h) in flat]
        checks.append(ValidationCheck(name="no_audit_sections",
                                      status=CheckStatus.FAILED if leaked else CheckStatus.PASSED,
                                      details=f"found {leaked}" if leaked else
                                      "audit sections are in evidence_trace.md, not the document"))

    n_fig = sum(1 for b in blocks if b.kind == "figure")
    if n_fig:
        from docx import Document
        n_img = len(Document(str(path)).inline_shapes)
        checks.append(ValidationCheck(name="figures_present",
                                      status=CheckStatus.PASSED if n_img >= n_fig else CheckStatus.FAILED,
                                      details=f"{n_img} images in the document, {n_fig} figures expected"
                                      + ("" if n_img >= n_fig else " (a diagram failed to render - see warnings)")))

    n_expected = sum(1 for b in blocks if b.kind == "table")
    checks.append(ValidationCheck(name="tables_present",
                                  status=CheckStatus.PASSED if n_tables >= n_expected else CheckStatus.FAILED,
                                  details=f"{n_tables} Word tables, {n_expected} expected"))

    status, details = (check_ieee_citations if clean else check_citations)(text, report, source_map)
    checks.append(ValidationCheck(name="citations_resolve", status=status, details=details))

    ph = sorted(set(m.group(0) for m in _PLACEHOLDER_RE.finditer(text)))
    checks.append(ValidationCheck(name="no_placeholders", status=CheckStatus.FAILED if ph else CheckStatus.PASSED,
                                  details=f"found {ph}" if ph else "none"))
    return checks


def inspect_pdf(path: Path | None) -> ValidationCheck:
    if not path or not Path(path).exists():
        return ValidationCheck(name="pdf_rendered", status=CheckStatus.NOT_RUN, mandatory=False,
                               details="no PDF (LibreOffice missing or PDF not requested)")
    try:
        from pypdf import PdfReader
        n = len(PdfReader(str(path)).pages)
    except Exception as e:      # noqa: BLE001
        return ValidationCheck(name="pdf_rendered", status=CheckStatus.FAILED, mandatory=False, details=str(e))
    return ValidationCheck(name="pdf_rendered", status=CheckStatus.PASSED if n > 0 else CheckStatus.FAILED,
                           mandatory=False, details=f"{n} pages")


def render_qa_markdown(checks: List[ValidationCheck], gates: Dict[str, str]) -> str:
    lines = ["# Document QA", "", "| Check | Status | Details |", "|---|---|---|"]
    lines += [f"| {c.name} | {c.status.value} | {c.details} |" for c in checks]
    lines += ["", "## Quality gates (spec 38.7)", ""]
    lines += [f"- **{k}**: {v}" for k, v in gates.items()]
    lines += ["", "visual_qa_passed is `not_run`: nobody has looked at the rendered pages yet. "
                  "Open the PDF and check tables and page breaks before calling the layout verified."]
    return "\n".join(lines)
