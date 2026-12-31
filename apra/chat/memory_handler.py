"""Memory requests, handled without the chat model choosing tools (Stage H).

remember that my final year project is APRA      -> personal fact; older "final year project" facts replaced
remember I prefer more bullets in reports        -> preference
remember for APRA we use Chroma for the vectors  -> project decision (APRA)
save that finding / save these findings          -> the last cited answer's sentences, each with paper + page
save research question: how do agents verify ... -> research note in the user's words
what findings have I saved about RAG             -> saved findings with their sources
which papers did my APRA report cite / my report history -> the report log
what did we decide for APRA                      -> the project's decisions and reports
correct #12 to ... / forget #12 / forget my study time / list my memories

Before Stage H the model saved "APRA" next to two older "Packet Sniffing" facts and later answered from the
old ones; the 4b model also refuses or ignores memory tools, so every case here is a rule.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

from apra import config
from apra.memory import research
from apra.memory.store import MemoryItem, norm, store
from apra.tools.memory import user_memory

# messages that are memory commands even when they look like a follow-up ("save that finding")
MEMORY_COMMAND = re.compile(
    r"\bsave (?:that|this|these|those|the|all|both)(?: \w+)? (?:findings?|answers?|results?|facts?)\b|"
    r"\b(?:my |the )?saved findings\b|\bwhat findings\b|"
    r"\bsave (?:this |a |my |the )?(?:research questions?|literature(?: review)? notes?|research notes?)\b|"
    r"\bwhich papers did (?:my|the|our) .{0,80}?report cite\b|\breport (?:history|log)\b|"
    r"\b(?:which|what) reports? (?:have|did) (?:i|we) (?:written|write|made|make|generated|generate)\b|"
    r"\bwhat (?:did|have) (?:we|i) decided?\b|\bcorrect (?:memory |#)\s*\d+|\bforget (?:memory |#)\s*\d+",
    re.I)

_REMEMBER = re.compile(r"^(?:(?:please|bro|hey|ok|okay|also|and)[\s,]+)*(?:remember|note down|note|keep in mind|"
                       r"don'?t forget)\b[\s,:]*(?:that\s+|this\s*:?\s*)?(?P<s>.+)$", re.I | re.S)
_FORGET = re.compile(r"^(?:(?:please|bro|hey)[\s,]+)*forget\b(?:\s+(?:that|about))?\s+(?P<s>.+)$", re.I | re.S)
_LIST = re.compile(r"\bwhat (?:do|else do) you (?:know|remember) about me\b|\b(?:list|show)?\s*(?:all\s+)?my "
                   r"(?:saved )?memories\b|\bwhat have you (?:saved|remembered)\b"
                   r"|\b(?:list|show|see|view)\s+(?:all\s+)?(?:the\s+|your\s+)?(?:saved\s+)?memor(?:y|ies)\b"
                   r"|\bwhat(?:'?s|\s+is)\s+in\s+(?:the\s+|your\s+|my\s+)?memory\b", re.I)
_SAVE_FINDINGS = re.compile(r"\bsave (?:that|this|these|those|the|all|both)(?: \w+)? (?:findings?|answers?|results?|"
                            r"facts?)\b", re.I)
_SAVE_NOTE = re.compile(r"\bsave (?:this |a |my |the )?(?P<label>research questions?|literature(?: review)? notes?|"
                        r"research notes?)\b\s*[:,-]?\s*(?P<s>.*)$", re.I | re.S)
_REPORTS = re.compile(r"\bwhich papers did (?:my|the|our) (?P<q>.{0,80}?)report cite\b|\breport (?:history|log)\b|"
                      r"\b(?:which|what) reports? (?:have|did) (?:i|we)\b", re.I)
_FINDINGS = re.compile(r"\b(?:my |the )?saved findings\b|\bwhat findings\b", re.I)
_CORRECT = re.compile(r"\bcorrect (?:memory |#)\s*(?P<id>\d+)\s*(?:to|:|=|->|with)?\s*(?P<s>.+)$", re.I | re.S)
_FORGET_ID = re.compile(r"\bforget (?:memory |#)\s*(?P<id>\d+)\b", re.I)
_DECIDED = re.compile(r"\bwhat (?:did|have) (?:we|i) decided?\b|\bwhat do you (?:know|remember) about\b", re.I)


def _uid(user_id: Optional[str]) -> str:
    return user_id or config.USER_ID


def project_in(text: str) -> Tuple[str, Optional[dict]]:
    """The saved project a message names (title or alias, whole words) -> (short name, project)."""
    try:
        from apra.agents.report_generation import load_projects, short_project
        projects = load_projects()
    except Exception:                         # noqa: BLE001 - no profile: no projects
        return "", None
    low = f" {norm(text)} "
    for p in projects:
        for name in [p.get("title", "")] + list(p.get("aliases") or []):
            if name.strip() and f" {norm(name)} " in low:
                return short_project(p), p
    return "", None


def _about(m: MemoryItem) -> str:
    """'(realm.pdf, p. 2; verified' / '(APRA's inference, not verified' - the source only when there is one."""
    return "(" + "; ".join(x for x in ((m.cite() if m.source.get("filename") else ""), _status_word(m)) if x)


