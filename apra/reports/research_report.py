"""Build a typed ResearchReport - a project report or a literature-survey report - from verified
evidence (spec 5.5, 14).

The paper comparison lives only in the Literature Survey chapter. A *reported* block is one
verified fact with its claim id, source ids and pages; *synthesis* tables cite every fact they use;
*generated* blocks are LLM text that passed the sentence checks of grounded_writer; *apra* text is
status/method notes and makes no claim about a paper.

Citations are numeric: "[2, p. 6]" = reference 2 (the report's paper list), page 6. The
reference list only states what APRA knows for certain about a local file; it never invents
authors, titles or years (spec 5.5 "Must not do").
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from apra.config import settings
from apra.reports.coverage import build_paper_coverage
from apra.reports.evidence_audit import EvidenceBundle
from apra.schemas.claims import CitationAudit
from apra.schemas.common import TaskType
from apra.schemas.coverage import PaperCoverage
from apra.schemas.report import ReportBlock, ReportSection, ResearchReport
from apra.tools.evidence.dossier import facts_for, rank_facts
from apra.tools.evidence.provenance import document_id_for
from apra.tools.retrieval.indexing import load_manifest
from apra.utils.text import numbers_in

MATRIX_FACTS_PER_CELL = 2
MATRIX_CELL_CHARS = 260

MATRIX_ROWS = [("Objective", ["objective"]), ("Problem", ["problem"]), ("Methodology", ["methodology"]),
               ("Algorithms", ["algorithms"]), ("Dataset", ["dataset"]), ("Metrics", ["metrics"]),
               ("Results", ["results"]), ("Advantages", ["advantages"]), ("Limitations", ["limitations"]),
               ("Future work", ["future_work"])]
NOT_REPORTED = "Not reported in the verified evidence."


# ------------------------------------------------------------------ citations
def cite(papers: List[str], filename: str, pages: List[int]) -> str:
    n = papers.index(filename) + 1
    pages = sorted(set(pages))
    if not pages:
        return f"[{n}]"
    if len(pages) == 1:
        return f"[{n}, p. {pages[0]}]"
    return f"[{n}, pp. {', '.join(str(p) for p in pages)}]"


def _pages(fact: dict, source_map: dict) -> List[int]:
    pages = [int(source_map[s]["page"]) for s in fact.get("ids", []) if s in source_map]
    return sorted(set(pages)) or [int(fact.get("page", 0))]


def fact_block(fact: dict, filename: str, papers: List[str], source_map: dict,
               kind: str = "bullet", with_paper: bool = False) -> ReportBlock:
    pages = _pages(fact, source_map)
    prefix = f"{filename}: " if with_paper else ""
    return ReportBlock(kind=kind, provenance="reported", text=f"{prefix}{fact['fact']} {cite(papers, filename, pages)}",
                       claim_id=fact["claim_id"], source_ids=fact["ids"], filename=filename, pages=pages)


def _notes(fact: dict) -> List[ReportBlock]:
    return [ReportBlock(kind="note", text=f"Note: {n}") for n in fact.get("audit_notes", [])]


def _note(text: str) -> ReportBlock:
    return ReportBlock(kind="note", text=text)


# ------------------------------------------------------------------ shared sections
def _coverage_rows(bundle: EvidenceBundle, papers: List[str]) -> List[PaperCoverage]:
    return [build_paper_coverage(fn, p.total_chunks, p.selected_chunks, p.stats, p.full_dossier,
                                 manifest=load_manifest(fn)) for fn, p in bundle.papers.items() if fn in papers]


def status_section(bundle: EvidenceBundle, audit: CitationAudit, papers: List[str]) -> ReportSection:
    blocks = [
        _note(f"Evidence gate: {audit.gate.value}. " + "; ".join(audit.gate_reasons) + "."),
        _note(f"Facts about the papers were extracted from their text, quote-checked against the passage and "
              f"confirmed by the Citation and Evidence Agent ({audit.verifier_version}); only supported facts "
              f"are used. Language-model text that cites a paper was checked sentence by sentence against "
              f"those facts, and its numbers against the facts and the author's brief; sentences that failed "
              f"were removed. Uncited sentences are the writer's framing, not findings. Citations [n, p. x] "
              f"refer to the reference list and the page of the cited passage. Quality mode: "
              f"{settings.quality_mode}."),
    ]
    rows = []
    for c in _coverage_rows(bundle, papers):
        rows.append([str(papers.index(c.filename) + 1), c.filename, str(c.page_count or "?"),
                     str(c.indexed_chunks), f"{c.processed_chunks} ({c.processed_pct:.0f}%)",
                     str(c.failed_chunks), str(c.facts_retained),
                     "; ".join(c.labels()) or "complete"])
    blocks.append(ReportBlock(kind="table", caption="Source coverage (each measure is separate)",
                              header=["Ref", "Paper", "Pages", "Passages", "Processed", "Failed",
                                      "Facts", "Status"], rows=rows))
    return ReportSection(heading="Scope and evidence status", blocks=blocks)


def verification_section(audit: CitationAudit) -> ReportSection:
    counts = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in sorted(audit.status_counts.items()))
    blocks = [_note(f"{audit.claims_total} extracted facts were checked: {counts}. "
                    f"{audit.claims_rendered} supported facts are presented. "
                    f"Audit id {audit.audit_id}; audit completed: {audit.audit_completed}.")]
    if audit.source_inconsistencies:
        blocks.append(ReportBlock(kind="paragraph", text="Inconsistencies found inside the source papers:"))
        blocks += [ReportBlock(kind="bullet", text=t) for t in audit.source_inconsistencies]
    if audit.withheld_claims:
        blocks.append(ReportBlock(kind="paragraph",
                                  text=f"{len(audit.withheld_claims)} extracted statements were withheld because "
                                       "their cited passage does not fully support them:"))
        blocks += [ReportBlock(kind="bullet", text=w.split(" — ")[0]) for w in audit.withheld_claims[:30]]
    return ReportSection(heading="Verification Summary", blocks=blocks)


def evidence_register(blocks: List[ReportBlock], papers: List[str], source_map: dict,
                      fact_by_sid: dict) -> ReportBlock:
    """Claim-to-source mapping (spec 5.5): every source passage the report's text relies on."""
    rows, seen = [], set()
    for b in blocks:
        for sid in b.source_ids:
            if sid in seen or sid not in source_map:
                continue
            seen.add(sid)
            rec = source_map[sid]
            if rec["filename"] not in papers:
                continue
            rows.append([str(papers.index(rec["filename"]) + 1), str(rec["page"]), rec.get("canonical_id", sid),
                         fact_by_sid.get(sid, "")[:160] or "(passage used by a table)"])
    rows.sort(key=lambda r: (int(r[0]), int(r[1]), r[2]))
    return ReportBlock(kind="table", caption="Evidence register: source passages behind the report's statements",
                       header=["Ref", "Page", "Source ID", "Verified fact from this passage"], rows=rows)


