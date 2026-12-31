"""Stage D: Citation and Evidence Agent, evidence gate, and extraction quality guardrails."""
import pytest

from apra.agents.citation_agent import CitationAgent
from apra.reports.comparison_report import build_evidence_appendix
from apra.reports.evidence_audit import check_rendered_citations
from apra.schemas import AgentName, Claim, SupportStatus, TaskContract, TaskStatus, derive_status
from apra.schemas.claims import EvidenceGate
from apra.schemas.common import VerificationMethod
from apra.tools.evidence.extraction import refine_fact_category
from apra.tools.evidence.provenance import assign_source_ids, document_id_for
from apra.verification.attribution_check import infer_evidence_status
from apra.verification.decompose import decompose_claims
from apra.verification.metric_conflicts import find_metric_conflicts
from apra.verification.nli import NLIVerifier

A_P6 = ("Anomaly Detection Rate: the dual-mode detection engine was able to identify the anomalies "
        "with the accuracy of 94.1%, while producing a false-positive rate of 3.8%.")
A_P7 = "Overall the solution reaches an anomaly detection recall rate of 94.1% on the testbed network."
B_P2 = "These visualizations will be updated at regular intervals of as little as 500 milliseconds."


class FakeNLI(NLIVerifier):
    """Entailment = 1 when every content word of the hypothesis is in the premise."""
    def __init__(self, contradict=(), available=True):
        super().__init__()
        self.contradict, self.available = set(contradict), available

    def _load(self):
        return self.available

    def _score(self, premise, hypothesis):
        from apra.utils.text import norm_terms
        if hypothesis in self.contradict:
            return {"entailment": 0.0, "contradiction": 0.99, "neutral": 0.01}
        ok = norm_terms(hypothesis) <= norm_terms(premise)
        return {"entailment": 1.0 if ok else 0.1, "contradiction": 0.0, "neutral": 0.0 if ok else 0.9}


@pytest.fixture
def papers(tmp_apra):
    recs_a, _ = assign_source_ids("a.pdf", [(A_P6, {"page": 6, "chunk": 0}), (A_P7, {"page": 7, "chunk": 0})])
    recs_b, _ = assign_source_ids("b.pdf", [(B_P2, {"page": 2, "chunk": 0})])
    return {"a6": recs_a[0]["source_id"], "a7": recs_a[1]["source_id"], "b2": recs_b[0]["source_id"],
            "A": document_id_for("a.pdf"), "B": document_id_for("b.pdf")}


def _claim(p, text, ids, paper="A", **kw):
    return Claim(text=text, source_ids=[p[i] for i in ids], paper_ids=[p[paper]], **kw)


# ------------------------------------------------------------------ per-claim verdicts
def test_supported_claim_and_cache(papers):
    agent = CitationAgent(nli=FakeNLI())
    claim = _claim(papers, "The detection engine was able to identify the anomalies with the accuracy of 94.1%.", ["a6"],
                   claimed_page=6)
    res = agent.verify(claim)
    assert res.status == SupportStatus.SUPPORTED and res.method == VerificationMethod.NLI_MODEL
    assert res.counts_as_verified and not res.requires_manual_review
    assert agent.verify(claim) == res and agent.cache_hits == 1


@pytest.mark.parametrize("kw, expected_reason", [
    (dict(ids=["b2"]), "paper_identity"),                                       # cites the other paper
    (dict(ids=["a6"], text="The engine identified anomalies with accuracy of 97.4%."), "numbers_in_span"),
    (dict(ids=["a6"], claimed_page=7), "page_reference"),
    (dict(ids=["a6"], quote="the engine detected every single attack flawlessly"), "quote_in_span"),
])
def test_deterministic_failures_are_critical(papers, kw, expected_reason):
    text = kw.pop("text", "The detection engine was able to identify the anomalies with the accuracy of 94.1%.")
    res = CitationAgent(nli=FakeNLI()).verify(_claim(papers, text, kw.pop("ids"), **kw))
    assert res.method == VerificationMethod.DETERMINISTIC and res.critical_failures
    assert expected_reason in res.critical_failures[0] and not res.counts_as_verified


