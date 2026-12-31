"""Intent by meaning: the message is compared with example phrasings of each task (embeddings, ~40 ms).

Runs after the Coordinator's rules and before the router model. The rules miss paraphrases ("turn my report
into a ppt", "show memory", "make the Scope section more detailed"); the 4b router model guesses, slowly.
match() returns
  ("intent", score)            - one task is clearly closest: use it
  ("ask", [first, second])     - two actions about as close (make slides / edit the report): ask the user
  None                         - not close to any example: the router model decides
The examples are plain wordings only (no user data). Their embeddings are cached in
config.INTENT_EXAMPLES_CACHE and rebuilt when the examples or the embedding model change.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from apra import config

EXAMPLES: Dict[str, List[str]] = {
    "make_slides": [
        "make slides from my report", "create a ppt of my project report", "turn my report into a presentation",
        "generate a powerpoint for the review", "I need a slide deck for my project", "can you do a ppt for me",
        "prepare presentation slides from the report", "convert the report to pptx", "make a deck for my review",
        "slides for the phase 1 review"],
    "report_edit": [
        "change the guide name in my report", "make the scope section more detailed", "remove the page borders",
        "add an architecture diagram to the proposed system section", "keep the borders only on the front pages",
        "rewrite the motivation section shorter", "change the caption of figure 3.1", "undo the last change",
        "add a table to the requirements chapter", "replace the student name in the report",
        "fix the logo on the title page", "delete the table from the design chapter", "rename figure 2 caption",
        "add borders up to the list of abbreviations", "change the font size of the headings"],
    "memory": [
        "show memory", "list my memories", "what is in the memory", "what do you remember about me",
        "remember that I prefer python", "forget my college name", "what is my university",
        "what's my friend's project", "which college do I study in", "how many hours do I study",
        "save this fact about me", "what do you know about me"],
    "list_papers": [
        "list my papers", "which papers do I have", "show all indexed research papers", "what pdfs are in my library",
        "how many papers are indexed", "show the documents in my collection"],
    "paper_question": [
        "what techniques do the papers use for this", "which tools do the papers mention",
        "according to my papers how does the method work", "what datasets are used in the papers",
        "give paper names and page references for the methods",
        "what do the indexed papers say about evaluation metrics", "what results does the paper report"],
    "summarize_paper": [
        "summarize the paper", "give me a summary of this paper", "explain the paper step by step",
        "short summary of the first paper"],
    "compare_papers": [
        "compare the two papers", "compare the first and the second paper", "what is the difference between these papers",
        "which paper performs better"],
    "research_gaps": [
        "what are the research gaps", "find the limitations and open problems in my papers",
        "what future work do the papers suggest"],
    "similarity_check": [
        "check my report for plagiarism", "run a similarity check", "is my report copied from the papers",
        "how much of my report matches the sources", "turnitin check on my report"],
    "discover": [
        "find papers on this topic", "search for research papers on a topic",
        "download papers about the subject", "look for recent papers on my topic",
        "get me some papers on this topic"],
    "ingest": [
        "index my papers", "add the new pdfs to the library", "ingest the papers folder", "index these pdfs"],
    "web_search": [
        "search the web for the latest langgraph release", "latest AI news", "who is the current prime minister",
        "who won the match yesterday", "what is the price of gold today", "look this up on the internet"],
    "project": [
        "what is my final year project", "tell me about my project", "summarize my project in 3 sentences",
        "which papers are relevant to my project", "what am I building for my major project"],
    "project_report": [
        "write a project report on my project", "generate a vtu style report", "I need a phase 1 project report",
        "make a major project report with 6 chapters"],
    "literature_survey": [
        "write a literature survey on the topic", "do a literature review of my papers",
        "survey report on my subject"],
    "chat": [
        "what is a tool", "explain a programming concept", "how to install mongodb on windows",
        "tell me a joke", "give me project ideas in a domain", "what is the capital of a country",
        "write a function to sort a list", "hi how are you", "what does this term mean",
        "explain this in simple words"],
}
# a wrong guess between these costs a long job or a changed report: ask instead
ACTIONS = {"make_slides", "report_edit", "similarity_check", "discover", "ingest", "project_report",
           "literature_survey"}
ACCEPT, MARGIN, ASK = 0.62, 0.05, 0.55          # tuned on the user's messages (scripts/eval_routing.py)

Embed = Callable[[List[str]], List[List[float]]]
_CACHE: Dict[str, object] = {}


def ollama_embed(texts: List[str]) -> List[List[float]]:
    import ollama
    return ollama.embed(model=config.EMBEDDING_MODEL, input=texts)["embeddings"]


def _unit(v: Sequence[float]) -> List[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def closeness(text: str, others: List[str], embed: Embed = ollama_embed) -> Optional[float]:
    """Highest cosine between text and others (the last exchange); None when off or unavailable."""
    if os.getenv("APRA_INTENT_EXAMPLES", "1") == "0" or not others:
        return None
    try:
        v = [_unit(x) for x in embed([text] + [o[:700] for o in others])]
    except Exception:                          # noqa: BLE001 - no embedder: rewrite as before
        return None
    return max(sum(a * b for a, b in zip(v[0], o)) for o in v[1:])


def _examples(embed: Embed) -> List[Tuple[str, List[float]]]:
    key = hashlib.sha256(json.dumps([config.EMBEDDING_MODEL, EXAMPLES], sort_keys=True).encode()).hexdigest()[:16]
    if _CACHE.get("key") == key:
        return _CACHE["rows"]  # type: ignore[return-value]
    path = config.INTENT_EXAMPLES_CACHE
    rows = None
    if embed is ollama_embed and path.exists():
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            rows = [(i, v) for i, v in d["rows"]] if d.get("key") == key else None
        except (ValueError, KeyError):
            rows = None
    if rows is None:
        pairs = [(i, t) for i, ts in EXAMPLES.items() for t in ts]
        rows = [(i, _unit(v)) for (i, _), v in zip(pairs, embed([t for _, t in pairs]))]
        if embed is ollama_embed:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"key": key, "rows": rows}), encoding="utf-8")
    _CACHE.update(key=key, rows=rows)
    return rows


def scores(text: str, embed: Embed = ollama_embed) -> List[Tuple[str, float]]:
    """Each task's best similarity to the message, highest first."""
    rows = _examples(embed)
    q = _unit(embed([text[:500]])[0])
    best: Dict[str, float] = {}
    for intent, v in rows:
        best[intent] = max(best.get(intent, -1.0), sum(a * b for a, b in zip(q, v)))
    return sorted(best.items(), key=lambda x: -x[1])