def _references(papers: List[str]) -> List[str]:
    out = []
    for fn in papers:
        m = load_manifest(fn) or {}
        pages = f", {m['page_count']} pages" if m.get("page_count") else ""
        sha = f", SHA-256 {m['file_sha256'][:12]}…" if m.get("file_sha256") else ""
        out.append(f"{fn} (local PDF, document id {document_id_for(fn)}{pages}{sha}). "
                   "Bibliographic details not yet verified.")
    return out


def _finish(report: ResearchReport, bundle: EvidenceBundle, audit: CitationAudit) -> ResearchReport:
    blocks = report.reported_blocks() + report.generated_blocks()
    fact_by_sid = {}
    for fn in report.papers:
        for facts in bundle.papers[fn].shown_dossier.values():
            for f in facts if isinstance(facts, list) else []:
                for sid in f.get("ids", []):
                    fact_by_sid.setdefault(sid, f["fact"])
    report.sections.append(ReportSection(heading="Evidence Register", part="appendix", blocks=[
        evidence_register(blocks, report.papers, bundle.source_map, fact_by_sid)]))
    report.source_ids_used = sorted({s for sec in report.sections for s in sec.source_ids})
    report.verification_summary = {"gate": audit.gate.value, **audit.status_counts,
                                   "presented": audit.claims_rendered}
    report.coverage_summary = {c.filename: c.model_dump() for c in _coverage_rows(bundle, report.papers)}
    report.evidence_gate, report.audit_id = audit.gate.value, audit.audit_id
    report.warnings += [f"source inconsistency: {t}" for t in audit.source_inconsistencies]
    return ResearchReport.model_validate(report.model_dump())     # re-run all validators


def numeric_results_table(papers: List[str], bundle: EvidenceBundle) -> Optional[ReportBlock]:
    """Every reported number with paper and page (spec 15.4). Values are copied, never computed."""
    rows, ids = [], []
    for fn in papers:
        for f in facts_for(bundle.papers[fn].shown_dossier, ["results", "metrics"], include_related=False):
            nums = numbers_in(f["fact"])
            if not nums:
                continue
            pages = _pages(f, bundle.source_map)
            rows.append([str(papers.index(fn) + 1), ", ".join(nums), f["fact"][:200],
                         ", ".join(str(p) for p in pages), f.get("evidence_status", "unclear")])
            ids += f["ids"]
    if not rows:
        return None
    return ReportBlock(kind="table", provenance="synthesis", source_ids=ids,
                       caption="Reported numbers (author-reported values; conditions differ between papers)",
                       header=["Ref", "Value(s)", "Statement", "Page", "Status"], rows=rows)


# ------------------------------------------------------------------ literature survey chapter
def literature_matrix(bundle: EvidenceBundle, papers: List[str]) -> ReportBlock:
    """One column per paper, one row per aspect (spec 14.2, 5.5 build_literature_matrix)."""
    shown = {fn: bundle.papers[fn].shown_dossier for fn in papers}
    rows, matrix_ids = [], []
    for label, cats in MATRIX_ROWS:
        row = [label]
        for fn in papers:
            facts = rank_facts(facts_for(shown[fn], cats, include_related=False), cats[0])[:MATRIX_FACTS_PER_CELL]
            if not facts:
                row.append("Not reported")
                continue
            parts = []
            for f in facts:
                flag = " (⚠ inconsistent metric in source, see Verification summary)" if f.get("audit_notes") else ""
                parts.append(f"{f['fact']}{flag} {cite(papers, fn, _pages(f, bundle.source_map))}")
                matrix_ids += f["ids"]
            cell = " ".join(parts)
            row.append(cell if len(cell) <= MATRIX_CELL_CHARS else cell[:MATRIX_CELL_CHARS].rsplit(" ", 1)[0] + " …")
        rows.append(row)
    return ReportBlock(kind="table", provenance="synthesis", source_ids=matrix_ids,
                       caption="Comparison of the surveyed papers (verified facts)",
                       header=["Aspect"] + [f"[{i}] {fn}" for i, fn in enumerate(papers, 1)], rows=rows)


REVIEW_CATEGORIES = ["objective", "problem", "methodology", "algorithms", "dataset", "results", "metrics",
                     "limitations"]


def paper_review(bundle: EvidenceBundle, papers: List[str], fn: str, writer) -> List[ReportBlock]:
    """LLM review of one paper; every sentence must be entailed by that paper's verified facts.
    Falls back to the verified facts themselves when the review does not pass."""
    ref = papers.index(fn) + 1
    blocks: List[ReportBlock] = []
    if writer is not None:
        blocks = writer.write("LITERATURE SURVEY", f"[{ref}] {fn}", words=170, refs=[ref],
                              categories=REVIEW_CATEGORIES, per_paper=14, require_citation=True, default_ref=ref,
                              instruction=(f"Review only paper [{ref}]: its aim, approach, evaluation and "
                                           "limitations, in that order. Every sentence must end with one of the "
                                           "given tags. Refer to it as 'the paper' or 'the authors'."))
        n_sent = sum(len(b.text.split(". ")) for b in blocks)
        if n_sent < 2:
            blocks = []
            writer.logs[-1].fallback = "review did not pass the checks; the paper's verified facts are shown instead"
    if not blocks:                              # verified facts, verbatim
        shown = bundle.papers[fn].shown_dossier
        for cat in ("objective", "methodology", "results", "limitations"):
            for f in rank_facts(facts_for(shown, [cat], include_related=False), cat)[:2]:
                blocks.append(fact_block(f, fn, papers, bundle.source_map))
    notes = {n for cat in ("results", "metrics") for x in facts_for(bundle.papers[fn].shown_dossier, [cat], False)
             for n in x.get("audit_notes", [])}
    blocks += [_note(f"Note: {n}") for n in sorted(notes)]   # within-paper inconsistencies, once each
    return blocks or [_note(NOT_REPORTED)]


def reported_gaps(bundle: EvidenceBundle, papers: List[str]) -> List[ReportBlock]:
    blocks: List[ReportBlock] = []
    for fn in papers:
        shown = bundle.papers[fn].shown_dossier
        for cat in ("limitations", "future_work"):
            for f in rank_facts(facts_for(shown, [cat], include_related=False), cat)[:3]:
                blocks.append(fact_block(f, fn, papers, bundle.source_map))
    return blocks


def _first_fact(shown: dict, cats: List[str], fn: str, papers: List[str], source_map: dict,
                 chars: int = 220) -> Tuple[str, List[str]]:
    for cat in cats:
        facts = rank_facts(facts_for(shown, [cat], include_related=False), cat)
        if facts:
            f = facts[0]
            t = f["fact"] if len(f["fact"]) <= chars else f["fact"][:chars].rsplit(" ", 1)[0] + " …"
            return f"{t} {cite(papers, fn, _pages(f, source_map))}", list(f["ids"])
    return "Not reported", []


def summary_matrix(bundle: EvidenceBundle, papers: List[str], titles: List[str]) -> ReportBlock:
    """Literature survey summary matrix, one row per paper (verified facts only)."""
    rows, ids = [], []
    for i, fn in enumerate(papers):
        shown = bundle.papers[fn].shown_dossier
        row = [f"[{i + 1}]", titles[i]]
        for cats in (["methodology", "algorithms", "objective"], ["results", "metrics", "advantages"],
                     ["limitations", "future_work"]):
            text, used = _first_fact(shown, cats, fn, papers, bundle.source_map)
            row.append(text)
            ids += used
        rows.append(row)
    return ReportBlock(kind="table", provenance="synthesis", source_ids=ids,
                       caption="Literature survey summary matrix",
                       header=["Ref", "Paper", "Methodology", "Key Findings", "Limitations"], rows=rows)


