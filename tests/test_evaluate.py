"""I3 scorer (scripts/evaluate.py): retrieval rank, citation paper/page, fact, refusal - offline."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("evaluate", ROOT / "scripts" / "evaluate.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)
Q = {"id": "rag-5", "question": "How large is the index?", "papers": ["rag.pdf"], "pages": {"rag.pdf": [4]},
     "evidence": {"rag.pdf": "21m"}, "expected": "21M 100-word chunks"}


def test_answerable_question_scored():
    passages = [{"filename": "other.pdf", "page_number": 4}, {"filename": "rag.pdf", "page_number": 5,
                                                              "text": "a total of **21M** documents"}]
    data = {"paragraphs": ["The index has 21M chunks [P1]. It is Wikipedia [P2].", ""], "answered": True,
            "passages": [{"n": 1, "filename": "rag.pdf", "page": 4}, {"n": 2, "filename": "x.pdf", "page": 9}],
            "kept": 3, "removed": [["s", "unsupported"]]}
    r = ev.score_one(Q, passages, data, entail=lambda p, h: 0.9 if "21M" in p else 0.1)
    assert r["retrieval_hit"] and r["rr"] == 0.5 and r["paper_hit"]          # page 5 is within one page of 4
    assert r["citation_paper_ok"] == 0.5 and r["cites_expected_page"] is True and r["supported_rate"] == 0.75
    assert r["fact_found"] and r["unresolved_citations"] == 0 and r["evidence_given"]


def test_unanswerable_refused_and_scorecard():
    none = {"id": "none-1", "question": "GPU price?", "papers": [], "pages": {}, "evidence": {}, "expected": "-"}
    r = ev.score_one(none, [], {"paragraphs": [], "answered": False}, None)
    assert r["refused_correctly"]
    bad = ev.score_one(none, [], {"paragraphs": ["It cost $5 [P1]."], "answered": True, "passages": []}, None)
    assert not bad["refused_correctly"] and bad["unresolved_citations"] == 1
    card = ev.scorecard([r, bad, ev.score_one(Q, [], {"paragraphs": []}, None)])
    assert "| Unanswerable questions refused | 50% |" in card and "Citations that resolve to a passage | 0%" in card


def test_benchmark_file_is_consistent():
    qs = json.loads((ROOT / "eval" / "benchmark.json").read_text(encoding="utf-8"))
    assert len({q["id"] for q in qs}) == len(qs) >= 30
    for q in qs:
        assert set(q["pages"]) == set(q["papers"]) == set(q["evidence"]) and all(q["pages"].values()), q["id"]


def test_fact_by_words_and_refusal_wording():
    assert ev.terms_covered("RAG is evaluated on FEVER [P1].", "FEVER") == 1.0
    for said in ("The provided passages do not contain specific findings on this.",
                 "No other passage provides information about the cost.",
                 "The survey does not explicitly recommend a specific language."):
        assert ev.refused([said], True), said
    assert not ev.refused(["The authors trained on eight V100 GPUs [P1]."], True)
