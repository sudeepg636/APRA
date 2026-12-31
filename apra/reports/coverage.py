"""Build and render coverage measures (spec 9.6) for summaries and comparisons."""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Set

from apra.config import settings
from apra.schemas.coverage import PaperCoverage

_SHORT_ID = re.compile(r"\bS\d{4,}\b")
_CANON_ID = re.compile(r"\bSRC-DOC[0-9A-F]{4}-P\d{4,}-C\d{4,}-SPAN\d{2}\b")


def dossier_source_ids(dossier: Dict[str, List[dict]]) -> Set[str]:
    return {ref["source_id"] for facts in dossier.values() for f in facts
            for ref in f.get("evidence", []) if ref.get("source_id")}


def build_paper_coverage(filename: str, indexed: int, selected: int, stats: dict,
                         dossier: Dict[str, List[dict]], cited_ids: Optional[Iterable[str]] = None,
                         manifest: Optional[dict] = None) -> PaperCoverage:
    manifest = manifest or {}
    return PaperCoverage(
        filename=filename,
        quality_mode=settings.quality_mode,
        indexed_chunks=indexed,
        selected_chunks=selected,
        processed_chunks=int(stats.get("ok", 0)),
        failed_chunks=int(stats.get("failed", 0)),
        chunks_with_evidence=int(stats.get("with_facts", 0)),
        facts_retained=sum(len(v) for v in dossier.values()),
        chunks_retained_in_dossier=len(dossier_source_ids(dossier)),
        sources_cited_in_report=None if cited_ids is None else len(set(cited_ids)),
        page_count=manifest.get("page_count"),
        low_text_pages=list(manifest.get("low_text_pages") or []),
    )


def cited_ids_by_paper(report_text: str, source_map: dict) -> Dict[str, Set[str]]:
    """Short source ids actually printed in a report (short or canonical form), per paper."""
    canon_to_short = {m["canonical_id"]: sid for sid, m in source_map.items() if m.get("canonical_id")}
    found = {s for s in _SHORT_ID.findall(report_text) if s in source_map}
    found |= {canon_to_short[c] for c in _CANON_ID.findall(report_text) if c in canon_to_short}
    out: Dict[str, Set[str]] = {}
    for sid in found:
        out.setdefault(source_map[sid]["filename"], set()).add(sid)
    return out


def render_coverage_markdown(rows: List[PaperCoverage]) -> str:
    lines = [
        "## Coverage (spec 9.6 — these measures are separate; none implies the others)",
        "",
        "| Paper | Mode | Indexed | Selected | Processed | Failed | With evidence | "
        "Facts kept | Passages in dossier | Passages cited |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for c in rows:
        cited = "n/a" if c.sources_cited_in_report is None else str(c.sources_cited_in_report)
        lines.append(
            f"| {c.filename} | {c.quality_mode} | {c.indexed_chunks} | "
            f"{c.selected_chunks} ({c.selected_pct:.0f}%) | {c.processed_chunks} ({c.processed_pct:.0f}%) | "
            f"{c.failed_chunks} | {c.chunks_with_evidence} | {c.facts_retained} | "
            f"{c.chunks_retained_in_dossier} | {cited} |")
    flagged = [(c.filename, c.labels()) for c in rows if c.labels()]
    if flagged:
        lines.append("")
        for name, labels in flagged:
            lines.append(f"- **{name}**: " + "; ".join(labels))
    lines.append("")
    return "\n".join(lines)
