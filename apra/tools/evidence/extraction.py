"""Quote-verified evidence extraction from single passages, with persistent cache reuse.

The LLM proposes facts + verbatim quotes. Python keeps a fact only if its quote
occurs in the passage and every number in the fact is supported (spec 8, 15).
"""
from __future__ import annotations

import json
import re
from typing import List, Optional

from apra import config
from apra.services.llm_service import active_model_signature, invoke_model, parse_json
from apra.storage.evidence_store import get_evidence_store
from apra.utils.text import fact_terms, numbers_ok, quote_in_passage
from apra.verification.attribution_check import infer_evidence_status, numbers_covered

EVIDENCE_PROMPT_VERSION = "evidence-extraction-v4.2-conservative-status"   # keys the LLM extraction cache
# Bump when validate_extracted_facts / refine_fact_category / infer_evidence_status change.
# It keys the dossier cache only, so cached LLM extractions are re-validated, not re-run.
VALIDATION_VERSION = "validation-v2-stageD"

CATEGORIES = [
    "objective", "problem", "methodology", "algorithms", "dataset",
    "metrics", "results", "advantages", "limitations", "future_work",
]
SCOPES = ["this_paper", "related_work", "unclear"]
EVIDENCE_STATUSES = ["proposed", "implemented", "evaluated", "background", "unclear"]

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": CATEGORIES},
                    "fact": {"type": "string"},
                    "quote": {"type": "string"},
                    "scope": {"type": "string", "enum": SCOPES},
                    "evidence_status": {"type": "string", "enum": EVIDENCE_STATUSES},
                },
                "required": ["category", "fact", "quote", "scope", "evidence_status"],
            },
        }
    },
    "required": ["facts"],
}

MAX_CONSECUTIVE_FAILURES = 3


def make_extraction_prompt(filename: str, record: dict, text: Optional[str] = None) -> str:
    return f"""
You extract research evidence from ONE passage of an academic paper.

PAPER: {filename}
PAGE: {record['page']}

PASSAGE:
\"\"\"
{text if text is not None else record['text']}
\"\"\"

Return JSON: {{"facts": [...]}}. For every fact give:
- category: one of {", ".join(CATEGORIES)}
  (objective = explicit aim; problem = motivation/threat/problem; methodology = architecture,
   components, procedures, tools and implementation design; algorithms = named computational
   algorithms/detection logic; dataset = actual dataset, testbed, hosts, traces or traffic source;
   metrics = measured dimensions such as throughput, latency, accuracy or packet loss;
   results = observed values/outcomes only; advantages = demonstrated positive properties of
   the authors' own tool, never attacker capabilities; limitations = constraints, failures,
   trade-offs or weaknesses; future_work = explicitly proposed future research)
- fact: ONE concise sentence using only information stated in the passage
- quote: an EXACT contiguous copy of 8-25 words that directly supports every factual detail
- scope: "this_paper" for the authors' own work, "related_work" for cited external work,
  otherwise "unclear"
- evidence_status: "proposed" for planned/intended/future architecture; "implemented" only
  when the passage explicitly says the feature exists or is built; "evaluated" only for a
  feature/result explicitly tested or measured; "background" for definitions/general context;
  otherwise "unclear"

Strict classification: storing data or describing a persistence tier is methodology, NOT a
 dataset; naming tools studied is dataset/study scope, NOT a result; generic definitions are
 background, NOT the authors' methodology; a security weakness in a protocol is a limitation
 of that protocol, not necessarily of the authors' tool. Do not infer implementation or
 evaluation from a design description. Do not put one claim in multiple categories.
Rules: no outside knowledge; every detail must be supported by quote; all numbers and units
must appear in quote; preserve conditions and comparison baselines; at most 5 facts; if none,
return {{"facts": []}}.
""".strip()


def _split_in_half(text: str) -> List[str]:
    mid = len(text) // 2
    bounds = [m.end() for m in re.finditer(r"(?<=[.!?])\s+", text)]
    cut = min(bounds, key=lambda p: abs(p - mid)) if bounds else text.rfind(" ", 0, mid)
    if cut is None or cut <= 0 or cut >= len(text) - 1:
        return [text]
    return [text[:cut].strip(), text[cut:].strip()]


def _extract_once(filename: str, record: dict, text: str):
    answer, status, _tokens = invoke_model(make_extraction_prompt(filename, record, text),
                                           config.MAP_NUM_PREDICT, EXTRACTION_SCHEMA, "extraction")
    data = parse_json(answer)
    if isinstance(data, dict) and isinstance(data.get("facts"), list):
        return data["facts"], status
    return None, status


