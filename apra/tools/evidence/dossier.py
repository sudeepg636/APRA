"""Per-paper evidence dossiers: category -> deduplicated facts with every evidence pointer."""
from __future__ import annotations

import json
import re
from typing import Dict, List, Tuple

from apra import config
from apra.config import settings
from apra.services.llm_service import active_model_signature
from apra.storage.evidence_store import get_evidence_store
from apra.tools.evidence.extraction import CATEGORIES, EVIDENCE_PROMPT_VERSION, VALIDATION_VERSION
from apra.utils.text import fact_terms, numbers_in

MERGE_JACCARD = 0.68


def build_dossier(filename: str, extracted) -> Dict[str, List[dict]]:
    """Deduplicate near-identical claims while retaining every evidence pointer."""
    struct: Dict[str, List[dict]] = {c: [] for c in CATEGORIES}
    for record, facts in extracted:
        for f in facts:
            category = f["category"]
            candidate_terms = fact_terms(f["fact"])
            best, best_score = None, 0.0
            for existing in struct[category]:
                old_terms = fact_terms(existing["fact"])
                if not candidate_terms or not old_terms:
                    continue
                score = len(candidate_terms & old_terms) / max(len(candidate_terms | old_terms), 1)
                nums_new, nums_old = set(numbers_in(f["fact"])), set(numbers_in(existing["fact"]))
                numeric_compatible = not nums_new or not nums_old or nums_new == nums_old
                if score >= MERGE_JACCARD and numeric_compatible and score > best_score:
                    best, best_score = existing, score

            sid = record["source_id"]
            quote = f.get("quote", "")
            ref = {"source_id": sid, "page": int(record["page"]), "chunk": int(record["chunk"]), "quote": quote}
            if best is not None:
                if sid not in best["ids"]:
                    best["ids"].append(sid)
                if quote and quote not in best["supporting_quotes"]:
                    best["supporting_quotes"].append(quote)
                if ref not in best["evidence"]:
                    best["evidence"].append(ref)
                if best.get("scope") != f.get("scope"):
                    best["scope"] = "unclear"
                if best.get("evidence_status") != f.get("evidence_status"):
                    statuses = {best.get("evidence_status"), f.get("evidence_status")}
                    best["evidence_status"] = next(
                        (x for x in ("evaluated", "implemented", "proposed", "background") if x in statuses),
                        "unclear")
                continue
            struct[category].append({
                **f,
                "ids": [sid],
                "supporting_quotes": [quote],
                "evidence": [ref],
                "page": int(record["page"]),
                "chunk": int(record["chunk"]),
                "filename": filename,
            })
    return struct


def get_or_build_dossier(filename: str, records: List[dict], extracted) -> Tuple[Dict[str, List[dict]], bool]:
    """Cached dossier keyed on source ids+hashes, model, prompt version and modes."""
    dossier_sig = f"{active_model_signature('extraction')}|analysis={config.model_for('analysis')}"
    raw_json, hit = get_evidence_store().get_or_build_dossier(
        filename=filename,
        source_records=records,
        model_name=dossier_sig,
        prompt_version=f"{EVIDENCE_PROMPT_VERSION}|{VALIDATION_VERSION}",
        quality_mode=settings.quality_mode,
        reasoning_enabled=settings.reasoning_enabled,
        builder=lambda: json.dumps(build_dossier(filename, extracted), ensure_ascii=False),
    )
    return json.loads(raw_json), hit


def facts_for(struct: Dict[str, List[dict]], cats: List[str], include_related: bool = False):
    out = []
    for c in cats:
        out += [f for f in struct.get(c, []) if include_related or f.get("scope") != "related_work"]
    return out


def rank_facts(facts, category: str):
    """Own work first, evaluated first, numeric results first, then document order."""
    def key(f):
        has_num = bool(re.search(r"\d", f.get("fact", "")))
        return (
            0 if f.get("scope") == "this_paper" else 1,
            0 if f.get("evidence_status") == "evaluated" else 1,
            0 if (category in ("results", "metrics") and has_num) else 1,
            int(f.get("page", 0)),
            int(f.get("chunk", 0)),
        )
    return sorted(facts, key=key)