def gaps_table(bundle: EvidenceBundle, papers: List[str]) -> Optional[ReportBlock]:
    rows, ids = [], []
    for fn in papers:
        shown = bundle.papers[fn].shown_dossier
        for cat in ("limitations", "future_work"):
            for f in rank_facts(facts_for(shown, [cat], include_related=False), cat)[:2]:
                rows.append([str(len(rows) + 1), f"{f['fact']} {cite(papers, fn, _pages(f, bundle.source_map))}",
                             f"[{papers.index(fn) + 1}]"])
                ids += f["ids"]
    if not rows:
        return None
    return ReportBlock(kind="table", provenance="synthesis", source_ids=ids,
                       caption="Research gaps reported in the surveyed papers",
                       header=["#", "Identified Research Gap", "Ref"], rows=rows)


def _paper_points(bundle: EvidenceBundle, papers: List[str], fn: str, skip: set) -> List[ReportBlock]:
    """Key contributions and limitations of one paper as bullet lists of verified facts (cited)."""
    shown = bundle.papers[fn].shown_dossier
    out: List[ReportBlock] = []
    for cats, lead, k in ((("objective", "methodology", "algorithms", "results"),
                           "The key contributions reported in this paper are:", 4),
                          (("limitations", "future_work"), "The limitations and open issues noted are:", 3)):
        facts = []
        for cat in cats:
            for f in rank_facts(facts_for(shown, [cat], include_related=False), cat)[:2]:
                if f["claim_id"] not in skip and len(facts) < k:
                    skip.add(f["claim_id"])
                    facts.append(f)
        if facts:
            out.append(ReportBlock(kind="paragraph", provenance="apra", text=lead))
            out += [fact_block(f, fn, papers, bundle.source_map) for f in facts]
    return out


def project_literature_survey(bundle: EvidenceBundle, papers: List[str], writer, titles: List[str],
                              topic: str) -> List[ReportSection]:
    """Literature Survey chapter of a project report, laid out like a VTU Phase-I report: method,
    one subsection per paper (review + contributions + limitations), comparison, gaps and how the
    project answers them, summary."""
    n = len(papers)
    method = [ReportBlock(kind="paragraph", provenance="apra", text=(
        f"The literature survey for this project reviews {n} research paper{'s' if n != 1 else ''} related to "
        f"{topic}. The survey followed the steps below, so that every statement taken from a paper can be "
        "traced to the page it comes from."))]
    method += [ReportBlock(kind="numbered", provenance="apra", text=t) for t in (
        "Collection: the papers were gathered and indexed page by page.",
        "Extraction: the objective, methodology, dataset, results and limitations of each paper were extracted "
        "from its text.",
        "Verification: every extracted statement was checked against the passage it came from, and only "
        "supported statements were kept.",
        "Comparison: the papers were compared aspect by aspect and their reported limitations were collected.",
        "Gap analysis: the open problems were related to the objectives of this project.")]
    secs = [ReportSection(heading="Literature Survey", blocks=[]),
            ReportSection(heading="Overview of Literature Review Methodology", level=2, blocks=method),
            ReportSection(heading="Review of Related Work", level=2, blocks=[])]
    for i, fn in enumerate(papers):
        review = paper_review(bundle, papers, fn, writer)
        used = {b.claim_id for b in review if b.claim_id}
        secs.append(ReportSection(heading=titles[i], level=3, blocks=review + _paper_points(bundle, papers, fn, used)))
    comp = [summary_matrix(bundle, papers, titles)]
    numbers = numeric_results_table(papers, bundle)
    if numbers:
        comp.append(numbers)
    if writer is not None:
        comp = writer.write("LITERATURE SURVEY", "Comparative Analysis", words=200, per_paper=4,
                            categories=("methodology", "results", "limitations"),
                            instruction="Compare the surveyed works: what their approaches share, how they differ and "
                                        "what each reports. Cite every finding. Do not rank them.")[:2] + comp
    secs.append(ReportSection(heading="Comparative Analysis", level=2, blocks=comp))
    gap_blocks: List[ReportBlock] = []
    gt = gaps_table(bundle, papers)
    if gt and writer is not None and writer.brief + (writer.docs.all_text if writer.docs else ""):
        answers = writer.respond("Research Gaps Identified", [r[1] for r in gt.rows],
                                 "For each research gap reported in the literature, say how the author's proposed "
                                 "project addresses it, or 'Not addressed in this project' if it does not.")
        if answers:
            gt = gt.model_copy(update={"header": ["#", "Identified Research Gap", "Ref", "How the Proposed System Addresses It"],
                                       "rows": [r + [a or "Not addressed in this project."] for r, a in zip(gt.rows, answers)],
                                       "caption": "Research gaps and how the proposed system addresses them"})
    if writer is not None:
        gap_blocks = writer.write("LITERATURE SURVEY", "Research Gaps Identified", words=220,
                                  categories=("limitations", "future_work"), per_paper=4,
                                  instruction="Discuss the open problems the papers report (cite each), then, in "
                                              "separate uncited sentences, how the author's project responds to them.")
    if gt:
        gap_blocks.append(gt)
    secs.append(ReportSection(heading="Research Gaps Identified", level=2,
                              blocks=gap_blocks or [_note("None of the papers states a verified limitation.")]))
    if writer is not None:
        summ = writer.write("LITERATURE SURVEY", "Summary", words=140, per_paper=2,
                            categories=("objective", "methodology", "limitations"),
                            instruction="Summarise what this literature survey found and how it shapes the project, "
                                        "in one paragraph.")
        if summ:
            secs.append(ReportSection(heading="Summary", level=2, blocks=summ[:1]))
    return secs


def literature_survey(bundle: EvidenceBundle, papers: List[str], comparison: Optional[dict],
                      writer, chapter: str = "Literature Survey",
                      titles: Optional[List[str]] = None) -> List[ReportSection]:
    titles = titles or [f"[{i}] {fn}" for i, fn in enumerate(papers, 1)]
    secs = [ReportSection(heading=chapter, blocks=[_note(
        f"This chapter reviews {len(papers)} papers. Each statement about a paper is checked against the "
        "paper's own text; citations [n, p. x] give the reference number and page.")])]
    for i, fn in enumerate(papers):
        secs.append(ReportSection(heading=titles[i], level=2, blocks=paper_review(bundle, papers, fn, writer)))
    comp = [_note("Each cell holds up to two verified facts. \"Not reported\" means no verified fact was found, "
                  "not that the paper lacks the aspect."), literature_matrix(bundle, papers)]
    numbers = numeric_results_table(papers, bundle)
    if numbers:
        comp += [_note("Numbers are copied from the papers. They were measured under different conditions and "
                       "must not be used to rank the papers."), numbers]
    secs.append(ReportSection(heading="Comparison of the Surveyed Papers", level=2, blocks=comp))
    rel = relations_section(comparison, papers, bundle.source_map)
    rel.level = 2
    secs.append(rel)
    gaps = reported_gaps(bundle, papers)
    secs.append(ReportSection(heading="Research Gaps Reported in the Literature", level=2,
                              blocks=gaps or [_note("None of the papers states a verified limitation or future work.")]))
    return secs


