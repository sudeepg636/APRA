import hashlib

import pytest

from apra.reports.citations import format_citations
from apra.reports.comparison_builder import build_academic_comparison
from apra.tools.evidence.dossier import build_dossier, facts_for
from apra.tools.evidence.extraction import refine_fact_category, validate_extracted_facts
from apra.verification.attribution_check import (assert_source_attribution, infer_evidence_status,
                                                 numbers_covered)
from apra.verification.nli import ComparisonVerdict, NLIVerifier

PASSAGE = ("We evaluated the proposed sniffer on a campus network and measured a detection "
           "accuracy of 97.5 percent across 1200 captured flows during the test week.")
RECORD = {"source_id": "S00001", "page": 4, "chunk": 2, "text": PASSAGE}


def _fact(**kw):
    base = {"category": "results", "fact": "The sniffer reached 97.5 percent detection accuracy on 1200 flows.",
            "quote": "measured a detection accuracy of 97.5 percent across 1200 captured flows",
            "scope": "this_paper", "evidence_status": "evaluated"}
    base.update(kw)
    return base


def test_valid_fact_is_kept_with_deterministic_status():
    out = validate_extracted_facts([_fact()], RECORD)
    assert out["rejected"] == 0 and len(out["facts"]) == 1
    # A results fact quoting a measured value (97.5 percent) is an evaluated result (Stage D rule).
    assert out["facts"][0]["evidence_status"] == "evaluated"
    assert "measured value" in out["facts"][0]["verification"]
    # The model's own label is never trusted: a methodology fact with no signal stays unclear.
    method = validate_extracted_facts(
        [_fact(category="methodology", fact="The proposed sniffer runs on a campus network and measured flows.",
               quote="the proposed sniffer on a campus network and measured a detection accuracy")], RECORD)
    assert method["facts"][0]["evidence_status"] == "unclear"
    signalled = validate_extracted_facts(
        [_fact(quote="We evaluated the proposed sniffer on a campus network and measured",
               fact="The authors evaluated the proposed sniffer on a campus network.")], RECORD)
    assert signalled["facts"][0]["evidence_status"] == "evaluated"


def test_invented_quote_is_rejected():
    out = validate_extracted_facts([_fact(quote="achieved a perfect detection accuracy on every flow")], RECORD)
    assert out["facts"] == [] and out["rejected"] == 1


def test_invented_number_is_rejected():
    out = validate_extracted_facts([_fact(fact="The sniffer reached 99.9 percent detection accuracy on 1200 flows.")],
                                   RECORD)
    assert out["facts"] == []


def test_model_status_is_not_trusted():
    status, _ = infer_evidence_status("evaluated", "Packet sniffing refers to capturing traffic",
                                      "refers to the process of capturing", "this_paper")
    assert status == "background"


def test_numbers_covered_only_for_results():
    assert numbers_covered("97.5 and 1200", "no numbers", category="methodology")[0]
    assert not numbers_covered("97.5 and 1200", "no numbers", category="results")[0]


def test_category_guardrail_moves_attacker_capability_out_of_advantages():
    assert refine_fact_category("advantages", "Attackers can launch attacks", "", "this_paper") == "problem"


def test_dossier_merges_near_duplicates_and_keeps_all_evidence():
    f = validate_extracted_facts([_fact()], RECORD)["facts"]
    rec2 = {**RECORD, "source_id": "S00002", "page": 5}
    dossier = build_dossier("p.pdf", [(RECORD, f), (rec2, f)])
    results = dossier["results"]
    assert len(results) == 1 and results[0]["ids"] == ["S00001", "S00002"]
    assert facts_for(dossier, ["results"]) == results


def _source(filename, text="t"):
    return {"filename": filename, "page": 1, "text": text,
            "content_hash": hashlib.sha256(text.encode()).hexdigest()}