def refine_fact_category(category: str, fact: str, quote: str, scope: str) -> str:
    """Conservative deterministic guardrails for common category mistakes."""
    text = f"{fact} {quote}".casefold()
    if scope == "related_work":
        return category
    if category == "results" and re.search(
            r"\b(tools? studied|tools? analyzed|studied tools|three popular tools|included wireshark|specific tools)\b", text):
        return "dataset"
    if category == "dataset" and re.search(
            r"\b(persistence tier|store raw packets|stores? .*alerts|stored .*forensic|data retention)\b", text):
        return "methodology"
    if category == "advantages" and re.search(r"\b(attacker|hackers?|launch(?:ing)? attacks?|further attacks?)\b", text):
        return "problem"
    if category == "methodology" and re.search(
            r"\b(is a process of|is a program or a device|refers to the process|eavesdrops on)\b", text):
        return "problem"
    if category == "limitations" and not re.search(
            r"\b(our|we|this (paper|study|work|system|approach)|the proposed|limitations?|future|"
            r"does not (yet )?support|not evaluated|only tested)\b", text):
        # "Limitations" means limitations of the paper's own work. Weaknesses of protocols or
        # attack steps are the problem being studied; detection steps are method.
        if re.search(r"\b(reveals?|detects?|identif(y|ies)|determines?)\b.*\b(sniffer|promiscuous)\b|"
                     r"\b(sniffer|promiscuous)\b.*\b(reveals?|detected|identified)\b", text):
            return "methodology"
        if re.search(r"\b(vulnerab\w*|attackers?|weak\w*|insecure|security (issue|aspects?)|"
                     r"clear ?text|plain ?text|(fails?|does not|lack of) (to )?(provide |offer )?\w*\s*encrypt\w*|"
                     r"not offer strong security|inadequate security)\b", text):
            return "problem"
    if category in ("results", "metrics", "methodology", "algorithms") and not re.search(r"\d", fact) \
            and re.search(r"\b(the|this) (paper|study|authors?)\b.*\b(discuss\w*|demonstrat\w*|present\w*|"
                          r"focus\w*|provides? an? (in-depth )?discussion|involv\w*|cover\w*|review\w*|describ\w*)\b|"
                          r"\b(were|was|are|is) (demonstrated|presented|discussed|described) in the (paper|study)\b",
                          text):
        # "Results obtained from these tools were demonstrated in the paper" says what the
        # paper covers, not what it found.
        return "objective"
    return category


def validate_extracted_facts(raw, record: dict) -> dict:
    kept, rejected = [], 0
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            rejected += 1
            continue
        category = str(item.get("category", "")).strip().lower()
        fact = str(item.get("fact", "")).strip()
        quote = str(item.get("quote", "")).strip()
        scope = str(item.get("scope", "unclear")).strip().lower()
        model_status = str(item.get("evidence_status", "unclear")).strip().lower()
        if model_status not in EVIDENCE_STATUSES:
            model_status = "unclear"

        category = refine_fact_category(category, fact, quote, scope)
        numeric_ok, _missing = numbers_covered(quote, fact, category=category)
        valid = (category in CATEGORIES and scope in SCOPES and len(fact_terms(fact)) >= 4
                 and quote_in_passage(quote, record["text"]) and numbers_ok(fact, quote) and numeric_ok)
        if valid:
            status, reason = infer_evidence_status(model_status, fact, quote, scope, category)
            kept.append({
                "category": category, "fact": fact, "quote": quote, "scope": scope,
                "evidence_status": status,
                "verification": f"exact_quote+numeric_support; status_reason={reason}",
            })
        else:
            rejected += 1
    return {"facts": kept, "rejected": rejected}


def extract_facts(filename: str, record: dict) -> dict:
    """One passage -> validated facts. Retries once on two halves if output was unusable."""
    raw, status = _extract_once(filename, record, record["text"])
    if raw is None:
        halves = _split_in_half(record["text"])
        if len(halves) < 2:
            raise RuntimeError(f"Extraction failed for {record['source_id']} (status={status})")
        raw = []
        for half in halves:
            part, status = _extract_once(filename, record, half)
            if part is None:
                raise RuntimeError(f"Extraction failed for {record['source_id']} (status={status})")
            raw.extend(part)
    return validate_extracted_facts(raw, record)


def map_chunks_to_evidence(filename: str, records: List[dict]):
    """Extract (or reuse cached) facts for every record. Returns ([(record, facts)], stats)."""
    if not records:
        raise RuntimeError(f"No indexed chunks were available for {filename}.")
    store = get_evidence_store()
    signature = active_model_signature("extraction")
    results = []
    stats = {"attempted": len(records), "ok": 0, "with_facts": 0, "failed": 0,
             "rejected": 0, "cache_hits": 0, "new": 0}
    consecutive_failed = 0
    print(f"  Extracting/reusing evidence from {len(records)} passage(s)...")

    for index, record in enumerate(records, start=1):
        source_id = record["source_id"]
        payload = None
        cached = store.get_extraction(source_id, signature, EVIDENCE_PROMPT_VERSION)
        if cached is not None:
            try:
                cached_payload = json.loads(cached)
                payload = validate_extracted_facts(cached_payload.get("facts", []), record)
                payload["rejected"] += int(cached_payload.get("rejected", 0))
                stats["cache_hits"] += 1
            except Exception:
                payload = None

        if payload is None:
            try:
                payload = extract_facts(filename, record)
                stats["new"] += 1
                store.save_extraction(source_id=source_id, model_name=signature,
                                      prompt_version=EVIDENCE_PROMPT_VERSION,
                                      extraction_text=json.dumps(payload), status="completed")
                consecutive_failed = 0
            except RuntimeError as error:
                stats["failed"] += 1
                consecutive_failed += 1
                print(f"  Warning: {error}")
                if consecutive_failed >= MAX_CONSECUTIVE_FAILURES:
                    raise RuntimeError(f"{MAX_CONSECUTIVE_FAILURES} extractions in a row failed - check Ollama.") from error
                continue

        stats["ok"] += 1
        stats["rejected"] += int(payload.get("rejected", 0))
        if payload.get("facts"):
            stats["with_facts"] += 1
        results.append((record, payload.get("facts", [])))

        if index == 1 or index % 10 == 0 or index == len(records):
            print(f"  Evidence progress: {index}/{len(records)} | cache hits: {stats['cache_hits']} "
                  f"| new: {stats['new']} | failed: {stats['failed']}")

    n_facts = sum(len(f) for _, f in results)
    print(f"  Kept {n_facts} verified facts; rejected {stats['rejected']} (quote or number mismatch).")
    return results, stats
