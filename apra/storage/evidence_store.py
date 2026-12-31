"""Persistent source registry and extraction cache for APRA / PDF RAG.

Backward-compatible with the existing SQLite schema. Adds transactional source
synchronization: unchanged chunks retain their IDs and extraction cache, while
obsolete/changed chunks are retired. Existing database data is preserved.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


class EvidenceStore:
    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.last_sync_carried_extractions = 0
        self._initialize()

    def _connect(self):
        con = sqlite3.connect(str(self.database_path), timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=30000")
        return con

    def _initialize(self):
        with self._connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript("""
                CREATE TABLE IF NOT EXISTS sources (
                    source_pk INTEGER PRIMARY KEY AUTOINCREMENT,
                    fingerprint TEXT NOT NULL UNIQUE, filename TEXT NOT NULL,
                    page INTEGER NOT NULL, chunk_index INTEGER NOT NULL,
                    content_hash TEXT NOT NULL, source_text TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_sources_filename ON sources(filename);
                CREATE TABLE IF NOT EXISTS extractions (
                    extraction_pk INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_pk INTEGER NOT NULL, model_name TEXT NOT NULL,
                    prompt_version TEXT NOT NULL, extraction_text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'completed',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(source_pk, model_name, prompt_version),
                    FOREIGN KEY(source_pk) REFERENCES sources(source_pk) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_extractions_source ON extractions(source_pk);
                CREATE TABLE IF NOT EXISTS dossiers (
                    dossier_key TEXT PRIMARY KEY, filename TEXT NOT NULL,
                    model_name TEXT NOT NULL, prompt_version TEXT NOT NULL,
                    quality_mode TEXT NOT NULL, reasoning_enabled INTEGER NOT NULL,
                    dossier_text TEXT NOT NULL, source_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_dossiers_filename ON dossiers(filename);
                CREATE TABLE IF NOT EXISTS verifications (
                    verification_key TEXT PRIMARY KEY, claim_id TEXT NOT NULL,
                    verifier_version TEXT NOT NULL, status TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_verifications_claim ON verifications(claim_id);
            """)

    @staticmethod
    def _source_fingerprint(filename, page, chunk_index, text):
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        identity = f"{filename}\0{page}\0{chunk_index}\0{content_hash}"
        return hashlib.sha256(identity.encode("utf-8")).hexdigest(), content_hash

    @staticmethod
    def _format_source_id(source_pk):
        return f"S{int(source_pk):05d}"

    @classmethod
    def _to_record(cls, row):
        return {
            "source_id": cls._format_source_id(row["source_pk"]),
            "source_pk": int(row["source_pk"]), "filename": str(row["filename"]),
            "page": int(row["page"]), "chunk": int(row["chunk_index"]),
            "content_hash": str(row["content_hash"]), "text": str(row["source_text"]),
        }

    def list_stored_filenames(self):
        with self._connect() as con:
            rows = con.execute("SELECT DISTINCT filename FROM sources ORDER BY filename").fetchall()
        return [str(r["filename"]) for r in rows if r["filename"]]

    def get_sources_by_filename(self, filename):
        with self._connect() as con:
            rows = con.execute(
                """SELECT source_pk,filename,page,chunk_index,content_hash,source_text
                   FROM sources WHERE filename=? ORDER BY page,chunk_index,source_pk""",
                (filename,),
            ).fetchall()
        return [self._to_record(r) for r in rows]

    def register_sources(self, filename, chunks):
        records = []
        with self._connect() as con:
            for document, metadata in chunks:
                metadata = metadata or {}
                page, chunk = int(metadata.get("page", 0)), int(metadata.get("chunk", 0))
                text = str(document or "")
                fp, digest = self._source_fingerprint(filename, page, chunk, text)
                con.execute(
                    """INSERT OR IGNORE INTO sources
                       (fingerprint,filename,page,chunk_index,content_hash,source_text)
                       VALUES (?,?,?,?,?,?)""",
                    (fp, filename, page, chunk, digest, text),
                )
                row = con.execute(
                    """SELECT source_pk,filename,page,chunk_index,content_hash,source_text
                       FROM sources WHERE fingerprint=?""", (fp,)
                ).fetchone()
                if row is None:
                    raise RuntimeError("Could not register source passage.")
                con.execute("UPDATE sources SET last_seen_at=CURRENT_TIMESTAMP WHERE source_pk=?",
                            (row["source_pk"],))
                records.append(self._to_record(row))
        return records

    def sync_document_sources(self, filename, chunks):
        """Atomically sync the current chunk set without discarding unchanged evidence."""
        prepared, keep = [], set()
        for document, metadata in chunks:
            metadata = metadata or {}
            page, chunk = int(metadata.get("page", 0)), int(metadata.get("chunk", 0))
            text = str(document or "")
            fp, digest = self._source_fingerprint(filename, page, chunk, text)
            prepared.append((fp, page, chunk, digest, text))
            keep.add(fp)
        records = []
        with self._connect() as con:
            old = con.execute("SELECT source_pk,fingerprint,content_hash FROM sources WHERE filename=?",
                              (filename,)).fetchall()
            existing_fps = {r["fingerprint"] for r in old}
            obsolete = [r["source_pk"] for r in old if r["fingerprint"] not in keep]
            # Same paper + identical text, new page/chunk position: reuse its cached extractions
            # (extraction output depends on the passage text; page/chunk come from the record).
            reusable: Dict[str, List[int]] = {}
            for r in old:
                if r["fingerprint"] not in keep:
                    reusable.setdefault(r["content_hash"], []).append(int(r["source_pk"]))
            carried = 0
            for fp, page, chunk, digest, text in prepared:
                con.execute(
                    """INSERT OR IGNORE INTO sources
                       (fingerprint,filename,page,chunk_index,content_hash,source_text)
                       VALUES (?,?,?,?,?,?)""",
                    (fp, filename, page, chunk, digest, text),
                )
                row = con.execute(
                    """SELECT source_pk,filename,page,chunk_index,content_hash,source_text
                       FROM sources WHERE fingerprint=?""", (fp,)
                ).fetchone()
                if row is None:
                    raise RuntimeError("Could not synchronize source.")
                if fp not in existing_fps and digest in reusable:
                    olds = reusable[digest]
                    cur = con.execute(
                        f"""INSERT OR IGNORE INTO extractions
                            (source_pk,model_name,prompt_version,extraction_text,status)
                            SELECT ?,model_name,prompt_version,extraction_text,status FROM extractions
                            WHERE status='completed' AND source_pk IN ({','.join('?' * len(olds))})""",
                        (row["source_pk"], *olds),
                    )
                    carried += max(cur.rowcount, 0)
                con.execute("UPDATE sources SET last_seen_at=CURRENT_TIMESTAMP WHERE source_pk=?",
                            (row["source_pk"],))
                records.append(self._to_record(row))
            # Delete obsolete rows only after their extractions were copied (cascade).
            if obsolete:
                con.executemany("DELETE FROM sources WHERE source_pk=?", [(x,) for x in obsolete])
                con.execute("DELETE FROM dossiers WHERE filename=?", (filename,))
        self.last_sync_carried_extractions = carried
        return records

    def _source_pk(self, source_id):
        if not source_id or not source_id.startswith("S"):
            return None
        try:
            pk = int(source_id[1:])
        except ValueError:
            return None
        with self._connect() as con:
            row = con.execute("SELECT source_pk FROM sources WHERE source_pk=?", (pk,)).fetchone()
        return int(row["source_pk"]) if row else None

    def get_source(self, source_id):
        """Stored record for a short source id (S00012), or None if unknown."""
        if not source_id or not source_id.startswith("S"):
            return None
        try:
            pk = int(source_id[1:])
        except ValueError:
            return None
        with self._connect() as con:
            row = con.execute(
                """SELECT source_pk,filename,page,chunk_index,content_hash,source_text
                   FROM sources WHERE source_pk=?""", (pk,)
            ).fetchone()
        return self._to_record(row) if row else None

    def find_source(self, filename, page, chunk_index):
        """Current record for (filename, page, chunk), or None."""
        with self._connect() as con:
            row = con.execute(
                """SELECT source_pk,filename,page,chunk_index,content_hash,source_text
                   FROM sources WHERE filename=? AND page=? AND chunk_index=?
                   ORDER BY source_pk DESC LIMIT 1""", (filename, int(page), int(chunk_index))
            ).fetchone()
        return self._to_record(row) if row else None

    def get_extraction(self, source_id, model_name, prompt_version):
        pk = self._source_pk(source_id)
        if pk is None:
            return None
        with self._connect() as con:
            row = con.execute(
                """SELECT extraction_text FROM extractions
                   WHERE source_pk=? AND model_name=? AND prompt_version=? AND status='completed'""",
                (pk, model_name, prompt_version),
            ).fetchone()
        return str(row["extraction_text"]) if row else None

    def save_extraction(self, source_id, model_name, prompt_version, extraction_text,
                        status="completed"):
        pk = self._source_pk(source_id)
        if pk is None:
            raise KeyError(f"Unknown source ID: {source_id}")
        with self._connect() as con:
            con.execute(
                """INSERT INTO extractions
                   (source_pk,model_name,prompt_version,extraction_text,status)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(source_pk,model_name,prompt_version) DO UPDATE SET
                   extraction_text=excluded.extraction_text,status=excluded.status,
                   updated_at=CURRENT_TIMESTAMP""",
                (pk, model_name, prompt_version, extraction_text, status),
            )

    def get_dossier(self, key):
        with self._connect() as con:
            row = con.execute("SELECT dossier_text FROM dossiers WHERE dossier_key=?",
                              (key,)).fetchone()
        return str(row["dossier_text"]) if row else None

    def save_dossier(self, dossier_key, filename, model_name, prompt_version,
                     quality_mode, reasoning_enabled, dossier_text, source_count):
        with self._connect() as con:
            con.execute(
                """INSERT INTO dossiers
                   (dossier_key,filename,model_name,prompt_version,quality_mode,
                    reasoning_enabled,dossier_text,source_count)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(dossier_key) DO UPDATE SET
                   dossier_text=excluded.dossier_text,source_count=excluded.source_count,
                   created_at=CURRENT_TIMESTAMP""",
                (dossier_key, filename, model_name, prompt_version, quality_mode,
                 int(bool(reasoning_enabled)), dossier_text, int(source_count)),
            )

    def get_or_build_dossier(self, filename, source_records, model_name, prompt_version,
                             quality_mode, reasoning_enabled, builder):
        key = make_dossier_cache_key(filename, source_records, model_name, prompt_version,
                                     quality_mode, reasoning_enabled)
        cached = self.get_dossier(key)
        if cached is not None:
            return cached, True
        built = builder()
        self.save_dossier(key, filename, model_name, prompt_version, quality_mode,
                          reasoning_enabled, built, len(source_records))
        return built, False

    # ---------------------------------------------------------------- claim verifications
    def get_verification(self, key: str) -> Optional[str]:
        with self._connect() as con:
            row = con.execute("SELECT result_json FROM verifications WHERE verification_key=?",
                              (key,)).fetchone()
        return str(row["result_json"]) if row else None

    def save_verification(self, key: str, claim_id: str, verifier_version: str, status: str,
                          result_json: str) -> None:
        """record_verification_result (spec 5.4): every audit outcome is stored."""
        with self._connect() as con:
            con.execute(
                """INSERT INTO verifications (verification_key,claim_id,verifier_version,status,result_json)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(verification_key) DO UPDATE SET status=excluded.status,
                   result_json=excluded.result_json, created_at=CURRENT_TIMESTAMP""",
                (key, claim_id, verifier_version, status, result_json))

    def clear_paper_cache(self, filename):
        with self._connect() as con:
            con.execute("DELETE FROM dossiers WHERE filename=?", (filename,))
            con.execute(
                """DELETE FROM extractions WHERE source_pk IN
                   (SELECT source_pk FROM sources WHERE filename=?)""", (filename,)
            )

    def stats(self):
        with self._connect() as con:
            sources = con.execute("SELECT COUNT(*) n FROM sources").fetchone()["n"]
            extracts = con.execute(
                "SELECT COUNT(*) n FROM extractions WHERE status='completed'"
            ).fetchone()["n"]
            dossiers = con.execute("SELECT COUNT(*) n FROM dossiers").fetchone()["n"]
            rows = con.execute(
                """SELECT s.filename,COUNT(DISTINCT s.source_pk) source_count,
                   COUNT(DISTINCT CASE WHEN e.status='completed' THEN e.source_pk END) cached_count
                   FROM sources s LEFT JOIN extractions e ON e.source_pk=s.source_pk
                   GROUP BY s.filename ORDER BY s.filename"""
            ).fetchall()
        return {"database_path": str(self.database_path), "sources": int(sources),
                "cached_extractions": int(extracts), "cached_dossiers": int(dossiers),
                "by_paper": [dict(r) for r in rows]}


def make_dossier_cache_key(filename, source_records, model_name, prompt_version,
                           quality_mode, reasoning_enabled):
    payload = {
        "filename": filename,
        "sources": sorted((r["source_id"], r["content_hash"]) for r in source_records),
        "model": model_name, "prompt_version": prompt_version,
        "quality_mode": quality_mode, "reasoning_enabled": bool(reasoning_enabled),
        "dossier_schema": 4,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


_STORE: Optional[EvidenceStore] = None


def get_evidence_store() -> EvidenceStore:
    """Shared EvidenceStore at config.EVIDENCE_DB_PATH (created on first use)."""
    global _STORE
    if _STORE is None:
        from apra import config
        _STORE = EvidenceStore(config.EVIDENCE_DB_PATH)
    return _STORE
