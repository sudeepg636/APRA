"""Structured multi-paper comparison (spec 10.2): attributed cells, gated pairs, quality gate."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from apra.utils.text import norm_terms
from apra.verification.attribution_check import assert_source_attribution
from apra.verification.nli import ComparisonVerdict, NLIVerifier

COMPARISON_ATTRIBUTES = ["methodology", "algorithms", "dataset", "metrics",
                         "results", "limitations", "future_work"]

# Domain vocabulary for the topic-level fallback (packet-sniffing validation domain).
TOPIC_VOCAB = {
    "packet capture / sniffing": {"packet", "capture", "sniff", "sniffing", "sniffer", "sniffers", "traffic"},
    "protocol analysis": {"protocol", "decode", "dissect", "analysis", "analyzer", "parser"},
    "network monitoring": {"network", "monitor", "interface", "flow"},
    "anomaly detection / security": {"anomaly", "detection", "attack", "threat", "intrusion", "security"},
    "tools (Wireshark / tcpdump / etc.)": {"wireshark", "tcpdump", "ethereal", "nmap", "scapy",
                                           "libpcap", "zenmap", "npcap"},
    "performance metrics": {"accuracy", "throughput", "loss", "latency", "rate", "efficiency"},
}


@dataclass
class ComparisonCell:
    paper: str
    attribute: str
    value: str
    evidence_span: str
    source_id: str
    page: int
    entailment_verdict: ComparisonVerdict
    entailment_score: float
    comparable_across_papers: bool
    attribution_ok: bool
    notes: List[str] = field(default_factory=list)


@dataclass
class ComparisonPair:
    attribute: str
    cell_a: ComparisonCell
    cell_b: ComparisonCell
    relation: str          # "commonality" | "related" | "contradiction"
    verdict: ComparisonVerdict
    meta: dict = field(default_factory=dict)


@dataclass
class SharedTopic:
    topic: str
    support: List[Tuple[str, dict]]   # [(filename, fact), ...]


def _extract_shared_topics(dossiers: Dict[str, dict], facts_for_fn) -> List[SharedTopic]:
    rows: List[SharedTopic] = []
    for topic, vocab in TOPIC_VOCAB.items():
        support: List[Tuple[str, dict]] = []
        for fn, dossier in dossiers.items():
            matches = [fact
                       for cat in ("objective", "problem", "methodology", "dataset", "results")
                       for fact in facts_for_fn(dossier, [cat], include_related=False)
                       if len(norm_terms(fact.get("fact", "")) & vocab) >= 2]
            if matches:
                support.append((fn, min(matches, key=lambda f: len(f.get("fact", "")))))
        if len(support) >= 2:
            rows.append(SharedTopic(topic=topic, support=support))
    return rows


def build_academic_comparison(dossiers: Dict[str, dict], source_map: dict, facts_for_fn,
                              nli: Optional[NLIVerifier] = None) -> dict:
    nli = nli or NLIVerifier(device="cpu")
    filenames = list(dossiers.keys())
    result = {
        "papers": filenames,
        "cells": {fn: {attr: [] for attr in COMPARISON_ATTRIBUTES} for fn in filenames},
        "pairs": [],
        "shared_topics": [],
        "gate": {},
    }

    # 1. Attributed cells: every fact must belong to the paper of its column.
    for filename in filenames:
        for attr in COMPARISON_ATTRIBUTES:
            for fact in facts_for_fn(dossiers[filename], [attr], include_related=False):
                ok, issues = assert_source_attribution(fact, filename, source_map)
                result["cells"][filename][attr].append(ComparisonCell(
                    paper=filename, attribute=attr,
                    value=str(fact.get("fact", "")).strip(),
                    evidence_span=str(fact.get("quote", "")).strip(),
                    source_id=(fact.get("ids") or [""])[0],
                    page=int(fact.get("page", 0)),
                    entailment_verdict=ComparisonVerdict.SUPPORTED if ok else ComparisonVerdict.NEI,
                    entailment_score=1.0 if ok else 0.0,
                    comparable_across_papers=True,
                    attribution_ok=ok,
                    notes=issues + list(fact.get("audit_notes", [])),
                ))

    # 2. Gated cross-paper pairs (same attribute only).
    for attr in COMPARISON_ATTRIBUTES:
        for i, fn_a in enumerate(filenames):
            for fn_b in filenames[i + 1:]:
                for cell_a in result["cells"][fn_a][attr]:
                    if not cell_a.attribution_ok or not cell_a.value:
                        continue
                    for cell_b in result["cells"][fn_b][attr]:
                        if not cell_b.attribution_ok or not cell_b.value:
                            continue
                        verdict, meta = nli.classify_pair(
                            cell_a.value, cell_a.evidence_span or cell_a.value,
                            cell_b.value, cell_b.evidence_span or cell_b.value)
                        if verdict == ComparisonVerdict.NEI:
                            continue
                        relation = ("commonality" if verdict == ComparisonVerdict.SUPPORTED
                                    else "contradiction" if verdict == ComparisonVerdict.CONTRADICTED
                                    else "related")
                        result["pairs"].append(ComparisonPair(attr, cell_a, cell_b, relation, verdict, meta))

    # 3. Topic-level fallback.
    result["shared_topics"] = _extract_shared_topics(dossiers, facts_for_fn)
    result["gate"] = build_quality_gate(result)
    return result


def build_quality_gate(comparison: dict) -> dict:
    cells = [c for attrs in comparison["cells"].values() for cs in attrs.values() for c in cs]
    cells_total = len(cells)
    attribution_ok = sum(1 for c in cells if c.attribution_ok)
    pairs = comparison["pairs"]
    return {
        "n_papers": len(comparison["papers"]),
        "n_cells": cells_total,
        "attribution_ok": attribution_ok,
        "attribution_integrity": round(attribution_ok / max(cells_total, 1), 4),
        "n_commonality_pairs": sum(1 for p in pairs if p.relation == "commonality"),
        "n_related_pairs": sum(1 for p in pairs if p.relation == "related"),
        "n_contradiction_pairs": sum(1 for p in pairs if p.relation == "contradiction"),
        "n_shared_topics": len(comparison["shared_topics"]),
        "verifier": ("NLI-DeBERTa-v3 gated (contra>=0.90 with shared entity and jaccard>=0.30, "
                     "entail>=0.80 both ways) + entity-overlap fallback"),
        "gate": "PASS" if attribution_ok == cells_total and cells_total > 0 else "ATTRIBUTION_FAILURE",
        "gate_scope": "source attribution only (each fact cites its own paper, hashes intact); "
                      "NOT a check that claims, pairs or contradictions are correct",
    }


def render_academic_comparison_markdown(comparison: dict, max_cells_per_paper_per_attr: int = 6,
                                        max_pairs_per_verdict: int = 20) -> str:
    lines = ["## Structured Academic Comparison", "", "### Quality Gate"]
    lines += [f"- **{k}**: `{v}`" for k, v in comparison["gate"].items()]
    lines.append("")

    for attr in COMPARISON_ATTRIBUTES:
        lines.append(f"### {attr.replace('_', ' ').title()}")
        for fn in comparison["papers"]:
            cells = comparison["cells"][fn][attr]
            if not cells:
                lines.append(f"- **{fn}**: _Not reported in the retrieved evidence._")
                continue
            for cell in cells[:max_cells_per_paper_per_attr]:
                badge = "OK" if cell.attribution_ok else "ATTRIBUTION-FAIL"
                lines.append(f"- **{fn}** [{badge}] p.{cell.page}: {cell.value}"
                             + (f" — `{cell.source_id}`" if cell.source_id else ""))
                lines += [f"  - ⚠ {note}" for note in cell.notes]
            remaining = len(cells) - max_cells_per_paper_per_attr
            if remaining > 0:
                lines.append(f"  - _… {remaining} more fact(s) omitted for readability_")
        lines.append("")

    shared = comparison.get("shared_topics", [])
    lines.append("### Shared research topics (topical overlap — NOT verified method commonality)")
    if not shared:
        lines.append("- _No shared research topic met the 2+ term threshold across ≥2 papers._")
    for topic in shared:
        lines.append(f"- **{topic.topic}**")
        for fn, fact in topic.support:
            sid = (fact.get("ids") or [""])[0]
            lines.append(f"  - **{fn}** p.{fact.get('page', '?')}: {fact.get('fact', '').strip()}"
                         + (f" — `{sid}`" if sid else ""))
    lines.append("")

    pairs = comparison["pairs"]
    for verdict, label in (
        (ComparisonVerdict.SUPPORTED, "Verified commonalities (NLI SUPPORTED or strong entity overlap)"),
        (ComparisonVerdict.RELATED, "Related concepts (entity overlap — NOT proven equivalence)"),
        (ComparisonVerdict.CONTRADICTED, "Possible contradictions (NLI ≥ 0.90 on overlapping claims — unverified, check manually)"),
    ):
        group = [p for p in pairs if p.verdict == verdict]
        if not group:
            continue
        lines.append(f"### {label}")
        group.sort(key=lambda p: (p.attribute, -(p.meta.get("nli_entail_fwd", 0)
                                                 + p.meta.get("nli_entail_bwd", 0)
                                                 + p.meta.get("nli_contra_max", 0))))
        for pair in group[:max_pairs_per_verdict]:
            meta = pair.meta
            scores = f"jaccard={meta.get('jaccard', 0):.2f}, shared={meta.get('shared_entities', [])}"
            if "nli_contra_max" in meta:
                scores += (f", contra={meta['nli_contra_max']:.2f}"
                           f", entail=[fwd={meta.get('nli_entail_fwd', 0):.2f}, "
                           f"bwd={meta.get('nli_entail_bwd', 0):.2f}]")
            lines.append(f"- {pair.attribute}: {pair.cell_a.paper} ↔ {pair.cell_b.paper} ({scores})")
            for tag, cell in (("A", pair.cell_a), ("B", pair.cell_b)):
                lines.append(f"  - {tag} **{cell.paper}** p.{cell.page}: {cell.value}"
                             + (f" — `{cell.source_id}`" if cell.source_id else ""))
        remaining = len(group) - max_pairs_per_verdict
        if remaining > 0:
            lines.append(f"_… {remaining} more {verdict.value} pair(s) omitted for readability_")
        lines.append("")

    return "\n".join(lines)
