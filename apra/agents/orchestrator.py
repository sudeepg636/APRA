"""Agent 3 - Orchestrator (spec 5.3, 11, 38): deterministic LangGraph execution of a ResearchPlan.
(apra/agents/orchestrator.py with the other four agents; its task registry is apra/graph/tasks.py.)

    orch = Orchestrator()
    run = orch.run(plan, on_event=print)      # -> RunResult (status, outputs, trace, run folder)
    run = orch.resume(request_id)             # continue an interrupted run from its checkpoint

Graph:  START -> schedule -> execute -> schedule ... -> finish -> END

* schedule  picks the next queued step whose dependencies completed; a step whose dependency failed
            is BLOCKED (never run on missing input).
* execute   dispatches the step to its agent (graph/tasks.py), builds a TaskContract + TaskResult and
            lets derive_status decide - an agent saying "done" is not enough. Transient errors are
            retried up to the step's max_retries with the same model and modes. A step with
            on_partial="expand_retrieval" that ends PARTIAL makes the Orchestrator add one bounded
            recovery round (wider search -> new draft -> new verification).
* finish    sets the run status from the final step and writes trace.json.

Only references and small dicts live in graph state; task outputs are JSON files in
data/runs/<request_id>/. State is checkpointed (SQLite) after every node, so an interrupted run
resumes without repeating finished steps.
"""
from __future__ import annotations

import json
import operator
import sqlite3
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Callable, Dict, List, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from apra import config
from apra.graph.tasks import REGISTRY, Services, TaskContext, TaskOutput
from apra.schemas.common import AgentName, CheckStatus, QualityMode, TaskStatus, utc_now
from apra.schemas.plan import ResearchPlan
from apra.schemas.tasks import ArtifactRef, TaskContract, TaskResult, derive_status, should_retry

TRANSIENT = ("LLMError", "ConnectionError", "TimeoutError", "URLError", "ReadTimeout", "ConnectError")
DONE = ("completed", "partial", "failed", "blocked", "needs_human_review", "superseded")


class RunState(TypedDict, total=False):
    plan: dict
    tasks: List[dict]
    trace: Annotated[List[dict], operator.add]
    current: Optional[str]
    recovery_rounds: int
    status: str


@dataclass
class RunResult:
    request_id: str
    status: str
    run_dir: Path
    tasks: List[dict]
    trace: List[dict]
    outputs: Dict[str, Any] = field(default_factory=dict)

    @property
    def final(self) -> Optional[dict]:
        """The last step that produced output (the deliverable)."""
        for t in reversed(self.tasks):
            if t["status"] in ("completed", "partial", "needs_human_review") and t["step_id"] in self.outputs:
                return {"step": t, "data": self.outputs[t["step_id"]]}
        return None


def runs_dir() -> Path:
    return config.DATA_DIR / "runs"


