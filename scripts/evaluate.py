"""I3 evaluation: run the benchmark questions through APRA and print a scorecard (spec Phase 12, section 19).

    python scripts/evaluate.py                     # every question in eval/benchmark.json (~1 h, local models)
    python scripts/evaluate.py --only rag-1 none-1 # some of them
    python scripts/evaluate.py --score data/eval/results/<file>.json   # re-print a saved run

Each question goes through the real pipeline (Coordinator plan -> Orchestrator: search, draft, verify), with
the search limited to the benchmark's papers. Scored against the labels in eval/benchmark.json:
  retrieval  - a passage from the expected paper and page (+-1) among the found passages; its rank (MRR)
  citations  - every [Pn] in the answer: right paper; one of them on the page holding the expected fact (+-1)
  support    - share of drafted sentences the Citation agent kept (the rest it removed as unsupported)
  fact       - the expected fact entailed by the answer (NLI >= FACT_MIN, any paragraph)
  refusal    - questions the papers cannot answer: APRA says so instead of answering
Results (every answer and number) go to data/eval/results/ (private: answers quote the papers).
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apra import config                                                     # noqa: E402
from apra.utils.text import fact_terms                                      # noqa: E402

BENCHMARK = ROOT / "eval" / "benchmark.json"
RESULTS = config.DATA_DIR / "eval" / "results"
FACT_MIN = 0.5           # NLI entailment of the expected fact by one answer paragraph
TERMS_MIN = 0.6          # or this share of the fact's content words in the answer (NLI scores fragments like "FEVER" ~0)
SAYS_NOT_FOUND = re.compile(r"^\s*no\b|\b(?:do(?:es)?\s+not|don't|doesn't)\s+(?:\w+ly\s+)?(?:contain|mention|provide|"
                            r"include|discuss|report|state|cover|specify|recommend)|\bno\s+(?:information|data|mention|details)\b|\bnot\s+(?:found|"
                            r"available|covered|mentioned|stated|reported)\b", re.I)


def terms_covered(answer: str, expected: str) -> float:
    want = fact_terms(expected)
    return len(want & fact_terms(answer)) / len(want) if want else 0.0


def refused(paras: List[str], answered: bool) -> bool:
    """APRA declined: no answer, or its first paragraph says the papers do not have it."""
    return not answered or bool(paras and SAYS_NOT_FOUND.search(paras[0]))
PAGE_SLACK = 1           # a passage split across a page break counts as the same page


def _page_ok(fn: str, page: Optional[int], q: dict) -> bool:
    pages = q["pages"].get(fn) or []
    return page is not None and any(abs(page - p) <= PAGE_SLACK for p in pages)


def score_one(q: dict, passages: List[dict], data: dict, entail: Optional[Callable[[str, str], float]]) -> dict:
    """passages: the first search's results in rank order ({filename, page_number}); data: the final verify
    step's output ({paragraphs, passages [{n, filename, page}], kept, removed, answered})."""
    answerable = bool(q["papers"])
    paras = [p for p in data.get("paragraphs") or [] if p.strip()]
    cited = [int(n) for p in paras for n in re.findall(r"\[P(\d+)\]", p)]
    by_n = {p.get("n"): p for p in data.get("passages") or []}
    removed = len(data.get("removed") or [])
    kept = int(data.get("kept") or 0)
    out = {"id": q["id"], "answerable": answerable, "answered": bool(data.get("answered")) and bool(paras),
           "citations": len(cited), "supported_rate": kept / (kept + removed) if kept + removed else None,
           "unresolved_citations": sum(1 for n in cited if n not in by_n)}
    if not answerable:
        out["refused_correctly"] = refused(paras, out["answered"])
        return out
    rank = next((i for i, p in enumerate(passages, 1)
                 if p.get("filename") in q["papers"] and _page_ok(p["filename"], p.get("page_number"), q)), None)
    flat = lambda t: re.sub(r"[^a-z0-9]", "", (t or "").lower())     # chunks carry markdown and line breaks
    out["evidence_given"] = any(flat(e) in flat(p.get("text")) for e in q["evidence"].values() for p in passages)
    out.update(retrieval_hit=rank is not None, rr=1 / rank if rank else 0.0,
               paper_hit=any(p.get("filename") in q["papers"] for p in passages))
    hits = [by_n[n] for n in cited if n in by_n]
    out["citation_paper_ok"] = (sum(h.get("filename") in q["papers"] for h in hits) / len(hits)) if hits else None
    # other citations may be other true facts (each is checked against its passage by the Citation agent)
    out["cites_expected_page"] = any(_page_ok(h.get("filename"), h.get("page"), q) for h in hits) if hits else None
    best = max((entail(p, q["expected"]) for p in paras), default=0.0) if entail and paras else None
    cover = terms_covered(" ".join(paras), q["expected"])
    out.update(fact_score=best, fact_terms=round(cover, 2),
               fact_found=(best is not None and best >= FACT_MIN) or cover >= TERMS_MIN)
    return out


def _mean(xs) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return statistics.mean(xs) if xs else None


