"""APRA chat: the Coordinator plans, the Orchestrator runs the agents, the chat agent handles the rest."""
from __future__ import annotations

import json
import os

from apra import config

AGENT_LABEL = {"retrieval": "Retrieval Agent", "report": "Report Generation Agent", "citation": "Citation Agent",
               "coordinator": "Coordinator Agent", "orchestrator": "Orchestrator Agent"}
O = "  [Orchestrator]"                    # Agent 3: every line below comes from it (apra/agents/orchestrator.py)


def _agent(name: str) -> str:
    return AGENT_LABEL.get(name, name)


def _event(kind, obj) -> None:
    if kind == "intent":
        print(f"  [Coordinator] intent: {obj.intent.replace('_', ' ')} ({obj.method})")
    elif kind == "plan":
        print("  [Coordinator] plan for the Orchestrator:\n  " + obj.describe().replace("\n", "\n  "))
    elif kind == "start":
        att = obj.get("attempt", 1)
        print(f"{O} step {obj['step_id']} -> {_agent(obj['agent'])}: {obj['description']}"
              + (f" (attempt {att} of {obj.get('max_retries', 0) + 1})" if att > 1 else "") + " ...", flush=True)
    elif kind == "done":
        mark = {"completed": "done", "partial": "PARTIAL", "failed": "FAILED"}.get(obj["status"], obj["status"])
        print(f"{O} step {obj['step_id']} {mark} ({obj['seconds']} s)"
              f"{': ' + obj['details'][:140] if obj['details'] else ''}")
    elif kind == "retry":
        print(f"{O} step {obj['step_id']} failed ({obj['details'][:120]}) -> retry "
              f"{obj['retries']} of {obj['max_retries']}")
    elif kind == "recovery":
        print(f"{O} step {obj['step_id']}: not enough support ({obj['details'][:100]}) -> adding a targeted "
              "retrieval round")
    elif kind == "blocked":
        print(f"{O} step {obj['step_id']} -> {_agent(obj['agent'])}: BLOCKED (a step it depends on failed)")
    elif kind == "finish":
        print(f"{O} run {obj['status']}: {obj['steps']} step(s), {obj['seconds']} s of agent work "
              f"(checkpoints + trace: {obj['run_dir']})")


def _confirm(plan) -> bool:
    ans = input(f"  This takes about {plan.estimated_minutes:.0f} min. Run it? [Y/n] ").strip().lower()
    return ans in ("", "y", "yes")


