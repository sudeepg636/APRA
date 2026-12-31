"""Stage S3: end-to-end smoke test. `python main.py smoke` (about 5 min) / `python main.py smoke --full` (+ a
document, about 10 more).

Runs APRA's main features through the real assistant, models and index, and prints PASS / WARN / FAIL per
feature. Memory, chat thread and outputs go to a throwaway folder: the user's memory, conversations and
reports are not touched (the library and index are only read). WARN = an outside service refused (search
engines, scholarly APIs), not an APRA fault. Exit code 1 when anything FAILs.
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import time
from pathlib import Path

# before apra.config is imported: everything APRA writes goes to the throwaway folder
TMP = Path(tempfile.mkdtemp(prefix="apra_smoke_"))
REAL_OUTPUTS = Path(os.getenv("APRA_OUTPUT_DIR", Path(__file__).resolve().parents[2] / "outputs"))
os.environ["APRA_MEMORY_DB"] = str(TMP / "memory.sqlite")
os.environ["APRA_CHECKPOINT_DB"] = str(TMP / "checkpoints.sqlite")
os.environ["APRA_OUTPUT_DIR"] = str(TMP / "outputs")
os.environ["APRA_THREAD_ID"] = "smoke"

from apra import config  # noqa: E402

RESULTS: list = []


class Warn(Exception):
    """An outside service refused: reported as WARN."""


def check(name: str):
    def wrap(fn):
        def run(*a):
            t, out = time.time(), io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    detail = fn(*a) or ""
                status = "PASS"
            except Warn as e:
                status, detail = "WARN", str(e)
            except AssertionError as e:
                status, detail = "FAIL", str(e) or "check failed"
            except Exception as e:             # noqa: BLE001 - a crash is a FAIL with its message
                status, detail = "FAIL", f"{type(e).__name__}: {str(e)[:150]}"
            RESULTS.append((name, status, round(time.time() - t), detail, out.getvalue()[-1500:]))
            print(f"  {status:4}  {name:34} {RESULTS[-1][2]:4} s  {detail[:90]}", flush=True)
        return run
    return wrap


# ------------------------------------------------------------------ setup
@check("Ollama and models")
def models():
    import ollama
    have = {m.model for m in ollama.list().models}
    need = {config.model_for("chat"), config.model_for("router"), config.EMBEDDING_MODEL}
    missing = [m for m in need if m not in have and f"{m}:latest" not in have]
    assert not missing, "not pulled: " + ", ".join(missing) + " (ollama pull <name>)"
    return ", ".join(sorted(need))


@check("Paper index")
def index():
    from apra.storage.chroma_store import get_collection
    from apra.storage.evidence_store import get_evidence_store
    n, papers = get_collection().count(), list(get_evidence_store().list_stored_filenames())
    assert n and papers, "no papers indexed (python main.py rag -> ingest)"
    return f"{len(papers)} papers, {n} chunks"


@check("NLI model (citation checks)")
def nli():
    from apra.verification.nli import NLIVerifier
    assert NLIVerifier(device="cpu")._load(), "the NLI model did not load"


# ------------------------------------------------------------------ chat features
def turn(bot, text):
    return bot.ask(text, confirm=lambda plan: True)


@check("Help")
def help_(bot):
    t = turn(bot, "help")
    assert t.route == "help" and "help papers" in t.answer, t.answer[:120]


@check("List papers")
def list_(bot):
    t = turn(bot, "which papers do I have")
    assert ".pdf" in t.answer, t.answer[:120]


@check("Paper question (cited, NLI-checked)")
def paper_q(bot):
    from apra.storage.evidence_store import get_evidence_store
    fn = sorted(get_evidence_store().list_stored_filenames())[0]
    t = turn(bot, f"what problem does the paper {fn} address?")
    assert t.route == "orchestrator" and t.run is not None, f"route {t.route}: {t.answer[:100]}"
    assert t.run.status in ("completed", "partial"), f"run {t.run.status}"
    return f"{fn}: run {t.run.status}, {'cited' if 'Sources:' in t.answer else 'no supported sentence'}"


@check("Memory save and recall")
def memory(bot):
    turn(bot, "remember that my favourite colour is teal")
    t = turn(bot, "what is my favourite colour?")
    assert "teal" in t.answer.lower(), t.answer[:120]


@check("General chat")
def chat(bot):
    t = turn(bot, "explain recursion in python briefly")
    assert t.route == "chat" and len(t.answer.split()) > 15, f"{t.route}: {t.answer[:100]}"


@check("Ideas + 'expand idea 2' follow-up")
def ideas(bot):
    from apra.chat.followup import list_items
    t = turn(bot, "give project ideas on IoT security for a mini project")
    items = list_items(t.answer)
    assert len(items) >= 3, f"no numbered list: {t.answer[:100]}"
    t2 = turn(bot, "expand idea 2")
    assert t2.route == "chat" and len(t2.answer.split()) > 80, f"{t2.route}: {t2.answer[:100]}"
    return f"{len(items)} ideas; expanded item 2 ({len(t2.answer.split())} words)"


@check("Save answer to a file")
def save(bot):
    t = turn(bot, "save this in a md file")
    files = list((TMP / "outputs" / "notes").glob("*.md"))
    assert files, t.answer[:120]
    return files[0].name


@check("Web search")
def web(bot):
    t = turn(bot, "who is the ceo of anthropic")
    assert t.route == "web", f"route {t.route}"
    if "could not get any web results" in t.answer:
        raise Warn("search engines refused (rate limit) - try later")
    assert "http" in t.answer, t.answer[:120]


@check("Paper discovery (search only)")
def discover(bot):
    t = turn(bot, "find papers on retrieval augmented generation")
    shortlist = bot.pending_discovery
    turn(bot, "cancel")
    if shortlist is None or not shortlist.shortlist:
        raise Warn("no shortlist (scholarly APIs unreachable?): " + t.answer[:80])
    return f"{len(shortlist.shortlist)} papers shortlisted, nothing downloaded"


@check("Plagiarism check (offline)")
def plagiarism():
    from apra.schemas.report import ResearchReport
    from apra.verification.similarity import check_report
    found = sorted(REAL_OUTPUTS.glob("reports/*/research_report.json"), key=lambda p: p.stat().st_mtime)
    if not found:
        raise Warn("no report written yet to check")
    r = ResearchReport.model_validate_json(found[-1].read_text(encoding="utf-8"))
    res = check_report(r, log=lambda *a: None)            # reads the report, writes nothing
    assert res.sentences > 0, "no sentences judged"
    return f"{found[-1].parent.name}: index {res.index}% ({', '.join(res.passes)})"


@check("Write a document (annotated bibliography)")
def document(bot):
    t = turn(bot, "write an annotated bibliography on retrieval augmented generation")
    assert t.run is not None and t.run.status in ("completed", "partial"), f"{t.route}: {t.answer[:120]}"
    docx = list((TMP / "outputs").rglob("*.docx"))
    assert docx, "no DOCX written"
    return docx[0].name


def main() -> None:
    full = "--full" in sys.argv
    print(f"APRA smoke test ({'full' if full else 'quick; --full adds a document'}). Throwaway data: {TMP}\n")
    models()
    index()
    nli()
    from apra.chat.agent import ChatAgent
    from apra.chat.assistant import APRAAssistant
    with contextlib.redirect_stdout(io.StringIO()):
        bot = APRAAssistant(chat=ChatAgent(thread_id="smoke"), log=lambda *a: None)
    for step in (help_, list_, paper_q, memory, chat, ideas, save, web, discover):
        step(bot)
    plagiarism()
    if full:
        document(bot)
    if hasattr(bot, "close"):
        bot.close()
    counts = {s: sum(1 for r in RESULTS if r[1] == s) for s in ("PASS", "WARN", "FAIL")}
    lines = ["# APRA smoke test", "", f"{counts['PASS']} passed, {counts['WARN']} warnings, {counts['FAIL']} failed", "",
             "| Feature | Result | Seconds | Detail |", "|---|---|---|---|"]
    lines += [f"| {n} | {s} | {sec} | {d} |" for n, s, sec, d, _ in RESULTS]
    for n, s, _, d, out in RESULTS:
        if s == "FAIL" and out.strip():
            lines += ["", f"## {n}: output before the failure", "", "```", out.strip(), "```"]
    report = TMP / "smoke_report.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{counts['PASS']} passed, {counts['WARN']} warnings, {counts['FAIL']} failed. Report: {report}")
    sys.exit(1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
