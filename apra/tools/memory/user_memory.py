"""The user's own facts and preferences (Stage H: now kept in apra.memory.store, kinds personal / preference /
project). Same functions as the prototype, so the chat tools keep working."""
from __future__ import annotations

import re
from typing import List, Optional

from apra.memory.store import STOP as _STOP, MemoryItem, norm, store, subject_of  # noqa: F401 (re-exported)

_initialized = False                     # kept for old test fixtures; the store opens per database path
PERSONAL_KINDS = ("personal", "preference", "project")


def _uid(user_id) -> str:
    return str(user_id)


def save_memory(user_id, category, fact):
    """Chat tool path: save without replacing older facts (exact duplicates are still merged)."""
    if not (fact or "").strip():
        return "Cannot save an empty memory."
    store().add(_uid(user_id), "personal", fact, subject=subject_of(fact, category or ""),
                source={"category": category or ""}, replace_subject=False)
    return "Memory saved successfully."


def search_memory(user_id, query):
    if not [w for w in norm(query).split() if len(w) > 2]:
        return "Please provide a more specific search."
    hits = store().search(_uid(user_id), query, kinds=PERSONAL_KINDS, limit=10)
    if not hits:
        return "No matching saved memories found."
    return "\n".join(f"ID: {m.id} | Category: {_label(m)} | Fact: {m.text}" for _, m in hits)


def list_memories(user_id):
    items = store().items(_uid(user_id), kinds=PERSONAL_KINDS)
    if not items:
        return "No memories saved yet."
    return "\n".join(f"ID: {m.id} | {_label(m)} | {m.text}" for m in items)


def _label(m: MemoryItem) -> str:
    if m.kind == "project":
        return f"project {m.project}"
    return m.kind if m.kind == "preference" else (m.source.get("category") or m.kind)


def _sentence(statement: str) -> str:
    s = re.sub(r"\s+", " ", statement).strip().strip(".")
    s = re.sub(r"^(that|this:)\s+", "", s, flags=re.I)
    return s[:1].upper() + s[1:] + "."


_PREFERENCE = re.compile(r"^(?:i\s+(?:would\s+)?(?:prefer|like|love|want|need|hate|dislike|don'?t (?:like|want))|"
                         r"(?:always|never|please always|please never)\b|my preferred\b)", re.I)


def kind_of(fact: str) -> str:
    """'I prefer more bullets' -> preference; everything else the user states about themselves -> personal."""
    return "preference" if _PREFERENCE.match(fact.strip()) else "personal"


def remember(user_id, statement: str, category: str = "", kind: str = "", project: str = "") -> dict:
    """Save a fact the user stated; older facts about the same subject (and exact duplicates) are replaced.
    -> {"saved": sentence, "replaced": [old facts], "id": n, "kind": kind}"""
    fact = _sentence(statement)
    kind = kind or ("project" if project else kind_of(fact))
    subj = subject_of(fact, category)
    item, replaced = store().add(_uid(user_id), kind, fact, project=project, subject=subj,
                                 source={"category": category or (subj.replace(" ", "_") if subj else "general")})
    if kind == "personal" and subj:      # older rows the chat tool saved under another category ("APRA")
        for m in store().items(_uid(user_id), kinds=["personal"]):
            if m.id != item.id and subject_of(m.text, m.source.get("category", "")) == subj:
                store().delete(_uid(user_id), m.id)
                replaced.append(m)
    gone = [m.text for m in replaced if norm(m.text) != norm(fact)]
    return {"saved": fact, "replaced": list(dict.fromkeys(gone)), "id": item.id, "kind": kind}


def relevant(user_id, question: str, limit: int = 5, kinds=PERSONAL_KINDS) -> list:
    """Saved facts about what the question asks (subject match first, then shared words), newest first."""
    out = []
    for score, m in store().search(_uid(user_id), question, kinds=kinds, limit=50):
        subj = m.subject or subject_of(m.text, m.source.get("category", ""))
        if subj and f" {subj} " in f" {norm(question)} ":
            score = 10
        out.append((score, m))
    out.sort(key=lambda x: -x[0])
    return [{"id": m.id, "fact": m.text, "saved_at": m.updated_at, "score": s, "kind": m.kind,
             "project": m.project, "subject": m.subject or subject_of(m.text, m.source.get("category", ""))}
            for s, m in out[:limit]]


def forget(user_id, text: str, kinds=PERSONAL_KINDS) -> list:
    """Delete the saved facts best matching the text (all ties); returns what was deleted."""
    hits = relevant(user_id, text, limit=20, kinds=kinds)
    if not hits:
        return []
    best = [h for h in hits if _score_key(h, text) == _score_key(hits[0], text)]
    for h in best:
        store().delete(_uid(user_id), h["id"])
    return [h["fact"] for h in best]


def _score_key(h: dict, text: str) -> int:
    q = set(norm(text).split()) - _STOP
    return len(q & set(norm(h["fact"]).split()))


def delete_memory(user_id, memory_id):
    try:
        ok = store().delete(_uid(user_id), int(memory_id))
    except (TypeError, ValueError):
        ok = False
    return "Memory deleted successfully." if ok else "Memory not found."


def items_for(user_id, kinds=PERSONAL_KINDS, project: Optional[str] = None) -> List[MemoryItem]:
    return store().items(_uid(user_id), kinds=kinds, project=project)
