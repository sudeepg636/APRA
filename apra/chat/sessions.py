"""Chat sessions: every APRA start is a new conversation with its own chat thread, and everything it made
(reports, documents, plagiarism checks) is listed under it. /sessions lists them, /open continues one.

The turns themselves live in the chat checkpointer under the session id (the thread id); this table only
names the sessions and their outputs. Long-term memory (facts, findings, report log) stays shared.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from typing import List, Optional

from apra import config

CURRENT: Optional[str] = None             # the session this process is talking in


def _db() -> sqlite3.Connection:
    path = config.DATA_DIR / "sessions.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, started TEXT, title TEXT DEFAULT '')")
    con.execute("CREATE TABLE IF NOT EXISTS outputs (session TEXT, at TEXT, kind TEXT, title TEXT, path TEXT)")
    return con


def new_id() -> str:
    return f"S-{datetime.now():%Y%m%d-%H%M%S}"


def start(session_id: Optional[str] = None) -> str:
    """Make session_id (or a new one) the current session; creates its row once."""
    global CURRENT
    CURRENT = session_id or new_id()
    with _db() as con:
        con.execute("INSERT OR IGNORE INTO sessions (id, started) VALUES (?, ?)",
                    (CURRENT, datetime.now().isoformat(timespec="seconds")))
    return CURRENT


_FILLER = re.compile(r"(?i)^(?:(?:hi|hey|hello|bro|ok|okay|so|now|please|pls|can you|could you|would you|"
                     r"i want you to|i want to|i need to|i need|help me|let'?s|kindly)\b[\s,!.]*)+")


def short_title(text: str, limit: int = 48) -> str:
    """'hey bro can you write a report on packet sniffing with anomaly detection using ...' ->
    'Write a report on packet sniffing with anomaly…'"""
    t = re.sub(r"\s+", " ", text.strip().splitlines()[0] if text.strip() else "")
    t = _FILLER.sub("", t).strip(" ?.!,") or t.strip()
    if len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return t[:1].upper() + t[1:]


def name(text: str, session_id: Optional[str] = None) -> None:
    """The first real message names the session (a short title; rename() changes it)."""
    sid = session_id or CURRENT
    if not sid or not text.strip() or text.startswith("/"):
        return
    with _db() as con:
        con.execute("UPDATE sessions SET title = ? WHERE id = ? AND title = ''", (short_title(text), sid))


def rename(title: str, session_id: Optional[str] = None) -> str:
    """The user's own name for a conversation."""
    sid = session_id or CURRENT
    title = re.sub(r"\s+", " ", title).strip()[:80]
    if not sid or not title:
        raise ValueError("Give the conversation a name.")
    with _db() as con:
        if not con.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, sid)).rowcount:
            raise ValueError("No such conversation.")
    return title


def add_output(kind: str, title: str, path: str, session_id: Optional[str] = None) -> None:
    sid = session_id or CURRENT
    if not sid:
        return
    with _db() as con:
        con.execute("INSERT INTO outputs VALUES (?, ?, ?, ?, ?)",
                    (sid, datetime.now().isoformat(timespec="seconds"), kind, title, str(path)))


def outputs(session_id: Optional[str] = None) -> List[dict]:
    sid = session_id or CURRENT
    with _db() as con:
        rows = con.execute("SELECT at, kind, title, path FROM outputs WHERE session = ? ORDER BY at", (sid,)).fetchall()
    return [dict(zip(("at", "kind", "title", "path"), r)) for r in rows]


def recent(limit: int = 15) -> List[dict]:
    """Newest first, with how many outputs each made; sessions without a message are left out."""
    with _db() as con:
        rows = con.execute("SELECT s.id, s.started, s.title, COUNT(o.session) FROM sessions s LEFT JOIN outputs o "
                           "ON o.session = s.id WHERE s.title != '' GROUP BY s.id ORDER BY s.started DESC LIMIT ?",
                           (limit,)).fetchall()
    return [dict(zip(("id", "started", "title", "outputs"), r)) for r in rows]


def find(ref: str) -> Optional[str]:
    """'/open 2' (number in /sessions) or '/open S-20261208-1432...' -> the session id."""
    ref = ref.strip()
    if ref.isdigit():
        rows = recent(50)
        n = int(ref)
        return rows[n - 1]["id"] if 1 <= n <= len(rows) else None
    with _db() as con:
        row = con.execute("SELECT id FROM sessions WHERE id LIKE ? ORDER BY started DESC", (ref + "%",)).fetchone()
    return row[0] if row else None


def listing(limit: int = 15) -> str:
    rows = recent(limit)
    if not rows:
        return "No earlier sessions yet."
    lines = ["Sessions (newest first) - continue one with /open <number>:"]
    for i, r in enumerate(rows, 1):
        mark = "  <- this one" if r["id"] == CURRENT else ""
        lines.append(f"  {i:2}. {r['started'][:16].replace('T', ' ')}  {r['title'][:60]}"
                     + (f"  ({r['outputs']} output{'s' if r['outputs'] != 1 else ''})" if r["outputs"] else "") + mark)
    return "\n".join(lines)


def describe(session_id: Optional[str] = None) -> str:
    out = outputs(session_id)
    if not out:
        return "Nothing generated in this session yet."
    return "Made in this session:\n" + "\n".join(f"  - {o['kind']}: {o['title']}  ({o['path']})" for o in out)
