"""Report blocks built from a research analysis, with no LLM (the fixed parts of a document outline).

A paper's own fact becomes a 'reported' block (claim id, source ids, [n, p. x] citation: the Citation audit
covers it and the export turns it into IEEE [n]). APRA's own reasoning becomes a 'synthesis' block that cites
the facts it rests on and says it is APRA's ('This review infers ...', 'Suggested experiment'), never
written as a paper's finding.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, List, Optional

from apra.analysis.engine import Analysis, Cite
from apra.reports.research_report import cite as ref
from apra.schemas.report import ReportBlock, ReportSection


def _cell(t: str, n: int = 160) -> str:
    t = " ".join(str(t).split())
    return t if len(t) <= n else t[: n - 3].rstrip() + "..."


def fact(c: Cite, papers: List[str], kind: str = "bullet", prefix: str = "") -> ReportBlock:
    """One verified fact as the paper states it."""
    text = f"{prefix}{c.text.rstrip('.')} {ref(papers, c.paper, [c.page])}" if c.paper in papers else c.text
    if c.claim_id and c.paper in papers:
        return ReportBlock(kind=kind, provenance="reported", text=text, claim_id=c.claim_id,
                           source_ids=c.ids or [c.source_id], filename=c.paper, pages=[c.page])
    return ReportBlock(kind=kind, provenance="synthesis", text=text, source_ids=c.ids or [c.source_id],
                       filename=c.paper, pages=[c.page])


def synthesis(text: str, basis: List[Cite], papers: List[str], kind: str = "paragraph") -> ReportBlock:
    cites = " ".join(dict.fromkeys(ref(papers, c.paper, [c.page]) for c in basis if c.paper in papers))
    return ReportBlock(kind=kind, provenance="synthesis", text=f"{text.rstrip()} {cites}".strip(),
                       source_ids=[i for c in basis for i in (c.ids or [c.source_id]) if i])


def apra(text: str, kind: str = "paragraph") -> ReportBlock:
    return ReportBlock(kind=kind, provenance="apra", text=text)


def library_table(a: Analysis, papers: List[str], titles: Dict[str, str]) -> List[ReportBlock]:
    """One row per paper. The year column only when some year is known; the method is the paper's shortest
    method fact, so the table stays readable."""
    with_year = any(a.years.get(fn) for fn in a.papers)
    rows = []
    for fn in a.papers:
        p = a.profiles[fn]
        method = min((c.text for c in p.methods[:4]), key=len, default="Not reported")
        row = [ref(papers, fn, []) if fn in papers else Path(fn).stem, _cell(titles.get(fn) or Path(fn).stem, 90)]
        row += [a.years.get(fn) or "-"] if with_year else []
        row += [_cell(method, 110), _cell(", ".join(p.datasets[:4]) or "Not named", 70),
                _cell(", ".join(p.metrics[:4]) or "Not reported", 60)]
        rows.append(row)
    header = ["Ref.", "Paper"] + (["Year"] if with_year else []) + ["Method", "Datasets", "Metrics"]
    return [ReportBlock(kind="table", provenance="synthesis", caption="Papers covered: methods, datasets and metrics",
                        header=header, rows=rows,
                        source_ids=[c.source_id for p in a.profiles.values() for c in p.methods[:2] if c.source_id])]


def themes(a: Analysis, papers: List[str], titles: Dict[str, str]) -> List[ReportSection]:
    out = []
    for th in a.themes:
        names = "; ".join(short_name(titles.get(p) or Path(p).stem) for p in th.papers)
        blocks = [synthesis(f"{len(th.papers)} of the papers share this theme ({names}); {th.evaluated} of them "
                            "report an evaluation" + (f", and they span {th.trend}" if th.trend else "") + ".",
                            th.examples, papers)]
        blocks += [fact(c, papers) for c in th.examples]
        out.append(ReportSection(heading=th.label.title().replace(", ", ", "), level=3, blocks=blocks))
    return out


def comparison(a: Analysis, papers: List[str], titles: Optional[Dict[str, str]] = None) -> List[ReportBlock]:
    out = [apra("Results are compared only where two papers report the same metric on the same dataset; results "
                "measured under different conditions are listed with the reason and are not ranked.")]
    if a.comparable:
        rows = [[m, ds, ref(papers, r.paper, [r.cite.page]), _cell(r.cite.text, 170)]
                for m, ds, grp in a.comparable for r in grp]
        out.append(ReportBlock(kind="table", provenance="synthesis", caption="Comparable results (same metric and dataset)",
                               header=["Metric", "Dataset", "Paper", "Reported result"], rows=rows,
                               source_ids=[r.cite.source_id for _, _, g in a.comparable for r in g if r.cite.source_id]))
    else:
        out.append(apra("No two papers report the same metric on the same dataset, so no result can be compared "
                        "directly."))
    for label, rows in a.not_comparable:
        datasets: Dict[str, str] = {}
        for r in rows:
            if r.dataset_known or r.paper not in datasets:
                datasets[r.paper] = ", ".join(r.datasets) if r.dataset_known else ""
        name = {fn: short_name((titles or {}).get(fn) or Path(fn).stem) for fn in datasets}
        if not any(datasets.values()):
            why = (f"{len(datasets)} papers report it, but none of these results names the dataset it was "
                   "measured on, so they cannot be set side by side")
        else:
            why = "; ".join(f"'{name[fn]}' on {ds or 'a dataset the result does not name'}"
                            for fn, ds in datasets.items())
        out.append(synthesis(f"Not comparable - {label}: {why}.", [r.cite for r in rows], papers))
        out += [fact(r.cite, papers) for r in rows[:5]]
    return out


def contradictions(a: Analysis, papers: List[str]) -> List[ReportBlock]:
    if not a.contradictions:
        return [apra("No contradiction was found between the verified facts of the papers.")]
    out = []
    for c in a.contradictions:
        out.append(synthesis(f"These two statements may disagree ({c.note})", [c.a, c.b], papers))
        out += [fact(c.a, papers, prefix="A: "), fact(c.b, papers, prefix="B: ")]
    return out


def reported_gaps(a: Analysis, papers: List[str]) -> List[ReportBlock]:
    gaps = a.reported_gaps
    if not gaps:
        return [apra("The verified facts contain no limitation or future work.")]
    out = []
    for g in gaps:
        if g.reason == "shared_future_work":
            out.append(synthesis(f"More than one paper points to this direction: {g.text.rstrip('.')}.", g.basis,
                                 papers, kind="bullet"))
        else:
            out.append(fact(g.basis[0], papers))
    return out


def inferred_gaps(a: Analysis, papers: List[str]) -> List[ReportBlock]:
    gaps = a.inferred_gaps
    if not gaps:
        return [apra("This review infers no further gap from the verified facts.")]
    out = [apra("The gaps below are inferred by this review from the cited facts; the papers do not state them.")]
    out += [synthesis(g.text, g.basis, papers, kind="bullet") for g in gaps[:8]]
    return out


def short_name(title: str, words: int = 6) -> str:
    t = title.split(":")[0].strip() if ":" in title and len(title.split(":")[0].split()) >= 1 else title
    w = t.split()
    return " ".join(w[:words]) + ("..." if len(w) > words else "")


def experiments(a: Analysis, papers: List[str], titles: Optional[Dict[str, str]] = None) -> List[ReportBlock]:
    if not a.experiments:
        return [apra("No gap was specific enough to plan an experiment.")]
    out = [apra("Suggested experiments (APRA's suggestions, built from the gaps above; not findings of the papers):")]
    for e in a.experiments:
        if e.gap.reason == "future_work":
            head = f"Follow the direction the paper proposes ({e.gap.text.rstrip('.')})"
        elif e.title.startswith("Address: ") and e.gap.basis:
            head = f"Address this limitation ({e.gap.basis[0].text.rstrip('.')})"
        else:
            head = e.title
        text = (f"{head}: {e.hypothesis} Data: {', '.join(e.datasets)}. Baseline: {'; '.join(e.baselines)}. "
                f"Measure: {', '.join(e.metrics)}. {e.outcome}")
        for fn in a.papers:                    # 'the method of 2005.11401' -> 'the method of "REALM"' (the
            name = short_name((titles or {}).get(fn) or Path(fn).stem)   # export keeps [n] only at the end)
            text = text.replace(f"the method of {Path(fn).stem}", f"the method of '{name}'")
            text = text.replace(f"{Path(fn).stem}'s", f"{name}'s")
        out.append(synthesis(text, e.gap.basis, papers, kind="numbered"))
    return out


def annotations(a: Analysis, papers: List[str], titles: Dict[str, str], bibliography: Dict[str, str],
                dossiers: Dict[str, dict], relevance: Optional[Callable[[str, List[Cite]], str]] = None,
                ) -> List[ReportSection]:
    """One entry per paper: the reference, what it does (verified facts), and its relevance."""
    from apra.analysis.engine import cite as mk, own
    out = []
    for fn in papers:
        d = dossiers.get(fn) or {}
        picks: List[Cite] = []
        for cat in ("objective", "methodology", "results", "limitations"):
            facts = own(d.get(cat, []))
            if facts:
                picks.append(mk(fn, facts[0], cat))
        blocks = [apra(bibliography.get(fn) or (titles.get(fn) or Path(fn).stem))]
        blocks += [fact(c, papers, prefix=f"{c.category.replace('_', ' ').capitalize()}: ") for c in picks]
        if relevance is not None and picks:
            rel = relevance(fn, picks)
            if rel:
                blocks.append(ReportBlock(kind="paragraph", provenance="generated", text=f"Relevance to the topic (APRA's note): {rel}"))
        if len(blocks) == 1:
            blocks.append(apra("No verified facts were kept for this paper."))
        out.append(ReportSection(heading=_cell(titles.get(fn) or Path(fn).stem, 120), level=3, blocks=blocks))
    return out
