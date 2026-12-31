"""Single-paper evidence summary (spec 10.1) - every line comes from a verified fact."""
from __future__ import annotations

from apra import config
from apra.agents.citation_agent import CitationAgent
from apra.config import settings
from apra.reports.evidence_audit import collect_verified_evidence, finalize_audit
from apra.reports.citations import format_citations
from apra.reports.coverage import build_paper_coverage, render_coverage_markdown
from apra.tools.evidence.dossier import facts_for, rank_facts
from apra.tools.evidence.extraction import CATEGORIES
from apra.tools.retrieval.corpus import get_chunks_for_current_mode
from apra.tools.retrieval.indexing import load_manifest

FACTS_PER_SECTION = 5
CITES_PER_FACT = 2


def summarize_paper(filename: str) -> str:
    if not get_chunks_for_current_mode(filename)[0]:
        return f"No stored or indexed chunks found for {filename}."
    # Stage D: only facts the Citation and Evidence Agent marks SUPPORTED are shown.
    bundle = collect_verified_evidence([filename], CitationAgent(), log=lambda *_: None)
    paper, smap, agent, audit_ctx = bundle.papers[filename], bundle.source_map, bundle.agent, bundle.ctx
    dossier, stats = paper.shown_dossier, paper.stats

    lines = [
        f"SUMMARY: {filename} ({settings.quality_mode} mode | "
        f"dossier_cache={'HIT' if paper.dossier_hit else 'MISS'} | "
        f"extraction_hits={stats['cache_hits']}/{paper.selected_chunks})",
        "",
    ]
    cited = set()
    for cat in CATEGORIES:
        flist = facts_for(dossier, [cat], include_related=(cat in ("problem", "limitations")))
        lines.append(f"### {cat.replace('_', ' ').title()}")
        if not flist:
            lines.append(f"- {config.NOT_REPORTED}")
        else:
            for f in rank_facts(flist, cat)[:FACTS_PER_SECTION]:
                ids = f.get("ids", [])[:CITES_PER_FACT]
                cited.update(i for i in ids if i in smap)
                id_tags = " ".join(f"`{i}`" for i in ids)
                lines.append(f"- {f['fact']} {format_citations(ids, smap)} {id_tags}".strip())
                lines += [f"  - ⚠ {note}" for note in f.get("audit_notes", [])]
        lines.append("")

    coverage = build_paper_coverage(filename, paper.total_chunks, paper.selected_chunks, stats, paper.full_dossier,
                                    cited_ids=cited, manifest=load_manifest(filename))
    lines.append(render_coverage_markdown([coverage]))
    text = "\n".join(lines).strip()
    audit, audit_md = finalize_audit(agent, audit_ctx, text, subject=f"summary of {filename}")
    return f"**Evidence gate: {audit.gate.value}** — {'; '.join(audit.gate_reasons)}\n\n{text}\n\n{audit_md}"


CHAT_SECTIONS = [("Objective", ["objective"]), ("Problem", ["problem"]), ("Approach", ["methodology", "algorithms"]),
                 ("Data and metrics", ["dataset", "metrics"]), ("Results", ["results"]),
                 ("Limitations", ["limitations"]), ("Future work", ["future_work"])]


def chat_summary(filename: str, short: bool = False) -> dict:
    """The same verified facts as summarize_paper, written for the chat: plain sections, a page after each fact,
    one source line. {"text", "sources", "facts"}; facts == 0 when nothing could be shown."""
    if not get_chunks_for_current_mode(filename)[0]:
        return {"text": f"No stored or indexed chunks found for {filename}.", "sources": [], "facts": 0}
    bundle = collect_verified_evidence([filename], CitationAgent(), log=lambda *_: None)
    paper, smap = bundle.papers[filename], bundle.source_map
    lines, pages, n = [], set(), 0
    for title, cats in CHAT_SECTIONS:
        flist = facts_for(paper.shown_dossier, cats, include_related=cats[0] in ("problem", "limitations"))
        shown = rank_facts(flist, cats[0])[:2 if short else 3]
        if not shown:
            continue
        lines.append(f"**{title}**")
        for f in shown:
            fp = sorted({int(smap[i]["page"]) for i in f.get("ids", [])[:CITES_PER_FACT] if i in smap})
            pages.update(fp)
            lines.append(f"- {f['fact'].rstrip('.')}." + (f" (p. {', '.join(map(str, fp))})" if fp else ""))
            n += 1
        lines.append("")
    src = [f"[1] {filename}, p. {', '.join(map(str, sorted(pages)))}"] if pages else []
    return {"text": "\n".join(lines).strip(), "sources": src, "facts": n}
