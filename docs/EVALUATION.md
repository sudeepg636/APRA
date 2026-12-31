# APRA evaluation (I3)

How well APRA answers questions about indexed papers, measured on a fixed benchmark with the real local
models. Run it again after any change to search, answer drafting or the Citation agent.

```powershell
python scripts/evaluate.py                     # all questions, ~17 min (close the UI first: both load the models)
python scripts/evaluate.py --only rag-3 none-2 # some questions
python scripts/evaluate.py --score data/eval/results/<file>.json   # re-score saved answers, no models needed
```

Results (every answer, its run id and the scores) are saved after each question in `data/eval/results/`, which
is private: answers quote the papers.

## Benchmark

`eval/benchmark.json`: 33 questions on four indexed papers - RAG (Lewis et al., `2005.11401.pdf`), REALM
(`realm.pdf`), DPR (`1000.pdf`) and the RAG survey (`2312.10997.pdf`).

- 28 answerable: 8 RAG, 7 REALM, 5 DPR, 6 survey, 2 needing several papers. Each has the expected paper(s),
  the pages (found by searching the PDF text for an evidence phrase, not guessed), the evidence phrase and the
  expected fact.
- 5 unanswerable (e.g. "Which mobile app ships REALM to end users?"): APRA should say the papers do not cover it.

The search is limited to these four papers, so the user's own report PDF in the library is not cited.

## Metrics

| Metric | How it is measured |
|---|---|
| Right paper / page found | a passage of the first search from the expected paper, page +-1 (recall@k) and its rank (MRR) |
| Passage holding the answer given to the model | the evidence phrase is in one of the passages the answer is drafted from |
| Citations resolve | every `[Pn]` in the answer names a retrieved passage |
| Citations to the right paper / page | share of citations to the expected paper; one citation on the expected page +-1 |
| Sentences kept by the Citation agent | kept / (kept + removed as unsupported) |
| Expected fact in the answer | NLI entailment >= 0.5 by one paragraph, or 60% of the fact's content words in the answer (NLI scores short facts like "FEVER" near 0) |
| Unanswerable questions refused | no answer, or the first paragraph says the papers do not have it |

## Results (2026-12-09, qwen3.5:4b, all-minilm, nli-deberta-v3-base)

| Metric | Run 1 | Run 2 (answer first + near-miss rescue) | Run 3 (+ X5 reranker) | Spec target |
|---|---|---|---|---|
| Right paper found | 100% | 100% | 100% | - |
| Right page found | 89% | 89% | 96% | - |
| Mean reciprocal rank | 0.68 | 0.68 | 0.77 | - |
| Passage holding the answer given to the model | - | ~46% | 71% | - |
| Citations resolve | 100% | 100% | 100% | 100% |
| Citations to the right paper | 89% | 93% | 99% | 100% |
| A citation on the fact's page | 74% | 82% | 92% | >= 95% |
| Sentences kept by the Citation agent | 56% | 62% | 62% | - |
| Expected fact in the answer (automatic) | 39% | 39% | 46% | - |
| Expected fact, hand-graded | ~14 / 28 | ~16 / 28 | ~17 / 28 + 4 partly | - |
| Unanswerable questions refused | 80% | 100% | 100% | - |
| Seconds per question (this PC) | 32 | 27 | 40 | - |

## What the numbers say

- No fabricated citations: every citation pointed at a passage that was retrieved, and the Citation agent
  removes sentences its passage does not support.
- Refusals work: after run 2 all five unanswerable questions were declined.
- The weak point is ranking, not the model. For 15 of 28 questions the passage holding the answer was not
  among the 8 passages the model drafts from; in a deeper search it ranks 9th-30th (e.g. "Which generator
  does RAG use?" - the BART-large chunk ranks 12th). "Right page found" hides this: another chunk of the same
  page counts as a hit. Stage X5 added a cross-encoder reranker (`cross-encoder/ms-marco-MiniLM-L-6-v2`)
  over the top 50 fused passages. Measured offline on the same top-30 candidates, the answer passage was in
  the top 8 for 20/28 questions (no reranker 14, BM25 as reranker 15) and in the top 3 for 17/28 (9 and 10).
  In the full run (3) the answer passage reached the model for 71% of questions instead of ~46%.
- Still open: the model sometimes answers a neighbouring point although the passage is there (rag-6 loses
  "44.5 EM"), and one answerable question (realm-4) was declined. Answers are ~13 s slower on this PC.
- Prompt wording did not fix it: a required "direct answer" field was tried and dropped (no better, 3-5x slower).

## Limits

- One run per change: the 4b model answers differently each time, so a change of 1-2 questions is noise.
- The automatic fact check misses correct paraphrases and can pass an answer whose first sentence is off;
  the hand grade is the better number.
- Labels were checked against the PDF text; the user's own review of them is pending.

## Failure handling (offline tests)

| Case | Test |
|---|---|
| Ollama down during search | `tests/test_ingestion_and_retrieval.py::test_search_reports_empty_index_and_ollama_down` |
| Ollama down while drafting an answer: retried, then "Cannot connect to the Ollama server. Start Ollama..." | `tests/test_orchestration.py::test_ollama_down_while_drafting_then_asked_again` |
| Broken or missing PDF | `tests/test_ingestion_and_retrieval.py::test_malformed_and_missing_pdfs_are_reported_not_crashed` |
| Crash (Ctrl+C) mid-run, resumed without repeating finished steps | `tests/test_orchestration.py::test_resume_does_not_repeat_finished_steps` |
| Deep extraction interrupted and resumed | `tests/test_extraction_resume_and_coverage.py::test_interrupted_deep_run_resumes_without_redoing_work` |