def test_cross_paper_attribution_is_detected():
    smap = {"S1": _source("a.pdf"), "S2": _source("b.pdf")}
    assert assert_source_attribution({"ids": ["S1"]}, "a.pdf", smap) == (True, [])
    ok, issues = assert_source_attribution({"ids": ["S2"]}, "a.pdf", smap)
    assert not ok and "belongs to b.pdf" in issues[0]
    ok, issues = assert_source_attribution({"ids": ["S9"]}, "a.pdf", smap)
    assert not ok and "unresolved" in issues[0]


def test_tampered_source_text_is_detected():
    smap = {"S1": {**_source("a.pdf", "original"), "text": "tampered"}}
    ok, issues = assert_source_attribution({"ids": ["S1"]}, "a.pdf", smap)
    assert not ok and "hash mismatch" in issues[0]


def test_citations_render_only_known_ids():
    smap = {"S1": {"filename": "a.pdf", "page": 3}}
    assert format_citations(["S1", "S1", "S404"], smap) == "[a.pdf, Page 3]"


def _offline_nli():
    nli = NLIVerifier()
    nli._load_failed = True          # deterministic fallback only, no model download
    return nli


def test_nli_fallback_verdicts():
    nli = _offline_nli()
    v, _ = nli.classify_pair("Wireshark captures TCP traffic", "Wireshark captures TCP traffic",
                             "Wireshark captures TCP traffic too", "Wireshark captures TCP traffic too")
    assert v == ComparisonVerdict.SUPPORTED
    v, _ = nli.classify_pair("cooking pasta recipes", "x", "orbital rocket launches", "y")
    assert v == ComparisonVerdict.NEI


def test_sentence_initial_words_are_not_entities():
    from apra.verification.nli import extract_entities
    ents = extract_entities("Captured files can be edited. Users run Wireshark over the MAC layer.")
    assert "captured" not in ents and "users" not in ents
    assert {"wireshark", "mac"} <= ents


class _AlwaysContradicts(NLIVerifier):
    """Mimics DeBERTa firing 'contradiction' on unrelated sentence pairs."""
    def _load(self):
        return True

    def _score(self, premise, hypothesis):
        return {"contradiction": 1.0, "entailment": 0.0, "neutral": 0.0}


@pytest.mark.parametrize("a, b", [
    # False contradictions from the 2026-12-06 DEEP comparison report.
    ("The system captures network frames regardless of their MAC addresses on the collision domain.",
     "Only the node with the cached MAC address can respond to the broadcast ping request."),
    ("Captured packets are pushed into a common analysis pipeline via a thread-safe packet queue.",
     "Captured files can be programmatically edited via command-line."),
    ("Users can configure Berkeley Packet Filter settings at the kernel level to reduce unnecessary packet transfers.",
     "Users can perform a reverse DNS lookup remotely or locally."),
])
def test_unrelated_claims_are_never_contradictions(a, b):
    verdict, meta = _AlwaysContradicts().classify_pair(a, a, b, b)
    assert verdict != ComparisonVerdict.CONTRADICTED, meta


def test_same_subject_conflict_is_still_a_contradiction():
    a = "The Snort detector reached a detection accuracy of 95 percent on the DARPA dataset."
    b = "The Snort detector reached a detection accuracy of 61 percent on the DARPA dataset."
    verdict, _ = _AlwaysContradicts().classify_pair(a, a, b, b)
    assert verdict == ComparisonVerdict.CONTRADICTED


def test_comparison_gate_fails_on_wrong_paper_citation():
    smap = {"S1": _source("a.pdf"), "S2": _source("b.pdf")}
    fact_a = {"fact": "Uses libpcap capture with BPF filtering on hosts", "quote": "", "ids": ["S1"],
              "scope": "this_paper", "page": 1}
    fact_b_wrong = {**fact_a, "ids": ["S1"]}          # paper b cites paper a's source
    dossiers = {"a.pdf": {"methodology": [fact_a]}, "b.pdf": {"methodology": [fact_b_wrong]}}
    result = build_academic_comparison(dossiers, smap, facts_for, nli=_offline_nli())
    assert result["gate"]["gate"] == "ATTRIBUTION_FAILURE"
    assert result["gate"]["attribution_ok"] == 1
