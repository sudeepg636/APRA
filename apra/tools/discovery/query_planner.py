"""Topic -> search strategy (spec 33.3): the core phrase, spelled-out acronyms, a key-word variant and,
when a model is available, up to two synonym queries. Every query is kept for reproducibility."""
from __future__ import annotations

import re
from typing import Callable, List, Optional

from pydantic import Field

from apra.schemas.common import Contract

ACRONYMS = {
    "rag": "retrieval augmented generation", "llm": "large language model", "llms": "large language models",
    "nlp": "natural language processing", "nli": "natural language inference", "qa": "question answering",
    "ids": "intrusion detection system", "iot": "internet of things", "ml": "machine learning",
    "dl": "deep learning", "cnn": "convolutional neural network", "rnn": "recurrent neural network",
    "gnn": "graph neural network", "gan": "generative adversarial network", "rl": "reinforcement learning",
    "cv": "computer vision", "asr": "automatic speech recognition", "ocr": "optical character recognition",
    "kg": "knowledge graph", "dpr": "dense passage retrieval", "ner": "named entity recognition",
    "xai": "explainable artificial intelligence", "sdn": "software defined networking",
    "ddos": "distributed denial of service", "ai": "artificial intelligence",
}
STOP = {"a", "an", "the", "of", "on", "in", "for", "and", "or", "to", "with", "using", "based", "about", "from",
        "by", "via", "towards", "toward", "into", "its", "their", "is", "are", "how", "what", "study", "studies",
        "research", "paper", "papers", "approach", "approaches", "method", "methods", "recent", "new", "latest",
        "survey", "review", "analysis", "system", "systems", "use", "applications", "application"}

# words that describe the kind of work, not its subject: they dilute key-word matching
GENERIC = {"framework", "frameworks", "based", "system", "systems", "approach", "approaches", "novel", "efficient",
           "effective", "design", "development", "implementation", "platform", "tool", "tools", "solution",
           "solutions", "technique", "techniques", "semi", "towards", "toward", "proposed", "improved", "enhanced"}
_CONNECT = r"(?i)\s+(?:with|for|using|based on|via|through|towards|toward|by|in|of|and|on|from|under)\s+"

SYNONYM_SYSTEM = ("You help search scholarly databases. Given a research topic (often a long project title), give 2 "
                  "short search queries for its MAIN concept in the established terms researchers use (for example "
                  "'automated red teaming large language models', 'LLM penetration testing'). Each query 2-5 words, "
                  "no quotes, no years. JSON only.")
SYNONYM_SCHEMA = {"type": "object", "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
                  "required": ["queries"]}


class SearchStrategy(Contract):
    topic: str
    queries: List[str]
    key_terms: List[str]                           # used for transparent ranking
    phrase: str                                    # the topic with acronyms spelled out
    notes: List[str] = Field(default_factory=list)


_UPPER_ONLY = {"ids", "cv"}                       # ordinary words in lower case


def _acronym(w: str) -> bool:
    return w.lower() in ACRONYMS and (w.isupper() or w.lower() not in _UPPER_ONLY)


def spell_out(text: str) -> str:
    """'RAG for QA' -> 'retrieval augmented generation for question answering'; 'AI-Based' stays."""
    return re.sub(r"(?<![\w-])([A-Za-z]{2,5})(?![\w-])", lambda m: ACRONYMS[m.group(1).lower()]
                  if _acronym(m.group(1)) else m.group(1), text)


def _tokens(text: str) -> List[str]:
    """Words as written; 'Human-in-the-Loop' stays one token, 'AI-Based' / 'semi-autonomous' are split."""
    out: List[str] = []
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", text):
        if "-" in tok and not re.search(r"(?i)-(in|the|of|to|on|and)-", tok):
            out += [t for t in tok.split("-") if t]
        else:
            out.append(tok)
    return out


def _core(text: str) -> List[str]:
    """The subject words of a phrase, as written (no stop or generic words)."""
    seen: List[str] = []
    for t in _tokens(text):
        low = t.lower()
        if low in STOP or low in GENERIC or (len(low) <= 2 and not _acronym(t)):
            continue
        if low not in (x.lower() for x in seen):
            seen.append(t)
    return seen


def key_terms(text: str) -> List[str]:
    """Lower-case terms for ranking; an acronym carries its expansion: 'ai|artificial intelligence'."""
    return [f"{t.lower()}|{ACRONYMS[t.lower()]}" if _acronym(t) else t.lower() for t in _core(text)]


def plan_queries(topic: str, llm=None, log: Callable[..., None] = lambda *a: None,
                 max_queries: int = 5) -> SearchStrategy:
    topic = re.sub(r"\s+", " ", topic).strip(" .?!")
    phrase = spell_out(topic)
    terms = key_terms(topic)
    queries: List[str] = []
    notes: List[str] = []

    def add(q: str):
        q = re.sub(r"\s+", " ", q).strip()
        if q and q.lower() not in (x.lower() for x in queries) and len(queries) < max_queries:
            queries.append(q)
    add(topic)
    core = _core(topic)
    chunks = [c for c in (_core(x) for x in re.split(_CONNECT, topic)) if c]
    if len(core) >= 5 and len(chunks) >= 2:       # a long title: its main concept, then main + each other one
        head = chunks[0]
        if len(head) >= 2:                         # one word alone ("hallucination") is far too broad
            add(" ".join(head))
        for other in chunks[1:3]:
            add(" ".join([t for t in head if not _acronym(t)] + other)[:90])
        notes.append("concepts: " + " | ".join(" ".join(c) for c in chunks))
    elif len(core) > 3:                            # key words only, in their order
        add(" ".join(core))
    if phrase.lower() != topic.lower() and len(topic.split()) <= 6:
        add(phrase)
        notes.append(f"acronyms spelled out: {phrase}")
    if llm is not None:
        try:
            data = llm.chat_json(SYNONYM_SYSTEM, f"Topic: {phrase}", SYNONYM_SCHEMA, retries=1)
            for q in (data.get("queries") or [])[:2]:
                q = re.sub(r"[\"'()]", "", str(q)).strip()
                if 2 <= len(q.split()) <= 7 and not re.search(r"\b(19|20)\d{2}\b", q):
                    add(q)
                    notes.append(f"model synonym: {q}")
        except Exception as e:                     # noqa: BLE001 - synonyms are optional
            log(f"(synonym queries skipped: {str(e)[:80]})")
    return SearchStrategy(topic=topic, queries=queries, key_terms=terms, phrase=phrase, notes=notes)