def test_unknown_source_is_not_verifiable(papers):
    res = CitationAgent(nli=FakeNLI()).verify(Claim(text="Some claim about sniffers.", source_ids=["S99999"]))
    assert res.status == SupportStatus.NOT_VERIFIABLE and res.critical_failures


def test_contradicted_and_partial(papers):
    alerts = "The live stream of alerts is updated at regular intervals of as little as 500 milliseconds."
    res = CitationAgent(nli=FakeNLI(contradict={alerts})).verify(_claim(papers, alerts, ["b2"], paper="B"))
    assert res.status == SupportStatus.CONTRADICTED and res.critical_failures and res.requires_manual_review
    partial = _claim(papers, "Grafana visualizations are updated at regular intervals.", ["b2"], paper="B")
    res = CitationAgent(nli=FakeNLI()).verify(partial)
    assert res.status == SupportStatus.PARTIALLY_SUPPORTED and not res.critical_failures


def test_without_nli_nothing_is_supported_or_cached(papers):
    agent = CitationAgent(nli=FakeNLI(available=False))
    claim = _claim(papers, "The detection engine was able to identify the anomalies with the accuracy of 94.1%.", ["a6"])
    res = agent.verify(claim)
    assert res.status == SupportStatus.NOT_VERIFIABLE and not res.critical_failures
    audit = agent.audit([claim])
    assert not audit.audit_completed and audit.gate == EvidenceGate.REVIEW_REQUIRED
    agent.verify(claim)
    assert agent.cache_hits == 0


# ------------------------------------------------------------------ report gate
def test_gate_depends_on_what_is_presented(papers):
    agent = CitationAgent(nli=FakeNLI())
    good = _claim(papers, "The detection engine was able to identify the anomalies with the accuracy of 94.1%.", ["a6"])
    partial = _claim(papers, "Grafana visualizations are updated at regular intervals.", ["b2"], paper="B")
    wrong = _claim(papers, "The engine identified anomalies with accuracy of 99.0%.", ["a6"])
    claims = [good, partial, wrong]

    shown_good = agent.audit(claims, rendered_claim_ids={good.claim_id})
    assert shown_good.gate == EvidenceGate.VERIFIED_DRAFT and len(shown_good.withheld_claims) == 2
    assert agent.audit(claims, rendered_claim_ids={good.claim_id, partial.claim_id}).gate \
        == EvidenceGate.REVIEW_REQUIRED
    rejected = agent.audit(claims, rendered_claim_ids={good.claim_id, wrong.claim_id})
    assert rejected.gate == EvidenceGate.REJECTED and rejected.critical_failures
    # A high pass rate must not hide a rendering error found in the final text (spec 15.3).
    assert agent.audit(claims, rendered_claim_ids={good.claim_id}, text_failures=["bad line"]).gate \
        == EvidenceGate.REJECTED


def test_run_returns_task_result_judged_by_checks(papers):
    agent = CitationAgent(nli=FakeNLI())
    claim = _claim(papers, "The engine identified anomalies with accuracy of 99.0%.", ["a6"])
    contract = TaskContract(request_id="REQ-1", agent_name=AgentName.CITATION, subroutine_name="citation_audit",
                            task_type="audit", completion_checks=["audit_completed", "no_critical_failures"],
                            required_artifact_types=["citation_audit"])
    audit, result = agent.run(contract, [claim])
    assert audit.gate == EvidenceGate.REJECTED
    assert result.status == TaskStatus.PARTIAL and derive_status(contract, result) == TaskStatus.PARTIAL
    assert result.artifacts[0].artifact_type == "citation_audit"


