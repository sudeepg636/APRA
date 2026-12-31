"""Markdown for an Analysis. Paper statements carry (paper, p. N) `source id`; APRA's own reasoning is
labelled 'APRA inference' or 'APRA suggestion' and lists the cited facts it rests on."""
from __future__ import annotations

from pathlib import Path
from typing import List

from apra.analysis.engine import Analysis, Gap

INFERENCE = "*APRA inference: worked out from the cited facts below, not stated by any paper.*"
SUGGESTION = "*APRA suggestion: a plan to test the gap, not a finding.*"
_REASON = {"shared_future_work": "raised by more than one paper", "future_work": "the paper's future work",
           "limitation": "a limitation the paper states", "unaddressed_limitation": "limitation nobody addresses",
           "single_dataset": "one dataset only", "no_common_metric": "no common metric",
           "not_evaluated": "proposed, not evaluated", "theme_not_evaluated": "no evaluation on the theme"}


def _stem(p: str) -> str:
    return Path(p).stem


def _cell(t: str, n: int = 110) -> str:
    t = " ".join(str(t).split()).replace("|", "/")
    return t if len(t) <= n else t[: n - 3] + "..."


def _gap_lines(g: Gap) -> List[str]:
    lines = [f"- **{g.text.strip()}** ({_REASON.get(g.reason, g.reason)})"]
    if g.kind == "reported" and len(g.basis) == 1:
        lines[0] = f"- {g.basis[0].line()}"
    else:
        lines += [f"  - based on: {c.line()}" for c in g.basis]
    return lines


def render_markdown(a: Analysis, title: str = "Research analysis") -> str:
    L = [f"# {title}", ""]
    L.append(f"Papers analysed: {len(a.papers)}. Every statement about a paper cites its page and source id; "
             "everything marked *APRA inference* or *APRA suggestion* is APRA's own reasoning.")
    L += ["", "## 1. Library", "", "| # | Paper | Year | Methods | Datasets | Metrics |", "|---|---|---|---|---|---|"]
    for i, fn in enumerate(a.papers, 1):
        p = a.profiles[fn]
        L.append(f"| {i} | {_cell(_stem(fn), 60)} | {a.years.get(fn) or '-'} | "
                 f"{_cell('; '.join(c.text for c in p.methods[:2]) or '-', 90)} | "
                 f"{_cell(', '.join(p.datasets[:4]) or '-', 50)} | {_cell(', '.join(p.metrics[:5]) or '-', 50)} |")
    L += ["", "## 2. Themes and trends", "", INFERENCE.replace("cited facts below", "papers' own cited facts")
          + " A theme is a set of key terms that two or more papers use about their aim, problem or method.", ""]
    if not a.themes:
        L.append("- No theme is shared by two or more papers.")
    for i, th in enumerate(a.themes, 1):
        L.append(f"### 2.{i} {th.label}")
        L.append(f"Papers: {', '.join(_stem(p) + (' (' + th.years[p] + ')' if th.years.get(p) else '') for p in th.papers)}"
                 f". Evaluated in {th.evaluated} of {len(th.papers)}." + (f" Trend: {th.trend}." if th.trend else ""))
        L += [f"- {c.line()}" for c in th.examples]
        L.append("")
    L += ["## 3. Comparison of results, with conditions", "",
          "Results are compared only when they use the same metric on the same dataset. APRA does not rank "
          "results measured under different conditions.", ""]
    if a.comparable:
        L += ["### Comparable results (same metric and dataset)", "",
              "| Metric | Dataset | Paper | Reported | Source |", "|---|---|---|---|---|"]
        for metric, ds, rows in a.comparable:
            for r in rows:
                L.append(f"| {metric} | {ds} | {_stem(r.paper)} | {_cell(r.cite.text, 120)} | p. {r.cite.page} "
                         f"`{r.cite.source_id}` |")
        L += ["", "Even here, splits, model size and training data may differ: read the quotes before ranking.", ""]
    else:
        L += ["- No two papers report the same metric on the same dataset, so no result can be compared directly.",
              ""]
    if a.not_comparable:
        L += ["### Same metric, different or unnamed datasets (not comparable)", ""]
        for metric, rows in a.not_comparable:
            per = {}
            for r in rows:
                per.setdefault(r.paper, [])
                for ds in (r.datasets if r.dataset_known else []):
                    if ds not in per[r.paper]:
                        per[r.paper].append(ds)
            L.append(f"- **{metric}**: " + "; ".join(
                f"{_stem(fn)} on {', '.join(ds) if ds else 'a dataset the result does not name'}"
                for fn, ds in per.items()))
            L += [f"  - {r.cite.line()}" for r in rows[:6]]
        L.append("")
    L += ["## 4. Possible contradictions", ""]
    if not a.contradictions:
        L.append("- None found between the verified facts.")
    for i, c in enumerate(a.contradictions, 1):
        how = "the NLI model" if c.method == "nli" else "opposite wording"
        L += [f"{i}. Flagged by {how}" + (f" (score {c.score:.2f})" if c.score else "") + ":",
              f"   - A: {c.a.line()}", f"   - B: {c.b.line()}", f"   - {c.note}"]
    L += ["", "## 5. Research gaps", "", "### 5.1 Reported by the papers", ""]
    rep = a.reported_gaps
    if not rep:
        L.append("- The verified facts hold no limitation or future work.")
    shared = [g for g in rep if g.reason == "shared_future_work"]
    if shared:
        L += ["**Raised by more than one paper:**", ""] + [x for g in shared for x in _gap_lines(g)] + [""]
    for fn in a.papers:
        mine = [g for g in rep if g.reason != "shared_future_work" and g.papers == [fn]]
        if mine:
            L += [f"**{_stem(fn)}:**", ""] + [x for g in mine for x in _gap_lines(g)] + [""]
    L.append("(The clearest-worded limitations and future work of each paper, at most three.)")
    L += ["", "### 5.2 Inferred by APRA", "", INFERENCE, ""]
    inf = a.inferred_gaps
    L += [x for g in inf[:10] for x in _gap_lines(g)] or ["- None."]
    L += ["", "## 6. Suggested experiments", "", SUGGESTION, ""]
    if not a.experiments:
        L.append("- No gap was specific enough to plan an experiment.")
    for i, e in enumerate(a.experiments, 1):
        L += [f"### 6.{i} {e.title}", f"- **Gap:** {e.gap.text.strip()}",
              f"- **Hypothesis:** {e.hypothesis}", f"- **Datasets:** {', '.join(e.datasets)}",
              f"- **Baseline:** {'; '.join(e.baselines)}", f"- **Metrics:** {', '.join(e.metrics)}",
              "- **Procedure:**"] + [f"  {n}. {s}" for n, s in enumerate(e.procedure, 1)] + \
             [f"- **What would confirm it:** {e.outcome}", ""]
    if a.notes:
        L += ["## Notes", ""] + [f"- {n}" for n in a.notes]
    return "\n".join(L).rstrip() + "\n"


