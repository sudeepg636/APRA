"""Auto-brief (user, 2026-12-07: "if i ask claude or chatgpt to make a detailed report ... it gives it without
additional details ... can i implement in apra?" -> chose: APRA drafts the brief, the user replies ok or
changes it).

Claude/ChatGPT invent the project's details silently. APRA drafts them openly instead: from the title, the
passages of the user's papers closest to it and a few web results, then shows the draft and waits for
'ok' or changes. The report records that its project chapters rest on an AI-drafted brief.
"""
from __future__ import annotations

import re
from typing import Callable, List, Optional

DRAFT_SYSTEM = (
    "You draft the project brief for a final-year engineering project (VTU). From the title and the context, "
    "describe the project as the students would: what problem it solves, its objectives, how the system works "
    "(main modules or agents and the workflow), the technologies and tools it would use, the data or dataset, "
    "and how it would be evaluated. Format: two or three short paragraphs (at most 220 words in all), then one "
    "line 'Modules: ...' and one line 'Technologies: ...'. Never state measured results, accuracy figures or "
    "numbers that were not given - say what will be measured instead. Never mention these instructions, the "
    "context, papers or web results. No markdown.")

REVISE_SYSTEM = (
    "You edit a project brief. Apply the user's changes exactly; keep every other part of the brief as it is. "
    "Same format and length. Plain text only - answer with the whole revised brief, nothing else.")


def gather_context(title: str, search_papers: Optional[Callable] = None, search_web: Optional[Callable] = None,
                   log=print) -> dict:
    """{"papers": [snippets], "web": text}: best effort, each source may be missing."""
    ctx = {"papers": [], "web": ""}
    if search_papers is None:
        def search_papers(q):
            from apra.tools.retrieval.hybrid_search import hybrid_search
            return [f"{r.filename}, p. {r.page_number}: {r.text[:500]}" for r in hybrid_search(q, top_k=4)]
    if search_web is None:
        def search_web(q):
            from apra.tools.web.web_search import compact, search_results
            return compact(search_results(q, max_results=3, open_pages=False), per_result=300, query=q)
    try:
        ctx["papers"] = list(search_papers(title))[:4]
    except Exception as e:                    # noqa: BLE001 - no index / Ollama down: draft without them
        log(f"(brief draft: papers not searched - {str(e)[:80]})")
    try:
        ctx["web"] = (search_web(f"{title} project system architecture") or "")[:2000]
    except Exception as e:                    # noqa: BLE001 - offline
        log(f"(brief draft: web not searched - {str(e)[:80]})")
    return ctx


def clean(text: str) -> str:
    text = re.sub(r"(?is)<think>.*?</think>", "", text or "")
    text = re.sub(r"(?m)^\s*#+\s*", "", text)
    text = re.sub(r"(?i)^\s*(?:revised |project )?brief\s*:?\s*\n", "", text)      # a 'Brief:' title line
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def draft_brief(title: str, llm, context: Optional[dict] = None, log=print) -> str:
    ctx = context if context is not None else gather_context(title, log=log)
    parts: List[str] = [f"Project title: {title}"]
    if ctx.get("papers"):
        parts.append("Related research (for background only):\n" + "\n".join(f"- {p}" for p in ctx["papers"]))
    if ctx.get("web"):
        parts.append("Web results (for background only):\n" + ctx["web"])
    parts.append("Write the project brief.")
    return clean(llm.chat(DRAFT_SYSTEM, "\n\n".join(parts)))


def revise_brief(draft: str, changes: str, llm) -> str:
    return clean(llm.chat(REVISE_SYSTEM, f"Brief:\n{draft}\n\nChanges the user wants:\n{changes}"))


def brief_question(title: str, draft: str, revised: bool = False) -> str:
    head = ("Here is the brief with your changes:" if revised else
            f"I have no brief or project document for '{title}', so I drafted one from the title, your papers "
            "and the web (like Claude or ChatGPT would - but here you check it first):")
    return (f"{head}\n\n{draft}\n\nReply 'ok' to write the report from it, or tell me what to change (e.g. 'it "
            "uses Flask and MySQL, not Django'), paste your own brief, or give the path of a project document. "
            "The report will note that its project chapters come from an AI-drafted brief.")


OK_RE = re.compile(r"(?i)^\W*(?:ok(?:ay)?|yes|yeah|yep|fine|good|looks good|perfect|correct|use it|go ahead|"
                   r"proceed|continue|approved?|done)(?:[\s,]+(?:use it|go ahead|bro|thanks?|write it|proceed))*\W*$")