def match(text: str, embed: Embed = ollama_embed, question: bool = False):
    """question: the message asks something ('which tools ...'): by meaning alone it never starts an action."""
    if os.getenv("APRA_INTENT_EXAMPLES", "1") == "0":
        return None
    try:
        ranked = scores(text, embed)
    except Exception:                      # noqa: BLE001 - Ollama down: the rules and the router still work
        return None
    if question:
        ranked = [r for r in ranked if r[0] not in ACTIONS]
    (first, s1), (second, s2) = ranked[0], ranked[1]
    if s1 >= ASK and s1 - s2 < MARGIN and first in ACTIONS and second in ACTIONS:
        return "ask", [first, second]
    if s1 >= ACCEPT and s1 - s2 >= MARGIN:
        return first, s1
    return None


LABELS = {"make_slides": "Make slides from the report", "report_edit": "Change the report",
          "similarity_check": "Check the report for plagiarism", "discover": "Find and download new papers",
          "ingest": "Index the papers folder", "project_report": "Write a new project report",
          "literature_survey": "Write a literature survey"}


def choice(reply: str, options: Sequence[str]) -> Optional[str]:
    """'1' / '2' / 'the second' / the option's label -> the chosen intent, else None (a new message)."""
    import re
    t = reply.strip().lower()
    m = re.match(r"^\W*(?:option\s*)?([12])\b", t)
    if m:
        return options[int(m.group(1)) - 1]
    for word, n in (("first", 0), ("second", 1)):
        if re.search(rf"\b(the )?{word}( one)?\b", t) and len(t.split()) <= 4:
            return options[n]
    return next((o for o in options if LABELS.get(o, o).lower() in t
                 or (len(t) >= 5 and t in LABELS.get(o, o).lower())), None)