# ------------------------------------------------------------------ outlines of the two report kinds
@dataclass
class Part:
    heading: str
    level: int = 2
    categories: Tuple[str, ...] = ()
    words: int = 160
    instruction: str = ""
    needs: str = ""                     # "results": only written when the author gave results
    figure: str = ""                    # legacy single figure: "flowchart" | "architecture"
    about_project: bool = False         # describes the author's own system: project docs only, no paper findings
    table: Optional[dict] = None        # {"columns": [...], "caption": ..., "instruction": ..., "id": "FR"}
    summary: bool = False               # chapter summary: written from the chapter's own sections
    bullets: str = ""                   # what the section's bullet list holds ("Term: explanation" items)
    steps: str = ""                     # what the section's numbered list holds
    paragraphs: str = "1-2"                # short prose, the detail goes in bullets (user, 2026-12-07)
    figures: Tuple[Tuple[str, str, str], ...] = ()   # (kind, caption, what): flowchart, architecture, dfd0,
                                                     # dfd1, usecase, sequence, block, mindmap, class, state, er
    per_item: Optional[dict] = None     # {"words": n, "bullets": "...", "max": 7}: one level-3 subsection per
                                        # row of this part's table (e.g. one per module)
    fixed: str = ""                     # "organization": written by APRA from the outline, no LLM


def _tbl(columns, caption, instruction, id_prefix="", allow_numbers=False, rows=(3, 10)) -> dict:
    return {"columns": columns, "caption": caption, "instruction": instruction, "id": id_prefix,
            "allow_numbers": allow_numbers, "rows": rows}


_SUMMARY = Part("Summary", words=110, about_project=True, summary=True)

# VTU Major Project Phase-I layout (APRA_PHASE1_REPORT.docx): four chapters, then references
PHASE1_OUTLINE: List[Tuple[str, List[Part]]] = [
    ("Introduction", [
        Part("Overview", words=220, about_project=True, paragraphs="2",
             instruction="Introduce the project: the field it belongs to, what the system is, who uses it and what "
                         "it does, at a high level.",
             bullets="4-6 key features of the system, each as 'Feature: what it does for the user'.",
             figures=(("mindmap", "Mind map of the system's features", ""),)),
        Part("Background Study", categories=("objective", "problem", "methodology"), words=280, paragraphs="2-3",
             instruction="Give the background of the topic: why it matters and how it is approached today, "
                         "using the findings (cited). End with one uncited sentence introducing the author's "
                         "project.",
             bullets="4-6 key concepts of the topic, each as 'Term: one-sentence explanation'."),
        Part("Motivation", words=180, about_project=True,
             instruction="Why this project was taken up: the practical difficulties it removes.",
             bullets="5-6 motivating reasons for the project."),
        Part("Problem Statement", categories=("problem", "limitations"), words=220,
             instruction="State the problem the project addresses, motivated by the limitations the papers "
                         "report (cite each).",
             bullets="4-6 specific problems the project sets out to solve (uncited, about the project's users)."),
        Part("Existing Systems", categories=("methodology", "limitations"), words=260,
             instruction="Describe the existing approaches in the surveyed papers and their reported "
                         "limitations. Every sentence about a paper's system must cite it.",
             bullets="5-7 disadvantages of existing systems; end a bullet with the paper's tag when it comes from "
                     "a finding."),
        Part("Proposed System", words=280, about_project=True, paragraphs="2",
             instruction="Describe the proposed system: what it does, its main parts and how a request flows "
                         "through it.",
             bullets="6-8 advantages of the proposed system.",
             figures=(("block", "Block diagram of the proposed system", ""),)),
        Part("Aim of the Project", words=100, about_project=True, paragraphs="1",
             instruction="State the overall aim of the project in one paragraph."),
        Part("Objectives of the Project", words=70, about_project=True, paragraphs="1",
             instruction="One short introductory paragraph.",
             steps="6-8 specific objectives, each a full sentence starting with 'To'."),
        Part("Scope of the Project", words=150, about_project=True,
             instruction="What the project covers and what it deliberately leaves out.",
             bullets="6-8 items: what is in scope, and items starting 'Out of scope:' for what is not."),
        Part("Applications", words=110, about_project=True, paragraphs="1",
             instruction="Where and by whom the system can be used.",
             bullets="5-7 application areas or user groups and how each uses the system."),
        Part("Organization of the Report", fixed="organization"),
        _SUMMARY]),
    ("LITERATURE_SURVEY", []),
    ("Requirement Specification", [
        Part("Hardware Requirements", words=110, about_project=True, paragraphs="1",
             instruction="Introduce the hardware the system needs and why (processing, memory for models, storage).",
             table=_tbl(["Component", "Minimum Specification", "Recommended Specification"],
                        "Hardware requirement specification",
                        "List the hardware components the system needs (processor, memory, GPU if any, storage, "
                        "network, display).", allow_numbers=True, rows=(4, 8))),
        Part("Software Requirements", words=110, about_project=True, paragraphs="1",
             instruction="Introduce the software stack of the project.",
             table=_tbl(["Category", "Technology", "Purpose"], "Software requirement specification",
                        "List the operating system, languages, frameworks, libraries, models, databases and tools "
                        "the project uses.", rows=(6, 14))),
        Part("Development Environment", words=110, about_project=True, paragraphs="1",
             instruction="Describe the environment in which the system is developed and tested.",
             bullets="5-7 development tools and practices (editor, environment, version control, testing, "
                     "documentation)."),
        Part("Functional Requirements", words=100, about_project=True, paragraphs="1",
             instruction="Introduce what the system must do.",
             table=_tbl(["Module", "Requirement Description", "Priority"], "Functional requirements",
                        "One row per function the system must perform; Priority is High, Medium or Low.", "FR",
                        rows=(6, 12))),
        Part("Non-Functional Requirements", words=100, about_project=True, paragraphs="1",
             instruction="Introduce the quality attributes the system must meet.",
             table=_tbl(["Category", "Requirement Description"], "Non-functional requirements",
                        "Performance, reliability, usability, security, privacy, scalability and maintainability "
                        "requirements suited to this system.", "NFR", rows=(6, 10))),
        Part("Use Case Identification", words=110, about_project=True, paragraphs="1",
             instruction="Introduce the users of the system and what they do with it.",
             table=_tbl(["Use Case", "Actor", "Description"], "Use cases of the system",
                        "One row per use case: a verb phrase, the actor, one sentence.", "UC", rows=(4, 10)),
             figures=(("usecase", "Use case diagram of the system", ""),)),
        Part("Feasibility Study", words=110, about_project=True, paragraphs="1",
             instruction="Introduce the feasibility of the project.",
             bullets="Exactly four bullets: Technical feasibility, Operational feasibility, Economic feasibility, "
                     "Schedule feasibility, each explaining why the project is feasible in that respect."),
        _SUMMARY]),
    ("System Design", [
        Part("Design Methodology", words=180, about_project=True, paragraphs="1",
             instruction="The design approach of the system and the principles it follows.",
             steps="5-7 stages of the design and development process, in order."),
        Part("System Architecture", words=260, about_project=True, paragraphs="1-2",
             instruction="Describe the architecture of the system: its layers and components and how data flows "
                         "between them.",
             bullets="One bullet per major component or layer: its name and its role.",
             figures=(("architecture", "Architecture of the proposed system", ""),)),
        Part("Data Flow Diagram", words=200, about_project=True,
             instruction="Explain how data moves through the system, first at the context level (Level 0), then "
                         "between the main processes and data stores (Level 1).",
             bullets="4-6 main data flows and what each carries.",
             figures=(("dfd0", "Level 0 data flow diagram (context diagram)", ""),
                      ("dfd1", "Level 1 data flow diagram", ""))),
        Part("System Flowchart", words=150, about_project=True, paragraphs="1-2",
             instruction="Explain the main workflow of the system.",
             steps="7-10 steps of the main workflow, in order.",
             figures=(("flowchart", "Flowchart of the system workflow", "the system's main workflow"),)),
        Part("UML Diagrams", words=160, about_project=True, paragraphs="1",
             instruction="Explain the interaction between the user and the system's components for one typical "
                         "request, as shown in the sequence diagram.",
             steps="5-8 interactions of the sequence, in order: who sends what to whom.",
             figures=(("sequence", "Sequence diagram of a typical request", ""),
                      ("class", "Class diagram of the system", ""),
                      ("state", "State diagram of a session", ""))),
        Part("Module Description", words=150, about_project=True, paragraphs="1",
             instruction="Introduce the modules of the system and how they work together.",
             table=_tbl(["Module", "Responsibility", "Input", "Output"], "Module responsibilities",
                        "One row per module of the system.", rows=(4, 8)),
             per_item={"words": 140, "bullets": "3-5 key functions of this module.", "max": 7}),
        Part("Data and Storage Design", words=150, about_project=True, paragraphs="1",
             instruction="How the system stores its data: what is stored, where and in which format.",
             table=_tbl(["Data Store", "Contents", "Format / Technology"], "Data stores of the system",
                        "One row per data store, file collection, index or database the project uses.", rows=(3, 8)),
             figures=(("er", "Entity-relationship diagram of the stored data", ""),)),
        _SUMMARY]),
]

