"""End-to-end multi-paper comparison run: dossiers -> comparison -> markdown report file."""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Tuple

from apra import config
from apra.agents.citation_agent import CitationAgent
from apra.config import settings
from apra.reports.evidence_audit import collect_verified_evidence, finalize_audit
from apra.reports.comparison_builder import build_academic_comparison, render_academic_comparison_markdown
from apra.reports.coverage import build_paper_coverage, cited_ids_by_paper, render_coverage_markdown
from apra.tools.retrieval.indexing import load_manifest
from apra.tools.evidence.dossier import facts_for
from apra.tools.evidence.extraction import CATEGORIES
from apra.tools.retrieval.corpus import known_papers
from apra.utils.text import norm
from apra.verification.nli import NLIVerifier

APPENDIX_QUOTES_PER_PAPER = 25


def build_evidence_appendix(dossiers: Dict[str, dict], source_map: dict) -> Dict[str, List[str]]:
    """Per-paper list of unique verified quotations, spread across pages.

    Quotes are taken round-robin by page (p.1, p.2, ... then the next quote of each page),
    so the appendix samples the whole paper instead of filling up with pages 1-2.
    """
    appendix_by_paper: Dict[str, List[str]] = {}
    for filename, dossier in dossiers.items():
        by_page: Dict[int, List[Tuple[int, str]]] = {}
        seen = set()
        for category in CATEGORIES:
            for fact in dossier.get(category, []):
                for ref in fact.get("evidence", []):
                    key = (ref.get("page", 0), norm(ref.get("quote", "")))
                    if key in seen or not ref.get("quote"):
                        continue
                    seen.add(key)
                    sid = ref.get("source_id", "")
                    canon = source_map.get(sid, {}).get("canonical_id", sid)
                    row = (f"- [{filename}, Page {ref['page']}] ({canon}) "
                           f"[{fact.get('evidence_status', 'unclear').upper()}] \"{ref['quote']}\"")
                    by_page.setdefault(int(ref["page"]), []).append((int(ref.get("chunk", 0)), row))
        queues = [sorted(rows) for _, rows in sorted(by_page.items())]
        picked: List[Tuple[int, int, str]] = []
        depth = 0
        while len(picked) < APPENDIX_QUOTES_PER_PAPER and any(depth < len(q) for q in queues):
            for page_idx, q in enumerate(queues):
                if depth < len(q) and len(picked) < APPENDIX_QUOTES_PER_PAPER:
                    picked.append((page_idx, q[depth][0], q[depth][1]))
            depth += 1
        appendix_by_paper[filename] = [row for _, _, row in sorted(picked)]   # back in reading order
    return appendix_by_paper


def compare_all_papers() -> str:
    filenames = known_papers()
    if len(filenames) < 2:
        return "Need at least 2 papers in ChromaDB or SQLite store to compare."

    print(f"\nHardware profile: {config.HARDWARE_PROFILE} ({config.PROFILE['label']})")
    print(f"Models: extraction={config.model_for('extraction')}, "
          f"analysis={config.model_for('analysis')} | embedder={config.EMBEDDING_MODEL}")
    print(f"Context: {config.MODEL_CONTEXT} | Quality: {settings.quality_mode} | "
          f"Reasoning: {'ON' if settings.reasoning_enabled else 'OFF'}")
    print("NLI verifier: loading DeBERTa-v3 (CPU by default to avoid VRAM "
          "pressure with Ollama; first call may take ~10s)...")
    nli = NLIVerifier(device="cpu")

    # Stage D: the Citation and Evidence Agent checks every fact; only supported ones are shown.
    bundle = collect_verified_evidence(filenames, CitationAgent(nli=nli))
    agent, audit_ctx, source_map_all = bundle.agent, bundle.ctx, bundle.source_map
    shown = {fn: p.shown_dossier for fn, p in bundle.papers.items()}
    coverage = [f"- {fn}: total {p.total_chunks} | selected {p.selected_chunks} | "
                f"cache_hits {p.stats['cache_hits']} | new {p.stats['new']} | "
                f"failed {p.stats['failed']} | with_facts {p.with_facts} | "
                f"dossier={'HIT' if p.dossier_hit else 'MISS'}" for fn, p in bundle.papers.items()]

    comparison = build_academic_comparison(dossiers=shown, source_map=source_map_all,
                                           facts_for_fn=facts_for, nli=nli)
    body = render_academic_comparison_markdown(comparison)

    appendix = build_evidence_appendix(shown, source_map_all)
    appendix_lines = ["", "## EVIDENCE APPENDIX (verified quotations per paper)", ""]
    for name in filenames:
        rows = appendix.get(name, [])
        appendix_lines.append(f"### {name} — {len(rows)} verified quotation(s)")
        appendix_lines += rows or ["- _No verified quotations were retained._"]
        appendix_lines.append("")

    header = ["=" * 48, "       ACADEMIC MULTI-PAPER COMPARISON", "=" * 48,
              f"Papers compared: {len(filenames)}", f"Quality mode: {settings.quality_mode}",
              "Coverage:", *coverage, ""]
    output = "\n".join(header) + "\n" + body + "\n" + "\n".join(appendix_lines)

    # Coverage is computed from the finished text, so "cited" means actually printed.
    cited = cited_ids_by_paper(output, source_map_all)
    rows = [build_paper_coverage(name, p.total_chunks, p.selected_chunks, p.stats, p.full_dossier,
                                 cited_ids=cited.get(name, set()), manifest=load_manifest(name))
            for name, p in bundle.papers.items()]
    output += "\n" + render_coverage_markdown(rows)

    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = config.REPORTS_DIR / f"comparison_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    audit, audit_md = finalize_audit(agent, audit_ctx, output, subject=out_file.name)
    output = (f"**Evidence gate: {audit.gate.value}** — {'; '.join(audit.gate_reasons)}\n\n"
              + output + "\n\n" + audit_md)
    print(f"Evidence gate: {audit.gate.value}")
    out_file.write_text(output, encoding="utf-8")
    print(f"\nSaved report to: {out_file}")
    return output