def _status_word(m: MemoryItem) -> str:
    return {"verified": "verified", "note": "not verified", "ai_hypothesis": "APRA's inference, not verified",
            "user_fact": "your note"}.get(m.status, m.status)


def handle_memory(text: str, user_id: Optional[str] = None, last_answer: Optional[dict] = None) -> str:
    """last_answer: {"question", "data"} of the latest cited answer, for 'save that finding'."""
    uid = _uid(user_id)
    t = text.strip()
    if _SAVE_FINDINGS.search(t):
        return save_last_answer(uid, last_answer)
    m = _SAVE_NOTE.search(t)
    if m:
        body = m.group("s").strip()
        if not body:
            return "Tell me the text too, e.g. 'save research question: how do agents verify citations?'"
        label = "research_question" if "question" in m.group("label").lower() else "literature_note"
        item = research.save_research_note(uid, body, label, project_in(body)[0])
        return f"Saved as a {label.replace('_', ' ')} (#{item.id}, your words - not a verified finding)."
    m = _CORRECT.search(t)
    if m:
        before = store().get(uid, int(m.group("id")))
        item = store().correct(uid, int(m.group("id")), m.group("s").strip().strip('"'))
        if item is None:
            return f"There is no memory #{m.group('id')}. Say 'list my memories' to see the numbers."
        note = (" It was a verified finding; the new text is no longer what the paper said, so it is kept as a "
                "note." if before is not None and before.status == "verified" else "")
        return f"Corrected #{item.id}: {item.text} (the old text is kept in its history).{note}"
    m = _FORGET_ID.search(t)
    if m:
        old = store().get(uid, int(m.group("id")))
        if old is None or not store().delete(uid, old.id):
            return f"There is no memory #{m.group('id')}."
        return f"Deleted #{old.id}: {old.text}"
    if _REPORTS.search(t):
        return report_history(uid, t)
    if _FINDINGS.search(t):
        topic = re.sub(r"(?i)^.*?\b(?:saved findings|what findings)\b(?:\s+(?:have i|did i|do i have|do you have))?"
                       r"(?:\s+saved)?\s*(?:about|on|for)?\s*", "", t).strip(" ?.")
        return findings_list(uid, topic)
    if _LIST.search(t):
        return list_all(uid)
    m = _FORGET.match(t)
    if m:
        what = m.group("s")
        kinds = ("research",) if re.search(r"\bfindings?\b", what, re.I) else user_memory.PERSONAL_KINDS
        gone = user_memory.forget(uid, what, kinds=kinds)
        return ("Deleted: " + "; ".join(gone)) if gone else "I had nothing saved about that."
    m = _REMEMBER.match(t)
    if m:
        statement = m.group("s")
        short, _ = project_in(statement)
        personal = re.match(r"(?i)^(?:that\s+)?(?:my\b|i\b|i'm\b)", statement.strip())
        r = user_memory.remember(uid, statement, project=short if short and not personal else "")
        where = {"preference": " (preference)", "project": f" (project {short})"}.get(r["kind"], "")
        out = f"Saved: {r['saved']}{where} - #{r['id']}"
        if r["replaced"]:
            out += "\nThis replaces what I had before: " + "; ".join(r["replaced"])
        return out
    short, _ = project_in(t)
    if short and _DECIDED.search(t):
        return project_recall(uid, short)
    return memory_answer(t, uid, strict=False) or "I have nothing saved about that yet."


# ------------------------------------------------------------------ the pieces
def save_last_answer(uid: str, last_answer: Optional[dict]) -> str:
    if not last_answer or not last_answer.get("data"):
        return ("There is no answer from your papers to save yet. Ask a question about your papers first, then "
                "say 'save that finding'.")
    saved = research.save_findings(uid, last_answer.get("question", ""), last_answer["data"],
                                   project_in(last_answer.get("question", ""))[0])
    if not saved:
        return "That answer had no cited sentences, so there was nothing to save as a finding."
    lines = [f"Saved {len(saved)} finding(s):"]
    lines += [f"  #{m.id} {m.text} {_about(m)})" for m in saved]
    return "\n".join(lines)