# full project report: Phase-I chapters + implementation, testing and conclusion
FULL_TAIL: List[Tuple[str, List[Part]]] = [
    ("Implementation", [
        Part("Technologies Used", words=160, about_project=True,
             instruction="The tools, languages, libraries and models of the project and what each is used for.",
             bullets="One bullet per main technology: its name and what it does in the project."),
        Part("Implementation Details", words=260, about_project=True, paragraphs="1-2",
             instruction="How the system is implemented, module by module.",
             steps="6-10 implementation steps in the order they were carried out."),
        Part("Algorithm", words=120, about_project=True, paragraphs="1",
             instruction="The main algorithm of the system.",
             steps="6-10 steps of the main algorithm, each a full sentence.",
             figures=(("flowchart", "Flowchart of the main algorithm", "the main algorithm"),))]),
    ("Testing and Results", [
        Part("Testing Environment", words=140, about_project=True,
             instruction="The test setup of the project; general terms if not given.",
             bullets="4-6 kinds of testing performed (unit, integration, system, user acceptance ...)."),
        Part("Test Cases", words=80, about_project=True, paragraphs="1",
             instruction="Introduce the test cases.",
             table=_tbl(["Test Case", "Input", "Expected Output", "Status"], "Test cases",
                        "One row per test of a main function; Status is the outcome the project reports, or "
                        "'To be executed' if none is given.", "TC", rows=(5, 10))),
        Part("Results and Discussion", categories=("results", "metrics"), words=220, needs="results",
             instruction="Report ONLY the author's own results given above. You may relate them to findings "
                         "from the papers, citing them, but do not claim one is better: conditions differ.")]),
    ("Conclusion", [
        Part("Conclusion", words=180, about_project=True, paragraphs="1-2",
             instruction="Conclude the report: what the project does and what it achieves.",
             bullets="4-6 key outcomes of the project."),
        Part("Future Scope", categories=("future_work", "limitations"), words=140,
             instruction="Future work for the project. When an idea comes from a paper's future work or "
                         "limitation, cite that paper.",
             bullets="4-6 future enhancements.")]),
]
OUTLINES = ("phase1", "full")

SURVEY_OUTLINE: List[Tuple[str, List[Part]]] = [
    ("Introduction", [
        Part("Introduction", categories=("objective", "problem"),
             instruction="Introduce the topic and why it matters, using the findings."),
        Part("Scope and Objectives of the Survey", categories=(), words=120,
             instruction="State what this survey covers: the topic and the reviewed papers.")]),
    ("Background", [
        Part("Background Concepts", categories=("methodology", "algorithms"), words=220,
             instruction="Explain the concepts and techniques the reviewed papers rely on.")]),
    ("LITERATURE_SURVEY", []),
    ("Discussion", [
        Part("Common Approaches", categories=("methodology", "algorithms"), words=200,
             instruction="Compare the approaches of the papers: what they share and how they differ. Cite each."),
        Part("Reported Results", categories=("results", "metrics"), words=180,
             instruction="Summarise what the papers report as results. Do not rank them: conditions differ.")]),
    ("Research Gaps and Future Directions", [
        Part("Future Directions", categories=("limitations", "future_work"), words=180,
             instruction="Discuss open problems and directions based on the limitations and future work the "
                         "papers report. Cite the paper for every gap you name.")]),
    ("Conclusion", [
        Part("Conclusion", categories=("objective", "results"), words=160,
             instruction="Conclude the survey: the main approaches, results and open gaps.")]),
]


CHAPTER_ABOUT = {
    "Introduction": "introduces the project: its background, motivation, problem statement, the existing and the "
                    "proposed systems, and the aim, objectives, scope and applications of the work",
    "Literature Survey": "reviews the related research papers, compares them and identifies the research gaps the "
                         "project responds to",
    "Requirement Specification": "specifies the hardware and software requirements, the functional and "
                                 "non-functional requirements, the use cases and the feasibility of the project",
    "System Design": "presents the design methodology, the system architecture, the data flow diagrams, the "
                     "flowchart, the UML diagrams, the modules and the data design of the system",
    "Implementation": "describes the technologies used and how the system and its main algorithm are implemented",
    "Testing and Results": "describes the testing environment, the test cases and the results obtained",
    "Conclusion": "concludes the report and outlines the future scope of the project",
}


