"""Glue between report builders and the Citation and Evidence Agent (Stage D).

    shown, ctx = verify_dossiers(dossiers, agent)       # before rendering
    ... render the report from `shown` ...
    audit, section = finalize_audit(agent, ctx, output_text, subject)   # after rendering

Only facts the agent marks SUPPORTED are rendered as facts. The rest are listed in the audit
section as withheld, with the reason. After rendering, every cited line of the finished text is
re-checked deterministically (ids resolve, paper and page match), so a rendering bug cannot
slip a wrong citation past the gate.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from apra.agents.citation_agent import CitationAgent, render_audit_markdown, save_audit
from apra.schemas.claims import CitationAudit, Claim, VerificationResult
from apra.schemas.common import CheckStatus
from apra.utils.text import norm
from apra.verification.claim_checks import run_deterministic_checks
from apra.verification.decompose import claims_from_facts, decompose_claims
from apra.verification.metric_conflicts import find_metric_conflicts


@dataclass
class AuditContext:
    claims: List[Claim] = field(default_factory=list)
    results: List[VerificationResult] = field(default_factory=list)
    inconsistencies: List[str] = field(default_factory=list)


def verify_dossiers(dossiers: Dict[str, dict], agent: CitationAgent) -> Tuple[Dict[str, dict], AuditContext]:
    """Return copies of the dossiers holding only supported facts, plus the audit context."""
    ctx = AuditContext()
    shown: Dict[str, dict] = {}
    for filename, dossier in dossiers.items():
        conflicts = find_metric_conflicts(
            (f["fact"], f.get("page"), f.get("ids", [])) for facts in dossier.values() for f in facts)
        ctx.inconsistencies += [c.describe(filename) for c in conflicts]
        flagged_values = {c.value: c for c in conflicts}

        kept = {}
        for category, facts in dossier.items():
            claims = claims_from_facts(filename, {category: facts})
            results = agent.verify_all(claims)
            ctx.claims += claims
            ctx.results += results
            kept[category] = []
            for fact, claim, res in zip(facts, claims, results):
                if not res.counts_as_verified:
                    continue
                fact = copy.deepcopy(fact)
                fact["claim_id"] = claim.claim_id
                notes = [f"source inconsistency: {flagged_values[v].describe(filename)}"
                         for v in flagged_values if f"{v}%" in fact["fact"].replace(" %", "%")]
                if notes:
                    fact["audit_notes"] = notes
                kept[category].append(fact)
        shown[filename] = kept
    return shown, ctx


@dataclass
class PaperEvidence:
    filename: str
    total_chunks: int
    selected_chunks: int
    stats: dict
    full_dossier: dict
    shown_dossier: dict
    dossier_hit: bool
    with_facts: int


@dataclass
class EvidenceBundle:
    """Everything a report needs: per-paper evidence (verified), the source map and the audit context."""
    papers: Dict[str, PaperEvidence]
    source_map: dict
    agent: CitationAgent
    ctx: AuditContext


def collect_verified_evidence(filenames: List[str], agent: CitationAgent | None = None,
                              log=print) -> EvidenceBundle:
    """Chunks -> cached/new extraction -> dossier -> Citation Agent. Shared by every report type."""
    from apra.config import settings
    from apra.tools.evidence.dossier import get_or_build_dossier
    from apra.tools.evidence.extraction import map_chunks_to_evidence
    from apra.tools.evidence.provenance import assign_source_ids
    from apra.tools.retrieval.corpus import get_chunks_for_current_mode

    agent = agent or CitationAgent()
    papers: Dict[str, PaperEvidence] = {}
    source_map: dict = {}
    full: Dict[str, dict] = {}
    for idx, filename in enumerate(filenames, start=1):
        log(f"\nPaper {idx}/{len(filenames)}: {filename}")
        chosen, total = get_chunks_for_current_mode(filename)
        log(f"[{filename}] Selected {len(chosen)} of {total} chunks ({settings.quality_mode}).")
        records, smap = assign_source_ids(filename, chosen)
        source_map.update(smap)
        extracted, stats = map_chunks_to_evidence(filename, records)
        dossier, hit = get_or_build_dossier(filename, records, extracted)
        full[filename] = dossier
        papers[filename] = PaperEvidence(filename, total, len(chosen), stats, dossier, {}, hit,
                                         sum(1 for _, facts in extracted if facts))
    log("\nCitation agent: checking every fact against its cited passage...")
    shown, ctx = verify_dossiers(full, agent)
    for fn, dossier in shown.items():
        papers[fn].shown_dossier = dossier
    log(f"  {len(ctx.results)} claims checked ({agent.cache_hits} from cache)")
    return EvidenceBundle(papers, source_map, agent, ctx)


def check_rendered_citations(output_text: str) -> List[str]:
    """Deterministic re-check of every cited line in the finished text (no NLI)."""
    failures = []
    for claim in decompose_claims(output_text):
        _, checks = run_deterministic_checks(claim)
        for name in ("sources_resolve", "paper_identity", "page_reference", "quote_in_span"):
            status, reason = checks.get(name, (CheckStatus.NOT_RUN, ""))
            if status == CheckStatus.FAILED:
                failures.append(f"rendered line '{claim.text[:80]}': {name}: {reason}")
    return failures


def finalize_audit(agent: CitationAgent, ctx: AuditContext, output_text: str,
                   subject: str) -> Tuple[CitationAudit, str]:
    text = norm(output_text)
    rendered = {c.claim_id for c in ctx.claims if norm(c.text) and norm(c.text) in text}
    audit = agent.audit(ctx.claims, rendered_claim_ids=rendered, source_inconsistencies=ctx.inconsistencies,
                        subject=subject, results=ctx.results,
                        text_failures=check_rendered_citations(output_text))
    path = save_audit(audit)
    return audit, render_audit_markdown(audit) + f"\n_Full audit: `{path}`_\n"
