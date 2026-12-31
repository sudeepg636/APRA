"""Interactive PDF research menu (the former pdf_rag.py main loop)."""
from __future__ import annotations

import json
from typing import Optional

from apra import config
from apra.config import settings


def _pick_paper() -> Optional[str]:
    from apra.tools.retrieval.corpus import known_papers
    names = known_papers()
    if not names:
        print("\nNo papers available.")
        return None
    print("\nSelect a paper:")
    for i, n in enumerate(names, start=1):
        print(f"  {i}. {n}")
    sel = input("Enter number: ").strip()
    if sel.isdigit() and 1 <= int(sel) <= len(names):
        return names[int(sel) - 1]
    print("Invalid selection.")
    return None


def _read_text(prompt: str) -> str:
    """Multi-line input: a path to a .txt/.md file, or lines ending with an empty line."""
    print(f"{prompt}\n  (type/paste text and finish with an empty line, or give a .txt/.md file path)")
    lines = []
    while True:
        line = input()
        if not line.strip():
            break
        lines.append(line)
    text = "\n".join(lines).strip()
    from pathlib import Path
    p = Path(text.strip('"'))
    if len(lines) == 1 and p.suffix.lower() in (".txt", ".md") and p.exists():
        return p.read_text(encoding="utf-8")
    return text


def _ask_images() -> list:
    """Screenshots: a folder (every picture in it) or one image path. The file name becomes the caption;
    name a file 'Results and Discussion - dashboard.png' to place it under that section."""
    from pathlib import Path
    raw = input("Screenshots folder or image path (Enter to skip): ").strip().strip('"')
    if not raw:
        return []
    p = Path(raw)
    files = sorted(f for f in (p.iterdir() if p.is_dir() else [p])
                   if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".gif"))
    images = []
    for f in files:
        section, _, cap = f.stem.partition(" - ")
        caption = (cap or section).replace("_", " ").strip()
        images.append({"path": str(f), "caption": caption[:1].upper() + caption[1:],
                       "section": section.strip() if cap else ""})
    print(f"  {len(images)} image(s) added")
    return images


def _research_analysis() -> None:
    """Stage I1 part 1 from the menu: the analysis of all indexed papers, saved as Markdown."""
    from datetime import datetime

    from apra import config
    from apra.analysis import analyse_library, render_markdown
    from apra.tools.retrieval.corpus import known_papers
    papers = known_papers()
    if not papers:
        print("\nNo papers indexed yet.")
        return
    analysis, _ = analyse_library(papers)
    out = config.REPORTS_DIR / f"analysis_{datetime.now().strftime('%Y-%m-%d_%H%M')}.md"
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text(render_markdown(analysis), encoding="utf-8")
    from apra.analysis.render import chat_summary
    print("\n" + chat_summary(analysis) + f"\n\nFull analysis: {out}")


def _write_research_document() -> None:
    """Stage I1 documents from the menu: pick the type, give a topic (or none = the whole library)."""
    from apra.agents.report_generation import ReportGenerationAgent
    from apra.documents import all_types
    from apra.schemas import ResearchRequest, TaskType
    types = all_types()
    print("\nDocument types:")
    for i, t in enumerate(types, 1):
        print(f"  {i}. {t.title} - {t.describe}")
    pick = input("Choose a number: ").strip()
    if not pick.isdigit() or not 1 <= int(pick) <= len(types):
        print("Cancelled.")
        return
    doc = types[int(pick) - 1]
    topic = input("Topic (Enter = all indexed papers): ").strip() or "Review of the Indexed Research Papers"
    brief = ""
    if doc.brief != "no":
        brief = input("Brief of your project (Enter to skip): ").strip()
    req = ResearchRequest.from_settings(topic, TaskType.RESEARCH_DOCUMENT)
    try:
        report, result = ReportGenerationAgent().write_document(req, doc.key, brief=brief)
    except ValueError as e:
        print(f"\n{e}")
        return
    print(f"\n{doc.title} written (status {result.status.value}, evidence gate {report.evidence_gate}).")
    for a in result.artifacts:
        print(f"  {a.artifact_type}: {a.uri}")


