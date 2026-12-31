"""Stage C: data contracts (spec 7, 33, 38, 39.4)."""
import pytest
from pydantic import ValidationError

from apra import config
from apra.schemas import (CONTRACTS, AgentName, ArtifactRef, CandidatePaper, CheckStatus, Claim,
                          EvidenceItem, ExtractedFact, FullTextState, ProviderSearchResult,
                          QualityGates, QualityMode, ReportSection, ResearchFinding, ResearchReport,
                          ResearchRequest, ScreeningDecision, SourceRecord, SupportStatus,
                          TaskContract, TaskResult, TaskStatus, TaskType, ValidationCheck,
                          VerificationMethod, VerificationResult, derive_status, should_retry)

CANON = "SRC-DOC8E74-P0001-C0003-SPAN01"


# ------------------------------------------------------------------ request
def test_request_rejects_blank_question_and_unknown_fields():
    with pytest.raises(ValidationError):
        ResearchRequest(user_question="   ", task_type=TaskType.SUMMARY)
    with pytest.raises(ValidationError):
        ResearchRequest(user_question="q", task_type=TaskType.SUMMARY, qualty_mode="FAST")   # typo


def test_request_takes_modes_from_runtime_settings(monkeypatch):
    monkeypatch.setattr(config.settings, "quality_mode", "FAST")
    monkeypatch.setattr(config.settings, "reasoning_enabled", True)
    req = ResearchRequest.from_settings("compare sniffers", TaskType.COMPARISON)
    assert req.quality_mode == QualityMode.FAST and req.reasoning_mode is True
    assert req.request_id.startswith("REQ-")


# ------------------------------------------------------------------ source ids
def test_source_ids_are_format_checked_and_deduplicated():
    claim = Claim(text="Uses libpcap.", source_ids=["[S00012]", "S00012", CANON])
    assert claim.source_ids == ["S00012", CANON]
    for bad in ("S12", "SRC-DOC8E74-P1-C3", "Smith2020", ""):
        with pytest.raises(ValidationError):
            Claim(text="x", source_ids=[bad])


# ------------------------------------------------------------------ claims
def test_claim_flags_are_derived_from_text_not_trusted():
    c = Claim(text="Accuracy reached 97.4% on the testbed.", is_numerical=False)
    assert c.is_numerical and c.claim_type == "numerical"
    c = Claim(text="Tool A is faster than tcpdump.")
    assert c.is_comparative and c.claim_type == "comparative"
    assert Claim(text="Same text.").claim_id == Claim(text="Same text.").claim_id


def test_supported_verdict_needs_checked_sources_and_excerpt():
    with pytest.raises(ValidationError):
        VerificationResult(claim_id="CLM-1", status=SupportStatus.SUPPORTED,
                           method=VerificationMethod.NLI_MODEL)
    ok = VerificationResult(claim_id="CLM-1", status=SupportStatus.SUPPORTED,
                            method=VerificationMethod.DETERMINISTIC,
                            source_ids_checked=["S00001"], evidence_excerpts=["quote"])
    assert ok.counts_as_verified


def test_contradicted_and_partial_always_need_manual_review():
    for status in (SupportStatus.CONTRADICTED, SupportStatus.PARTIALLY_SUPPORTED):
        r = VerificationResult(claim_id="CLM-1", status=status, method=VerificationMethod.NLI_MODEL,
                               source_ids_checked=["S00001"], evidence_excerpts=["q"])
        assert r.requires_manual_review and not r.counts_as_verified


# ------------------------------------------------------------------ evidence
def test_evidence_item_from_source_record():
    rec = SourceRecord(source_id="S00001", canonical_id=CANON, document_id="DOC8E74",
                       filename="a.pdf", page_number=1, chunk_index=3, text="t", content_hash="h")
    item = EvidenceItem.from_source(rec, project_id="p1")
    assert (item.page_number, item.canonical_id, item.project_id) == (1, CANON, "p1")
    with pytest.raises(ValidationError):
        item.text = "changed"          # evidence is immutable


def _fact(**kw):
    base = dict(category="results", fact="Accuracy was 94.1%.", quote="accuracy of 94.1%",
                scope="this_paper", evidence_status="evaluated",
                verification="exact_quote+numeric_support; status_reason=x",
                ids=["S00001"], page=6, chunk=2, filename="a.pdf")
    base.update(kw)
    return base


def test_fact_to_finding():
    finding = ResearchFinding.from_fact(ExtractedFact.model_validate(_fact()))
    assert finding.verification_status == "quote_verified" and finding.reported_or_inferred == "reported"
    assert finding.finding_id == ResearchFinding.from_fact(ExtractedFact.model_validate(_fact())).finding_id
    unchecked = ResearchFinding.from_fact(ExtractedFact.model_validate(_fact(verification="")))
    assert unchecked.verification_status == "unverified"


@pytest.mark.parametrize("bad", [dict(ids=[]), dict(category="opinions"), dict(scope="maybe"),
                                 dict(evidence_status="proven")])
def test_fact_rejects_bad_values(bad):
    with pytest.raises(ValidationError):
        ExtractedFact.model_validate(_fact(**bad))


# ------------------------------------------------------------------ discovery
def test_candidate_paper_doi_and_dedup():
    a = CandidatePaper(provider="arxiv", provider_id="1", title="Packet  Sniffing!", query="q",
                       doi="https://doi.org/10.1109/ABC.2020.1")
    b = CandidatePaper(provider="semantic_scholar", provider_id="x", title="packet sniffing", query="q",
                       doi="10.1109/abc.2020.1")
    assert a.doi == "10.1109/abc.2020.1" and a.dedup_key == b.dedup_key
    c = CandidatePaper(provider="arxiv", provider_id="2", title="Packet Sniffing", query="q", publication_year=2020)
    assert c.dedup_key == "title:packet sniffing|2020"