class Orchestrator:
    def __init__(self, services: Optional[Services] = None, checkpoint_path: Optional[Path] = None, log=print):
        self.services = services or Services(log=log)
        self.log = log
        self.on_event: Callable[..., None] = lambda *a, **k: None
        path = Path(checkpoint_path or config.CHECKPOINT_DB_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        from langgraph.checkpoint.sqlite import SqliteSaver
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self.checkpointer = SqliteSaver(self._conn)
        g = StateGraph(RunState)
        g.add_node("schedule", self._schedule)
        g.add_node("execute", self._execute)
        g.add_node("finish", self._finish)
        g.add_edge(START, "schedule")
        g.add_conditional_edges("schedule", lambda s: "execute" if s.get("current") else "finish",
                                {"execute": "execute", "finish": "finish"})
        g.add_edge("execute", "schedule")
        g.add_edge("finish", END)
        self.graph = g.compile(checkpointer=self.checkpointer)

    def close(self) -> None:
        self._conn.close()

    # ---------------------------------------------------------------- public
    def run(self, plan: ResearchPlan, on_event: Optional[Callable[..., None]] = None) -> RunResult:
        self.on_event = on_event or self.on_event
        tasks = [{**s.model_dump(mode="json"), "status": "queued", "retries": 0, "task_id": "", "artifact": "",
                  "error": "", "seconds": 0.0, "details": ""} for s in plan.steps]
        state: RunState = {"plan": plan.model_dump(mode="json"), "tasks": tasks, "trace": [], "current": None,
                           "recovery_rounds": 0, "status": "running"}
        rid = plan.request.request_id
        self._dir(rid).mkdir(parents=True, exist_ok=True)
        (self._dir(rid) / "plan.json").write_text(plan.model_dump_json(indent=1), encoding="utf-8")
        out = self.graph.invoke(state, self._cfg(rid, len(tasks)))
        return self._result(rid, out)

    def resume(self, request_id: str, on_event: Optional[Callable[..., None]] = None) -> RunResult:
        """Continue an interrupted run; finished steps are not repeated."""
        self.on_event = on_event or self.on_event
        cfg = self._cfg(request_id, 12)
        snap = self.graph.get_state(cfg)
        if not snap.values:
            raise ValueError(f"no checkpoint for run {request_id}")
        if not snap.next:                                   # already finished
            return self._result(request_id, snap.values)
        for t in snap.values["tasks"]:                      # a step cut off mid-run is queued again
            if t["status"] == "running":
                t["status"] = "queued"
        self.graph.update_state(cfg, {"tasks": snap.values["tasks"], "current": None}, as_node="execute")
        out = self.graph.invoke(None, cfg)
        return self._result(request_id, out)

    def unfinished_runs(self) -> List[str]:
        out = []
        if runs_dir().exists():
            for d in sorted(runs_dir().iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
                if (d / "plan.json").exists() and not (d / "trace.json").exists():
                    out.append(d.name)
        return out

    # ---------------------------------------------------------------- nodes
    def _schedule(self, s: RunState) -> dict:
        tasks = [dict(t) for t in s["tasks"]]
        status = {t["step_id"]: t["status"] for t in tasks}
        trace = []
        for t in tasks:
            if t["status"] != "queued":
                continue
            deps = [status.get(d) for d in t["depends_on"]]
            if any(d in ("failed", "blocked") for d in deps):
                t["status"] = "blocked"
                t["details"] = "a step it depends on failed"
                status[t["step_id"]] = "blocked"
                trace.append(self._event("blocked", t))
                self.on_event("blocked", t)
                continue
            if all(d in ("completed", "partial", "needs_human_review", "superseded") for d in deps):
                return {"tasks": tasks, "current": t["step_id"], "trace": trace}
        return {"tasks": tasks, "current": None, "trace": trace}

    def _execute(self, s: RunState) -> dict:
        plan = ResearchPlan.model_validate(s["plan"])
        tasks = [dict(t) for t in s["tasks"]]
        t = next(x for x in tasks if x["step_id"] == s["current"])
        rid = plan.request.request_id
        run_dir = self._dir(rid)
        contract = TaskContract(
            request_id=rid, project_id=plan.request.project_id, agent_name=AgentName(t["agent"]),
            subroutine_name=t["subroutine"], task_type=plan.request.task_type.value,
            input_artifact_ids=[x["artifact"] for x in tasks if x["step_id"] in t["depends_on"] and x["artifact"]],
            completion_checks=t["completion_checks"], max_retries=t["max_retries"],
            quality_mode=plan.request.quality_mode, reasoning_mode=plan.request.reasoning_mode)
        t["task_id"], t["status"] = contract.task_id, "running"
        t["attempt"] = t.get("retries", 0) + 1
        self.on_event("start", t)
        started, t0 = utc_now(), time.time()
        inputs = {d: self._load(tasks, d) for d in t["depends_on"]}
        fn = REGISTRY.get((AgentName(t["agent"]), t["subroutine"]))
        try:
            if fn is None:
                raise LookupError(f"no task '{t['subroutine']}' for agent {t['agent']}")
            out: TaskOutput = fn(TaskContext(request=plan.request.model_dump(mode="json"), params=t["params"],
                                             inputs=inputs, run_dir=run_dir, services=self.services, log=self.log))
            result = self._result_of(contract, t, out, started)
            art = run_dir / f"{t['step_id']}.json"
            art.write_text(json.dumps(out.data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            t["artifact"] = str(art)
        except Exception as e:                              # noqa: BLE001 - a failing agent is a result, not a crash
            from apra.services.llm_service import format_ollama_error
            name, plain = type(e).__name__, format_ollama_error(e)
            result = TaskResult(task_id=contract.task_id, agent_name=contract.agent_name,
                                subroutine_name=t["subroutine"], status=TaskStatus.FAILED,
                                errors=[plain if plain.startswith("Cannot connect") else f"{name}: {str(e)[:400]}"], retryable=name in TRANSIENT,
                                error_code="ollama_unavailable" if name in TRANSIENT else "exception",
                                retry_count=t["retries"], started_at=started,
                                quality_mode=contract.quality_mode, reasoning_mode=contract.reasoning_mode)
            (run_dir / f"{t['step_id']}.error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        verdict = derive_status(contract, result)
        t["seconds"] = round(time.time() - t0, 1)
        (run_dir / f"{t['step_id']}.result.json").write_text(result.model_dump_json(indent=1), encoding="utf-8")
        t["details"] = "; ".join(c.details for c in result.validation_results if c.details)[:300] or \
            "; ".join(result.errors)[:300]
        trace = []
        recovery = s.get("recovery_rounds", 0)
        if verdict in (TaskStatus.FAILED, TaskStatus.PARTIAL) and should_retry(contract, result):
            t["retries"] += 1
            t["status"] = "queued"
            trace.append(self._event("retry", t, verdict.value))
            self.on_event("retry", t)
        elif (verdict == TaskStatus.PARTIAL and t.get("on_partial") == "expand_retrieval"
              and recovery < plan.max_recovery_rounds):
            t["status"] = "superseded"
            new = self._recovery_steps(tasks, t)
            tasks += new
            recovery += 1
            trace.append(self._event("recovery", t, f"added {[n['step_id'] for n in new]}"))
            self.on_event("recovery", t)
        else:
            t["status"] = verdict.value
            trace.append(self._event("done", t, verdict.value))
            self.on_event("done", t)
        return {"tasks": tasks, "trace": trace, "recovery_rounds": recovery, "current": None}

    def _finish(self, s: RunState) -> dict:
        tasks = s["tasks"]
        last = next((t for t in reversed(tasks) if t["status"] != "superseded"), tasks[-1])
        if any(t["status"] == "needs_human_review" for t in tasks):
            status = "needs_human_review"
        elif last["status"] == "completed" and all(t["status"] in ("completed", "superseded") for t in tasks):
            status = "completed"
        elif last["status"] in ("completed", "partial"):
            status = "partial"
        else:
            status = "failed"
        rid = s["plan"]["request"]["request_id"]
        trace = s.get("trace", []) + [{"at": utc_now(), "event": "finish", "status": status}]
        (self._dir(rid) / "trace.json").write_text(json.dumps({"status": status, "tasks": tasks, "trace": trace},
                                                              indent=1, ensure_ascii=False), encoding="utf-8")
        try:                                  # a display error must never fail a finished run
            self.on_event("finish", {"step_id": "run", "agent": "orchestrator", "status": status, "request_id": rid,
                                     "run_dir": str(self._dir(rid)), "details": "",
                                     "steps": len([t for t in tasks if t["status"] != "superseded"]),
                                     "seconds": round(sum(t.get("seconds") or 0 for t in tasks), 1)})
        except Exception as e:                # noqa: BLE001
            self.log(f"(finish event not shown: {str(e)[:80]})")
        return {"status": status, "trace": [trace[-1]]}

    # ---------------------------------------------------------------- helpers
    def _result_of(self, contract: TaskContract, t: dict, out: TaskOutput, started: str) -> TaskResult:
        failed = [c for c in out.checks if c.mandatory and c.status == CheckStatus.FAILED]
        status = TaskStatus.COMPLETED if not failed else TaskStatus.PARTIAL
        arts = [ArtifactRef(artifact_id=f"{contract.task_id}:{k}", artifact_type=k, uri=p) for k, p in out.files]
        if out.data is not None:
            arts.append(ArtifactRef(artifact_id=f"{contract.task_id}:output", artifact_type="task_output",
                                    uri=str(self._dir(contract.request_id) / f"{t['step_id']}.json")))
        return TaskResult(task_id=contract.task_id, agent_name=contract.agent_name, subroutine_name=t["subroutine"],
                          status=status, artifacts=arts, metrics=out.metrics, validation_results=out.checks,
                          warnings=out.warnings, retryable=out.retryable and status != TaskStatus.COMPLETED,
                          retry_count=t["retries"], started_at=started, quality_mode=contract.quality_mode,
                          reasoning_mode=contract.reasoning_mode)

    @staticmethod
    def _recovery_steps(tasks: List[dict], failed: dict) -> List[dict]:
        """Targeted retrieval round: a wider search, a new draft from it, a new verification."""
        by_id = {t["step_id"]: t for t in tasks}
        search = next(by_id[d] for d in failed["depends_on"] if by_id[d]["subroutine"] == "search")
        draft = next(by_id[d] for d in failed["depends_on"] if by_id[d]["subroutine"] == "compose_answer")
        n = max(int(t["step_id"][1:]) for t in tasks)
        ids = [f"s{n + 1}", f"s{n + 2}", f"s{n + 3}"]
        base = {"status": "queued", "retries": 0, "task_id": "", "artifact": "", "error": "", "seconds": 0.0,
                "details": "", "max_retries": 1, "on_partial": None}
        p = dict(search["params"])
        p["top_k"] = min(int(p.get("top_k", 6)) * 2, 14)
        p["papers"] = []                                    # widen to the whole library
        return [
            {**base, "step_id": ids[0], "agent": search["agent"], "subroutine": "search", "params": p,
             "depends_on": [], "completion_checks": ["passages_found"],
             "description": f"Targeted retrieval: wider search ({p['top_k']} passages, all papers)"},
            {**base, "step_id": ids[1], "agent": draft["agent"], "subroutine": "compose_answer",
             "params": draft["params"], "depends_on": [ids[0]], "completion_checks": ["answer_drafted"],
             "description": "Redraft the answer from the wider evidence"},
            {**base, "step_id": ids[2], "agent": failed["agent"], "subroutine": failed["subroutine"],
             "params": failed["params"], "depends_on": ids[:2], "completion_checks": failed["completion_checks"],
             "description": "Verify the new answer"},
        ]

    @staticmethod
    def _load(tasks: List[dict], step_id: str) -> Any:
        t = next(x for x in tasks if x["step_id"] == step_id)
        return json.loads(Path(t["artifact"]).read_text(encoding="utf-8")) if t["artifact"] else None

    @staticmethod
    def _event(kind: str, t: dict, info: str = "") -> dict:
        return {"at": utc_now(), "event": kind, "step": t["step_id"], "agent": t["agent"],
                "subroutine": t["subroutine"], "status": t["status"], "seconds": t.get("seconds", 0),
                "info": info or t.get("details", "")}

    @staticmethod
    def _dir(request_id: str) -> Path:
        return runs_dir() / request_id

    @staticmethod
    def _cfg(request_id: str, n_tasks: int) -> dict:
        return {"configurable": {"thread_id": f"run:{request_id}"}, "recursion_limit": 8 * (n_tasks + 6)}

    def _result(self, rid: str, state: dict) -> RunResult:
        outputs = {}
        for t in state["tasks"]:
            if t.get("artifact") and Path(t["artifact"]).exists():
                outputs[t["step_id"]] = json.loads(Path(t["artifact"]).read_text(encoding="utf-8"))
        return RunResult(request_id=rid, status=state.get("status", "running"), run_dir=self._dir(rid),
                         tasks=state["tasks"], trace=state.get("trace", []), outputs=outputs)
