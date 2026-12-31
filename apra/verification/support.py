"""check_claim_support (spec 5.4): does the cited text say what the claim says?

Runs only after the deterministic checks passed (spec 8.4). Thresholds were chosen on the
295 real facts of 2026-12-06 (entailment is bimodal: 271 facts >= 0.8, few in between):

  entailment >= 0.80 (cited span or its verified quote)      -> SUPPORTED
  contradiction >= 0.90 and >= 50% of claim terms in span     -> CONTRADICTED
  >= 50% of claim terms in the span                           -> PARTIALLY_SUPPORTED
  otherwise                                                   -> UNSUPPORTED

Typical PARTIALLY_SUPPORTED case: the span says "It requires fewer resources" and the claim
names the tool ("Tcpdump requires ...") - the subject is not in the cited text.
If the NLI model cannot load, nothing is marked SUPPORTED: the result is NOT_VERIFIABLE
(semantic check not run) and the claim needs review.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from apra.schemas.claims import Claim
from apra.schemas.common import SupportStatus, VerificationMethod
from apra.schemas.evidence import SourceRecord
from apra.utils.text import norm_terms, quote_in_passage
from apra.verification.nli import NLIVerifier

ENTAIL_MIN = 0.80
CONTRA_MIN = 0.90
COVERAGE_MIN = 0.50
SUPPORT_VERSION = "support-v1(e0.80,c0.90,cov0.50)"


@dataclass
class SupportVerdict:
    status: SupportStatus
    method: VerificationMethod
    score: Optional[float]
    explanation: str
    excerpts: List[str]


def term_coverage(claim_text: str, records: List[SourceRecord]) -> float:
    terms = norm_terms(claim_text)
    if not terms:
        return 0.0
    span_terms = set().union(*(norm_terms(r.text) for r in records)) if records else set()
    return len(terms & span_terms) / len(terms)


def check_claim_support(claim: Claim, records: List[SourceRecord], nli: NLIVerifier) -> SupportVerdict:
    coverage = term_coverage(claim.text, records)
    premises = [r.text for r in records]
    # A quote already proven to be inside a cited span is a tighter premise than the whole chunk.
    if claim.quote and any(quote_in_passage(claim.quote, r.text, min_words=4) for r in records):
        premises.append(claim.quote)
    excerpts = [claim.quote] if claim.quote else [r.text[:300] for r in records[:2]]

    if not nli._load():
        return SupportVerdict(SupportStatus.NOT_VERIFIABLE, VerificationMethod.DETERMINISTIC, None,
                              f"semantic check not run (NLI model unavailable); term coverage {coverage:.2f}",
                              excerpts)

    scores = [nli._score(p, claim.text) for p in premises]
    entail = max(s["entailment"] for s in scores)
    contra = max(s["contradiction"] for s in scores)
    detail = f"entailment {entail:.2f}, contradiction {contra:.2f}, term coverage {coverage:.2f}"

    if entail >= ENTAIL_MIN:
        status = SupportStatus.SUPPORTED
    elif contra >= CONTRA_MIN and coverage >= COVERAGE_MIN:
        status = SupportStatus.CONTRADICTED
    elif coverage >= COVERAGE_MIN:
        status = SupportStatus.PARTIALLY_SUPPORTED
    else:
        status = SupportStatus.UNSUPPORTED
    return SupportVerdict(status, VerificationMethod.NLI_MODEL, round(entail, 3), detail, excerpts)
