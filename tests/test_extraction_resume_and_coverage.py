"""Extraction robustness (truncation, failures, interruption/resume) and coverage reporting."""
import json

import pytest

from apra.reports.coverage import build_paper_coverage, cited_ids_by_paper, render_coverage_markdown
from apra.tools.evidence import extraction

SENTENCE = ("We evaluated the detector on a campus network and measured a detection accuracy of "
            "97.5 percent across 1200 captured flows")


def _records(n):
    from apra.tools.evidence.provenance import assign_source_ids
    chunks = [(f"{SENTENCE} in run number {i}. Additional context sentence for passage {i}.",
               {"page": i + 1, "chunk": 0}) for i in range(n)]
    records, _ = assign_source_ids("paper.pdf", chunks)
    return records


def _good_answer():
    return json.dumps({"facts": [{
        "category": "results",
        "fact": "The detector reached 97.5 percent detection accuracy across 1200 captured flows.",
        "quote": "measured a detection accuracy of 97.5 percent across 1200 captured flows",
        "scope": "this_paper", "evidence_status": "evaluated"}]})


class FakeModel:
    def __init__(self, script=None, interrupt_after=None):
        self.calls = 0
        self.script = list(script or [])
        self.interrupt_after = interrupt_after

    def __call__(self, prompt, num_predict, schema=None, role="analysis", ctx_override=None):
        self.calls += 1
        if self.interrupt_after is not None and self.calls > self.interrupt_after:
            raise KeyboardInterrupt
        if self.script:
            return self.script.pop(0)
        return _good_answer(), "stop", "40"


def test_truncated_output_is_split_and_retried(tmp_apra, monkeypatch):
    fake = FakeModel(script=[(None, "length", "1000")])
    monkeypatch.setattr(extraction, "invoke_model", fake)
    result = extraction.extract_facts("paper.pdf", _records(1)[0])
    assert fake.calls == 3                        # whole passage, then two halves
    assert result["facts"]


def test_three_consecutive_failures_abort(tmp_apra, monkeypatch):
    monkeypatch.setattr(extraction, "invoke_model", FakeModel(script=[(None, "length", "0")] * 20))
    monkeypatch.setattr(extraction, "_split_in_half", lambda text: [text])
    with pytest.raises(RuntimeError, match="3 extractions in a row failed"):
        extraction.map_chunks_to_evidence("paper.pdf", _records(5))


def test_interrupted_deep_run_resumes_without_redoing_work(tmp_apra, monkeypatch):
    records = _records(5)
    first = FakeModel(interrupt_after=2)
    monkeypatch.setattr(extraction, "invoke_model", first)
    with pytest.raises(KeyboardInterrupt):
        extraction.map_chunks_to_evidence("paper.pdf", records)
    assert first.calls == 3                       # 2 saved, 3rd interrupted

    second = FakeModel()
    monkeypatch.setattr(extraction, "invoke_model", second)
    results, stats = extraction.map_chunks_to_evidence("paper.pdf", records)
    assert stats["cache_hits"] == 2 and stats["new"] == 3 and second.calls == 3
    assert len(results) == 5 and stats["failed"] == 0


def test_cache_is_not_reused_when_reasoning_mode_changes(tmp_apra, monkeypatch):
    from apra.config import settings
    records = _records(1)
    monkeypatch.setattr(extraction, "invoke_model", FakeModel())
    extraction.map_chunks_to_evidence("paper.pdf", records)
    monkeypatch.setattr(settings, "reasoning_enabled", not settings.reasoning_enabled)
    fake = FakeModel()
    monkeypatch.setattr(extraction, "invoke_model", fake)
    _, stats = extraction.map_chunks_to_evidence("paper.pdf", records)
    assert stats["cache_hits"] == 0 and fake.calls == 1


def _dossier():
    return {"results": [{"fact": "x", "evidence": [{"source_id": "S00001"}, {"source_id": "S00002"}]}],
            "methodology": [{"fact": "y", "evidence": [{"source_id": "S00002"}]}]}


def test_coverage_measures_are_separate(monkeypatch):
    from apra.config import settings
    monkeypatch.setattr(settings, "quality_mode", "DEEP")
    stats = {"ok": 9, "failed": 1, "with_facts": 4}
    cov = build_paper_coverage("p.pdf", indexed=10, selected=10, stats=stats, dossier=_dossier(),
                               cited_ids={"S00001"}, manifest={"page_count": 5, "low_text_pages": [4]})
    assert (cov.indexed_chunks, cov.selected_chunks, cov.processed_chunks, cov.failed_chunks,
            cov.chunks_with_evidence, cov.facts_retained, cov.chunks_retained_in_dossier,
            cov.sources_cited_in_report) == (10, 10, 9, 1, 4, 2, 2, 1)
    labels = " ".join(cov.labels())
    assert "INCOMPLETE" in labels and "LOW-TEXT" in labels and "EXPLORATORY" not in labels


def test_fast_mode_is_always_labelled_exploratory(monkeypatch):
    from apra.config import settings
    monkeypatch.setattr(settings, "quality_mode", "FAST")
    cov = build_paper_coverage("p.pdf", 5, 5, {"ok": 5}, {})
    assert any("EXPLORATORY" in label for label in cov.labels())
    table = render_coverage_markdown([cov])
    assert "| p.pdf | FAST | 5 | 5 (100%) | 5 (100%) |" in table and "EXPLORATORY" in table


def test_cited_ids_counts_only_ids_printed_in_the_report():
    smap = {"S00001": {"filename": "a.pdf", "canonical_id": "SRC-DOCAAAA-P0001-C0000-SPAN01"},
            "S00002": {"filename": "b.pdf", "canonical_id": "SRC-DOCBBBB-P0002-C0000-SPAN01"},
            "S00003": {"filename": "b.pdf", "canonical_id": "SRC-DOCBBBB-P0003-C0000-SPAN01"}}
    text = "fact `S00001` ... appendix (SRC-DOCBBBB-P0002-C0000-SPAN01) ... unknown S00999"
    assert cited_ids_by_paper(text, smap) == {"a.pdf": {"S00001"}, "b.pdf": {"S00002"}}
