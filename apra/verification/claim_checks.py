"""Deterministic citation checks (spec 5.4 tools, 8.4). No model is involved here.

Each check returns (CheckStatus, reason). A FAILED check from this module is a *critical*
failure: it means a wrong or unverifiable citation, which no amount of semantic similarity
can excuse (spec 15.3: a high pass rate must not hide one bad metric or attribution).
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple
import unicodedata

from apra.schemas.claims import Claim
from apra.schemas.common import CheckStatus
from apra.schemas.evidence import SourceRecord
from apra.tools.evidence.provenance import SourceResolutionError, resolve_source_id
from apra.utils.text import numbers_in, quote_in_passage

CheckOutcome = Tuple[CheckStatus, str]

# A number in a claim counts as supported when the same number appears in a cited span.
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def resolve_sources(claim: Claim) -> Tuple[List[SourceRecord], CheckOutcome]:
    """resolve_source_id + fetch_original_evidence for every cited id."""
    if not claim.source_ids:
        return [], (CheckStatus.FAILED, "claim cites no source")
    records, bad = [], []
    for sid in claim.source_ids:
        try:
            records.append(resolve_source_id(sid))
        except SourceResolutionError as e:
            bad.append(str(e))
    if bad:
        return records, (CheckStatus.FAILED, "; ".join(bad))
    return records, (CheckStatus.PASSED, f"{len(records)} source(s) resolved")


def validate_paper_identity(claim: Claim, records: List[SourceRecord]) -> CheckOutcome:
    """detect_cross_paper_attribution: every source must belong to a paper the claim is about,
    and every paper the claim is about must be cited (spec 8.3)."""
    if not claim.paper_ids:
        return CheckStatus.NOT_RUN, "claim names no paper"
    wanted = set(claim.paper_ids)
    foreign = sorted({f"{r.source_id}->{r.filename}" for r in records if r.document_id not in wanted})
    if foreign:
        return CheckStatus.FAILED, f"cites another paper: {', '.join(foreign)}"
    uncited = wanted - {r.document_id for r in records}
    if uncited:
        return CheckStatus.FAILED, f"no source cited for paper(s) {sorted(uncited)}"
    return CheckStatus.PASSED, "all sources belong to the claimed paper(s)"


def validate_page_reference(claim: Claim, records: List[SourceRecord]) -> CheckOutcome:
    if claim.claimed_page is None:
        return CheckStatus.NOT_RUN, "no page shown"
    pages = sorted({r.page_number for r in records})
    if claim.claimed_page in pages:
        return CheckStatus.PASSED, f"page {claim.claimed_page} matches"
    return CheckStatus.FAILED, f"shown page {claim.claimed_page} but sources are on page(s) {pages}"


def check_quote(claim: Claim, records: List[SourceRecord]) -> CheckOutcome:
    if not claim.quote:
        return CheckStatus.NOT_RUN, "no quote"
    if any(quote_in_passage(claim.quote, r.text, min_words=4) for r in records):
        return CheckStatus.PASSED, "quote found verbatim in a cited span"
    return CheckStatus.FAILED, "quote not found in any cited span"


def detect_unsupported_metrics(claim: Claim, records: List[SourceRecord]) -> CheckOutcome:
    """Every number in the claim must appear in at least one cited span (spec 15.4)."""
    nums = numbers_in(claim.text)
    if not nums:
        return CheckStatus.NOT_RUN, "no numbers"
    span_nums = {n for r in records for n in _NUM_RE.findall(unicodedata.normalize("NFKC", r.text))}
    missing = [n for n in nums if n not in span_nums]
    if missing:
        return CheckStatus.FAILED, f"number(s) not in cited evidence: {', '.join(missing)}"
    return CheckStatus.PASSED, f"all numbers found ({', '.join(nums)})"


def run_deterministic_checks(claim: Claim) -> Tuple[List[SourceRecord], Dict[str, CheckOutcome]]:
    records, resolved = resolve_sources(claim)
    checks: Dict[str, CheckOutcome] = {"sources_resolve": resolved}
    if resolved[0] == CheckStatus.FAILED:
        return records, checks
    checks["paper_identity"] = validate_paper_identity(claim, records)
    checks["page_reference"] = validate_page_reference(claim, records)
    checks["quote_in_span"] = check_quote(claim, records)
    checks["numbers_in_span"] = detect_unsupported_metrics(claim, records)
    return records, checks
