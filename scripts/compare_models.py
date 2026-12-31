"""Write the same report sections with two local models and save them side by side.

    python scripts/compare_models.py                      # qwen3.5:4b vs qwen3.5:9b, red-teaming project
    python scripts/compare_models.py --models qwen3.5:4b qwen3.5:9b --sections Overview "Problem Statement"

Both models get the same project documents, the same verified paper evidence and the same checks
(grounded_writer: number checks, NLI on cited sentences). Figures and per-module subsections are left out:
this compares the writing. Output: outputs/model_compare/<date>/ (one .md per model + compare.md).
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apra import config                                                     # noqa: E402
from apra.agents.citation_agent import CitationAgent                         # noqa: E402
from apra.agents.report_generation import report_embedder                   # noqa: E402
from apra.reports.evidence_audit import collect_verified_evidence            # noqa: E402
from apra.reports.grounded_writer import FindingIndex, GroundedWriter        # noqa: E402
from apra.reports.project_docs import ProjectDocs                            # noqa: E402
from apra.reports.research_report import PHASE1_OUTLINE, _write_part         # noqa: E402

TOPIC = "AI-Based Semi Autonomous Red Teaming Framework with Human-in-the-Loop Feedback"
BRIEF = Path(r"C:\SG\AI_Based_Semi_Autonomous_Red_Teaming_Project_Brief.md")
PAPERS = ["2312.11500.pdf", "2506.14682.pdf", "Bhandari2026_An_Autonomous_Multi_Turn_Red_Teaming.pdf"]
SECTIONS = ["Overview", "Background Study", "Problem Statement", "Proposed System", "Functional Requirements",
            "System Architecture"]


def to_md(blocks) -> str:
    out = []
    for b in blocks:
        if b.kind == "paragraph":
            out.append(b.text + "\n")
        elif b.kind in ("bullet", "bullets"):
            out.append(f"- {b.text}")
        elif b.kind in ("numbered", "step", "steps"):
            out.append(f"1. {b.text}")
        elif b.kind == "table" and getattr(b, "header", None):
            out.append(f"\n*{b.caption or 'Table'}*\n")
            out.append("| " + " | ".join(b.header) + " |")
            out.append("|" + "---|" * len(b.header))
            out += ["| " + " | ".join(str(c) for c in r) + " |" for r in b.rows]
            out.append("")
        elif getattr(b, "text", ""):
            out.append(b.text + "\n")
    return "\n".join(out).strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["qwen3.5:4b", "qwen3.5:9b"])
    ap.add_argument("--sections", nargs="+", default=SECTIONS)
    ap.add_argument("--ctx", type=int, default=8192, help="context window, the same for every model")
    args = ap.parse_args()

    from report_agent.llm import OllamaLLM
    citation = CitationAgent()
    bundle = collect_verified_evidence(PAPERS, citation, log=lambda *a: None)
    docs = ProjectDocs.load("", [BRIEF])
    parts = [(c, p) for c, ps in PHASE1_OUTLINE for p in ps if p.heading in args.sections]
    out_dir = config.ROOT_DIR / "outputs" / "model_compare" / datetime.now().strftime("%Y%m%d-%H%M")
    out_dir.mkdir(parents=True, exist_ok=True)

    results = {}
    for model in args.models:
        llm = OllamaLLM(model, num_ctx=args.ctx, temperature=0.3)
        llm.check()
        writer = GroundedWriter(llm, citation.nli, FindingIndex(bundle, list(bundle.papers)), kind="project report",
                                topic=TOPIC, docs=docs, cache_dir=None, log=lambda *a: None,
                                embed=report_embedder())
        md, times, done = [f"# {model}\n"], {}, []
        for chapter in dict.fromkeys(c for c, _ in parts):      # as in a real report: plan each chapter first
            writer.plan_chapter(chapter, [(p.heading, " ".join(x for x in (p.instruction, p.bullets, p.steps) if x),
                                           bool(p.categories) and not p.about_project)
                                          for c, ps in PHASE1_OUTLINE if c == chapter for p in ps
                                          if not p.fixed and not p.summary and not p.needs])
        for chapter, p in parts:
            p = dataclasses.replace(p, figure="", figures=(), per_item=None)
            print(f"[{model}] {chapter} / {p.heading} ...", flush=True)
            t = time.time()
            blocks, _ = _write_part(writer, chapter, p, done)
            times[p.heading] = round(time.time() - t, 1)
            done.append(p.heading)
            md.append(f"## {p.heading}\n\n_{times[p.heading]} s_\n\n{to_md(blocks)}\n")
        (out_dir / f"{model.replace(':', '_')}.md").write_text("\n".join(md), encoding="utf-8")
        results[model] = {"seconds": times, "total_seconds": round(sum(times.values()), 1),
                          "checks": writer.summary()}
        print(f"[{model}] done in {results[model]['total_seconds']} s", flush=True)

    (out_dir / "timings.json").write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    print(f"\nSaved to {out_dir}")


if __name__ == "__main__":
    main()
