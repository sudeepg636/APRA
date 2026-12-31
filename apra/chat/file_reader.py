"""Answer questions about a file or folder the user names by path ("what is in C:\\...\\README.md",
"summarise C:\\notes\\idea.docx", "what files are in C:\\SG\\APRA\\images").

Read-only, and only paths the user typed. Text-like files, .docx and .pdf are read as text; a large file
is cut into passages and the ones that match the question are used; pictures go to the vision model;
a folder is listed. The model answers from that content only.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from apra import config

TEXT_SUFFIXES = {".txt", ".md", ".rst", ".py", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs",
                 ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".csv", ".log", ".html", ".css", ".xml", ".sql",
                 ".bat", ".ps1", ".sh", ".tex", ".bib", ".ipynb"}
DOC_SUFFIXES = {".docx", ".pdf"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
MAX_BYTES = 20 * 1024 * 1024
CONTEXT_CHARS = 6000             # fits MODEL_CONTEXT 4096 tokens with the question and the answer

SYSTEM = ("You answer a question about one file or folder of the user's, using ONLY the content given. Be "
          "specific: quote names, numbers and headings from it. If the content does not answer the question, say "
          "what the file does contain instead. Do not invent content. No citations or source lists.")


def find_paths(text: str) -> List[Path]:
    """Existing files/folders named in the text (longest match first, so paths with spaces work)."""
    out: List[Path] = []
    for m in re.finditer(r"[A-Za-z]:[\\/]", text):
        rest = text[m.start():]
        cands = [rest[:i].rstrip(" .,;:)'\"?") for i in range(len(rest), 2, -1)
                 if i == len(rest) or rest[i] in " ,;?\"')\n"]
        hit = next((Path(c) for c in cands if c and Path(c).exists()), None)
        if hit and hit not in out:
            out.append(hit)
    return out


def named_paths(text: str) -> List[str]:
    """Every path-looking token, existing or not (to report the ones that are missing)."""
    return [p.rstrip(" .,;:)'\"?") for p in re.findall(r"[A-Za-z]:[\\/][^\s\"'<>|,;?]*", text)]


def read_any(path: Path) -> str:
    suf = path.suffix.lower()
    if suf in DOC_SUFFIXES:
        from apra.reports.project_docs import read_text
        return read_text(path)
    if suf == ".ipynb":
        import json
        nb = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return "\n\n".join("".join(c.get("source", [])) for c in nb.get("cells", []))
    return path.read_text(encoding="utf-8", errors="replace")


def folder_listing(folder: Path, limit: int = 60) -> str:
    items = sorted(folder.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    lines = [f"{'[folder] ' if p.is_dir() else ''}{p.name}"
             + (f"  ({p.stat().st_size // 1024} KB)" if p.is_file() else "") for p in items[:limit]]
    more = f"\n... and {len(items) - limit} more" if len(items) > limit else ""
    return f"{folder} contains {len(items)} item(s):\n" + "\n".join(lines) + more


def _context(text: str, question: str) -> str:
    if len(text) <= CONTEXT_CHARS:
        return text
    from apra.reports.project_docs import ProjectDocs, chunk_text
    chunks = chunk_text(text, "file")
    docs = ProjectDocs(chunks=chunks)
    # sections whose heading contains a phrase of the question come first ("stage f" -> "## Stage F (...)");
    # the word search alone drops one-letter words and would treat every "Stage" section alike
    words = re.findall(r"[a-z0-9]+", question.lower())
    phrases = {f"{a} {b}" for a, b in zip(words, words[1:])}
    named = [c for c in chunks if any(re.search(rf"\b{re.escape(p)}\b", c.heading.lower()) for p in phrases)]
    head = text[:1200]
    parts, size = [head], len(head)
    for c in named + [c for c in docs.search(question, k=8) if c not in named]:
        piece = f"[{c.heading}]\n{c.text}" if c.heading else c.text
        if c.text[:200] in head or size + len(piece) > CONTEXT_CHARS:
            continue
        parts.append(piece)
        size += len(piece)
    return "\n\n...\n\n".join(parts)


def answer_about_files(text: str, llm=None, vision_llm=None) -> str:
    paths = find_paths(text)
    if not paths:
        missing = named_paths(text)
        return (f"I cannot find {missing[0]}. Check the path (copy it from Explorer's address bar) and send it "
                "again." if missing else "Give me the full path of the file or folder, e.g. C:\\SG\\notes.txt.")
    question = text
    for p in paths:
        question = question.replace(str(p), " ").replace(str(p).replace("\\", "/"), " ")
    question = re.sub(r"\s+", " ", question).strip(" ,.:")
    if len(question.split()) < 2 or re.fullmatch(r"(?i)(read|open|show|check|see|look at|what is in|what's in)"
                                                 r"( this| the file| file)?", question):
        question = "Summarise what this contains: its purpose and main points."
    answers = [_answer_one(p, question, llm, vision_llm) for p in paths[:3]]
    return "\n\n".join(answers)


def _answer_one(path: Path, question: str, llm, vision_llm) -> str:
    if path.is_dir():
        listing = folder_listing(path)
        if re.search(r"(?i)\b(list|which|what) (files|items)\b|\bwhat('s| is) in\b|\bcontents?\b", question) or \
                question.startswith("Summarise what this contains"):
            return listing
        return _ask(llm, f"Folder listing:\n{listing}\n\nQuestion: {question}", listing)
    suf = path.suffix.lower()
    if path.stat().st_size > MAX_BYTES:
        return f"{path.name} is {path.stat().st_size // (1024 * 1024)} MB - too large to read here."
    if suf in IMAGE_SUFFIXES:
        vision = vision_llm or _llm("vision")
        from apra.tools.documents.ocr import ocr_image
        words = re.sub(r"\s+", " ", ocr_image(path)).strip()[:1500]      # the exact text in a screenshot
        system = "Describe the picture accurately and answer the question about it." + (
            " The text read from it by OCR is given; quote it exactly." if words else "")
        try:
            return f"{path.name}: " + vision.chat(system, question + (f"\n\nText in the picture (OCR): {words}"
                                                                       if words else ""), images=[str(path)]).strip()
        except Exception as e:                # noqa: BLE001
            return f"I could not read the picture {path.name}: {str(e)[:120]}"
    if suf not in TEXT_SUFFIXES | DOC_SUFFIXES:
        return (f"{path.name} is a {suf or 'binary'} file; I can read text, code, Markdown, CSV/JSON, .docx, .pdf "
                "and pictures.")
    try:
        content = read_any(path)
    except Exception as e:                    # noqa: BLE001
        return f"I could not read {path.name}: {str(e)[:160]}"
    if not content.strip():
        from apra.tools.documents.ocr import available
        return f"{path.name} has no readable text" + ("" if available() else " (a scanned PDF needs OCR: install "
                                                       "Tesseract - winget install UB-Mannheim.TesseractOCR)") + "."
    ctx = _context(content, question)
    note = "" if len(ctx) >= len(content) else f" (long file: {len(content.split())} words; the most relevant parts were used)"
    head = f"{path.name}{note}:\n"
    return head + _ask(llm, f"File: {path.name}\nContent:\n{ctx}\n\nQuestion: {question}", ctx)


def _ask(llm, user: str, fallback: str) -> str:
    try:
        return (llm or _llm("chat")).chat(SYSTEM, user).strip() or fallback[:1500]
    except Exception as e:                    # noqa: BLE001
        return f"(the model is unavailable: {str(e)[:80]}) Start of the content:\n{fallback[:1500]}"


def _llm(role: str):
    from report_agent.llm import OllamaLLM
    return OllamaLLM(config.model_for(role), num_ctx=config.MODEL_CONTEXT, temperature=0.2, timeout=180)