def scorecard(rows: List[dict]) -> str:
    ans = [r for r in rows if r["answerable"]]
    neg = [r for r in rows if not r["answerable"]]
    pct = lambda v: "n/a" if v is None else f"{100 * v:.0f}%"
    lines = ["| Metric | Value | Spec target |", "|---|---|---|",
             f"| Retrieval: right paper and page found (recall@k) | {pct(_mean(r['retrieval_hit'] for r in ans))} | - |",
             f"| Retrieval: mean reciprocal rank | {_mean(r['rr'] for r in ans) or 0:.2f} | - |",
             f"| Retrieval: the passage holding the answer given to the model | "
             f"{pct(_mean(r.get('evidence_given') for r in ans))} | - |",
             f"| Retrieval: right paper found at all | {pct(_mean(r['paper_hit'] for r in ans))} | - |",
             f"| Answered (answerable questions) | {pct(_mean(r['answered'] for r in ans))} | - |",
             f"| Expected fact in the answer (NLI >= {FACT_MIN} or {TERMS_MIN:.0%} of its words) | {pct(_mean(r['fact_found'] for r in ans))} | - |",
             f"| Citations that resolve to a passage | "
             f"{pct(1 - sum(r['unresolved_citations'] for r in rows) / max(1, sum(r['citations'] for r in rows)))} "
             f"| 100% |",
             f"| Citations to the right paper | {pct(_mean(r['citation_paper_ok'] for r in ans))} | 100% |",
             f"| A citation to the page holding the expected fact (+-{PAGE_SLACK}) | "
             f"{pct(_mean(r['cites_expected_page'] for r in ans))} | >= 95% |",
             f"| Drafted sentences kept by the Citation agent | {pct(_mean(r['supported_rate'] for r in rows))} | - |",
             f"| Unanswerable questions refused | {pct(_mean(r['refused_correctly'] for r in neg))} | - |",
             "", f"{len(ans)} answerable + {len(neg)} unanswerable questions."]
    return "\n".join(lines)


def run(questions: List[dict], log=print, save: Optional[Callable[[List[dict]], None]] = None) -> List[dict]:
    """save(rows) after every question: a run stopped half way keeps what it finished."""
    from apra.agents.coordinator import Coordinator
    from apra.agents.orchestrator import Orchestrator
    from apra.graph.tasks import Services
    from apra.reports.grounded_answer import _entail
    from apra.schemas.plan import Intent
    papers = sorted({f for q in questions for f in q["papers"]}) or None
    services = Services(log=lambda *a: None)
    orch = Orchestrator(services, checkpoint_path=RESULTS.parent / "eval_checkpoints.sqlite", log=lambda *a: None)
    coord = Coordinator(log=lambda *a: None)
    entail = lambda premise, hyp: _entail(services.nli, premise, hyp)
    rows = []
    for i, q in enumerate(questions, 1):
        t0 = time.time()
        intent = Intent(intent="paper_question", request=q["question"], papers=papers or [], method="rules")
        r = orch.run(coord.plan(intent))
        first = json.loads((r.run_dir / "s1.json").read_text(encoding="utf-8")) if (r.run_dir / "s1.json").exists() \
            else []
        data = (r.final or {}).get("data") or {}
        row = {**score_one(q, first, data, entail), "seconds": round(time.time() - t0, 1), "run": r.request_id,
               "status": r.status, "answer": data.get("paragraphs") or []}
        rows.append(row)
        if save:
            save(rows)
        log(f"[{i}/{len(questions)}] {q['id']}: {row['seconds']} s, answered={row['answered']}"
            + (f", fact={row.get('fact_score') or 0:.2f}, retrieval={'hit' if row.get('retrieval_hit') else 'miss'}"
               if q["papers"] else f", refused={row['refused_correctly']}"), flush=True)
    return rows


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", nargs="*", help="question ids")
    ap.add_argument("--score", help="a saved results file: print its scorecard")
    a = ap.parse_args(argv)
    if a.score:      # re-score saved answers with the current rules (NLI scores are kept, no model needed)
        qs = {q["id"]: q for q in json.loads(BENCHMARK.read_text(encoding="utf-8"))}
        rows = json.loads(Path(a.score).read_text(encoding="utf-8"))["rows"]
        for r in rows:
            if not r["answerable"]:
                r["refused_correctly"] = refused(r["answer"], r["answered"])
            else:
                cover = terms_covered(" ".join(r["answer"]), qs[r["id"]]["expected"])
                r.update(fact_terms=round(cover, 2), fact_found=(r.get("fact_score") or 0) >= FACT_MIN
                         or cover >= TERMS_MIN)
        print(scorecard(rows))
        return
    qs = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    if a.only:
        qs = [q for q in qs if q["id"] in a.only]
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"eval_{datetime.now():%Y%m%d_%H%M}.json"

    def save(rows):
        out.write_text(json.dumps({"models": {r: config.model_for(r) for r in ("analysis", "chat")}, "rows": rows,
                                   "scorecard": scorecard(rows), "questions": len(qs)}, indent=1,
                                  ensure_ascii=False), encoding="utf-8")
    rows = run(qs, save=save)
    print("\n" + scorecard(rows) + f"\n\nSaved: {out}")


if __name__ == "__main__":
    main()