def organization_blocks(plan: List[Tuple[str, List["Part"]]]) -> List[ReportBlock]:
    chapters = ["Literature Survey" if c == "LITERATURE_SURVEY" else c for c, _ in plan]
    out = [ReportBlock(kind="paragraph", provenance="apra",
                       text=f"This report is organized into {len(chapters)} chapters, as follows.")]
    out += [ReportBlock(kind="numbered", provenance="apra",
                        text=f"Chapter {i} - {c}: this chapter {CHAPTER_ABOUT.get(c, 'covers ' + c.lower())}.")
            for i, c in enumerate(chapters, 1)]
    return out


def _image_blocks(images: List[dict], heading: str, used: set) -> List[ReportBlock]:
    out = []
    for i, img in enumerate(images):
        if i not in used and img.get("section", "").strip().lower() == heading.lower():
            used.add(i)
            out.append(ReportBlock(kind="figure", caption=img.get("caption") or "Screenshot of the system",
                                   image_path=str(img["path"])))
    return out


def _arrange(blocks: List[ReportBlock], figures: List[ReportBlock], tables: List[ReportBlock]) -> List[ReportBlock]:
    """First paragraph, its figures, the other paragraphs, the lists, then the tables."""
    paras = [b for b in blocks if b.kind == "paragraph"]
    lists = [b for b in blocks if b.kind != "paragraph"]
    return paras[:1] + figures + paras[1:] + lists + tables


def _write_part(writer, chapter: str, p: "Part", done: List[str]) -> Tuple[List[ReportBlock], List[ReportSection]]:
    """One section of a chapter: text, its lists, figures and table; plus per-row subsections."""
    instruction = p.instruction
    if p.summary:
        instruction = (f"Summarise this chapter ({chapter}) in one paragraph. It covered: "
                       + ", ".join(done) + ". Do not introduce new details.")
    blocks = writer.write(chapter.upper(), p.heading, words=p.words, categories=p.categories,
                          instruction=instruction, avoid=[] if p.summary else done,
                          about_project=p.about_project, bullets="" if p.summary else p.bullets,
                          steps="" if p.summary else p.steps, paragraphs="1" if p.summary else p.paragraphs)
    if p.summary:
        return blocks[:1], []
    tables: List[ReportBlock] = []
    if p.table:
        t = p.table
        tables = writer.table(p.heading, t["columns"], t["caption"], t["instruction"],
                              rows=tuple(t.get("rows", (3, 10))), allow_numbers=t.get("allow_numbers", False))
        if t.get("id"):
            tables = [tb.model_copy(update={
                "header": [f"{t['id']}#"] + tb.header,
                "rows": [[f"{t['id']}{i}"] + r for i, r in enumerate(tb.rows, 1)]}) for tb in tables]
    figs: List[ReportBlock] = []
    specs = list(p.figures) or ([(p.figure, "", "")] if p.figure else [])
    for kind, caption, what in specs:
        if kind == "flowchart":
            figs += writer.flowchart(p.heading, caption or "Flowchart of the proposed system",
                                     **({"what": what} if what else {}))
        elif kind == "architecture":
            figs += writer.architecture(p.heading, caption or "Architecture of the proposed system")
        else:
            figs += writer.diagram(p.heading, kind, caption)
    subs: List[ReportSection] = []
    if p.per_item and tables:
        key = 1 if p.table.get("id") else 0
        for row in tables[0].rows[:p.per_item.get("max", 7)]:
            name = row[key]
            sub = writer.write(chapter.upper(), name, words=p.per_item.get("words", 140), about_project=True,
                               paragraphs="1-2", bullets=p.per_item.get("bullets", ""),
                               instruction=f"Describe the '{name}' of the system: its purpose, how it works and how "
                                           "it connects to the other modules.")
            if sub:
                subs.append(ReportSection(heading=name, level=3, blocks=sub))
    out = _arrange(blocks, figs, tables)
    if not out:
        out = [_note(f"{p.heading}: no text passed the evidence checks; write this section by hand.")]
    return out, subs


# ------------------------------------------------------------------ list of abbreviations
_ACRO = re.compile(r"\b([A-Z][A-Za-z0-9]*[A-Z][A-Za-z0-9]*)s?\b")
_ROMAN = {"II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII"}
COMMON_ABBREVIATIONS = {
    "AI": "Artificial Intelligence", "API": "Application Programming Interface", "CPU": "Central Processing Unit",
    "GPU": "Graphics Processing Unit", "RAM": "Random Access Memory", "LLM": "Large Language Model",
    "RAG": "Retrieval-Augmented Generation", "NLI": "Natural Language Inference", "PDF": "Portable Document Format",
    "DOCX": "Office Open XML Word Document", "JSON": "JavaScript Object Notation", "UI": "User Interface",
    "CLI": "Command-Line Interface", "ML": "Machine Learning", "NLP": "Natural Language Processing",
    "SQL": "Structured Query Language", "OS": "Operating System", "IDE": "Integrated Development Environment",
    "DFD": "Data Flow Diagram", "UML": "Unified Modeling Language", "FR": "Functional Requirement",
    "NFR": "Non-Functional Requirement", "UC": "Use Case", "HTTP": "Hypertext Transfer Protocol",
    "TCP": "Transmission Control Protocol", "UDP": "User Datagram Protocol", "IP": "Internet Protocol",
    "DNS": "Domain Name System", "ARP": "Address Resolution Protocol", "ICMP": "Internet Control Message Protocol",
    "IDS": "Intrusion Detection System", "NIC": "Network Interface Card", "MAC": "Media Access Control",
    "SSD": "Solid State Drive", "HDD": "Hard Disk Drive", "VTU": "Visvesvaraya Technological University",
    "IEEE": "Institute of Electrical and Electronics Engineers", "BM25": "Best Matching 25 (ranking function)",
    "DPI": "Deep Packet Inspection", "SYN": "Synchronize (TCP flag)", "LAN": "Local Area Network",
    "VRAM": "Video Random Access Memory", "URL": "Uniform Resource Locator", "HTML": "HyperText Markup Language",
}


def _expansion(acr: str, text: str) -> str:
    """'Full Name (ACR)' in the project's own text, where the initials spell the acronym."""
    for m in re.finditer(r"((?:[A-Za-z][\w-]*\s+){1,8})\(\s*" + re.escape(acr) + r"s?\s*\)", text):
        words = m.group(1).split()
        for k in range(len(words), 0, -1):
            cand = words[-k:]
            initials = "".join(w[0] for w in cand if w.lower() not in ("of", "and", "the", "for", "in")).upper()
            if initials == acr.upper():
                return " ".join(cand)
    return ""


def abbreviations(sections: List[ReportSection], source_text: str) -> Optional[ReportSection]:
    from apra.reports.docx_export import document_blocks
    texts = []
    for s in sections:
        texts.append(s.heading)
        for b in document_blocks(s.blocks):
            texts += [b.text, b.caption] + [c for r in b.rows for c in r] + list(b.header)
    doc = " ".join(t for t in texts if t)
    found = {m.group(1) for m in _ACRO.finditer(doc)}
    rows = []
    for a in sorted(found):
        if a in _ROMAN or len(a) > 8 or not a.isupper() and not re.fullmatch(r"[A-Z]+[a-z]?[A-Z]+", a):
            continue
        full = _expansion(a, source_text + " " + doc) or COMMON_ABBREVIATIONS.get(a.upper(), "")
        if full:
            rows.append([a, full])
    if len(rows) < 3:
        return None
    return ReportSection(heading="List of Abbreviations", part="front", blocks=[ReportBlock(
        kind="table", provenance="apra", caption="", header=["Abbreviation", "Full Form"], rows=rows)])


