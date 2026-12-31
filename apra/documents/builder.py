"""Build a ResearchReport for one document type: fixed parts from the analysis, the rest by the grounded writer.

Same evidence rules as the reports: every block that states a paper's finding is a verified fact or a
sentence that passed NLI against one; APRA's own reasoning is marked as APRA's (apra/documents/blocks.py).
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Callable, Dict, List, Optional

from apra.analysis.engine import Analysis
from apra.documents import blocks as B
from apra.documents.types import DocumentType
from apra.reports.research_report import _note, _write_part, abbreviations, summary_matrix
from apra.schemas.common import TaskType
from apra.schemas.report import ReportBlock, ReportSection, ResearchReport


def search_blocks(papers: List[str], search_log: Optional[dict],
                  figures_dir: Optional[Path] = None) -> List[ReportBlock]:
    """PRISMA 2020 counts read from the discovery logs (apra.documents.prisma.prisma_counts), with the flow
    diagram when figures_dir is given. Without a log only what APRA knows is stated."""
    if search_log and "included" in search_log:
        return _prisma_blocks(papers, search_log, figures_dir)
    if not search_log:
        return [B.apra(f"{len(papers)} studies were included: the papers in the indexed library. No discovery "
                       "search log was found for them, so search and screening counts are not reported "
                       "(papers found with 'find papers on ...' keep their log)."),
                ReportBlock(kind="table", provenance="apra", caption="Study selection",
                            header=["Stage", "Records"], rows=[["Included in this review", str(len(papers))]])]
    q = search_log.get("queries") or []
    rows = [[k.replace("_", " ").capitalize(), str(search_log[k])]
            for k in ("identified", "duplicates_removed", "screened", "excluded", "downloaded") if k in search_log]
    rows.append(["Included in this review", str(len(papers))])
    out = [B.apra("Searches were run on " + ", ".join(search_log.get("sources") or ["scholarly indexes"])
                  + (" with the queries: " + "; ".join(f"'{x}'" for x in q[:6]) if q else "") + ".")]
    out.append(ReportBlock(kind="table", provenance="apra", caption="Study selection (PRISMA counts)",
                           header=["Stage", "Records"], rows=rows))
    return out


def _prisma_blocks(papers: List[str], c: dict, figures_dir: Optional[Path]) -> List[ReportBlock]:
    q = c.get("queries") or []
    when = f" on {', '.join(c['dates'])}" if c.get("dates") else ""
    out = [B.apra(f"Studies were identified by {len(c['runs'])} APRA discovery search(es){when} on "
                  f"{', '.join(c.get('sources') or ['scholarly indexes'])}"
                  + (" with the queries " + "; ".join(f"'{x}'" for x in q[:6]) if q else "")
                  + f". Records were merged across sources, screened automatically on title, abstract and "
                    f"relevance with a recorded reason for every exclusion, and the shortlist was shown to the "
                    f"user, who chose what to download. Papers already in the user's library were included as "
                    f"'identified via other methods' (PRISMA 2020). All counts are read from the saved search logs.")]
    rows = [["Records identified", str(c["identified"])], ["Duplicates removed", str(c["duplicates_removed"])],
            ["Records screened", str(c["screened"])], ["Records excluded at screening", str(c["excluded"])],
            ["Passed screening", str(c["passed_screening"])], ["Shortlisted for the user", str(c["shortlisted"])],
            ["Reports sought for retrieval", str(c["sought"])], ["Reports not retrieved", str(c["not_retrieved"])],
            ["Reports retrieved", str(c["retrieved"])],
            ["Identified via other methods (user's library)", str(c["other_sources"])],
            ["Studies included in this review", str(c["included"])]]
    for r, n in c.get("exclusion_reasons") or []:
        rows.insert(4, [f"  excluded: {r}", str(n)])
    out.append(ReportBlock(kind="table", provenance="apra", caption="Study selection (PRISMA 2020 counts)",
                           header=["Stage", "Records"], rows=rows))
    if figures_dir is not None:
        try:
            from apra.documents.figures import prisma_flow
            img = prisma_flow(c, Path(figures_dir) / "prisma_flow.png")
            out.append(ReportBlock(kind="figure", provenance="apra", image_path=str(img),
                                   caption="PRISMA 2020 flow diagram of study selection"))
        except Exception as exc:                       # noqa: BLE001 - the table already carries the counts
            out.append(B.apra(f"(The flow diagram could not be drawn: {exc})"))
    return out


def timeline_blocks(months: int = 8, figures_dir: Optional[Path] = None) -> List[ReportBlock]:
    """A default work plan, as a Gantt chart when figures_dir is given (and as a table either way, so the
    user can edit the months in the document)."""
    from apra.documents.figures import PHASES
    phases = [(n, a, min(b, months)) for n, a, b in PHASES]
    rows = [[name, f"M{a}" + (f"-M{b}" if b != a else ""), str(b - a + 1)] for name, a, b in phases]
    out = [B.apra(f"A proposed {months}-month work plan (adjust it to your schedule)."),
           ReportBlock(kind="table", provenance="apra", caption="Proposed work plan",
                       header=["Phase", "Months", "Duration (months)"], rows=rows)]
    if figures_dir is not None:
        try:
            from apra.documents.figures import gantt
            img = gantt(phases, months, Path(figures_dir) / "work_plan_gantt.png")
            out.append(ReportBlock(kind="figure", provenance="apra", image_path=str(img),
                                   caption=f"Gantt chart of the proposed {months}-month work plan"))
        except Exception as exc:                       # noqa: BLE001
            out.append(B.apra(f"(The Gantt chart could not be drawn: {exc})"))
    return out


def build_document(doc: DocumentType, analysis: Analysis, bundle, writer, *, title: str,
                   request_id: str = "REQ-local", titles: Optional[Dict[str, str]] = None,
                   bibliography: Optional[Dict[str, str]] = None, search_log: Optional[dict] = None,
                   figures_dir: Optional[Path] = None, log: Callable = print) -> ResearchReport:
    papers = list(bundle.papers)
    titles = titles or {fn: Path(fn).stem.replace("_", " ") for fn in papers}
    dossiers = {fn: p.shown_dossier for fn, p in bundle.papers.items()}
    sections: List[ReportSection] = []
    for chapter, parts in doc.outline:
        sections.append(ReportSection(heading=chapter, blocks=[]))
        done: List[str] = []
        written = [p for p in parts if not p.fixed]
        if writer is not None and written and hasattr(writer, "plan_chapter"):
            writer.plan_chapter(chapter, [(p.heading, " ".join(x for x in (p.instruction, p.bullets, p.steps) if x),
                                           bool(p.categories) and not p.about_project) for p in written])
        for p in parts:
            blocks: List[ReportBlock] = []
            subs: List[ReportSection] = []
            if p.fixed:
                log(f"  {chapter} / {p.heading}: from the analysis")
                key = p.fixed
                if key == "analysis:library":
                    blocks = B.library_table(analysis, papers, titles)
                elif key == "analysis:themes":
                    subs = B.themes(analysis, papers, titles)
                    blocks = [B.apra(f"The papers fall into {len(subs)} theme(s), found from the terms they share.")
                              if subs else B.apra("No theme is shared by two or more papers.")]
                elif key == "analysis:comparison":
                    blocks = B.comparison(analysis, papers, titles)
                elif key == "analysis:contradictions":
                    blocks = B.contradictions(analysis, papers)
                elif key == "analysis:reported_gaps":
                    blocks = B.reported_gaps(analysis, papers)
                elif key == "analysis:inferred_gaps":
                    blocks = B.inferred_gaps(analysis, papers)
                elif key == "analysis:experiments":
                    blocks = B.experiments(analysis, papers, titles)
                elif key == "matrix":
                    blocks = [summary_matrix(bundle, papers, [titles.get(fn, fn) for fn in papers])]
                elif key == "search":
                    blocks = search_blocks(papers, search_log, figures_dir)
                elif key == "timeline":
                    blocks = timeline_blocks(figures_dir=figures_dir)
                elif key == "annotations":
                    rel = None
                    if writer is not None and hasattr(writer, "llm"):
                        rel = _relevance(writer, title)
                    subs = B.annotations(analysis, papers, titles, bibliography or {}, dossiers, rel)
                else:
                    blocks = [_note(f"{p.heading}: unknown fixed part '{key}'.")]
            elif writer is None:
                blocks = [_note(f"{p.heading}: not written (no language model configured).")]
            elif p.needs == "results" and not (getattr(writer, "results", "") or "").strip():
                blocks = [B.apra("No measured results were given for this project, so none are reported. Add "
                                 "them to the brief (for example 'Recall@8 was 0.82 on 200 questions') and "
                                 "regenerate the paper.")]
            else:
                has_brief = bool((getattr(writer, "brief", "") or "").strip()) or getattr(writer, "docs", None) is not None
                if p.about_project and not has_brief:
                    # no brief: write it from the papers' methods and directions instead of inventing a project
                    # and no diagram: a figure there would draw a system the user never described
                    p = replace(p, about_project=False, categories=p.categories or ("methodology", "future_work"),
                                figures=())
                blocks, subs = _write_part(writer, chapter, p, done)
            if p.heading == chapter and not sections[-1].blocks:
                sections[-1].blocks = blocks
            else:
                sections.append(ReportSection(heading=p.heading, level=p.level, blocks=blocks))
            sections += subs
            done.append(p.heading)
    if writer is not None and doc.abstract_words and doc.brief == "required":
        given = bool((getattr(writer, "results", "") or "").strip())
        abstract = writer.write("ABSTRACT", "Abstract", words=doc.abstract_words, paragraphs="1",
                                about_project=True,
                                instruction=f"Write the abstract of this paper about the project '{title}' in one "
                                            "paragraph: the problem, what the project does and how it is built, "
                                            + ("and its measured results as given." if given else
                                               "and that it has not been evaluated yet (no results were given).")
                                            + " No bullets, no citations.")
    elif writer is not None and doc.abstract_words:
        abstract = writer.write("ABSTRACT", "Abstract", words=doc.abstract_words,
                                categories=("objective", "methodology", "results"), per_paper=3, paragraphs="1",
                                instruction=f"Write the abstract of this {doc.title.lower()} on '{title}' in one "
                                            f"paragraph: the topic, what {len(papers)} papers were reviewed, the "
                                            "main findings and the open gaps. No bullets.")
    if writer is not None and doc.abstract_words:
        abstract = [b for b in abstract if b.kind == "paragraph"][:1]
        if abstract:
            sections.insert(0, ReportSection(heading="Abstract", part="front", blocks=abstract))
    if writer is not None and doc.toc:
        facts = " ".join(f.fact for f in getattr(getattr(writer, "index", None), "findings", []))
        abbr = abbreviations(sections, facts)
        if abbr:
            sections.insert(1 if sections and sections[0].part == "front" else 0, abbr)
    return ResearchReport(request_id=request_id, report_type=TaskType.RESEARCH_DOCUMENT, papers=papers,
                          title=title, sections=sections)


def _relevance(writer, topic: str):
    """One sentence per paper on why it matters for the topic; APRA's framing, not a finding."""
    def rel(fn: str, picks) -> str:
        facts = "\n".join(f"- {c.text}" for c in picks)
        try:
            text = writer.llm.chat("You write one sentence (max 35 words) saying why a paper is relevant to a "
                                   "topic, using only the facts given. No citations, no numbers that are not in "
                                   "the facts.", f"Topic: {topic}\nPaper facts:\n{facts}\n\nRelevance sentence:")
        except Exception:                     # noqa: BLE001 - the entry is complete without it
            return ""
        text = " ".join(str(text).replace("<think>", " ").split())
        return text.split("</think>")[-1].strip()[:300]
    return rel