def findings_list(uid: str, topic: str = "") -> str:
    items = research.recall_findings(uid, topic, limit=10)
    if not items:
        return ("No saved findings" + (f" about '{topic}'" if topic else "") +
                ". After an answer from your papers, say 'save that finding'.")
    head = "Saved findings" + (f" about '{topic}'" if topic else "") + ":"
    return "\n".join([head] + [f"  #{m.id} {m.text} {_about(m)}; saved {m.created_at[:10]})"
                               for m in items])


def report_history(uid: str, text: str) -> str:
    items = research.reports(uid, text)
    if not items:
        return "No reports recorded yet (reports are recorded from now on, when they finish)."
    lines = []
    for m in items[:8]:
        s = m.source
        lines.append(f"- {s.get('name')} ({s.get('kind', '').replace('_', ' ')}"
                     + (f", {s['chapters']} chapters" if s.get("chapters") else "") + f"), folder {s.get('folder')}")
        if s.get("papers"):
            lines += [f"    cites: {p}" for p in s["papers"]]
    return "Your reports, newest first:\n" + "\n".join(lines)


def project_recall(uid: str, short: str) -> str:
    notes = store().items(uid, kinds=["project"], project=short)
    reps = store().items(uid, kinds=["report"], project=short)
    if not notes and not reps:
        return f"Nothing saved for {short} yet. Say e.g. 'remember for {short} we use Chroma for the vectors'."
    lines = [f"What I have for {short}:"]
    lines += [f"  #{m.id} {m.text} (saved {m.updated_at[:10]})" for m in notes]
    if reps:
        lines.append("  Reports: " + "; ".join(m.source.get("name", "") for m in reps[:5]))
    return "\n".join(lines)


def list_all(uid: str) -> str:
    s = store()
    out: List[str] = []
    for title, kind in (("About you", "personal"), ("Your preferences", "preference")):
        items = s.items(uid, kinds=[kind])
        if items:
            out.append(f"{title}:")
            out += [f"  #{m.id} {m.text}" for m in items]
    projects = s.items(uid, kinds=["project"])
    for p in dict.fromkeys(m.project for m in projects):
        out.append(f"Project {p}:")
        out += [f"  #{m.id} {m.text}" for m in projects if m.project == p]
    n_find, n_rep = len(s.items(uid, kinds=["research"])), len(s.items(uid, kinds=["report"]))
    if n_find or n_rep:
        out.append(f"Also {n_find} saved finding(s) ('my saved findings') and {n_rep} report(s) ('my report "
                   "history').")
    if not out:
        return "What I have saved about you:\nNo memories saved yet."
    return ("What I have saved about you:\n" + "\n".join(out)
            + "\n(Change one with 'correct #n to ...', delete one with 'forget #n'.)")


def memory_answer(question: str, user_id: Optional[str] = None, strict: bool = True) -> Optional[str]:
    """Answer a question about the user from saved facts. strict: only when a fact's subject is named in
    the question ("what is my final year project" vs "My final year project is APRA")."""
    hits = user_memory.relevant(_uid(user_id), question)
    if not hits:
        return None
    top = hits[0]
    subj = top.get("subject") or user_memory.subject_of(top["fact"])
    if subj and f" {subj} " in f" {norm(question)} ":
        return _second_person(top["fact"])
    if strict:
        return None
    return "From what you told me:\n" + "\n".join(f"- {_second_person(h['fact'])}" for h in hits[:3])


def memory_context(question: str, user_id: Optional[str] = None) -> Tuple[str, List[MemoryItem]]:
    """Saved memories clearly about this message, for the chat model (user's choice 2026-12-07: memory is used
    automatically in chat, not in reports). -> (context text, records used); only strong matches (two shared
    content words or the record's subject named)."""
    used = [m for _, m in store().search(_uid(user_id), question,
                                         kinds=("personal", "preference", "project", "research"),
                                         limit=4, min_score=2)]
    if not used:
        return "", []
    lines = [f"- {m.text}" + (f" [{m.cite()}]" if m.kind == "research" else "") for m in used]
    return ("Saved memory about the user (use it only if it helps answer; it may be outdated):\n"
            + "\n".join(lines)), used


def _second_person(fact: str) -> str:
    s = re.sub(r"^My\b", "Your", fact.strip())
    s = re.sub(r"^I am\b|^I'm\b", "You are", s)
    s = re.sub(r"\bmy\b", "your", s)
    return s