def chat_summary(a: Analysis, max_lines: int = 22) -> str:
    """The short version for the chat window; the full analysis is in the file."""
    L = [f"Papers: {len(a.papers)}. Themes: {len(a.themes)}. Comparable result groups: {len(a.comparable)}. "
         f"Possible contradictions: {len(a.contradictions)}. Gaps: {len(a.reported_gaps)} reported, "
         f"{len(a.inferred_gaps)} inferred by APRA. Suggested experiments: {len(a.experiments)}.", ""]
    if a.themes:
        L.append("Themes (APRA inference):")
        L += [f"  - {th.label}: {', '.join(_stem(p) for p in th.papers)}" + (f" - {th.trend}" if th.trend else "")
              for th in a.themes[:5]]
    if a.contradictions:
        c = a.contradictions[0]
        L += ["Possible contradiction (check both quotes):", f"  A: {c.a.line()}", f"  B: {c.b.line()}"]
    shared = [g for g in a.reported_gaps if g.reason == "shared_future_work"]
    top = (shared or a.reported_gaps)[:2]
    if top:
        L.append("Reported gaps (from the papers):")
        L += [f"  - {g.basis[0].line()}" for g in top]
    if a.inferred_gaps:
        L.append("Inferred gaps (APRA inference):")
        L += [f"  - {g.text}" for g in a.inferred_gaps[:2]]
    if a.experiments:
        L.append("Suggested experiments (APRA suggestion):")
        L += [f"  - {e.title}" for e in a.experiments[:3]]
    return "\n".join(L[:max_lines])
