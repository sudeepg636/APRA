"""Deterministic provenance and evidence-status checks (no LLM)."""
from __future__ import annotations

import hashlib
import re
from typing import List, Tuple
import unicodedata


def assert_source_attribution(fact: dict, expected_filename: str, source_map: dict) -> Tuple[bool, List[str]]:
    """Every source id of `fact` must resolve, belong to `expected_filename`, and match its hash."""
    issues: List[str] = []
    ids = fact.get("ids", []) or []
    if not ids:
        return False, ["fact has no source_ids"]
    for sid in ids:
        record = source_map.get(sid)
        if record is None:
            issues.append(f"unresolved source_id: {sid}")
            continue
        if record.get("filename") != expected_filename:
            issues.append(f"source {sid} belongs to {record.get('filename')}, not {expected_filename}")
        text = record.get("text", "")
        stored_hash = record.get("content_hash")
        if stored_hash and text and stored_hash != hashlib.sha256(text.encode("utf-8")).hexdigest():
            issues.append(f"source {sid} content_hash mismatch")
    return (len(issues) == 0, issues)


def numbers_covered(quote: str, fact: str, category: str = "", threshold: float = 0.5) -> Tuple[bool, List[str]]:
    """For results/metrics facts: the fact must carry most numbers from its quote."""
    if category not in ("results", "metrics"):
        return True, []
    quote_nums = set(re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", quote)))
    fact_nums = set(re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", fact)))
    if not quote_nums:
        return True, []
    if len(quote_nums) >= 2 and not fact_nums:
        return False, sorted(quote_nums)
    missing = sorted(quote_nums - fact_nums)
    covered = len(quote_nums & fact_nums) / len(quote_nums)
    return (covered >= threshold), missing


_MEASURED_VALUE = re.compile(
    r"\d+(?:\.\d+)?\s*(%|percent\b|[kmg]bps\b|[kmg]b/s\b|ms\b|milliseconds?\b|seconds?\b|"
    r"packets?\s*(per|/)\s*s(ec(ond)?)?\b|pps\b)", re.I)


def infer_evidence_status(model_status: str, fact: str, quote: str, scope: str,
                          category: str = "") -> Tuple[str, str]:
    """Deterministic evidence status (the model's own label is only recorded, never trusted)."""
    if scope == "related_work":
        return "background", "scope=related_work"
    text = f"{fact} {quote}".casefold()
    if re.search(r"\b(we|the authors?)\s+(evaluated|tested|measured|benchmarked|experimented)\b", text) \
            or re.search(r"\b(results?|experiments?|evaluation)\s+(show|indicate|demonstrate|reveal|confirm)\b", text) \
            or re.search(r"\b(was|were)\s+(evaluated|tested|benchmarked|measured)\b|\bevaluators?\b|"
                         r"\bduring (the )?(experiments?|evaluation|tests?)\b", text):
        return "evaluated", "explicit evaluation signal"
    if category in ("results", "metrics") and _MEASURED_VALUE.search(quote) \
            and not re.search(r"\b(should|will|must|target|aims? to|expected to)\b", text):
        return "evaluated", "measured value reported in results/metrics"
    if re.search(r"\b(we|the authors?)\s+(propose|intend|plan|aim)\b|"
                 r"\b(will be|should be|is designed to|is intended to|future work)\b", text):
        return "proposed", "explicit proposal signal"
    if re.search(r"\b(is a (process|program|device|technique)|refers to|generally|typically)\b", text):
        return "background", "definition/background signal"
    if scope == "this_paper" and re.search(
            r"\b(implements?|builds?|develops?|constructs?|deploys?|integrates?)\b|"
            r"\b(is|was|were|are) implemented\b|\bimplemented (in|using|with|on)\b|\bwritten in\b", text):
        return "implemented", "explicit implementation signal"
    return "unclear", f"no explicit signal (model said: {model_status})"
