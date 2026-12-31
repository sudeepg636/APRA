"""Agent 5 - Report Generation Agent, APRA side (spec 5.5, 14, 38.4, 38.7).

    agent = ReportGenerationAgent()
    # the user's project: a brief is required, results optional
    report, result = agent.write(ResearchRequest(user_question="Packet sniffer with anomaly detection",
                                                 task_type=TaskType.PROJECT_REPORT), brief="...", results="...")
    # a survey of the topic: no brief
    report, result = agent.write(ResearchRequest(user_question="Packet sniffing tools",
                                                 task_type=TaskType.LITERATURE_REVIEW))

1. collect verified evidence (extraction cache + Citation Agent; only SUPPORTED facts)
2. the Literature Survey chapter: per-paper reviews (LLM, every sentence entailed by that paper's
   verified facts, else the facts verbatim), comparison table, numbers, reported gaps
3. the other chapters: LLM text grounded in the verified findings + the user's brief; cited
   sentences NLI-checked, numbers checked, failures dropped (apra/reports/grounded_writer.py)
4. the Citation Agent audits exactly the facts the report presents
5. render through packages/report_agent (preset or the user's saved .docx template)
6. re-open the DOCX, check headings / text / tables / citations; set the quality gates
7. save: DOCX, PDF, MD, research_report.json, report_spec.json, writing_log.json, qa.md, audit JSON

Completion is judged from the checks (derive_status), never from "done".
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from apra import config
from apra.agents.citation_agent import CitationAgent, save_audit
from apra.reports.comparison_builder import build_academic_comparison
from apra.reports.bibliography import references as bib_references
from apra.reports.docx_export import DOCUMENT_TYPES, evidence_trace_markdown, export_report
from apra.reports.document_qa import inspect_docx, inspect_pdf, render_qa_markdown
from apra.reports.evidence_audit import EvidenceBundle, check_rendered_citations, collect_verified_evidence
from apra.reports.grounded_writer import FindingIndex, GroundedWriter
from apra.reports.research_report import _references, attach_audit, build_research_report, project_plan
from apra.schemas.claims import CitationAudit, EvidenceGate
from apra.schemas.common import AgentName, CheckStatus, TaskStatus, TaskType
from apra.schemas.report import ResearchReport
from apra.schemas.request import ResearchRequest
from apra.schemas.tasks import ArtifactRef, TaskContract, TaskResult, ValidationCheck, derive_status
from apra.tools.evidence.dossier import facts_for
from apra.tools.retrieval.corpus import known_papers

SUPPORTED_TYPES = (TaskType.PROJECT_REPORT, TaskType.LITERATURE_REVIEW)
DEFAULT_PRESET = "apra_research"     # packages/report_agent/presets/apra_research.json; a template overrides it
PROJECT_TEMPLATE = "vtu_phase1"      # saved from PROJECT_PHASE_1.docx; used for project reports when present
PROFILE_PATH = config.ROOT_DIR / "report_profile.json"   # students, guide, college ... for the front matter
MANDATORY_CHECKS = ["docx_reopens", "headings_present", "facts_present", "generated_text_present",
                    "tables_present", "citations_resolve", "no_placeholders", "no_audit_sections",
                    "evidence_gate", "writing_checked"]


def _profile_raw(path: Optional[Path] = None) -> dict:
    p = Path(path) if path else PROFILE_PATH
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def load_profile(path: Optional[Path] = None) -> dict:
    """The front-matter details (report_profile.json): students, guide, hod, principal, college ..."""
    return {k: v for k, v in _profile_raw(path).items() if not k.startswith("_") and k != "projects"}


def load_projects(path: Optional[Path] = None) -> List[dict]:
    """Projects the user reports on: title, aliases, brief, documents (paths relative to the APRA folder)."""
    return list(_profile_raw(path).get("projects", []))


def update_profile(changes: dict, path: Optional[Path] = None) -> dict:
    """Save front-matter changes the user stated (e.g. a new coordinator). Returns the old values."""
    p = Path(path) if path else PROFILE_PATH
    data = _profile_raw(p)
    old = {k: data.get(k) for k in changes}
    data.update(changes)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return old


def register_project(project: dict, path: Optional[Path] = None) -> None:
    """Remember a project's brief/documents so the next report on it needs no brief."""
    p = Path(path) if path else PROFILE_PATH
    data = _profile_raw(p)
    projects = [x for x in data.get("projects", []) if x.get("title", "").lower() != project["title"].lower()]
    data["projects"] = projects + [project]
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def project_for(request: ResearchRequest, path: Optional[Path] = None) -> Optional[dict]:
    """The saved project (report_profile.json 'projects') this report is about, by title or alias."""
    from apra.reports.project_docs import find_project
    try:
        return find_project({"projects": load_projects(path)}, request.user_question)
    except Exception:                         # noqa: BLE001 - an unreadable profile must not stop a report
        return None


