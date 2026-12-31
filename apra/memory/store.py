"""APRA memory (Stage H, spec §12): one SQLite table, separate kinds, provenance on every record.

kinds
  personal    facts about the user ("my final year project is APRA")
  preference  how the user wants things ("I prefer more bullets in reports")
  project     decisions and notes for one of the user's projects ("for APRA we use Chroma")
  research    saved findings, research questions, literature notes, gap hypotheses
  report      one record per generated report (name, chapters, cited papers, files)
(conversation memory is the chat thread in data/checkpoints.sqlite, not stored here)

status: who vouches for the text (spec §12.5 "distinguish user-provided facts from AI-generated hypotheses")
  user_fact      the user said it
  verified       a sentence that passed the citation check against a paper passage; needs a source with a
                 filename and page - anything else is stored as a note, never as verified
  note           saved by the user from APRA's output, not verified
  ai_hypothesis  APRA's own inference (e.g. the "Taken together" research-gap sentence)
  record         a log entry written by APRA (reports)

Rules: exact duplicates are not stored twice (the old one is refreshed); a newer fact about the same subject
replaces the older one (kept in history, marked replaced); corrections keep the previous text in history;
deletion is soft (deleted_at) so a mistake can be traced.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

KINDS = ("personal", "preference", "project", "research", "report")
STATUSES = ("user_fact", "verified", "note", "ai_hypothesis", "record")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    history TEXT NOT NULL DEFAULT '[]',
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS memory_items_user_kind ON memory_items(user_id, kind);
"""


_IS = re.compile(r"^(?:that\s+)?(?:my|our|the)\s+(?P<subject>.{2,60}?)\s+(?:is|are|was|will be|=)\s+(?P<value>.+)$",
                 re.I)


def subject_of(fact: str, category: str = "") -> str:
    """'My final-year project is APRA' -> 'final year project'; the key that a newer fact replaces."""
    m = _IS.match((fact or "").strip().rstrip("."))
    if m:
        return norm(m.group("subject"))
    cat = norm(category)
    return cat if len(cat.split()) >= 2 else ""      # 'final_year_project' yes, 'project'/'skills' too vague


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@dataclass
class MemoryItem:
    id: int
    kind: str
    text: str
    status: str
    project: str = ""
    subject: str = ""
    source: Dict = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    history: List[Dict] = field(default_factory=list)

    def cite(self) -> str:
        """Where the text comes from, for display: 'realm.pdf, p. 3' / 'you' / 'APRA (not verified)'."""
        s = self.source or {}
        if s.get("filename"):
            return f"{s['filename']}, p. {s.get('page', '?')}"
        if s.get("report_id"):
            return s.get("name") or s["report_id"]
        return {"user_fact": "you", "note": "saved note, not verified", "ai_hypothesis": "APRA's inference, "
                "not verified", "verified": "verified", "record": "APRA"}.get(self.status, self.status)


def _row(r) -> MemoryItem:
    return MemoryItem(id=r[0], kind=r[1], project=r[2], subject=r[3], text=r[4], status=r[5],
                      source=json.loads(r[6] or "{}"), created_at=r[7], updated_at=r[8],
                      history=json.loads(r[9] or "[]"))


_COLS = "id, kind, project, subject, text, status, source, created_at, updated_at, history"


class MemoryStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)   # orchestrator threads
        self.conn.executescript(_SCHEMA)
        self._migrate_old()

    def close(self) -> None:
        self.conn.close()

    # ------------------------------------------------------------------ the prototype's table
    def _migrate_old(self) -> None:
        """Rows of the old flat 'memories' table become personal facts (once; the old table is renamed)."""
        old = self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='memories'").fetchone()
        if not old:
            return
        with self.conn:
            for uid, cat, fact, at in self.conn.execute(
                    "SELECT user_id, category, fact, created_at FROM memories ORDER BY id").fetchall():
                self.conn.execute(
                    "INSERT INTO memory_items (user_id, kind, project, subject, text, status, source, created_at, "
                    "updated_at) VALUES (?, 'personal', '', ?, ?, 'user_fact', ?, ?, ?)",
                    (uid, subject_of(fact, cat or ""), fact, json.dumps({"category": cat or ""}), at, at))
            self.conn.execute("ALTER TABLE memories RENAME TO memories_migrated")

    # ------------------------------------------------------------------ write
    def add(self, user_id: str, kind: str, text: str, *, status: str = "user_fact", project: str = "",
            subject: str = "", source: Optional[Dict] = None,
            replace_subject: bool = True) -> Tuple[MemoryItem, List[MemoryItem]]:
        """Save one record -> (record, records it replaced). Same text (same kind and project) -> the existing
        record is refreshed instead of a duplicate. replace_subject: older records with the same subject are
        replaced (soft-deleted, the new record's history names them)."""
        text = re.sub(r"\s+", " ", text or "").strip()
        if kind not in KINDS:
            raise ValueError(f"unknown memory kind {kind!r}")
        if status not in STATUSES:
            raise ValueError(f"unknown memory status {status!r}")
        if not text:
            raise ValueError("cannot save an empty memory")
        source = dict(source or {})
        if status == "verified" and not (source.get("filename") and source.get("page")):
            status = "note"                      # §12.5: never store an unsourced claim as verified
        t = now()
        same = [m for m in self.items(user_id, kinds=[kind], project=project) if norm(m.text) == norm(text)]
        if same:
            m = same[0]
            better = status == "verified" and m.status != "verified"
            with self.conn:
                self.conn.execute("UPDATE memory_items SET updated_at = ?, status = ?, source = ? WHERE id = ?",
                                  (t, status if better else m.status,
                                   json.dumps(source if better or not m.source else m.source), m.id))
            return self.get(user_id, m.id), []
        replaced: List[MemoryItem] = []
        if replace_subject and subject:
            replaced = [m for m in self.items(user_id, kinds=[kind], project=project) if m.subject == subject]
        with self.conn:
            for m in replaced:
                self.conn.execute("UPDATE memory_items SET deleted_at = ? WHERE id = ?", (t, m.id))
            hist = [{"at": t, "replaced": m.text, "id": m.id} for m in replaced]
            cur = self.conn.execute(
                "INSERT INTO memory_items (user_id, kind, project, subject, text, status, source, created_at, "
                "updated_at, history) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, kind, project, subject, text, status, json.dumps(source), t, t, json.dumps(hist)))
        return self.get(user_id, cur.lastrowid), replaced

    def correct(self, user_id: str, item_id: int, new_text: str) -> Optional[MemoryItem]:
        """Change a record's text; the old text stays in its history. A corrected verified finding is no
        longer what the paper said, so it becomes a note."""
        m = self.get(user_id, item_id)
        if m is None:
            return None
        hist = m.history + [{"at": now(), "was": m.text}]
        status = "note" if m.status == "verified" else m.status
        with self.conn:
            self.conn.execute("UPDATE memory_items SET text = ?, status = ?, updated_at = ?, history = ? "
                              "WHERE id = ?", (new_text.strip(), status, now(), json.dumps(hist), item_id))
        return self.get(user_id, item_id)

    def delete(self, user_id: str, item_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute("UPDATE memory_items SET deleted_at = ? WHERE id = ? AND user_id = ? "
                                    "AND deleted_at IS NULL", (now(), item_id, user_id))
        return cur.rowcount > 0

    # ------------------------------------------------------------------ read
    def get(self, user_id: str, item_id: int) -> Optional[MemoryItem]:
        r = self.conn.execute(f"SELECT {_COLS} FROM memory_items WHERE id = ? AND user_id = ? AND deleted_at IS "
                              "NULL", (item_id, user_id)).fetchone()
        return _row(r) if r else None

    def items(self, user_id: str, kinds: Optional[Sequence[str]] = None, project: Optional[str] = None,
              limit: int = 0) -> List[MemoryItem]:
        """Live records, newest first."""
        q, args = f"SELECT {_COLS} FROM memory_items WHERE user_id = ? AND deleted_at IS NULL", [user_id]
        if kinds:
            q += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        if project is not None:
            q += " AND project = ?"
            args.append(project)
        q += " ORDER BY updated_at DESC, id DESC" + (f" LIMIT {int(limit)}" if limit else "")
        return [_row(r) for r in self.conn.execute(q, args).fetchall()]

    def search(self, user_id: str, query: str, kinds: Optional[Sequence[str]] = None,
               project: Optional[str] = None, limit: int = 5, min_score: int = 1) -> List[Tuple[int, MemoryItem]]:
        """Records about what the query asks: subject named in the query = 10, else shared content words
        (project name counts as a word). -> [(score, record)], best first, newest first on ties."""
        q = f" {norm(query)} "
        words = {w for w in q.split() if len(w) > 2 and w not in STOP}
        words |= {s for w in words for s in SAME.get(w, ())}     # "my uni" finds "College is under VTU"
        out = []
        for m in self.items(user_id, kinds, project):
            if m.subject and f" {m.subject} " in q:
                score = 10
            else:
                src = m.source or {}                 # a finding is also about its paper and the question asked
                toks = set(norm(f"{m.text} {m.subject} {m.project} {src.get('filename', '')} {src.get('name', '')} "
                                f"{src.get('title', '')} {src.get('question', '')}").split())
                score = sum(1 for w in words if w in toks or (len(w) >= 4 and any(t.startswith(w) for t in toks)))
            if score >= min_score:
                out.append((score, m))
        out.sort(key=lambda x: -x[0])                   # stable: newest first among equals
        return out[:limit]


SAME = {w: {"uni", "university", "college"} - {w} for w in ("uni", "university", "college")}
STOP = {"what", "which", "who", "whom", "where", "when", "does", "did", "the", "are", "was", "you", "your", "have",
        "know", "remember", "about", "tell", "and", "for", "with", "that", "this", "my", "mine", "is", "do", "of",
        "saved", "save", "findings", "finding", "memory", "memories", "me", "any", "all", "from", "our", "we",
        "has", "had", "how", "why", "can", "could", "should", "would", "will", "into", "there", "their", "them",
        "its", "not", "but", "also", "use", "used", "uses", "using", "some", "more", "most"}

_STORES: Dict[str, MemoryStore] = {}


def store(path: Optional[Path] = None) -> MemoryStore:
    """The store at config.MEMORY_DB_PATH (one connection per path; tests point the path at a temp folder)."""
    from apra import config
    p = str(Path(path or config.MEMORY_DB_PATH).resolve())
    if p not in _STORES or not Path(p).exists():
        _STORES[p] = MemoryStore(Path(p))
    return _STORES[p]


def items_text(items: Iterable[MemoryItem]) -> str:
    return "\n".join(f"#{m.id} [{m.kind}{', ' + m.project if m.project else ''}] {m.text} ({m.cite()})"
                     for m in items)