# ------------------------------------------------------------------ finished-text checks
def test_decompose_and_recheck_rendered_text(papers):
    md = "\n".join([
        "### Results",
        f"- **a.pdf** [OK] p.6: The engine identified anomalies with accuracy of 94.1%. — `{papers['a6']}`",
        f"- **b.pdf** [OK] p.6: The engine identified anomalies with accuracy of 94.1%. — `{papers['a6']}`",
        "- The tool is fast [a.pdf, Page 6]",
        "### Coverage",
        "- a.pdf: total 2 | selected 2",
    ])
    claims = decompose_claims(md)
    assert len(claims) == 3 and claims[0].claimed_page == 6 and claims[0].category == "Results"
    assert claims[2].source_ids == []                       # human citation without an id
    failures = check_rendered_citations(md)
    assert any("paper_identity" in f for f in failures)     # b.pdf line cites a.pdf's passage
    assert any("sources_resolve" in f for f in failures)    # no id at all


# ------------------------------------------------------------------ source inconsistencies
def test_metric_conflict_inside_one_paper():
    conflicts = find_metric_conflicts([
        ("The engine identified anomalies with an accuracy of 94.1%.", 6, ["S1"]),
        ("Anomaly detection recall rate reaches 94.1%.", 7, ["S2"]),
        ("Protocol identification accuracy reached 97.4%.", 1, ["S3"]),
        ("Protocol identification accuracy rate is 97.4%.", 7, ["S4"]),
        ("False-positive rate of 3.8% and accuracy of 98.2%.", 6, ["S5"]),
    ])
    assert len(conflicts) == 1 and conflicts[0].value == "94.1"
    assert conflicts[0].labels == ["accuracy", "recall"]
    assert '"' not in conflicts[0].describe("a.pdf")        # must not look like a quotation


# ------------------------------------------------------------------ extraction guardrails
@pytest.mark.parametrize("fact, category, expected", [
    ("The FTP protocol fails to provide encryption.", "limitations", "problem"),
    ("The default version of HTTP has vulnerabilities that allow attackers to read credentials.", "limitations", "problem"),
    ("Other machines send ARP probes, which reveals the node running the sniffer.", "limitations", "methodology"),
    ("Our system was only tested on a simulated campus network.", "limitations", "limitations"),
    ("Results obtained from these tools were demonstrated in the paper.", "results", "objective"),
    ("The study provides an in-depth discussion on the functioning of each tool.", "methodology", "objective"),
    ("Accuracy reached 97.4% in the paper's evaluation.", "results", "results"),
])
def test_category_guardrails(fact, category, expected):
    assert refine_fact_category(category, fact, "", "this_paper") == expected


def test_measured_results_count_as_evaluated():
    assert infer_evidence_status("unclear", "Accuracy was 94.1%.", "with the accuracy of 94.1%",
                                 "this_paper", "results")[0] == "evaluated"
    assert infer_evidence_status("unclear", "Loss should stay below 1%.", "loss should stay below 1%",
                                 "this_paper", "results")[0] != "evaluated"
    assert infer_evidence_status("unclear", "The tool was evaluated on a campus network.", "",
                                 "this_paper", "dataset")[0] == "evaluated"
    assert infer_evidence_status("unclear", "Uses 94 rules.", "uses 94 rules", "this_paper", "methodology")[0] \
        == "unclear"


def test_appendix_samples_every_page():
    facts = [{"evidence_status": "unclear",
              "evidence": [{"source_id": f"S{p:05d}{c}", "page": p, "chunk": c, "quote": f"quote {p}-{c}"}
                           for c in range(5)]} for p in (1, 2, 3)]
    rows = build_evidence_appendix({"a.pdf": {"methodology": facts}}, {})["a.pdf"]
    pages = [int(r.split("Page ")[1].split("]")[0]) for r in rows]
    assert set(pages) == {1, 2, 3} and pages == sorted(pages)