def short_project(project: Optional[dict]) -> str:
    """The project name memory records use: its shortest alias ('APRA'), '' when not a saved project."""
    from apra.memory.research import short_title
    return short_title("", project) if project else ""


def extra_chapters(template: Optional[str]) -> List[str]:
    """The template's chapters after the Phase-I four that APRA can write (apra_phase1: six more)."""
    if not template or str(template).lower().endswith((".docx", ".dotx")):
        return []
    from apra.reports.research_report import BASE_CHAPTERS, EXTRA_CHAPTERS
    try:
        from report_agent.templates import get_template
        names = get_template(template).get("chapters", [])
    except Exception:                         # noqa: BLE001 - unknown template: just the four
        return []
    return [c for c in names[BASE_CHAPTERS:] if c.upper() in EXTRA_CHAPTERS]


def chapter_choices(template: Optional[str]) -> List[str]:
    """All chapter titles a report with this template can have, in order (for 'how many chapters?')."""
    from apra.reports.research_report import EXTRA_CHAPTERS
    return (["Introduction", "Literature Survey", "Requirement Specification", "System Design"]
            + [EXTRA_CHAPTERS[c.upper()][0] for c in extra_chapters(template)])


def default_template(kind: TaskType) -> str:
    if kind == TaskType.PROJECT_REPORT:
        try:
            from report_agent.templates import get_template
            get_template(PROJECT_TEMPLATE)
            return PROJECT_TEMPLATE
        except Exception:                     # noqa: BLE001 - template not saved on this machine
            pass
    return DEFAULT_PRESET


def report_embedder():
    """Ranks paper findings by meaning for each section; None when the embedding model is not running."""
    from apra.agents.discovery import _embedder
    return _embedder()


def default_llm():
    from report_agent.llm import OllamaLLM
    llm = OllamaLLM(config.model_for("document"), num_ctx=8192, temperature=0.3)
    llm.check()                               # clear error now, not twenty failed sections later
    return llm


def writing_log(writer) -> dict:
    """The drafting step's summary and per-section log (writing_log.json), plain JSON so a later step can use it."""
    return {**writer.summary(), "llm": getattr(writer.llm, "model", ""),
            "log": [{"section": l.heading, "kept": l.kept, "from_cache": l.from_cache, "seconds": l.seconds,
                     "failed": l.failed, "dropped": [{"sentence": s, "reason": r} for s, r in l.dropped]}
                    for l in writer.logs]}


def similarity_check(report, files: dict) -> ValidationCheck:
    """Stage X1: sentences that keep a cited paper's wording -> similarity_check.md next to the document.
    Advisory (not mandatory): the user rephrases before submission."""
    try:
        from apra.verification.similarity import check_report, save
        sim = check_report(report)
        if files:
            save(sim, Path(next(iter(files.values()))).parent, report.title)
        very = sum(m.level == "very close" for m in sim.matches)
        return ValidationCheck(name="similarity", mandatory=False,
                               status=CheckStatus.FAILED if very else CheckStatus.PASSED,
                               details=f"{len(sim.matches)} of {sim.sentences} sentences ({sim.percent}%) keep a "
                                       f"source's wording ({very} very close); see similarity_check.md")
    except Exception as e:                     # noqa: BLE001 - advisory: never blocks a report
        return ValidationCheck(name="similarity", mandatory=False, status=CheckStatus.NOT_RUN,
                               details=f"not run: {str(e)[:120]}")


