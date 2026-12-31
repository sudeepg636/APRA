"""What each plan step does: (agent, subroutine) -> a function the Orchestrator dispatches.

A task function receives a TaskContext and returns a TaskOutput: the data it produced (saved to the
run folder as a JSON artifact, only its path goes into graph state), named checks, metrics and
warnings. It never decides its own final status - the Orchestrator does that with derive_status.
Agents are created lazily and shared within one run (one NLI model, one LLM client).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from apra.schemas.common import AgentName, CheckStatus
from apra.schemas.tasks import ValidationCheck


@dataclass
class TaskContext:
    request: dict                       # ResearchRequest as a dict
    params: dict
    inputs: Dict[str, Any]              # outputs of the steps this one depends on, by step id
    run_dir: Path
    services: "Services"
    log: Callable[..., None] = print


@dataclass
class TaskOutput:
    data: Any
    checks: List[ValidationCheck] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    files: List[Tuple[str, str]] = field(default_factory=list)      # (artifact type, path) of user files
    retryable: bool = False


def check(name: str, ok: bool, details: str = "", mandatory: bool = True) -> ValidationCheck:
    return ValidationCheck(name=name, status=CheckStatus.PASSED if ok else CheckStatus.FAILED,
                           details=details, mandatory=mandatory)


class Services:
    """Shared, lazily created agents/models for one run."""
    def __init__(self, llm=None, nli=None, retrieval=None, citation=None, report=None, log=print):
        self._llm, self._nli, self._retrieval, self._citation, self._report = llm, nli, retrieval, citation, report
        self.log = log

    @property
    def llm(self):
        if self._llm is None:
            from apra import config
            from report_agent.llm import OllamaLLM
            # same context size as the chat/router calls: a different num_ctx makes Ollama reload the model
            self._llm = OllamaLLM(config.model_for("analysis"), num_ctx=config.MODEL_CONTEXT, temperature=0.2)
        return self._llm

    @property
    def citation(self):
        if self._citation is None:
            from apra.agents.citation_agent import CitationAgent
            self._citation = CitationAgent(nli=self._nli)
        return self._citation

    @property
    def nli(self):
        return self._nli or self.citation.nli

    @property
    def retrieval(self):
        if self._retrieval is None:
            from apra.agents.retrieval_agent import RetrievalAgent
            self._retrieval = RetrievalAgent()
        return self._retrieval

    @property
    def report(self):
        if self._report is None:
            from apra.agents.report_generation import ReportGenerationAgent
            self._report = ReportGenerationAgent(citation_agent=self.citation, log=self.log)
        return self._report


# ------------------------------------------------------------------ Retrieval Agent
from contextlib import contextmanager


@contextmanager
def _diagrams(on):
    """The report's own choice of diagrams, for the length of one write."""
    from apra.config import settings
    old, settings.diagrams_enabled = settings.diagrams_enabled, bool(on)
    try:
        yield
    finally:
        settings.diagrams_enabled = old


def t_search(ctx: TaskContext) -> TaskOutput:
    p = ctx.params
    k = int(p.get("top_k", 6))
    queries = p.get("queries") or [p["query"]]
    if p.get("split_papers") and p.get("papers"):     # a comparison: every paper gets its own hits
        per = [ctx.services.retrieval.search(q, k, [f]) for q in queries for f in p["papers"]]
    else:
        per = [ctx.services.retrieval.search(q, k, p.get("papers") or None) for q in queries]
    passages, seen = [], set()
    for i in range(k):                                  # round-robin merge: each query contributes its best hits
        for hits in per:
            if i < len(hits) and hits[i].canonical_id not in seen and len(passages) < k + 2:
                seen.add(hits[i].canonical_id)
                passages.append(hits[i])
    data = [x.model_dump() for x in passages]
    papers = sorted({x.filename for x in passages})
    return TaskOutput(data=data, checks=[check("passages_found", bool(data), f"{len(data)} passages from {papers}")],
                      metrics={"passages": len(data), "papers": len(papers)})


