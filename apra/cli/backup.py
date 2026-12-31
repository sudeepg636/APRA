"""Stage S5: backup and restore of everything that is the user's own (not in git).

    python main.py backup                 -> backups/APRA_backup_<date>.zip
    python main.py backup D:\\USB          -> the zip in that folder
    python main.py backup --check <zip>   -> verify a backup (every file against its checksum)
    python main.py restore <zip>          -> verify, back up the current state, then put the backup back

What is kept: data/ (index, evidence, memory, conversations, sessions, runs), research_library/ (papers,
collections, discovery history, manifests), outputs/ (reports, documents, notes), report_profile.json
(projects, students, guide), images/. SQLite databases are copied with SQLite's own backup, so a backup
taken while APRA is open is still consistent. Restore asks first and keeps a safety backup of what it replaces.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from apra import config

ROOT = config.ROOT_DIR
PARTS = ["data", "research_library", "outputs", "report_profile.json", "images"]
SKIP = {"__pycache__"}
_DB = (".sqlite", ".sqlite3", ".db")


def _files(root: Path) -> List[Path]:
    out = []
    for part in PARTS:
        p = root / part
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out += [f for f in p.rglob("*") if f.is_file() and not SKIP & set(f.parts)
                    and not f.name.endswith(("-wal", "-shm", "-journal"))]
    return out


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _snapshot(src: Path, dst: Path) -> None:
    """A consistent copy of a database that may be open (WAL included)."""
    a, b = sqlite3.connect(f"file:{src}?mode=ro", uri=True), sqlite3.connect(dst)
    try:                                       # 'with' only commits: closed explicitly or Windows keeps the lock
        a.backup(b)
    finally:
        a.close()
        b.close()


def backup(dest: Optional[Path] = None, root: Path = ROOT, log=print) -> Path:
    dest = Path(dest) if dest else root / "backups"
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"APRA_backup_{datetime.now():%Y-%m-%d_%H%M%S}.zip"
    files, manifest = _files(root), {}
    log(f"Backing up {len(files)} files to {out} ...")
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            rel = f.relative_to(root).as_posix()
            src = f
            if f.suffix in _DB:
                src = Path(tmp) / f"{len(manifest)}{f.suffix}"
                try:
                    _snapshot(f, src)
                except sqlite3.DatabaseError:  # not a database after all: the file as it is
                    src = f
            z.write(src, rel)
            manifest[rel] = {"size": src.stat().st_size, "sha256": _sha(src)}
        z.writestr("APRA_BACKUP.json", json.dumps({"created": datetime.now().isoformat(timespec="seconds"),
                                                   "files": manifest}, indent=1))
    mb = out.stat().st_size / 1e6
    log(f"Done: {len(manifest)} files, {mb:.1f} MB. Check it any time: python main.py backup --check \"{out}\"")
    return out


def verify(zip_path: Path) -> Dict[str, int]:
    """Every file present with its checksum; raises ValueError naming what is wrong."""
    with zipfile.ZipFile(zip_path) as z:
        try:
            meta = json.loads(z.read("APRA_BACKUP.json"))
        except KeyError:
            raise ValueError("not an APRA backup (APRA_BACKUP.json missing)")
        bad = []
        for rel, info in meta["files"].items():
            try:
                h = hashlib.sha256(z.read(rel)).hexdigest()
            except KeyError:
                bad.append(f"missing {rel}")
                continue
            if h != info["sha256"]:
                bad.append(f"damaged {rel}")
        if bad:
            raise ValueError(f"{len(bad)} problem(s): " + "; ".join(bad[:5]))
    return {"files": len(meta["files"]), "created": meta["created"]}


def restore(zip_path: Path, root: Path = ROOT, log=print, ask=input) -> Optional[Path]:
    """Verify, keep a safety backup of the current state, replace the backed-up parts. None when cancelled."""
    info = verify(zip_path)
    log(f"Backup of {info['created']} is complete ({info['files']} files, all checksums match).")
    answer = ask("Restoring replaces your current data, library, outputs and profile with this backup. "
                 "Close APRA in other windows first. Continue? [y/N] ").strip().lower()
    if answer not in ("y", "yes"):
        log("Cancelled - nothing changed.")
        return None
    safety = backup(root / "backups" / "before_restore", root=root, log=lambda *a: None)
    log(f"Safety backup of the current state: {safety}")
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if n != "APRA_BACKUP.json"]
        for part in PARTS:                      # what the backup holds replaces the current copy
            if any(n == part or n.startswith(part + "/") for n in names):
                p = root / part
                if p.is_dir():
                    shutil.rmtree(p)
                elif p.exists():
                    p.unlink()
        for n in names:
            target = (root / n).resolve()
            if root.resolve() not in target.parents:   # a zip entry must stay inside APRA's folder
                raise ValueError(f"unsafe path in backup: {n}")
            z.extract(n, root)
    log(f"Restored {len(names)} files. Start APRA again.")
    return safety


def main() -> None:
    args = sys.argv[2:]
    cmd = sys.argv[1] if len(sys.argv) > 1 else "backup"
    try:
        if cmd == "restore":
            if not args:
                print("Usage: python main.py restore <backup zip>   (backups are in the backups folder)")
                raise SystemExit(2)
            restore(Path(args[0]))
        elif args[:1] == ["--check"] and len(args) == 2:
            info = verify(Path(args[1]))
            print(f"OK: backup of {info['created']}, {info['files']} files, all checksums match.")
        else:
            backup(Path(args[0]) if args else None)
    except (ValueError, zipfile.BadZipFile, FileNotFoundError) as e:
        print(f"Backup problem: {e}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