def quality_gates(report, files: dict, formats: List[str], audit, wsum: dict, bundle) -> List[ValidationCheck]:
    """Document QA (DOCX/PDF/Markdown), the evidence gate and the writing check; sets report.gates.
    Shared by reports and the I1 document types."""
    checks: List[ValidationCheck] = []
    if "docx" in files:
        checks += inspect_docx(files["docx"], report, bundle.source_map)
    else:
        checks.append(ValidationCheck(name="docx_reopens", status=CheckStatus.FAILED, details="no DOCX produced"))
    checks.append(inspect_pdf(files.get("pdf")))
    if "md" in files:
        md_fail = check_rendered_citations(files["md"].read_text(encoding="utf-8"))
        checks.append(ValidationCheck(name="markdown_citations", mandatory=False,
                                      status=CheckStatus.FAILED if md_fail else CheckStatus.PASSED,
                                      details="; ".join(md_fail[:3]) or "no source-id citation problems"))
    checks.append(similarity_check(report, files))
    checks.append(ValidationCheck(name="evidence_gate", details=f"{audit.gate.value}: {'; '.join(audit.gate_reasons)}",
                                  status=CheckStatus.PASSED if audit.gate == EvidenceGate.VERIFIED_DRAFT
                                  else CheckStatus.FAILED))
    checks.append(ValidationCheck(
        name="writing_checked", status=CheckStatus.FAILED if wsum["failed_sections"] else CheckStatus.PASSED,
        details=(f"{wsum['sentences_kept']} LLM sentences kept, {wsum['sentences_dropped']} dropped by the "
                 f"evidence checks" + (f"; sections to write by hand: {wsum['failed_sections']}"
                                       if wsum["failed_sections"] else "")
                 + (f"; fallbacks: {wsum['fallback_sections']}" if wsum["fallback_sections"] else ""))))
    by = {c.name: c.status for c in checks}

    def gate(*names) -> CheckStatus:
        vals = [by.get(n, CheckStatus.NOT_RUN) for n in names]
        if CheckStatus.FAILED in vals:
            return CheckStatus.FAILED
        return CheckStatus.PASSED if all(v == CheckStatus.PASSED for v in vals) else CheckStatus.NOT_RUN

    g = report.gates
    g.execution_completed = CheckStatus.PASSED
    g.artifact_complete = CheckStatus.PASSED if all(f in files for f in formats) else CheckStatus.FAILED
    g.content_quality_passed = gate("facts_present", "generated_text_present", "evidence_gate", "writing_checked")
    g.provenance_passed = (gate("citations_resolve") if not audit.critical_failures else CheckStatus.FAILED)
    g.document_structure_passed = gate("docx_reopens", "headings_present", "tables_present", "no_placeholders",
                                       *(["figures_present"] if "figures_present" in by else []))
    g.visual_qa_passed = CheckStatus.NOT_RUN          # nobody has looked at the pages
    report.mark_release("docx")
    return checks


def index_terms(title: str, analysis, limit: int = 6) -> list:
    """IEEE 'Index Terms': the topic and the analysis's theme labels, lower case, no repeats."""
    seen, out = set(), []
    for t in [title] + [th.label for th in analysis.themes]:
        t = " ".join(t.replace("/", " ").split()).strip(" .").lower()
        if t and t not in seen and len(t.split()) <= 6 and not t.startswith("review of"):
            seen.add(t); out.append(t[:1].upper() + t[1:] if not out else t)
    return out[:limit]


