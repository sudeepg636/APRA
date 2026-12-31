"""Follow-up suggestions under an answer (like the chips in Claude / ChatGPT).

Rule-based on purpose: they appear instantly (an extra model call would add 5-10 s on the local model), and every
suggestion is a wording APRA is known to understand - a re-ask the style follow-up handles, an item the
named-reference follow-up expands, or a command with its own rule.
"""
from __future__ import annotations

import re
from typing import List

from apra.chat.followup import list_items

RESEARCH = {"paper_question", "summarize_paper", "compare_papers", "research_gaps", "analyse_papers"}
DOCUMENTS = {"project_report", "literature_survey", "write_document", "report_edit"}


def _short(title: str, n: int = 48) -> str:
    title = re.sub(r"\*\*|__|`", "", title).split(":")[0].strip(" .")
    return title if len(title) <= n else title[:n].rsplit(" ", 1)[0] + "…"


def suggestions(route: str, intent: str, answer: str, papers: List[str] = (), made_files: bool = False,
                topic: str = "") -> List[str]:
    """Up to three next messages for the answer just given."""
    out: List[str] = []
    if route == "choose":                        # "did you mean 1 or 2?": one chip per option
        return [f"{n}. {t}" for n, t in re.findall(r"^([12])\. (.+)$", answer, re.M)]
    if intent == "list_papers":
        names = re.findall(r"^- (\S+\.pdf)", answer, re.M)
        if names:
            out.append(f"Summarize {names[0]}")
        if len(names) > 1:
            out.append(f"Compare {names[0]} and {names[1]}")
        out.append("Find new papers on retrieval augmented generation")
        return out[:3]
    if route == "report_setup" and not answer.startswith("OK, no report"):
        return ["Open Report Studio"]
    if route == "report_edit" and len(re.findall(r"^- ", answer, re.M)) >= 3:
        return ["Open Report Studio", "Undo the last change"]
    if made_files or intent in DOCUMENTS:
        return ["Check the latest report for plagiarism", "List my papers"]
    if route in ("help", "memory", "mode", "cancelled", "screen") or intent in ("help", "memory", "ingest"):
        return []
    items = list_items(answer)
    if len(items) >= 2:                      # ideas / options / steps: open one of them up
        firsts = [_short(v[0]) for _, v in sorted(items.items())[:2] if v and v[0]]
        out += [f"Expand {t}" for t in firsts if len(t.split()) >= 2]
        out.append("Save this answer to a file")
        return out[:3]
    if intent in RESEARCH or route == "orchestrator":
        out += ["Explain it step by step", "Save this answer to a file"]
        if topic:                            # hand over to the Report agent (it asks its setup questions first)
            out.append(f"Draft a report on {_short(topic, 60)}")
        return out
    if len(answer) > 400:
        return ["Make it shorter", "Give an example", "Save this answer to a file"]
    return ["Give an example", "Explain it step by step"]