def t_check_library(ctx: TaskContext) -> TaskOutput:
    p = ctx.params
    r = ctx.services.retrieval.check_library(p.get("papers") or [], int(p.get("min_papers", 1)))
    det = (f"{len(r['scope'])} paper(s) in scope" + (f"; not indexed: {r['missing']}" if r["missing"] else ""))
    return TaskOutput(data=r, checks=[check("papers_available", r["ok"], det)], metrics={"papers": len(r["scope"])})


# ------------------------------------------------------------------ Report Generation Agent
def _passages(ctx: TaskContext):
    from apra.reports.grounded_answer import passages_from
    lists = [(int(k[1:]), v) for k, v in ctx.inputs.items() if isinstance(v, list)]
    return passages_from(max(lists)[1] if lists else [])      # the latest search this step depends on


def t_compose_answer(ctx: TaskContext) -> TaskOutput:
    from apra.reports.grounded_answer import compose_answer
    passages = _passages(ctx)
    draft = compose_answer(ctx.params["question"], passages, ctx.services.llm, ctx.params.get("mode", "answer"),
                           ctx.params.get("context", ""))
    n = sum(len(x.split()) for x in draft.get("paragraphs", []))
    return TaskOutput(data=draft, checks=[check("answer_drafted", n >= 5, f"{n} words")], metrics={"words": n})


def t_summarize(ctx: TaskContext) -> TaskOutput:
    from apra.reports.summary_builder import summarize_paper
    paper = ctx.params.get("paper") or (ctx.inputs.get("s1", {}).get("scope") or [""])[0]
    if ctx.params.get("chat"):                 # the answer in the chat: verified facts, written to be read
        from apra.reports.summary_builder import chat_summary
        out = chat_summary(paper, short=bool(ctx.params.get("short")))
        return TaskOutput(data={"paper": paper, "chat": out["text"], "sources": out["sources"]},
                          checks=[check("summary_written", out["facts"] > 0, f"{out['facts']} verified facts")])
    text = summarize_paper(paper)
    path = ctx.run_dir / f"summary_{Path(paper).stem}.md"
    path.write_text(text, encoding="utf-8")
    ok = not text.startswith("No stored") and "SUMMARY" in text[:200]
    gate = "REJECTED" not in text
    return TaskOutput(data={"path": str(path), "paper": paper, "preview": text[:1500]},
                      checks=[check("summary_written", ok, str(path)),
                              check("evidence_gate", gate, "gate shown in the summary", mandatory=False)],
                      files=[("markdown", str(path))])


def t_compare(ctx: TaskContext) -> TaskOutput:
    from apra.reports.comparison_report import compare_all_papers
    text = compare_all_papers()
    path = ctx.run_dir / "comparison.md"
    path.write_text(text, encoding="utf-8")
    ok = len(text) > 500 and "failed" not in text[:200].lower()
    return TaskOutput(data={"path": str(path), "preview": text[:1500]},
                      checks=[check("comparison_written", ok, str(path))], files=[("markdown", str(path))])