class ReportGenerationAgent:
    def __init__(self, citation_agent: Optional[CitationAgent] = None, llm=None, log=print, vision_llm=None):
        self.citation = citation_agent or CitationAgent()
        self._llm = llm
        self._vision = vision_llm
        self.log = log

    # ------------------------------------------------------------------ content
    def build(self, request: ResearchRequest, bundle: EvidenceBundle, brief: str = "", results: str = "",
              writer: Optional[GroundedWriter] = None, images: Optional[List[dict]] = None,
              outline: str = "phase1", titles: Optional[List[str]] = None,
              docs=None, chapters: Optional[int] = None,
              extra_chapters: Sequence[str] = (), audit: bool = True):
        """-> (report, audit, writer); audit=False -> (report body, None, writer)."""
        papers = list(bundle.papers)
        comparison = None
        if len(papers) >= 2:
            shown = {fn: p.shown_dossier for fn, p in bundle.papers.items()}
            comparison = build_academic_comparison(shown, bundle.source_map, facts_for, nli=self.citation.nli)
        if writer is None:
            writer = GroundedWriter(self._llm or default_llm(), self.citation.nli, FindingIndex(bundle, papers),
                                    kind=DOCUMENT_TYPES[request.task_type.value].lower(),
                                    topic=request.user_question, brief=brief, results=results,
                                    cache_dir=config.DATA_DIR / "draft_cache", log=self.log, docs=docs,
                                    embed=report_embedder())
        self.log(f"\nWriting the report with {getattr(writer.llm, 'model', 'the LLM')} "
                 "(cached sections are reused)...")
        body = build_research_report(bundle, writer, kind=request.task_type, title=request.user_question,
                                     comparison=comparison, request_id=request.request_id,
                                     has_results=bool(results.strip()), images=images, outline=outline,
                                     titles=titles, chapters=chapters, extra_chapters=extra_chapters)
        if not audit:
            return body, None, writer
        report, citation_audit = self.audit_body(request, body, bundle)
        return report, citation_audit, writer

    def audit_body(self, request: ResearchRequest, body: ResearchReport,
                   bundle: EvidenceBundle) -> Tuple[ResearchReport, CitationAudit]:
        """Citation agent: the audit covers exactly the verified facts the report presents verbatim."""
        ctx = bundle.ctx
        audit = self.citation.audit(ctx.claims, rendered_claim_ids={b.claim_id for b in body.reported_blocks()},
                                    source_inconsistencies=ctx.inconsistencies, results=ctx.results,
                                    subject=f"{request.task_type.value}: {request.user_question[:80]}")
        return attach_audit(body, bundle, audit), audit

    # ------------------------------------------------------------------ I1 document types
    def write_document(self, request: ResearchRequest, doc_type: str, brief: str = "", results: str = "",
                       formats: Optional[List[str]] = None, meta: Optional[dict] = None,
                       contract: Optional[TaskContract] = None, search_log: Optional[dict] = None,
                       docs=None) -> Tuple[ResearchReport, TaskResult]:
        """One of the Stage I1 documents (apra/documents/types.py): verified evidence -> research analysis ->
        the type's outline (fixed parts from the analysis, the rest by the grounded writer) -> DOCX/PDF/MD
        with the same document QA, evidence gate and audit as the reports."""
        from datetime import date

        from apra.analysis.engine import analyse
        from apra.documents import get
        from apra.documents.builder import build_document
        from apra.memory.research import log_report, report_name
        doc = get(doc_type)
        formats = formats or ["docx", "pdf", "md"]
        filenames = request.source_scope or known_papers()
        if len(filenames) < doc.min_papers:
            raise ValueError(f"a {doc.title.lower()} needs {doc.needs_text()}; {len(filenames)} indexed")
        if doc.brief == "required" and len(brief.split()) < 15 and not (docs and docs.chunks):
            raise ValueError(f"a {doc.title.lower()} needs a brief of your project (a few sentences)")
        if doc.results == "required" and not results.strip():
            raise ValueError(f"a {doc.title.lower()} needs your measured results")
        from apra.documents.types import display_title
        title = display_title(request.user_question) or "Research Library"
        contract = contract or TaskContract(
            request_id=request.request_id, project_id=request.project_id, agent_name=AgentName.REPORT,
            subroutine_name="write_document", task_type=request.task_type.value,
            input_artifact_ids=sorted(filenames), completion_checks=MANDATORY_CHECKS,
            required_artifact_types=["docx", "research_report_json"],
            quality_mode=request.quality_mode, reasoning_mode=request.reasoning_mode)

        bundle = collect_verified_evidence(filenames, self.citation, log=self.log)
        papers = list(bundle.papers)
        bib = bib_references(papers)
        titles = {e.filename: e.title or e.filename for e in bib}
        self.log("\nAnalysing the verified facts (themes, comparison, contradictions, gaps)...")
        analysis = analyse({fn: p.shown_dossier for fn, p in bundle.papers.items()},
                           {e.filename: e.year for e in bib}, self.citation.nli)
        writer = GroundedWriter(self._llm or default_llm(), self.citation.nli, FindingIndex(bundle, papers),
                                kind=doc.title.lower(), topic=title, brief=brief, results=results,
                                cache_dir=config.DATA_DIR / "draft_cache", log=self.log, docs=docs,
                                embed=report_embedder())
        if docs is not None:
            self.log(f"Project documents: {', '.join(docs.sources) or 'brief only'} ({docs.words} words)")
        self.log(f"\nWriting the {doc.title.lower()} with {getattr(writer.llm, 'model', 'the LLM')}...")
        name, folder = report_name(title, doc.key, None, config.REPORTS_DIR)
        out_dir = config.REPORTS_DIR / folder
        if search_log is None and any(k == "search" for _, parts in doc.outline for p in parts
                                      for k in [getattr(p, "fixed", "")]):
            from apra.documents.prisma import prisma_counts
            search_log = prisma_counts(papers, request.user_question)
            self.log("PRISMA counts: " + (f"{search_log['identified']} records from {len(search_log['runs'])} "
                                          f"saved search(es)" if search_log else "no saved search relates to "
                                          "these papers"))
        report = build_document(doc, analysis, bundle, writer, title=title, request_id=request.request_id,
                                titles=titles, bibliography={e.filename: e.ieee() for e in bib},
                                search_log=search_log, figures_dir=out_dir / "figures", log=self.log)
        ctx = bundle.ctx
        audit = self.citation.audit(ctx.claims, rendered_claim_ids={b.claim_id for b in report.reported_blocks()},
                                    source_inconsistencies=ctx.inconsistencies, results=ctx.results,
                                    subject=f"{doc.key}: {title[:80]}")
        report = attach_audit(report, bundle, audit)
        audit_path = save_audit(audit)
        wsum = writer.summary()

        refs = [e.ieee() for e in bib]
        made = f"Prepared with APRA from {len(papers)} verified papers - {date.today().strftime('%d %B %Y')}"
        layout = {"title_block": [doc.title, made], "toc": doc.toc, "page_breaks": False, **doc.layout}
        if layout.pop("subtitle", True) is False:          # IEEE: no document-type line under the title
            layout["title_block"] = [made]
        if layout.get("ieee_abstract"):
            layout["index_terms"] = index_terms(title, analysis)
        self.log(f"\nRendering {', '.join(formats)} with preset '{doc.preset}' -> {out_dir}")
        files, warnings, _spec = export_report(report, out_dir, formats, preset=doc.preset,
                                               meta={"document_type": doc.title, **(meta or {})},
                                               references=refs, layout=layout)
        report.warnings += warnings
        from dataclasses import asdict
        from apra.analysis.render import render_markdown
        (out_dir / "analysis.md").write_text(render_markdown(analysis), encoding="utf-8")
        (out_dir / "analysis.json").write_text(json.dumps(asdict(analysis), indent=1, ensure_ascii=False,
                                                          default=str), encoding="utf-8")
        trace = out_dir / "evidence_trace.md"
        trace.write_text(evidence_trace_markdown(report, refs), encoding="utf-8")
        checks = quality_gates(report, files, formats, audit, wsum, bundle)
        report.output_paths = [str(p) for p in files.values()] + [str(trace), str(audit_path)]
        report_json = out_dir / "research_report.json"
        report_json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        cited = [e.title or e.filename for e in bib]
        (out_dir / "report_info.json").write_text(json.dumps(
            {"name": name, "report_id": report.report_id, "folder": str(out_dir), "title": title, "kind": doc.key,
             "document_type": doc.title, "template": doc.preset, "papers": cited,
             "files": {k: str(v) for k, v in files.items()}}, indent=1, ensure_ascii=False), encoding="utf-8")
        qa_md = out_dir / "qa.md"
        qa_md.write_text(render_qa_markdown(checks, {k: v.value for k, v in report.gates.model_dump().items()}),
                         encoding="utf-8")
        artifacts = [ArtifactRef(artifact_id=f"{report.report_id}:{fmt}", artifact_type=fmt, uri=str(p),
                                 size_bytes=p.stat().st_size) for fmt, p in files.items()]
        artifacts.append(ArtifactRef(artifact_id=report.report_id, artifact_type="research_report_json",
                                     uri=str(report_json), size_bytes=report_json.stat().st_size))
        failed_mandatory = any(c.mandatory and c.status == CheckStatus.FAILED for c in checks)
        result = TaskResult(
            task_id=contract.task_id, agent_name=AgentName.REPORT, subroutine_name=contract.subroutine_name,
            status=TaskStatus.PARTIAL if failed_mandatory else TaskStatus.COMPLETED,
            artifacts=artifacts, validation_results=checks, warnings=report.warnings,
            metrics={"papers": len(report.papers), "facts_presented": len(report.reported_blocks()),
                     "generated_blocks": len(report.generated_blocks()), "sections": len(report.sections),
                     "evidence_gate": audit.gate.value, "sentences_kept": wsum["sentences_kept"],
                     "sentences_dropped": wsum["sentences_dropped"]},
            quality_mode=request.quality_mode, reasoning_mode=request.reasoning_mode,
            versions={"verifier": audit.verifier_version, "template": doc.preset, "writer": wsum["version"],
                      "llm": getattr(writer.llm, "model", ""), "document_type": doc.key},
            completion_evidence={"qa": str(qa_md), "audit": str(audit_path), "release_ready": not report.is_draft})
        result = result.model_copy(update={"status": derive_status(contract, result)})
        self.log(f"Evidence gate: {audit.gate.value} | status: {result.status.value}")
        try:
            log_report(config.USER_ID, name=name, report_id=report.report_id, folder=str(out_dir), kind=doc.key,
                       title=title, template=doc.preset, papers=cited,
                       files={k: str(v) for k, v in files.items()}, status=result.status.value)
        except Exception as e:                # noqa: BLE001
            self.log(f"(document not saved to memory: {str(e)[:100]})")
        self.report_name = name
        return report, result

    # ------------------------------------------------------------------ full run
    def write(self, request: ResearchRequest, brief: str = "", results: str = "",
              formats: Optional[List[str]] = None, template: Optional[str] = None, meta: Optional[dict] = None,
              contract: Optional[TaskContract] = None, images: Optional[List[dict]] = None,
              outline: str = "phase1", docs=None, image_folder: Optional[Path] = None,
              meta_overrides: Optional[dict] = None,
              chapters: Optional[int] = None, brief_drafted: bool = False) -> Tuple[ResearchReport, TaskResult]:
        """images: [{"path": "...png", "caption": "...", "section": "Results and Discussion"}] - the user's
        screenshots/photos; an unknown or empty section puts them in a Screenshots section.
        image_folder: caption every picture in the folder with the vision model instead (screenshots ->
        figures with descriptive captions, photos -> Project Gallery).
        docs: ProjectDocs, the author's project documents (chapters about the project draw on them).
        meta: front-matter details; default report_profile.json, then meta_overrides (e.g. a new
        coordinator for this report). outline: "phase1" | "full". chapters: how many chapters (4 = the
        Phase-I four; more adds the template's further chapters, e.g. up to 10 for apra_phase1).
        The document gets IEEE citations and no audit sections; the sentence-level trace and the
        audit are written to evidence_trace.md next to it."""
        self.check_request(request, brief, outline, docs)
        images = self.caption_images(request, image_folder, images)
        bundle = self.evidence(request)
        body, writer = self.draft(request, bundle, brief, results, images, outline, docs, chapters, template)
        report, audit = self.audit_body(request, body, bundle)
        return self.render(request, report, audit, writing_log(writer), bundle, brief=brief, results=results,
                           formats=formats, template=template, meta=meta, contract=contract, images=images,
                           outline=outline, docs=docs, meta_overrides=meta_overrides, chapters=chapters,
                           brief_drafted=brief_drafted)

    # ------------------------------------------------------------------ the stages (Orchestrator steps s2-s6)
    def check_request(self, request: ResearchRequest, brief: str, outline: str, docs=None) -> None:
        if outline not in ("phase1", "full"):
            raise ValueError("outline must be 'phase1' or 'full'")
        if request.task_type not in SUPPORTED_TYPES:
            raise ValueError(f"report type {request.task_type.value} is not supported "
                             f"(supported: {[t.value for t in SUPPORTED_TYPES]})")
        own_words = len(brief.split()) + (docs.words if docs is not None else 0)
        if request.task_type == TaskType.PROJECT_REPORT and own_words < 15:
            raise ValueError("a project report needs a brief of at least a few sentences: what the project is, "
                             "how it works, the tools used")

    def caption_images(self, request: ResearchRequest, image_folder: Optional[Path],
                       images: Optional[List[dict]]) -> Optional[List[dict]]:
        """Report agent: the user's pictures, captioned by the vision model (cached), checked to exist."""
        if image_folder:
            from apra.reports.images import describe_images
            from report_agent.llm import OllamaLLM
            if not Path(image_folder).is_dir():
                raise ValueError(f"image folder not found: {image_folder}")
            self.log(f"\nCaptioning the pictures in {image_folder} with the vision model...")
            vision = self._vision or OllamaLLM(config.model_for("vision"), num_ctx=8192, temperature=0.1)
            images = (images or []) + describe_images(Path(image_folder), request.user_question, vision,
                                                      config.DATA_DIR / "draft_cache", log=self.log)
        for img in images or []:
            p = Path(str(img.get("path", "")))
            if not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"):
                raise ValueError(f"image not found or not a picture: {p}")
        return images

    def evidence(self, request: ResearchRequest) -> EvidenceBundle:
        """Citation agent: every paper's facts, each checked against its passage (cached after the first run)."""
        filenames = request.source_scope or known_papers()
        if not filenames:
            raise ValueError("no papers to survey: ingest PDFs first")
        return collect_verified_evidence(filenames, self.citation, log=self.log)

    def _template(self, request: ResearchRequest, template: Optional[str]):
        project = project_for(request) if request.task_type == TaskType.PROJECT_REPORT else None
        if not template and project and project.get("template"):
            template = project["template"]    # e.g. APRA -> apra_phase1 (the user's own Phase-I report layout)
        extra = extra_chapters(template) if request.task_type == TaskType.PROJECT_REPORT else []
        return project, template, extra

    def draft(self, request: ResearchRequest, bundle: EvidenceBundle, brief: str = "", results: str = "",
              images: Optional[List[dict]] = None, outline: str = "phase1", docs=None,
              chapters: Optional[int] = None, template: Optional[str] = None):
        """Report agent: the chapters, grounded in the verified facts -> (report body before the audit, writer)."""
        project, template, extra = self._template(request, template)
        if chapters:
            self.log(f"Chapters: {min(max(chapters, 4), 4 + len(extra))} "
                     f"(the template offers {4 + len(extra)})")
        bib = bib_references(list(bundle.papers))
        body, _, writer = self.build(request, bundle, brief, results, images=images, outline=outline,
                                     titles=[e.title or e.filename for e in bib], docs=docs,
                                     chapters=chapters, extra_chapters=extra, audit=False)
        return body, writer

    def render(self, request: ResearchRequest, report: ResearchReport, audit: CitationAudit, writing: dict,
               bundle: EvidenceBundle, brief: str = "", results: str = "", formats: Optional[List[str]] = None,
               template: Optional[str] = None, meta: Optional[dict] = None, contract: Optional[TaskContract] = None,
               images: Optional[List[dict]] = None, outline: str = "phase1", docs=None,
               meta_overrides: Optional[dict] = None, chapters: Optional[int] = None,
               brief_drafted: bool = False) -> Tuple[ResearchReport, TaskResult]:
        """Report agent: DOCX/PDF/MD with the template, evidence trace, quality gates, the report log.
        writing: writing_log(writer) - what the drafting step kept and dropped."""
        formats = formats or ["docx", "pdf", "md"]
        filenames = list(bundle.papers)
        contract = contract or TaskContract(
            request_id=request.request_id, project_id=request.project_id, agent_name=AgentName.REPORT,
            subroutine_name="render_report", task_type=request.task_type.value,
            input_artifact_ids=sorted(filenames), completion_checks=MANDATORY_CHECKS,
            required_artifact_types=["docx", "research_report_json"],
            quality_mode=request.quality_mode, reasoning_mode=request.reasoning_mode)

        project, template, extra = self._template(request, template)
        bib = bib_references(list(bundle.papers))
        wsum = {k: v for k, v in writing.items() if k not in ("log", "llm")}
        off_topic = [Path(i["path"]).name for i in images or [] if i.get("on_topic") is False]
        if off_topic:                         # after the audit's own warnings, as before the steps
            report.warnings.append(f"pictures that do not look like '{request.user_question}': {off_topic}")
        audit_path = save_audit(audit)

        from report_agent.templates import use_template
        preset = use_template(template) if template else default_template(request.task_type)
        if meta is None:                      # the cover/certificate belong to project reports
            meta = load_profile() if request.task_type == TaskType.PROJECT_REPORT else {}
            if project and project.get("team"):
                meta = {**meta, **project["team"]}   # this project's students/guide; meta_overrides still win
        meta = {k: v for k, v in {**meta, **(meta_overrides or {})}.items() if k != "projects"}
        from apra.memory.research import report_name
        name, folder = report_name(request.user_question, request.task_type.value, project, config.REPORTS_DIR)
        out_dir = config.REPORTS_DIR / folder          # readable (user, 2026-12-07); the RPT id stays inside
        self.log(f"\nRendering {', '.join(formats)} with template '{preset}' -> {out_dir}")
        refs = [e.ieee() for e in bib]
        files, warnings, _spec = export_report(report, out_dir, formats, preset=preset, meta=meta, references=refs)
        report.warnings += warnings
        brief_text = brief.strip() or (docs.brief if docs is not None else "")
        if brief_drafted:                     # auto-brief: say so wherever the user looks
            report.warnings.append("the project chapters are written from a brief APRA drafted (you approved "
                                   "it) - check the facts about your project before submitting")
        if brief_text:                        # the chat editor uses it when drawing / rewriting later
            (out_dir / "brief.txt").write_text(("[AI-drafted brief, approved by the user]\n\n" if brief_drafted
                                                else "") + brief_text + ("\n\nResults:\n" + results.strip() if results.strip()
                                                             else ""), encoding="utf-8")
        if docs is not None and docs.sources:
            (out_dir / "project_documents.txt").write_text("\n".join(docs.sources), encoding="utf-8")
        if images:
            (out_dir / "images.json").write_text(json.dumps(images, indent=1, ensure_ascii=False), encoding="utf-8")
        trace = out_dir / "evidence_trace.md"
        trace.write_text(evidence_trace_markdown(report, refs) + "\n\n## Local files behind the references\n\n"
                         + "\n".join(f"[{i}] {r}" for i, r in enumerate(_references(report.papers), 1))
                         + "\n\nReference entries were read from each paper's first page; check them before "
                           "submission.\n", encoding="utf-8")

        # ---------------------------------------------------------------- QA and gates
        checks = quality_gates(report, files, formats, audit, wsum, bundle)
        g = report.gates

        report.output_paths = [str(p) for p in files.values()] + [str(trace), str(audit_path)]
        report_json = out_dir / "research_report.json"
        report_json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        (out_dir / "writing_log.json").write_text(json.dumps(
            {**wsum, "log": writing.get("log", [])}, indent=1, ensure_ascii=False), encoding="utf-8")
        n_chapters = (len(project_plan(outline, extra, chapters))
                      if request.task_type == TaskType.PROJECT_REPORT else None)
        cited = [e.title or e.filename for e in bib]
        (out_dir / "report_info.json").write_text(json.dumps(
            {"name": name, "report_id": report.report_id, "folder": str(out_dir), "title": request.user_question,
             "kind": request.task_type.value, "chapters": n_chapters, "template": preset, "papers": cited,
             "files": {k: str(v) for k, v in files.items()}}, indent=1, ensure_ascii=False), encoding="utf-8")
        qa_md = out_dir / "qa.md"
        qa_md.write_text(render_qa_markdown(checks, {k: v.value for k, v in g.model_dump().items()}),
                         encoding="utf-8")

        artifacts = [ArtifactRef(artifact_id=f"{report.report_id}:{fmt}", artifact_type=fmt, uri=str(p),
                                 size_bytes=p.stat().st_size) for fmt, p in files.items()]
        artifacts.append(ArtifactRef(artifact_id=report.report_id, artifact_type="research_report_json",
                                     uri=str(report_json), size_bytes=report_json.stat().st_size))
        failed_mandatory = any(c.mandatory and c.status == CheckStatus.FAILED for c in checks)
        result = TaskResult(
            task_id=contract.task_id, agent_name=AgentName.REPORT, subroutine_name=contract.subroutine_name,
            status=TaskStatus.PARTIAL if failed_mandatory else TaskStatus.COMPLETED,
            artifacts=artifacts, validation_results=checks, warnings=report.warnings,
            metrics={"papers": len(report.papers), "facts_presented": len(report.reported_blocks()),
                     "generated_blocks": len(report.generated_blocks()), "sections": len(report.sections),
                     "evidence_gate": audit.gate.value, "sentences_kept": wsum["sentences_kept"],
                     "sentences_dropped": wsum["sentences_dropped"]},
            quality_mode=request.quality_mode, reasoning_mode=request.reasoning_mode,
            versions={"verifier": audit.verifier_version, "template": preset, "writer": wsum["version"],
                      "llm": writing.get("llm", "")},
            completion_evidence={"qa": str(qa_md), "audit": str(audit_path), "release_ready": not report.is_draft})
        result = result.model_copy(update={"status": derive_status(contract, result)})
        self.log(f"Evidence gate: {audit.gate.value} | release ready: {not report.is_draft} | "
                 f"status: {result.status.value}")
        if report.is_draft:
            self.log("  blocking gates: " + ", ".join(report.gates.blocking("docx")))
        try:                                  # project memory: which report, which papers (Stage H)
            from apra.memory.research import log_report
            log_report(config.USER_ID, name=name, report_id=report.report_id, folder=str(out_dir),
                       kind=request.task_type.value, title=request.user_question,
                       project=short_project(project), chapters=n_chapters, template=preset, papers=cited,
                       files={k: str(v) for k, v in files.items()}, status=result.status.value)
        except Exception as e:                # noqa: BLE001 - the report itself is done; memory is a bonus
            self.log(f"(report not saved to memory: {str(e)[:100]})")
        self.report_name = name
        return report, result
