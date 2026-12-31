"""Agent 4 - Citation and Evidence Agent (spec 5.4, 8.4, 15, 38.4).

    agent = CitationAgent()
    audit = agent.audit(claims, rendered_claim_ids={...})

Per claim:
  1. deterministic checks (resolve ids, paper identity, page, quote, numbers) - claim_checks
  2. only if those pass: semantic support (NLI) - support
  3. result stored in the evidence store (record_verification_result) and cached by
     claim text + cited ids + their content hashes + verifier version.

Report gate (spec 15.3), over the claims the report presents as facts:
  REJECTED         any critical failure (bad id, wrong paper/page, unsupported number,
                   quote not in span, contradicted or unsupported claim)
  REVIEW_REQUIRED  any presented claim not fully SUPPORTED, or the audit did not complete
  VERIFIED_DRAFT   everything presented is SUPPORTED; limitations disclosed in the audit
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from apra import config
from apra.schemas.claims import CitationAudit, Claim, EvidenceGate, VerificationResult
from apra.schemas.common import AgentName, CheckStatus, SupportStatus, TaskStatus, VerificationMethod
from apra.schemas.tasks import ArtifactRef, TaskContract, TaskResult, ValidationCheck
from apra.storage.evidence_store import get_evidence_store
from apra.verification.claim_checks import run_deterministic_checks
from apra.verification.decompose import decompose_claims
from apra.verification.nli import NLIVerifier
from apra.verification.support import SUPPORT_VERSION, check_claim_support

VERIFIER_VERSION = f"citation-agent-v1|{SUPPORT_VERSION}"
_CRITICAL_STATUSES = {SupportStatus.CONTRADICTED, SupportStatus.UNSUPPORTED}


class CitationAgent:
    def __init__(self, nli: Optional[NLIVerifier] = None, use_cache: bool = True):
        self.nli = nli or NLIVerifier(device="cpu")
        self.use_cache = use_cache
        self.cache_hits = 0

    # ------------------------------------------------------------------ one claim
    def verify(self, claim: Claim) -> VerificationResult:
        records, checks = run_deterministic_checks(claim)
        key = self._cache_key(claim, records)
        if self.use_cache:
            cached = get_evidence_store().get_verification(key)
            if cached:
                self.cache_hits += 1
                return VerificationResult.model_validate_json(cached)

        failed = [f"{name}: {reason}" for name, (status, reason) in checks.items()
                  if status == CheckStatus.FAILED]
        check_status = {name: status for name, (status, _) in checks.items()}

        if failed:
            # Identity/number/quote failures are decided by code; semantics are not consulted.
            status = (SupportStatus.NOT_VERIFIABLE if check_status.get("sources_resolve") == CheckStatus.FAILED
                      else SupportStatus.UNSUPPORTED)
            result = VerificationResult(
                claim_id=claim.claim_id, status=status, method=VerificationMethod.DETERMINISTIC,
                source_ids_checked=[r.source_id for r in records], explanation="; ".join(failed),
                checks=check_status, critical_failures=failed, requires_manual_review=True,
                verifier_version=VERIFIER_VERSION)
        else:
            verdict = check_claim_support(claim, records, self.nli)
            critical = ([f"{verdict.status.value}: {verdict.explanation}"]
                        if verdict.status in _CRITICAL_STATUSES else [])
            result = VerificationResult(
                claim_id=claim.claim_id, status=verdict.status, method=verdict.method,
                source_ids_checked=[r.source_id for r in records],
                evidence_excerpts=verdict.excerpts,
                explanation=verdict.explanation, score=verdict.score, checks=check_status,
                critical_failures=critical,
                requires_manual_review=verdict.status != SupportStatus.SUPPORTED,
                verifier_version=VERIFIER_VERSION)

        semantic_skipped = (result.status == SupportStatus.NOT_VERIFIABLE and not failed)
        if self.use_cache and not semantic_skipped:     # retry later once the NLI model is available
            get_evidence_store().save_verification(key, claim.claim_id, VERIFIER_VERSION,
                                                   result.status.value, result.model_dump_json())
        return result

    @staticmethod
    def _cache_key(claim: Claim, records) -> str:
        payload = json.dumps({"claim": claim.model_dump(mode="json"),
                              "hashes": sorted(r.content_hash for r in records),
                              "version": VERIFIER_VERSION}, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def verify_all(self, claims: List[Claim],
                   progress: Optional[Callable[[int, int], None]] = None) -> List[VerificationResult]:
        out = []
        for i, claim in enumerate(claims, start=1):
            out.append(self.verify(claim))
            if progress and (i % 25 == 0 or i == len(claims)):
                progress(i, len(claims))
        return out

    # ------------------------------------------------------------------ whole report
    def audit(self, claims: List[Claim], rendered_claim_ids: Optional[Iterable[str]] = None,
              source_inconsistencies: Iterable[str] = (), subject: str = "",
              results: Optional[List[VerificationResult]] = None,
              text_failures: Iterable[str] = ()) -> CitationAudit:
        """Gate a report.

        rendered_claim_ids: claims presented as facts (default: all).
        text_failures: critical failures found by re-checking the finished text.
        """
        results = results if results is not None else self.verify_all(claims)
        by_id = {c.claim_id: c for c in claims}
        rendered = set(rendered_claim_ids) if rendered_claim_ids is not None else set(by_id)

        critical, review, withheld = list(text_failures), [], []
        semantic_ran = True
        for res in results:
            text = by_id[res.claim_id].text if res.claim_id in by_id else res.claim_id
            line = f"[{res.status.value}] {text} — {res.explanation}"
            if res.claim_id in rendered:
                if res.critical_failures:
                    critical.append(line)
                elif res.status != SupportStatus.SUPPORTED:
                    review.append(line)
            elif res.status != SupportStatus.SUPPORTED or res.critical_failures:
                withheld.append(line)
            if res.status == SupportStatus.NOT_VERIFIABLE and res.method == VerificationMethod.DETERMINISTIC \
                    and not res.critical_failures:
                semantic_ran = False

        inconsistencies = list(source_inconsistencies)
        if critical:
            gate, reasons = EvidenceGate.REJECTED, [f"{len(critical)} presented claim(s) failed a critical check"]
        elif review or not semantic_ran:
            gate = EvidenceGate.REVIEW_REQUIRED
            reasons = [f"{len(review)} presented claim(s) are not fully supported"] if review else []
            if not semantic_ran:
                reasons.append("semantic (NLI) check did not run for some claims")
        else:
            gate, reasons = EvidenceGate.VERIFIED_DRAFT, ["every presented claim is supported by its cited text"]
        if inconsistencies:
            reasons.append(f"{len(inconsistencies)} inconsistency(ies) inside the sources, disclosed")

        return CitationAudit(
            subject=subject, verifier_version=VERIFIER_VERSION, audit_completed=semantic_ran,
            claims_total=len(results), claims_rendered=len(rendered & {r.claim_id for r in results}),
            status_counts=dict(Counter(r.status.value for r in results)),
            method_counts=dict(Counter(r.method.value for r in results)),
            critical_failures=critical, review_items=review, source_inconsistencies=inconsistencies,
            withheld_claims=withheld, gate=gate, gate_reasons=reasons, results=results)

    def audit_text(self, markdown: str, subject: str = "", source_inconsistencies: Iterable[str] = ()) -> CitationAudit:
        """Audit finished report text: every cited line is a presented claim."""
        claims = decompose_claims(markdown)
        return self.audit(claims, source_inconsistencies=source_inconsistencies, subject=subject)

    # ------------------------------------------------------------------ orchestrator interface
    def run(self, contract: TaskContract, claims: List[Claim],
            rendered_claim_ids: Optional[Iterable[str]] = None) -> tuple[CitationAudit, TaskResult]:
        audit = self.audit(claims, rendered_claim_ids)
        path = save_audit(audit)
        checks = [
            ValidationCheck(name="audit_completed",
                            status=CheckStatus.PASSED if audit.audit_completed else CheckStatus.NOT_RUN),
            ValidationCheck(name="no_critical_failures",
                            status=CheckStatus.FAILED if audit.critical_failures else CheckStatus.PASSED,
                            details=f"{len(audit.critical_failures)} critical"),
            ValidationCheck(name="evidence_gate", details=audit.gate.value, mandatory=False,
                            status=CheckStatus.PASSED if audit.gate == EvidenceGate.VERIFIED_DRAFT
                            else CheckStatus.FAILED),
        ]
        status = (TaskStatus.PARTIAL if audit.critical_failures
                  else TaskStatus.COMPLETED if audit.audit_completed else TaskStatus.NEEDS_HUMAN_REVIEW)
        result = TaskResult(
            task_id=contract.task_id, agent_name=AgentName.CITATION, subroutine_name=contract.subroutine_name,
            status=status, validation_results=checks,
            artifacts=[ArtifactRef(artifact_id=audit.audit_id, artifact_type="citation_audit", uri=str(path),
                                   size_bytes=path.stat().st_size)],
            metrics={"claims_total": audit.claims_total, "claims_rendered": audit.claims_rendered,
                     **{f"n_{k}": v for k, v in audit.status_counts.items()}, "cache_hits": self.cache_hits},
            quality_mode=contract.quality_mode, reasoning_mode=contract.reasoning_mode,
            versions={"verifier": VERIFIER_VERSION},
            completion_evidence={"audit_path": str(path), "gate": audit.gate.value})
        return audit, result


def save_audit(audit: CitationAudit, directory: Optional[Path] = None) -> Path:
    directory = directory or config.AUDIT_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{audit.audit_id}.json"
    path.write_text(audit.model_dump_json(indent=2), encoding="utf-8")
    return path


def render_audit_markdown(audit: CitationAudit, max_items: int = 15) -> str:
    lines = ["## Citation audit (Citation and Evidence Agent)", "",
             f"- **Evidence gate**: `{audit.gate.value}` — " + "; ".join(audit.gate_reasons),
             f"- **Audit completed**: `{audit.audit_completed}` (whether the checks ran; separate from the gate)",
             f"- **Claims checked**: {audit.claims_total} | presented as facts: {audit.claims_rendered}",
             "- **Outcomes**: " + ", ".join(f"{k}={v}" for k, v in sorted(audit.status_counts.items())),
             "- **Decided by**: " + ", ".join(f"{k}={v}" for k, v in sorted(audit.method_counts.items()))
             + " (nli_model = DeBERTa entailment, deterministic = ids/pages/numbers/quotes checked by code)",
             f"- **Verifier**: `{audit.verifier_version}` | audit id `{audit.audit_id}`", ""]
    for title, items in (("Critical failures in presented claims", audit.critical_failures),
                         ("Presented claims needing review", audit.review_items),
                         ("Inconsistencies inside the source papers", audit.source_inconsistencies),
                         ("Claims withheld from the report (not supported by their cited text)",
                          audit.withheld_claims)):
        if not items:
            continue
        lines.append(f"### {title} ({len(items)})")
        lines += [f"- {item}" for item in items[:max_items]]
        if len(items) > max_items:
            lines.append(f"- _… {len(items) - max_items} more in the audit file_")
        lines.append("")
    return "\n".join(lines)