# chapters a template can add after the four Phase-I chapters (user, 2026-12-07: their APRA Phase-I report has
# ten; the user chooses how many a report gets). Keyed by the template's chapter title (upper case); every
# section is about the author's own project (project documents only, no paper findings).
EXTRA_CHAPTERS: Dict[str, Tuple[str, List[Part]]] = {
    "AGENT DESIGN AND AI MODEL ARCHITECTURE": ("Agent Design and AI Model Architecture", [
        Part("Agent Design Philosophy", words=170, about_project=True, paragraphs="1-2",
             instruction="The principles behind how the system's agents are designed: separation of roles, "
                         "communication, keeping the user in control.",
             bullets="4-6 design principles, each as 'Principle: what it means in this system'."),
        Part("Orchestrator Agent Design", words=180, about_project=True, paragraphs="1",
             instruction="How the orchestrator (or coordinating component) runs the other agents: routing, "
                         "state, checkpoints, retries.",
             steps="5-8 steps the orchestrator follows for one request, in order."),
        Part("Agent Roles and Responsibilities", words=90, about_project=True, paragraphs="1",
             instruction="Introduce the agents (or main AI components) of the system.",
             table=_tbl(["Agent", "Role", "Input", "Output"], "Agent roles and responsibilities",
                        "One row per agent or AI component of the system.", rows=(3, 8))),
        Part("Retrieval-Augmented Generation Pipeline", words=170, about_project=True, paragraphs="1",
             instruction="How the system retrieves relevant passages and grounds the model's answers in them. "
                         "If the project does not use retrieval, describe how it supplies context to the model.",
             steps="5-8 steps of the pipeline, from the user's query to the grounded answer."),
        Part("Large Language Model Integration", words=160, about_project=True, paragraphs="1-2",
             instruction="Which language models the system uses, how they are served and called, and how their "
                         "output is checked.",
             bullets="4-6 integration points, each as 'Component: how it uses the model'."),
        _SUMMARY]),
    "TECHNOLOGY STACK, ALGORITHMS, AND DESIGN PATTERNS": ("Technology Stack, Algorithms, and Design Patterns", [
        Part("Technology Stack", words=90, about_project=True, paragraphs="1",
             instruction="Introduce the technologies the project is built with.",
             table=_tbl(["Layer", "Technology", "Purpose"], "Technology stack",
                        "One row per main technology, library, framework or model the project uses.", rows=(5, 12))),
        Part("Key Algorithms", words=180, about_project=True, paragraphs="1",
             instruction="The main algorithms of the system and what each does.",
             steps="5-8 steps of the most important algorithm, each a full sentence."),
        Part("Design Patterns Applied", words=150, about_project=True, paragraphs="1",
             instruction="Software design patterns the system's structure follows.",
             bullets="4-6 patterns, each as 'Pattern: where and why it is used in this system'."),
        Part("Security and Privacy Design", words=150, about_project=True, paragraphs="1",
             instruction="How the system protects data and users: local processing, access control, "
                         "validation, logging.",
             bullets="4-6 security or privacy measures, each as 'Measure: what it protects'."),
        _SUMMARY]),
    "SYSTEM DEPLOYMENT ARCHITECTURE AND RISK ANALYSIS": ("System Deployment Architecture and Risk Analysis", [
        Part("Deployment Architecture", words=170, about_project=True, paragraphs="1-2",
             instruction="Where and how the system runs: machines, services, models and storage, and how they "
                         "are installed and started.",
             bullets="4-6 deployment components, each as 'Component: where it runs'."),
        Part("Scalability Considerations", words=140, about_project=True, paragraphs="1",
             instruction="How the system copes with more documents, users or requests, and its limits.",
             bullets="4-6 considerations, each as 'Aspect: how it scales'."),
        Part("Risk Analysis", words=80, about_project=True, paragraphs="1",
             instruction="Introduce the main project and technical risks.",
             table=_tbl(["Risk", "Impact", "Likelihood", "Mitigation"], "Risk analysis",
                        "One row per risk: Impact and Likelihood are High, Medium or Low.", "R", rows=(4, 8))),
        Part("Ethical Considerations", words=140, about_project=True, paragraphs="1",
             instruction="Ethical questions the project raises and how it handles them.",
             bullets="4-6 considerations, each as 'Issue: how the system addresses it'."),
        _SUMMARY]),
    "USE CASE ANALYSIS AND USER INTERFACE DESIGN": ("Use Case Analysis and User Interface Design", [
        Part("Primary Use Cases", words=80, about_project=True, paragraphs="1",
             instruction="Introduce the main ways the system is used.",
             table=_tbl(["Use Case", "Actor", "Description", "Outcome"], "Primary use cases",
                        "One row per main use case of the system.", "UC", rows=(4, 8))),
        Part("User Interface Design", words=170, about_project=True, paragraphs="1-2",
             instruction="How the user interacts with the system: the interface, its screens or commands, "
                         "and the main interaction flow.",
             bullets="4-6 interface elements, each as 'Element: what the user does with it'."),
        Part("Accessibility and Usability", words=130, about_project=True, paragraphs="1",
             instruction="How the system is made easy to learn and use for its intended users.",
             bullets="4-6 usability features."),
        _SUMMARY]),
    "ADVANTAGES, LIMITATIONS, AND FUTURE ENHANCEMENTS": ("Advantages, Limitations, and Future Enhancements", [
        Part("Advantages of the Proposed System", words=120, about_project=True, paragraphs="1",
             instruction="The main strengths of the system.",
             bullets="6-8 advantages, each as 'Advantage: why it matters'."),
        Part("Limitations", words=120, about_project=True, paragraphs="1",
             instruction="The current limitations of the system, stated plainly.",
             bullets="4-6 limitations."),
        Part("Future Enhancements", words=130, about_project=True, paragraphs="1",
             instruction="Improvements planned or possible for later versions.",
             bullets="5-7 future enhancements, each as 'Enhancement: what it adds'."),
        _SUMMARY]),
    "CONCLUSION": ("Conclusion", [
        Part("Conclusion", words=220, about_project=True, paragraphs="2",
             instruction="Conclude the report: what the project set out to do, what was designed in this phase, "
                         "and what comes next.",
             bullets="4-6 key outcomes of this phase.")]),
}
BASE_CHAPTERS = 4                                   # Introduction, Literature Survey, Requirements, System Design


def project_plan(outline: str = "phase1", extra: Sequence[str] = (), chapters: Optional[int] = None):
    """The chapters of a project report: the four Phase-I chapters, then the first chapters-4 of `extra`
    (a template's chapter titles beyond the fourth that EXTRA_CHAPTERS can write). outline "full" (no
    chapter count) keeps the old implementation / testing / conclusion tail."""
    known = [EXTRA_CHAPTERS[t.upper()] for t in extra if t.upper() in EXTRA_CHAPTERS]
    if chapters is None:
        return PHASE1_OUTLINE + (FULL_TAIL if outline == "full" else [])
    n = max(BASE_CHAPTERS, min(int(chapters), BASE_CHAPTERS + len(known)))
    return PHASE1_OUTLINE + known[:n - BASE_CHAPTERS]


