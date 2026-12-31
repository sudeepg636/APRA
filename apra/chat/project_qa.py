"""Questions about the user's own project ("summarize my project APRA", "what are the modules of APRA?").

Answered from the project's saved brief and documents (report_profile.json -> projects), not from the
indexed research papers: the papers are other people's work, the project is the user's.
"""
from __future__ import annotations

import re
from typing import List, Optional

from apra import config

SYSTEM = ("You answer a question about the user's own project using ONLY the project brief and project "
          "documents given. Be specific: name the components, tools and steps the documents describe. If the "
          "documents do not cover the question, say so. Do not invent results, numbers or features. No citations.")
_MY_PROJECT = re.compile(r"\b(?:my|our)\s+(?:final[- ]year\s+|major\s+|mini\s+|own\s+)?project\b", re.I)


def named_project(text: str, projects: List[dict], memory_project: str = "") -> Optional[dict]:
    """The saved project the message is about: named by title/alias, or 'my project' when one is known."""
    low = text.lower()
    for p in projects:
        for name in [p.get("title", "")] + list(p.get("aliases", [])):
            n = name.strip().lower()
            if n and re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", low):
                return p
    if _MY_PROJECT.search(text):
        if memory_project:                     # "My final year project is APRA." -> the APRA entry
            from apra.reports.project_docs import find_project
            hit = find_project({"projects": projects}, memory_project)
            if hit:
                return hit
        if len(projects) == 1:
            return projects[0]
    return None


def answer_about_project(question: str, project: dict, llm=None) -> str:
    from apra.reports.project_docs import project_docs_for
    docs = project_docs_for(project, config.ROOT_DIR)
    if not docs.brief and not docs.chunks:
        return (f"I have '{project.get('title')}' saved but no brief or documents for it. Give me a project "
                "document path, e.g. 'my project document is C:\\...\\spec.md'.")
    ctx = docs.context(question, max_chars=5500)
    user = f"Project: {project.get('title')}\nProject brief and documents:\n{ctx}\n\nQuestion: {question}"
    try:
        if llm is None:
            from report_agent.llm import OllamaLLM
            llm = OllamaLLM(config.model_for("chat"), num_ctx=config.MODEL_CONTEXT, temperature=0.2, timeout=180)
        answer = llm.chat(SYSTEM, user).strip()
    except Exception as e:                    # noqa: BLE001
        return f"(the model is unavailable: {str(e)[:80]}) From the project brief:\n{docs.brief[:1200]}"
    src = ", ".join(["brief"] + docs.sources)
    return f"{answer}\n\n(From your saved project '{project.get('title')}': {src}.)"


def memory_project_title() -> str:
    """The project the user told APRA about ('my final year project is APRA')."""
    try:
        from apra.tools.memory import user_memory
        for h in user_memory.relevant(config.USER_ID, "my final year project my project my major project"):
            m = re.match(r"(?i)^my (?:final[- ]year |major |mini )?project is (.+?)\.?$", h["fact"])
            if m:
                return m.group(1)
    except Exception:                         # noqa: BLE001
        pass
    return ""
