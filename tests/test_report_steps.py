"""Orchestrator split (user, 2026-12-09): a report runs as agent steps - Retrieval, Report (pictures), Citation
(facts), Report (draft), Citation (audit), Report (render) - and what each step makes reaches the next one."""
from types import SimpleNamespace

from apra.agents.coordinator import Coordinator
from apra.agents.orchestrator import Orchestrator
from apra.graph.tasks import Services
from apra.schemas import TaskType
from apra.schemas.claims import CitationAudit, EvidenceGate
from apra.schemas.common import CheckStatus, TaskStatus
from apra.schemas.plan import Intent
from apra.schemas.report import ReportSection, ResearchReport
from apra.schemas.tasks import ArtifactRef, TaskResult, ValidationCheck

LIB = ["a.pdf", "b.pdf", "c.pdf"]


class FakeRetrieval:
    def check_library(self, papers=(), min_papers=1):
        return {"library": LIB, "scope": list(papers) or LIB, "missing": [], "ok": True}


class FakeReportAgent:
    """Records what each stage received; makes the smallest real objects the steps save and reload."""
    report_name = "Fake_Report"

    def __init__(self, tmp):
        self.tmp, self.seen = tmp, {}

    def check_request(self, req, brief, outline, docs=None):
        self.seen["checked"] = outline

    def caption_images(self, req, folder, images):
        return [{"path": str(folder / "p.png"), "caption": "A photo"}]

    def evidence(self, req):
        self.seen.setdefault("evidence_scope", []).append(list(req.source_scope))
        paper = SimpleNamespace(shown_dossier={"methodology": [{"text": "x"}, {"text": "y"}]})
        return SimpleNamespace(papers={f: paper for f in req.source_scope}, ctx=SimpleNamespace(results=[1, 2, 3]))

    def draft(self, req, bundle, brief, results, images, outline, docs, chapters, template):
        self.seen["draft_images"] = images
        body = ResearchReport(request_id=req.request_id, report_type=TaskType.PROJECT_REPORT, title="T",
                              sections=[ReportSection(heading="Introduction")])
        writer = SimpleNamespace(summary=lambda: {"sentences_kept": 5, "sentences_dropped": 1, "version": "w1",
                                                  "failed_sections": [], "fallback_sections": []},
                                 llm=SimpleNamespace(model="m"), logs=[])
        return body, writer

    def audit_body(self, req, body, bundle):
        self.seen["audited"] = body.title
        return body, CitationAudit(verifier_version="v", audit_completed=True, gate=EvidenceGate.VERIFIED_DRAFT)

    def render(self, req, report, audit, writing, bundle, **kw):
        self.seen.update(render_writing=writing["sentences_kept"], render_gate=audit.gate.value,
                         render_images=kw["images"])
        docx = self.tmp / "r.docx"
        docx.write_bytes(b"x")
        return report, TaskResult(task_id="T", agent_name="report", subroutine_name="render_report",
                                  status=TaskStatus.COMPLETED,
                                  artifacts=[ArtifactRef(artifact_id="r:docx", artifact_type="docx", uri=str(docx))],
                                  validation_results=[ValidationCheck(name="x", status=CheckStatus.PASSED)])


def test_report_runs_as_agent_steps(tmp_apra):
    (tmp_apra / "pics").mkdir()
    coord = Coordinator(llm=None, library=lambda: LIB, covers=lambda t: False, log=lambda *a: None,
                        relevance=lambda t, ps: {p: 0.6 for p in ps}, matcher=lambda *a, **k: None)
    intent = Intent(intent="project_report", request="report", topic="T", brief="A brief of the project " * 5,
                    papers=["a.pdf", "c.pdf"], image_folder=str(tmp_apra / "pics"))
    plan = coord.plan(intent)
    agent = FakeReportAgent(tmp_apra)
    events = []
    run = Orchestrator(Services(retrieval=FakeRetrieval(), report=agent, log=lambda *a: None),
                       checkpoint_path=tmp_apra / "ckpt.sqlite", log=lambda *a: None).run(
        plan, on_event=lambda kind, t: events.append((kind, t.get("agent"), t.get("subroutine"))))
    assert run.status == "completed", [(t["step_id"], t["status"]) for t in run.tasks]
    started = [(a, s) for k, a, s in events if k == "start"]
    assert started == [("retrieval", "check_library"), ("report", "caption_images"), ("citation", "verify_evidence"),
                       ("report", "draft_report"), ("citation", "audit_report"), ("report", "render_report")]
    # every step that reloads the facts sees the same papers (not the whole library)
    assert agent.seen["evidence_scope"] == [["a.pdf", "c.pdf"]] * 4
    assert agent.seen["draft_images"][0]["caption"] == "A photo" == agent.seen["render_images"][0]["caption"]
    assert agent.seen["render_writing"] == 5 and agent.seen["render_gate"] == "VERIFIED_DRAFT"
    assert run.final["data"]["files"] == [["docx", str(tmp_apra / "r.docx")]] or \
        run.final["data"]["files"] == [("docx", str(tmp_apra / "r.docx"))]


def test_chat_actions_run_through_the_orchestrator(tmp_apra):
    """User, 2026-12-09 ('i cant see the orchestrator'): report edits, slides, ingest, memory... are one-step
    Orchestrator runs, shown in the progress panel and logged in data/runs like the research runs."""
    from apra.chat.assistant import APRAAssistant
    from apra.graph.tasks import PENDING_ACTIONS
    bot = APRAAssistant.__new__(APRAAssistant)
    bot.orch = Orchestrator(Services(log=lambda *a: None), checkpoint_path=tmp_apra / "ckpt.sqlite",
                            log=lambda *a: None)
    bot.chat = SimpleNamespace(record=lambda *a: None)
    events = []
    t = bot._act(Intent(intent="report_edit", request="undo"), "undo", "report_edit", lambda: "Undone: x",
                 lambda kind, obj: events.append((kind, getattr(obj, "get", lambda k: None)("agent"))))
    assert t.answer == "Undone: x" and t.route == "report_edit" and t.run.status == "completed"
    assert [k for k, _ in events] == ["plan", "start", "done", "finish"]
    assert ("start", "report") in events and ("finish", "orchestrator") in events
    assert (t.run.run_dir / "s1.json").exists() and not PENDING_ACTIONS     # logged; the handler is not kept

    def broken():
        raise RuntimeError("disk full")
    t = bot._act(Intent(intent="memory", request="remember x"), "remember x", "memory", broken)
    assert t.run.status == "failed" and "disk full" in t.answer and not PENDING_ACTIONS   # said, not crashed