def main() -> None:
    config.ensure_dirs()
    from apra.chat import sessions
    from apra.chat.agent import ChatAgent
    from apra.cli.doctor import checks, explain, problems
    from apra.chat.assistant import APRAAssistant

    # every start is a new conversation (APRA_THREAD_ID pins one, for tests and scripted checks)
    session = sessions.start(os.getenv("APRA_THREAD_ID") or None)
    bot = APRAAssistant(chat=ChatAgent(thread_id=session))
    print("===================================")
    print("   APRA - Agentic Research Assistant")
    print("===================================")
    print("Model:", config.model_for("chat"), "| Quality:", config.settings.quality_mode)
    print("Ask about your papers, ask for a summary / comparison / research gaps / a report,")
    print("edit a report, or just chat. Research tasks are planned and run by the agents.")
    print(f"\nSession {session} (new conversation). /sessions lists earlier ones, /open <n> continues one.")
    print("Commands: /sessions  /open <n>  /new  /mode auto|research|chat  /plan  /trace  /runs  /resume <id>  "
          "/debug on|off  /clear  /exit")
    print("One message only: start with ?? to answer from your papers, !! for general chat.")
    found = problems(checks())
    if found:
        print("\n" + found)
    unfinished = bot.orch.unfinished_runs()
    if unfinished:
        print(f"Unfinished runs (resume with /resume <id>): {', '.join(unfinished[:3])}")

    try:
        while True:
            label = "" if bot.mode == "auto" else f" [{bot.mode}]"
            user_input = input(f"\nYou{label}: ").strip()
            command = user_input.lower()
            if command.startswith("/"):
                user_input = user_input.rstrip("\\/.;, ")
                command = user_input.lower()
            from apra.chat.prompt_screen import screen
            if command in ["/exit", "exit", "quit"] or (len(command.split()) == 1 and screen(command).kind == "exit"
                                                        and command not in ("bye", "close")):   # 'exiyt' too
                print("APRA stopped.")
                break
            if not user_input:
                continue
            if command.startswith("/debug"):
                if command in ("/debug on", "/debug off"):
                    bot.debug = command == "/debug on"
                print(f"Debug mode is {'ON' if bot.debug else 'OFF'}.")
                continue
            if command == "/sessions":
                print(sessions.listing())
                continue
            if command == "/new" or command.startswith("/open"):
                parts = user_input.split()
                sid = sessions.new_id() if command == "/new" else (sessions.find(parts[1]) if len(parts) == 2 else None)
                if not sid:
                    print("Usage: /open <number or session id>  (see /sessions)")
                    continue
                bot.chat.thread_id = sessions.start(sid)
                bot.pending = bot.pending_discovery = bot.last = bot.last_question = None
                if command == "/new":
                    print(f"New session {sid}.")
                    continue
                print(f"Continuing session {sid}. Last messages:")
                for role, text in bot.chat.history(4):
                    print(f"  {'You' if role == 'user' else 'APRA'}: {text[:200].replace(chr(10), ' ')}")
                print(sessions.describe(sid))
                continue
            if command == "/clear":
                bot.chat.clear()
                print("Conversation memory cleared.")
                continue
            if command == "/plan":
                t = bot.last
                print(t.plan.describe() if t and t.plan else "No plan yet (the last message did not need one).")
                continue
            if command == "/trace":
                t = bot.last
                if t and t.run:
                    print(f"  Orchestrator trace of run {t.run.run_dir.name if hasattr(t.run.run_dir, 'name') else ''}:")
                    for s in t.run.tasks:
                        print(f"  {s['step_id']}  {_agent(s['agent']):24} {s['subroutine']:16} {s['status']:10} "
                              f"{s['seconds']} s, retries {s['retries']}  {s['details'][:90]}")
                    print(f"  run status: {t.run.status} | files: {t.run.run_dir}")
                else:
                    print("No run yet.")
                continue
            if command == "/runs":
                root = config.DATA_DIR / "runs"
                runs = sorted(root.glob("*/plan.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:8] \
                    if root.exists() else []
                for p in runs:
                    tr = p.parent / "trace.json"
                    st = json.loads(tr.read_text(encoding="utf-8"))["status"] if tr.exists() else "unfinished"
                    q = json.loads(p.read_text(encoding="utf-8"))["request"]["user_question"]
                    print(f"  {p.parent.name}  {st:18} {q[:70]}")
                if not runs:
                    print("No runs yet.")
                continue
            if command.startswith("/resume"):
                parts = user_input.split()
                if len(parts) != 2:
                    print("Usage: /resume <run id>  (see /runs)")
                    continue
                try:
                    turn = bot.resume(parts[1], on_event=_event)
                    print("\n" + turn.answer)
                except Exception as e:      # noqa: BLE001
                    print(f"Could not resume: {explain(e)}")
                continue
            sessions.name(user_input)
            try:
                print()
                turn = bot.ask(user_input, confirm=_confirm, on_event=_event)
                print("\n========== APRA ==========\n")
                print(turn.answer)
                print("\n==========================")
            except KeyboardInterrupt:
                print("\nInterrupted. A research run can be continued with /resume <id> (see /runs).")
            except Exception as error:      # noqa: BLE001 - keep the chat alive
                print("\n" + explain(error))
    finally:
        bot.close()


if __name__ == "__main__":
    main()
