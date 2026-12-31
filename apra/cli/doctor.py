"""Stage S4: startup check and plain-language errors.

`python main.py doctor` checks what APRA needs and says how to fix what is missing; chat and the menu run
the same check at start and print only the problems. explain(error) turns an exception into one line the
user can act on and keeps the traceback in logs/errors.log (no Python traceback on screen).
"""
from __future__ import annotations

import re
import socket
import traceback
from datetime import datetime
from typing import List, Tuple

from apra import config

Check = Tuple[str, bool, str, bool]          # (what, ok, detail or fix, required)


def checks() -> List[Check]:
    """Fast (a few seconds): no model is loaded."""
    out: List[Check] = []
    try:
        import ollama
        have = {m.model for m in ollama.list().models}
        out.append(("Ollama is running", True, "", True))
        for role in ("chat", "router", "document"):
            m = config.model_for(role)
            ok = m in have or f"{m}:latest" in have
            out.append((f"model {m} ({role})", ok, "" if ok else f"run: ollama pull {m}", True))
        m = config.EMBEDDING_MODEL
        ok = m in have or f"{m}:latest" in have
        out.append((f"embedding model {m}", ok, "" if ok else f"run: ollama pull {m}", True))
    except Exception:                          # noqa: BLE001 - not running / not installed
        out.append(("Ollama is running", False, "start the Ollama app (or run: ollama serve); install it from "
                    "https://ollama.com if it is missing", True))
    try:
        from apra.storage.evidence_store import get_evidence_store
        n = len(list(get_evidence_store().list_stored_filenames()))
        out.append(("papers indexed", n > 0, f"{n} papers" if n else
                    "put PDFs in research_library\\papers, then type 'ingest the new pdfs' in chat", False))
    except Exception as e:                     # noqa: BLE001
        out.append(("paper index readable", False, f"{type(e).__name__}: {str(e)[:100]}", True))
    from apra.tools.documents import ocr
    out.append(("Tesseract OCR (scanned PDFs)", ocr.available(), "" if ocr.available() else
                "scanned pages are skipped; install: winget install UB-Mannheim.TesseractOCR", False))
    try:                                       # the report engine's own finders (also look in Program Files)
        from report_agent.build import find_soffice
        from report_agent.diagrams import find_dot, find_mmdc
        tools = [("LibreOffice (PDF of reports)", find_soffice(), "reports are DOCX only; install: winget install "
                  "TheDocumentFoundation.LibreOffice"),
                 ("Graphviz (architecture diagrams)", find_dot(), "diagrams are skipped; install: winget install "
                  "Graphviz.Graphviz"),
                 ("Mermaid CLI (flowcharts)", find_mmdc(), "flowcharts are skipped; install Node.js (winget install "
                  "OpenJS.NodeJS), then: npm install -g @mermaid-js/mermaid-cli")]
        out += [(w, bool(path), "" if path else fix, False) for w, path, fix in tools]
    except ImportError:
        out.append(("report engine", False, "run: pip install -e packages\\report_agent", True))
    try:
        socket.create_connection(("api.openalex.org", 443), timeout=3).close()
        out.append(("internet", True, "", False))
    except OSError:
        out.append(("internet", False, "offline: web search, paper discovery and the online plagiarism check "
                    "will not work", False))
    return out


def problems(results: List[Check]) -> str:
    """Only what is wrong, one line each with its fix; '' when all is well."""
    bad = [(w, fix, req) for w, ok, fix, req in results if not ok]
    if not bad:
        return ""
    lines = ["Startup check:"]
    lines += [f"  {'PROBLEM' if req else 'note'}: {w} - {fix}" for w, fix, req in bad]
    if any(req for _, _, req in bad):
        lines.append("  APRA cannot answer until the problems are fixed. Check again: python main.py doctor")
    return "\n".join(lines)


def explain(error: BaseException) -> str:
    """One line the user can act on; the traceback goes to logs/errors.log."""
    log = config.LOG_DIR / "errors.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S}\n")
            f.write("".join(traceback.format_exception(type(error), error, error.__traceback__)))
    except OSError:
        pass
    msg = str(error)
    low = msg.lower()
    if re.search(r"10061|connection refused|failed to connect|localhost:11434|connecterror", low + type(error).__name__.lower()):
        text = "Ollama is not running. Start the Ollama app (or run: ollama serve) and try again."
    elif re.search(r"model ['\"]?[\w.:-]+['\"]? not found|pull model", low):
        m = re.search(r"model ['\"]?([\w.:-]+)", msg)
        text = f"A model is not downloaded. Run: ollama pull {m.group(1) if m else '<model>'}"
    elif "context length" in low or "too long" in low:
        text = ("The conversation is too long for the model. Type /new for a fresh conversation, or ask in a "
                "shorter message.")
    elif isinstance(error, PermissionError):
        f = getattr(error, "filename", "") or ""
        text = (f"Cannot write {f or 'a file'}: it is open in another program (Word, a PDF viewer?). Close it "
                f"and try again.")
    elif isinstance(error, FileNotFoundError):
        text = f"File or folder not found: {getattr(error, 'filename', '') or msg}"
    elif re.search(r"ratelimit|rate limit|429|too many requests", low):
        text = "A search service is refusing requests (rate limit). Wait a few minutes and try again."
    elif re.search(r"timed? ?out|timeout", low):
        text = "A service did not answer in time (the model may still be loading). Try again."
    else:
        text = f"Something went wrong: {type(error).__name__}: {msg[:300]}"
    return f"{text}\n(details: {log})"


def main() -> None:
    results = checks()
    print("APRA startup check\n")
    for w, ok, detail, req in results:
        print(f"  {'OK     ' if ok else ('PROBLEM' if req else 'note   ')}  {w}{'  - ' + detail if detail else ''}")
    bad = [r for r in results if not r[1] and r[3]]
    print("\nAll required parts are ready." if not bad else "\nFix the PROBLEM lines, then run this again.")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