def test_downloaded_candidate_needs_pdf_url():
    with pytest.raises(ValidationError):
        CandidatePaper(provider="arxiv", provider_id="1", title="t", query="q",
                       full_text_state=FullTextState.DOWNLOADED)


def test_provider_errors_and_screening_reasons_are_recorded():
    with pytest.raises(ValidationError):
        ProviderSearchResult(provider="arxiv", query="q", status="error")
    assert ProviderSearchResult(provider="arxiv", query="q", status="empty").result_count == 0
    with pytest.raises(ValidationError):
        ScreeningDecision(dedup_key="k", include=False, reasons=[" "])


# ------------------------------------------------------------------ report
def test_report_sections_may_only_cite_listed_sources():
    with pytest.raises(ValidationError):
        ResearchReport(request_id="REQ-1", report_type=TaskType.SUMMARY, title="t",
                       source_ids_used=["S00001"],
                       sections=[ReportSection(heading="h", source_ids=["S00002"])])


def test_report_stays_draft_until_mandatory_gates_pass():
    rpt = ResearchReport(request_id="REQ-1", report_type=TaskType.SUMMARY, title="t")
    assert not rpt.mark_release() and rpt.is_draft
    for gate in ("execution_completed", "artifact_complete", "content_quality_passed", "provenance_passed"):
        setattr(rpt.gates, gate, CheckStatus.PASSED)
    assert rpt.mark_release("markdown") and not rpt.is_draft
    assert not rpt.gates.release_ready("docx")          # docx also needs document_structure_passed
    assert rpt.gates.blocking("docx") == ["document_structure_passed=not_run"]
    assert QualityGates().visual_qa_passed == CheckStatus.NOT_RUN   # never "passed" by default


# ------------------------------------------------------------------ tasks
def _contract(**kw):
    base = dict(request_id="REQ-1", agent_name=AgentName.REPORT, subroutine_name="render_markdown",
                task_type="report", completion_checks=["file_exists", "citations_resolve"],
                required_artifact_types=["report_markdown"], quality_thresholds={"attribution_integrity": 1.0})
    base.update(kw)
    return TaskContract(**base)


def _result(contract, status=TaskStatus.COMPLETED, checks=None, metrics=None, artifacts=True, **kw):
    checks = checks if checks is not None else {"file_exists": "passed", "citations_resolve": "passed"}
    return TaskResult(
        task_id=contract.task_id, agent_name=contract.agent_name, subroutine_name=contract.subroutine_name,
        status=status, validation_results=[ValidationCheck(name=n, status=CheckStatus(s)) for n, s in checks.items()],
        metrics=metrics if metrics is not None else {"attribution_integrity": 1.0},
        artifacts=[ArtifactRef(artifact_id="a1", artifact_type="report_markdown", uri="x.md")] if artifacts else [],
        **kw)


def test_result_cannot_claim_completed_with_failed_check():
    c = _contract()
    with pytest.raises(ValidationError):
        _result(c, checks={"file_exists": "failed", "citations_resolve": "passed"})
    with pytest.raises(ValidationError):
        _result(c, status=TaskStatus.FAILED)              # failed needs an error


def test_orchestrator_derives_status_from_checks_not_the_agent():
    c = _contract()
    assert derive_status(c, _result(c)) == TaskStatus.COMPLETED
    assert derive_status(c, _result(c, checks={"file_exists": "passed"})) == TaskStatus.NEEDS_HUMAN_REVIEW
    assert derive_status(c, _result(c, checks={"file_exists": "passed", "citations_resolve": "not_run"})) \
        == TaskStatus.NEEDS_HUMAN_REVIEW
    assert derive_status(c, _result(c, metrics={"attribution_integrity": 0.9})) == TaskStatus.PARTIAL
    assert derive_status(c, _result(c, metrics={})) == TaskStatus.PARTIAL
    assert derive_status(c, _result(c, artifacts=False)) == TaskStatus.PARTIAL
    failed_check = _result(c, status=TaskStatus.PARTIAL,
                           checks={"file_exists": "passed", "citations_resolve": "failed"})
    assert derive_status(c, failed_check) == TaskStatus.PARTIAL
    other = _contract()
    with pytest.raises(ValueError):
        derive_status(other, _result(c))


def test_retry_is_bounded_and_transient_only():
    c = _contract(max_retries=2)
    timeout = _result(c, status=TaskStatus.FAILED, error_code="provider_timeout", checks={})
    assert should_retry(c, timeout)
    assert not should_retry(c, timeout.model_copy(update={"retry_count": 2}))
    bad_input = _result(c, status=TaskStatus.FAILED, error_code="no_extractable_text", checks={})
    assert not should_retry(c, bad_input)


def test_idempotency_key_is_stable_and_mode_sensitive():
    a, b = _contract(input_artifact_ids=["x", "y"]), _contract(input_artifact_ids=["y", "x"])
    assert a.idempotency_key == b.idempotency_key and a.task_id != b.task_id
    assert _contract(reasoning_mode=True).idempotency_key != a.idempotency_key
    assert _contract(quality_mode=QualityMode.FAST).idempotency_key != a.idempotency_key


# ------------------------------------------------------------------ model registry / export
def test_model_registry_roles():
    assert config.model_for("extraction") == config.MODEL_REGISTRY["extraction"]
    assert config.model_for("embedding") == config.EMBEDDING_MODEL
    with pytest.raises(KeyError):
        config.model_for("verify")
    if not config.MODEL_REGISTRY["vision"]:
        with pytest.raises(LookupError):
            config.model_for("vision")


def test_every_contract_exports_json_schema():
    for model in CONTRACTS:
        assert model.model_json_schema()["title"] == model.__name__