def t_analyse(ctx: TaskContext) -> TaskOutput:
    """Stage I1: the research analysis over the papers in scope (all indexed papers when none are named)."""
    import json
    from dataclasses import asdict
    from datetime import datetime

    from apra import config
    from apra.analysis import analyse_library, render_markdown
    from apra.analysis.render import chat_summary
    from apra.reports.comparison_report import known_papers
    papers = list((ctx.inputs.get("s1") or {}).get("scope") or ctx.params.get("papers") or known_papers())
    nli = None
    try:
        nli = ctx.services.nli
    except Exception:                         # noqa: BLE001 - without NLI, contradictions use wording only
        pass
    analysis, _ = analyse_library(papers, log=ctx.services.log, nli=nli)
    md = render_markdown(analysis)
    path = ctx.run_dir / "analysis.md"
    path.write_text(md, encoding="utf-8")
    jpath = ctx.run_dir / "analysis.json"
    jpath.write_text(json.dumps(asdict(analysis), indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    keep = config.REPORTS_DIR / f"analysis_{datetime.now().strftime('%Y-%m-%d_%H%M')}.md"
    try:
        config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        keep.write_text(md, encoding="utf-8")
    except OSError:
        keep = path
    counts = {"papers": len(analysis.papers), "themes": len(analysis.themes),
              "comparable": len(analysis.comparable), "contradictions": len(analysis.contradictions),
              "reported_gaps": len(analysis.reported_gaps), "inferred_gaps": len(analysis.inferred_gaps),
              "experiments": len(analysis.experiments)}
    ok = bool(analysis.papers) and ("## 5. Research gaps" in md)
    return TaskOutput(data={"path": str(keep), "json": str(jpath), "preview": chat_summary(analysis),
                            "counts": counts},
                      checks=[check("analysis_written", ok, str(keep))],
                      files=[("markdown", str(keep)), ("json", str(jpath))], metrics=counts)


def report_stats(report) -> dict:
    from apra.reports.docx_export import in_document
    blocks = [b for i, s in enumerate(report.sections) if in_document(report, i) for b in s.blocks if b.kind != "note"]
    words = sum(len(b.text.split()) for b in blocks) + sum(len(" ".join(c for r in b.rows for c in r).split())
                                                           for b in blocks if b.kind == "table")
    return {"words": words, "sections": sum(1 for s in report.sections if s.part == "body"),
            "tables": sum(b.kind == "table" for b in blocks),
            "figures": sum(b.kind == "figure" for b in blocks),
            "list items": sum(b.kind in ("bullet", "numbered") for b in blocks),
            "photos": sum(b.kind == "gallery" for b in blocks)}


def t_write_report(ctx: TaskContext) -> TaskOutput:
    from apra.schemas import ResearchRequest, TaskType
    p = ctx.params
    kind = TaskType.PROJECT_REPORT if p.get("kind") == "project" else TaskType.LITERATURE_REVIEW
    scope = p.get("papers") or ctx.inputs.get("s1", {}).get("scope") or []
    req = ResearchRequest.from_settings(p["title"], kind, source_scope=scope)
    docs = None
    if p.get("documents") or p.get("brief"):
        from apra import config
        from apra.reports.project_docs import ProjectDocs
        files = [Path(f) if Path(f).is_absolute() else config.ROOT_DIR / f for f in p.get("documents", [])]
        docs = ProjectDocs.load(p.get("brief", ""), [f for f in files if f.is_file()])
    changes = p.get("detail_changes") or {}
    if changes:                               # the user said "the new coordinator is ...": keep it for later reports
        from apra.agents.report_generation import update_profile
        update_profile(changes)
    with _diagrams(p.get("diagrams", True)):
        report, result = ctx.services.report.write(
            req, brief=p.get("brief", ""), outline=p.get("outline", "phase1"), docs=docs,
            image_folder=Path(p["image_folder"]) if p.get("image_folder") else None, meta_overrides=changes,
            chapters=p.get("chapters"), brief_drafted=bool(p.get("brief_drafted")),
            template=p.get("template") or None)
    files = [(a.artifact_type, a.uri) for a in result.artifacts if a.artifact_type in ("docx", "pdf")]
    failed = [c.name for c in result.validation_results if c.mandatory and c.status == CheckStatus.FAILED]
    return TaskOutput(
        data={"report_id": report.report_id, "name": getattr(ctx.services.report, "report_name", report.report_id),
              "status": result.status.value, "files": files,
              "stats": report_stats(report), "warnings": [w for w in report.warnings if "picture" in w][:3],
              "gate": report.evidence_gate, "failed_checks": failed,
              "checks": [(c.name, c.status.value, c.details[:120]) for c in result.validation_results]},
        checks=[check("report_written", bool(files) and not failed,
                      f"{result.status.value}; failed: {failed}" if failed else result.status.value)],
        metrics=dict(result.metrics), files=files)


# ------------------------------------------------------------------ a report as agent steps (s2-s6)
# The same work as t_write_report, one Orchestrator step per stage: a failed step is retried or resumed alone.
# The verified facts are reloaded from the caches in each step that needs them (seconds, no model calls);
# what only one step makes (captions, the draft, the audit, the writing log) goes through the run folder.
def _job(ctx: TaskContext):
    """The report request and the author's documents, the same in every step of the run."""
    from apra.schemas import ResearchRequest, TaskType
    p = ctx.params
    kind = TaskType.PROJECT_REPORT if p.get("kind") == "project" else TaskType.LITERATURE_REVIEW
    s1 = ctx.inputs.get("s1") or (json.loads((ctx.run_dir / "s1.json").read_text(encoding="utf-8"))
                                  if (ctx.run_dir / "s1.json").exists() else {})   # later steps: s1's saved output
    scope = p.get("papers") or s1.get("scope") or []
    req = ResearchRequest.from_settings(p["title"], kind, source_scope=scope,
                                        **({"request_id": ctx.request["request_id"]} if ctx.request.get("request_id")
                                           else {}))
    docs = None
    if p.get("documents") or p.get("brief"):
        from apra import config
        from apra.reports.project_docs import ProjectDocs
        files = [Path(f) if Path(f).is_absolute() else config.ROOT_DIR / f for f in p.get("documents", [])]
        docs = ProjectDocs.load(p.get("brief", ""), [f for f in files if f.is_file()])
    return req, docs


def _images(ctx: TaskContext):
    return ctx.inputs["s2"].get("images") if "s2" in ctx.inputs else None


def t_caption_images(ctx: TaskContext) -> TaskOutput:
    req, _ = _job(ctx)
    p = ctx.params
    images = ctx.services.report.caption_images(req, Path(p["image_folder"]) if p.get("image_folder") else None, None)
    return TaskOutput(data={"images": images or []},
                      checks=[check("pictures_captioned", True, f"{len(images or [])} picture(s)")])


def t_verify_evidence(ctx: TaskContext) -> TaskOutput:
    req, docs = _job(ctx)
    ctx.services.report.check_request(req, ctx.params.get("brief", ""), ctx.params.get("outline", "phase1"), docs)
    bundle = ctx.services.report.evidence(req)
    facts = sum(len(v) for pe in bundle.papers.values() for v in pe.shown_dossier.values() if isinstance(v, list))
    return TaskOutput(data={"papers": list(bundle.papers), "claims_checked": len(bundle.ctx.results), "facts": facts},
                      checks=[check("evidence_verified", bool(bundle.papers),
                                    f"{len(bundle.papers)} paper(s), {facts} verified facts")],
                      metrics={"facts": facts, "claims_checked": len(bundle.ctx.results)})


def t_draft_report(ctx: TaskContext) -> TaskOutput:
    from apra.agents.report_generation import writing_log
    req, docs = _job(ctx)
    p, agent = ctx.params, ctx.services.report
    with _diagrams(p.get("diagrams", True)):
        bundle = agent.evidence(req)
        body, writer = agent.draft(req, bundle, p.get("brief", ""), "", _images(ctx), p.get("outline", "phase1"),
                                   docs, p.get("chapters"), p.get("template") or None)
    path = ctx.run_dir / "draft_body.json"
    path.write_text(body.model_dump_json(indent=1), encoding="utf-8")
    writing = writing_log(writer)
    return TaskOutput(data={"body": str(path), "writing": writing, "sections": len(body.sections)},
                      checks=[check("chapters_drafted", bool(body.sections),
                                    f"{len(body.sections)} sections; {writing['sentences_kept']} sentences kept, "
                                    f"{writing['sentences_dropped']} dropped")],
                      metrics={"sentences_kept": writing["sentences_kept"]})


def t_audit_report(ctx: TaskContext) -> TaskOutput:
    from apra.schemas.report import ResearchReport
    req, _ = _job(ctx)
    agent = ctx.services.report
    body = ResearchReport.model_validate_json(Path(ctx.inputs["s4"]["body"]).read_text(encoding="utf-8"))
    report, audit = agent.audit_body(req, body, agent.evidence(req))
    rp, ap = ctx.run_dir / "report_audited.json", ctx.run_dir / "citation_audit.json"
    rp.write_text(report.model_dump_json(indent=1), encoding="utf-8")
    ap.write_text(audit.model_dump_json(indent=1), encoding="utf-8")
    return TaskOutput(data={"report": str(rp), "audit": str(ap), "gate": audit.gate.value},
                      checks=[check("report_audited", True, f"evidence gate {audit.gate.value}")])


def t_render_report(ctx: TaskContext) -> TaskOutput:
    from apra.schemas.claims import CitationAudit
    from apra.schemas.report import ResearchReport
    req, docs = _job(ctx)
    p, agent = ctx.params, ctx.services.report
    changes = p.get("detail_changes") or {}
    if changes:                               # the user said "the new coordinator is ...": keep it for later reports
        from apra.agents.report_generation import update_profile
        update_profile(changes)
    report = ResearchReport.model_validate_json(Path(ctx.inputs["s5"]["report"]).read_text(encoding="utf-8"))
    audit = CitationAudit.model_validate_json(Path(ctx.inputs["s5"]["audit"]).read_text(encoding="utf-8"))
    with _diagrams(p.get("diagrams", True)):
        report, result = agent.render(req, report, audit, ctx.inputs["s4"]["writing"], agent.evidence(req),
                                      brief=p.get("brief", ""), images=_images(ctx), outline=p.get("outline", "phase1"),
                                      docs=docs, meta_overrides=changes, chapters=p.get("chapters"),
                                      brief_drafted=bool(p.get("brief_drafted")), template=p.get("template") or None)
    return _report_output(ctx, report, result)


def _report_output(ctx: TaskContext, report, result) -> TaskOutput:
    """What chat shows for a finished report (the same as t_write_report's)."""
    files = [(a.artifact_type, a.uri) for a in result.artifacts if a.artifact_type in ("docx", "pdf")]
    failed = [c.name for c in result.validation_results if c.mandatory and c.status == CheckStatus.FAILED]
    return TaskOutput(
        data={"report_id": report.report_id, "name": getattr(ctx.services.report, "report_name", report.report_id),
              "status": result.status.value, "files": files,
              "stats": report_stats(report), "warnings": [w for w in report.warnings if "picture" in w][:3],
              "gate": report.evidence_gate, "failed_checks": failed,
              "checks": [(c.name, c.status.value, c.details[:120]) for c in result.validation_results]},
        checks=[check("report_written", bool(files) and not failed,
                      f"{result.status.value}; failed: {failed}" if failed else result.status.value)],
        metrics=dict(result.metrics), files=files)


# ------------------------------------------------------------------ chat actions (one step each)
# shortcut: the action's handler lives in this process (request id -> function), so an action interrupted by a
# crash cannot be resumed - send the message again; move the handlers here if resuming them is ever needed.
PENDING_ACTIONS: Dict[str, Callable[[], str]] = {}


def t_action(ctx: TaskContext) -> TaskOutput:
    """Run the chat handler the assistant registered for this request (report edit, slides, ingest, memory...)."""
    fn = PENDING_ACTIONS.pop(ctx.request.get("request_id", ""), None)
    if fn is None:
        raise LookupError("this action cannot be resumed: send the message again")
    answer = fn() or ""
    return TaskOutput(data={"answer": answer},
                      checks=[check("answered", bool(answer.strip()), answer.strip().splitlines()[0][:120]
                                    if answer.strip() else "no answer")])


def t_write_document(ctx: TaskContext) -> TaskOutput:
    """Stage I1 documents (apra/documents): same output shape as t_write_report, so chat shows it the same way."""
    from apra.documents import get
    from apra.schemas import ResearchRequest, TaskType
    p = ctx.params
    scope = p.get("papers") or ctx.inputs.get("s1", {}).get("scope") or []
    req = ResearchRequest.from_settings(p["title"], TaskType.RESEARCH_DOCUMENT, source_scope=scope)
    docs = None
    if p.get("documents"):                    # the project paper: the user's own project documents
        from apra import config
        from apra.reports.project_docs import ProjectDocs
        files = [Path(f) if Path(f).is_absolute() else config.ROOT_DIR / f for f in p["documents"]]
        docs = ProjectDocs.load(p.get("brief", ""), [f for f in files if f.is_file()])
    kw = {"docs": docs} if docs is not None else {}
    with _diagrams(p.get("diagrams", True)):
        report, result = ctx.services.report.write_document(req, p["doc_type"], brief=p.get("brief", ""),
                                                            results=p.get("results", ""), **kw)
    files = [(a.artifact_type, a.uri) for a in result.artifacts if a.artifact_type in ("docx", "pdf")]
    failed = [c.name for c in result.validation_results if c.mandatory and c.status == CheckStatus.FAILED]
    return TaskOutput(
        data={"report_id": report.report_id, "name": getattr(ctx.services.report, "report_name", report.report_id),
              "document_type": get(p["doc_type"]).title, "status": result.status.value, "files": files,
              "chapters": [c for c, _ in get(p["doc_type"]).outline],
              "stats": report_stats(report), "warnings": report.warnings[:3], "gate": report.evidence_gate,
              "failed_checks": failed,
              "checks": [(c.name, c.status.value, c.details[:120]) for c in result.validation_results]},
        checks=[check("report_written", bool(files) and not failed,
                      f"{result.status.value}; failed: {failed}" if failed else result.status.value)],
        metrics=dict(result.metrics), files=files)


# ------------------------------------------------------------------ Citation and Evidence Agent
def t_verify_answer(ctx: TaskContext) -> TaskOutput:
    from apra.reports.grounded_answer import verify_answer
    passages = _passages(ctx)
    drafts = [(int(k[1:]), v) for k, v in ctx.inputs.items() if isinstance(v, dict) and "paragraphs" in v]
    draft = max(drafts, key=lambda kv: kv[0])[1]
    v = verify_answer(draft, passages, ctx.services.nli, [p.filename for p in passages])
    data = {"paragraphs": v.paragraphs, "removed": v.removed, "used": v.used, "status": v.status,
            "kept": v.kept, "cited_kept": v.cited_kept, "answered": v.answered,
            "passages": [p.__dict__ for p in passages]}
    ok = v.cited_kept > 0 or not v.answered
    return TaskOutput(data=data,
                      checks=[check("claims_verified", ok and v.nli_available,
                                    f"{v.cited_kept} cited sentences supported, {len(v.removed)} removed"
                                    + ("" if v.nli_available else "; NLI unavailable: NOT verified"))],
                      metrics={"supported": v.cited_kept, "removed": len(v.removed)})

from apra.agents.coordinator import ACTION_STEPS  # noqa: E402


REGISTRY: Dict[Tuple[AgentName, str], Callable[[TaskContext], TaskOutput]] = {
    (AgentName.RETRIEVAL, "search"): t_search,
    (AgentName.RETRIEVAL, "check_library"): t_check_library,
    (AgentName.REPORT, "compose_answer"): t_compose_answer,
    (AgentName.REPORT, "summarize"): t_summarize,
    (AgentName.REPORT, "compare"): t_compare,
    (AgentName.REPORT, "analyse"): t_analyse,
    (AgentName.REPORT, "write_document"): t_write_document,
    (AgentName.REPORT, "write_report"): t_write_report,
    (AgentName.REPORT, "caption_images"): t_caption_images,           # a report as agent steps
    (AgentName.CITATION, "verify_evidence"): t_verify_evidence,
    (AgentName.REPORT, "draft_report"): t_draft_report,
    (AgentName.CITATION, "audit_report"): t_audit_report,
    (AgentName.REPORT, "render_report"): t_render_report,
    **{(agent, sub): t_action for agent, sub, _ in ACTION_STEPS.values()},
    (AgentName.CITATION, "verify_answer"): t_verify_answer,
}
