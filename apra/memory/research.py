"""Research and report memory (Stage H).

save_findings  "save that finding" after a cited answer: each cited sentence with its paper and page; verified
               only when the citation check ran and kept it, the "Taken together" gap sentence as APRA's
               hypothesis
log_report     one record per generated report (user, 2026-12-07: "i need them saved but make the naming of
               the report more human readable") - name, chapters, template, cited papers, files
report_name    "APRA Project Report 2026-12-07" (+ " (2)" for a second one that day); folder
               APRA_Project_Report_2026-12-07[_2]
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from apra.memory.store import MemoryItem, norm, store

KIND_LABEL = {"project_report": "Project Report", "literature_review": "Literature Survey",
              "literature_survey": "Literature Survey",
              # Stage I1 document types (apra/documents/types.py keys)
              "research_paper": "Research Paper", "project_paper": "Project Paper", "executive_summary": "Executive Summary",
              "systematic_review": "Systematic Review", "proposal": "Research Proposal",
              "comparative_analysis": "Comparative Analysis", "annotated_bibliography": "Annotated Bibliography"}


# ------------------------------------------------------------------ readable report names
def short_title(title: str, project: Optional[dict] = None) -> str:
    """APRA's project -> its shortest alias ('APRA'); other titles -> their first words (at most ~40 chars)."""
    if project:
        names = [a for a in [project.get("title", "")] + list(project.get("aliases") or []) if a.strip()]
        if names:
            return min(names, key=len).strip()
    t = re.sub(r"\s+", " ", re.sub(r"[^\w\s-]", " ", title or "Report")).strip()
    out = ""
    for w in t.split():
        if out and len(out) + 1 + len(w) > 40:
            break
        out = f"{out} {w}".strip()
    return out or "Report"


def report_name(title: str, kind: str, project: Optional[dict] = None, root: Optional[Path] = None,
                day: Optional[date] = None) -> Tuple[str, str]:
    """-> (display name, folder name), unique inside root: 'APRA Project Report 2026-12-07' /
    'APRA_Project_Report_2026-12-07', then ' (2)' / '_2' for the next one that day."""
    day = day or date.today()
    base = f"{short_title(title, project)} {KIND_LABEL.get(kind, 'Report')} {day.isoformat()}"
    folder = re.sub(r"[^A-Za-z0-9.-]+", "_", base).strip("_")
    name, n = base, 1
    while root is not None and (Path(root) / (folder if n == 1 else f"{folder}_{n}")).exists():
        n += 1
    if n > 1:
        name, folder = f"{base} ({n})", f"{folder}_{n}"
    return name, folder


# ------------------------------------------------------------------ report log
def log_report(user_id: str, *, name: str, report_id: str, folder: str, kind: str, title: str,
               project: str = "", chapters: Optional[int] = None, template: str = "",
               papers: Sequence[str] = (), files: Optional[Dict[str, str]] = None, status: str = "") -> MemoryItem:
    """One 'report' record; its text says what it is, its source keeps everything needed to find it again."""
    what = KIND_LABEL.get(kind, "Report").lower()
    text = (f"{name}: {what} on '{title}'" + (f", {chapters} chapters" if chapters else "")
            + (f", template {template}" if template else "")
            + (f", cites {len(papers)} paper(s): " + "; ".join(papers) if papers else ""))
    item, _ = store().add(user_id, "report", text, status="record", project=project,
                          source={"report_id": report_id, "name": name, "folder": folder, "kind": kind,
                                  "title": title, "chapters": chapters, "template": template,
                                  "papers": list(papers), "files": files or {}, "status": status},
                          replace_subject=False)
    from apra.chat import sessions                 # listed under the chat session that made it
    sessions.add_output(KIND_LABEL.get(kind, "Report"), f"{name} - {title}", folder)
    return item


def reports(user_id: str, query: str = "") -> List[MemoryItem]:
    """Report records, newest first; with a query, those whose name/title/project share its words (all if none
    match)."""
    items = store().items(user_id, kinds=["report"])
    if not query:
        return items
    q = set(norm(query).split())
    hit = [m for m in items if q & set(norm(f"{m.source.get('name', '')} {m.source.get('title', '')} "
                                            f"{m.project}").split()) - {"report", "project", "the", "my"}]
    return hit or items


# ------------------------------------------------------------------ findings
_TAG = re.compile(r"\s*\[(?:P?\d+(?:\s*,\s*P?\d+)*)\]")


def findings_from_answer(data: dict) -> List[dict]:
    """The sentences of a grounded answer worth saving: [{"text", "status", "source"}]. data is the
    paper_question / research_gaps task output (paragraphs with [P#] tags, passages, status)."""
    from apra.reports.grounded_answer import _tags
    from apra.reports.grounded_writer import split_sentences
    passages = {int(p["n"]): p for p in data.get("passages", [])}
    checked = data.get("status") not in ("unverified", None)
    out = []
    for para in data.get("paragraphs", []):
        for s in split_sentences(para):
            tags = [t for t in _tags(s) if t in passages]
            text = _TAG.sub("", s).strip()
            if not text:
                continue
            if tags:
                p = passages[tags[0]]
                out.append({"text": text, "status": "verified" if checked else "note",
                            "source": {"filename": p["filename"], "page": p["page"], "source_id": p["source_id"],
                                       "also": [f"{passages[t]['filename']}, p. {passages[t]['page']}"
                                                for t in tags[1:]]}})
            elif re.match(r"(?i)taken together\b", text):
                out.append({"text": text, "status": "ai_hypothesis", "source": {"type": "research_gap"}})
    return out


def save_findings(user_id: str, question: str, data: dict, project: str = "") -> List[MemoryItem]:
    saved = []
    for f in findings_from_answer(data):
        src = {**f["source"], "question": question[:300]}
        item, _ = store().add(user_id, "research", f["text"], status=f["status"], project=project, source=src,
                              replace_subject=False)
        saved.append(item)
    return saved


def save_research_note(user_id: str, text: str, label: str = "note", project: str = "") -> MemoryItem:
    """A research question / literature-review note the user dictates: their own words, not a verified fact."""
    item, _ = store().add(user_id, "research", text, status="user_fact", project=project,
                          source={"type": label}, replace_subject=False)
    return item


def recall_findings(user_id: str, query: str, limit: int = 8, min_score: int = 1) -> List[MemoryItem]:
    if not norm(query).strip():
        return store().items(user_id, kinds=["research"], limit=limit)
    return [m for _, m in store().search(user_id, query, kinds=["research"], limit=limit, min_score=min_score)]