def _write_report_document() -> None:
    """Stage E: Report Generation Agent -> DOCX/PDF/MD with QA and quality gates."""
    from apra.agents.report_generation import ReportGenerationAgent
    from apra.schemas import ResearchRequest, TaskType

    kind = input("1 = project report (your project + literature survey), 2 = survey report on the topic: ").strip()
    if kind not in ("1", "2"):
        print("Invalid choice.")
        return
    title = input("Report title / topic: ").strip()
    if not title:
        print("A title is needed.")
        return
    from apra.agents.report_generation import PROFILE_PATH, default_template, load_profile

    brief = results = ""
    images = []
    outline = "phase1"
    task = TaskType.PROJECT_REPORT if kind == "1" else TaskType.LITERATURE_REVIEW
    if kind == "1":
        o = input("Chapters: 1 = Phase-I (intro, survey, requirements, design), "
                  "2 = full (+ implementation, testing, conclusion) [1]: ").strip()
        outline = "full" if o == "2" else "phase1"
        brief = _read_text("Project brief: what you built, how it works, tools used")
        if outline == "full":
            results = _read_text("Your measured results (Enter on an empty line to skip)")
        images = _ask_images()
        prof = load_profile()
        print(f"Front matter from {PROFILE_PATH}: " +
              (", ".join(s["name"] for s in prof.get("students", [])) or "no students listed (no cover page)"))
    default = default_template(task)
    template = input(f"Template name or .docx path (Enter = the project's saved template, else {default}): "
                     ).strip().strip('"') or None     # None: a saved project's template (APRA -> apra_phase1) wins
    req = ResearchRequest.from_settings(title, task)
    chapters = None
    if kind == "1" and outline == "phase1":       # the template may offer more chapters (apra_phase1: ten)
        from apra.agents.report_generation import chapter_choices, project_for
        project = project_for(req) or {}
        names = chapter_choices(template or project.get("template"))
        if len(names) > 4:
            print(f"This template has {len(names)} chapters:")
            for i, n in enumerate(names, 1):
                print(f"  {i}. {n}")
            c = input(f"How many chapters? 4-{len(names)} (each extra one adds about 3 minutes) [4]: ").strip()
            chapters = int(c) if c.isdigit() else (99 if c.lower() == "all" else None)
    try:
        report, result = ReportGenerationAgent().write(req, brief=brief, results=results, template=template,
                                                       images=images, outline=outline, chapters=chapters)
    except Exception as e:      # noqa: BLE001 - show the reason, keep the menu alive
        from apra.cli.doctor import explain
        print(f"\nReport failed: {explain(e)}")
        return
    print(f"\nStatus: {result.status.value} | evidence gate: {report.evidence_gate} | "
          f"release ready: {not report.is_draft}")
    for c in result.validation_results:
        print(f"  [{c.status.value}] {c.name}: {c.details[:110]}")
    print("Files:")
    for a in result.artifacts:
        print("  ", a.uri)
    print("Visual QA is not_run: open the PDF and check the layout yourself.")


def main() -> None:
    config.ensure_dirs()
    # Imported here so `python main.py --help` works without loading chroma/ollama.
    from apra.cli.doctor import checks, explain, problems

    found = problems(checks())
    if found:
        print("\n" + found)
    while True:
        print("\n" + "=" * 40)
        print("          PDF RESEARCH RAG SYSTEM")
        print("=" * 40)
        print(f"Quality: {settings.quality_mode} | Reasoning: "
              f"{'ON' if settings.reasoning_enabled else 'OFF'} | Profile: {config.HARDWARE_PROFILE}")
        print(f"LLM: {config.MODEL_NAME} | Embedder: {config.EMBEDDING_MODEL} "
              f"(chunk/embed cap: {config.CHUNK_SIZE} chars)")
        print("1. Ingest PDFs (reuses stored sources & embeddings)")
        print("2. Search research papers (hybrid)")
        print("3. List indexed/stored papers")
        print("4. Summarize a research paper (reuses stored evidence/dossiers)")
        print("5. Compare all research papers (reuses stored evidence/dossiers)")
        print("6. Toggle quality mode (FAST / DEEP)")
        print("7. Toggle reasoning (OFF / ON)")
        print("8. Show current settings")
        print("9. Exit")
        print("10. Show persistent evidence cache status")
        print("11. Show model residency (ollama ps)")
        print("12. Write report (project or survey; literature survey from verified evidence)")
        print("13. Research analysis (themes, comparison, contradictions, gaps, experiments)")
        print("14. Write a research document (paper, executive summary, systematic review, proposal, ...)")

        choice = input("\nSelect an option: ").strip()
        if choice == "9":
            break
        try:
            _menu_choice(choice)
        except KeyboardInterrupt:
            print("\nStopped.")
        except Exception as e:      # noqa: BLE001 - keep the menu alive, no traceback on screen
            print("\n" + explain(e))


def _menu_choice(choice: str) -> None:
    # Imported here so `python main.py --help` works without loading chroma/ollama.
    from apra.reports.comparison_report import compare_all_papers
    from apra.reports.summary_builder import summarize_paper
    from apra.services.llm_service import MODEL_STATS, show_model_residency
    from apra.storage.evidence_store import get_evidence_store
    from apra.tools.retrieval.corpus import list_indexed_pdfs
    from apra.tools.retrieval.hybrid_search import search_research_papers
    from apra.tools.retrieval.indexing import ingest_pdfs
    if choice == "1":
        print("\n" + ingest_pdfs())
    elif choice == "2":
        print("\n" + search_research_papers(input("Enter search query: ").strip()))
    elif choice == "3":
        print("\n" + list_indexed_pdfs())
    elif choice == "4":
        fn = _pick_paper()
        if fn:
            print("\n" + summarize_paper(fn))
    elif choice == "5":
        print("\n" + compare_all_papers())
    elif choice == "6":
        print(f"\nQuality mode set to {settings.toggle_quality()}.")
    elif choice == "7":
        print(f"\nReasoning set to {'ON' if settings.toggle_reasoning() else 'OFF'}.")
    elif choice == "8":
        print(f"\nProfile: {config.HARDWARE_PROFILE} ({config.PROFILE['label']}) | "
              f"Context: {config.MODEL_CONTEXT} (Stage 2: {config.STAGE2_CONTEXT}) | "
              f"Quality: {settings.quality_mode} | "
              f"Reasoning: {'ON' if settings.reasoning_enabled else 'OFF'} | "
              f"Model: {config.MODEL_NAME} | Embedder: {config.EMBEDDING_MODEL}\n"
              f"Model stats: {json.dumps(MODEL_STATS)}")
    elif choice == "10":
        print("\n" + json.dumps(get_evidence_store().stats(), indent=2))
    elif choice == "11":
        show_model_residency()
    elif choice == "12":
        _write_report_document()
    elif choice == "13":
        _research_analysis()
    elif choice == "14":
        _write_research_document()
    else:
        print("\nInvalid option.")


if __name__ == "__main__":
    main()