def build_research_report(bundle: EvidenceBundle, writer, *, kind: TaskType, title: str,
                          comparison: Optional[dict] = None, request_id: str = "REQ-local",
                          has_results: bool = False, images: Optional[List[dict]] = None,
                          outline: str = "phase1", titles: Optional[List[str]] = None,
                          chapters: Optional[int] = None, extra_chapters: Sequence[str] = ()) -> ResearchReport:
    """Project report or literature-survey report, body only (attach_audit adds the audit sections,
    which are written to separate files, never into the document).
    outline (project reports): "phase1" = VTU Phase-I chapters; "full" adds implementation, testing
    and conclusion. titles: paper titles for headings and tables (default: file names).
    images: [{"path", "caption", "kind", "section"}]: screenshots become numbered figures (their own
    section, or "Screenshots"), photos go to the unnumbered Project Gallery."""
    papers = list(bundle.papers)
    titles = titles or [fn.rsplit(".", 1)[0].replace("_", " ") for fn in papers]
    is_project = kind == TaskType.PROJECT_REPORT
    plan = project_plan(outline, extra_chapters, chapters) if is_project else SURVEY_OUTLINE
    images = images or []
    photos = [i for i, img in enumerate(images) if img.get("kind") == "photo"]
    used_images: set = set(photos)
    sections: List[ReportSection] = []
    for chapter, parts in plan:
        if chapter == "LITERATURE_SURVEY":
            if is_project:
                sections += project_literature_survey(bundle, papers, writer, titles, title)
            else:
                sections += literature_survey(bundle, papers, comparison, writer, titles=titles)
            continue
        sections.append(ReportSection(heading=chapter, blocks=[]))
        done: List[str] = []
        if writer is not None and hasattr(writer, "plan_chapter"):     # each section gets its own points
            writer.plan_chapter(chapter, [(p.heading, " ".join(x for x in (p.instruction, p.bullets, p.steps) if x),
                                           bool(p.categories) and not p.about_project)
                                          for p in parts if not p.fixed and not p.summary and not p.needs])
        for p in parts:
            subs: List[ReportSection] = []
            if p.fixed == "organization":
                blocks = organization_blocks(plan)
            elif p.summary and writer is None:
                continue
            elif p.needs == "results" and not has_results:
                blocks = [_note("No test results were provided for this project, so none are reported. "
                                "Add the measured results to the brief and regenerate this report.")]
            elif writer is None:
                blocks = [_note(f"{p.heading}: not written (no language model configured).")]
            else:
                blocks, subs = _write_part(writer, chapter, p, done)
                if p.summary and not blocks:
                    continue                  # a missing summary is no loss
            blocks = blocks + _image_blocks(images, p.heading, used_images)
            if p.heading == chapter and not sections[-1].blocks:
                sections[-1].blocks = blocks     # "Introduction" under "Introduction": no repeated heading
            else:
                sections.append(ReportSection(heading=p.heading, level=p.level, blocks=blocks))
            sections += subs
            done.append(p.heading)
    rest = [ReportBlock(kind="figure", caption=img.get("caption") or "Screenshot of the system",
                        image_path=str(img["path"])) for i, img in enumerate(images) if i not in used_images]
    if rest:       # screenshots without a matching section: before the Conclusion chapter, else before the
        idx = next((i for i, s in enumerate(sections) if s.level == 1 and s.heading == "Conclusion"), None)
        if idx is None:                       # last chapter's Summary
            idx = next((i for i in range(len(sections) - 1, -1, -1)
                        if sections[i].level == 2 and sections[i].heading == "Summary"), len(sections))
        sections.insert(idx, ReportSection(heading="Screenshots", level=2, blocks=rest))
    if photos:
        sections.append(ReportSection(heading="Project Gallery", part="gallery", blocks=[
            ReportBlock(kind="gallery", caption=images[i].get("caption", ""), image_path=str(images[i]["path"]))
            for i in photos]))
    if writer is not None:
        abstract = writer.write("ABSTRACT", "Abstract", words=300, categories=("objective", "methodology", "results"),
                                per_paper=3, about_project=is_project, paragraphs="3",
                                instruction=("Write the abstract of the whole report in 3 paragraphs: " +
                                             ("the problem, the proposed system and how it works, and that the "
                                              f"report includes a literature survey of {len(papers)} papers, the "
                                              "requirements and the system design. " if is_project else
                                              "topic, what was surveyed, main findings. ") +
                                             "No bullets."))
        abstract = [b for b in abstract if b.kind == "paragraph"][:3]
        if abstract:
            sections.insert(0, ReportSection(heading="Abstract", part="front", blocks=abstract))
        own = (writer.docs.all_text if getattr(writer, "docs", None) else getattr(writer, "brief", "")) or ""
        facts = " ".join(f.fact for f in getattr(getattr(writer, "index", None), "findings", []))
        abbr = abbreviations(sections, f"{own} {facts}")
        if abbr:
            sections.insert(1 if abstract else 0, abbr)
    return ResearchReport(request_id=request_id, report_type=kind, papers=papers, title=title, sections=sections)


def attach_audit(body: ResearchReport, bundle: EvidenceBundle, audit: CitationAudit) -> ResearchReport:
    """Appendices (evidence status, verification summary, evidence register) + gate, on a copy."""
    report = body.model_copy(deep=True)
    report.sections = [s for s in report.sections if s.part != "appendix"]
    st, ver = status_section(bundle, audit, report.papers), verification_section(audit)
    st.part = ver.part = "appendix"
    st.heading = "Evidence Status"
    report.sections += [st, ver]
    return _finish(report, bundle, audit)


def relations_section(comparison: Optional[dict], papers: List[str], source_map: dict) -> ReportSection:
    """Common approaches / related concepts / possible contradictions from the gated NLI pairs."""
    blocks: List[ReportBlock] = [_note(
        "Pairs are found by entity overlap and NLI between verified facts of different papers. "
        "Related means the facts share a subject, not that the methods are equivalent.")]
    if comparison:
        for relation, label in (("commonality", "Common approaches"), ("related", "Related concepts"),
                                ("contradiction", "Possible contradictions (check manually)")):
            pairs = [p for p in comparison["pairs"] if p.relation == relation][:8]
            if not pairs:
                continue
            blocks.append(ReportBlock(kind="paragraph", text=f"{label}:"))
            for pr in pairs:
                a, b = pr.cell_a, pr.cell_b
                text = (f"{a.value} {cite(papers, a.paper, [a.page])} ↔ {b.value} {cite(papers, b.paper, [b.page])}")
                blocks.append(ReportBlock(kind="bullet", provenance="synthesis", text=text,
                                          source_ids=[s for s in (a.source_id, b.source_id) if s]))
    if len(blocks) == 1:
        blocks.append(_note("No cross-paper relation passed the verification thresholds."))
    return ReportSection(heading="Common Approaches and Differences", blocks=blocks)
