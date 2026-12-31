"""Stage S5: backup and restore round trip, damage detection, cancel, open databases."""
import sqlite3
import zipfile

import pytest

from apra.cli import backup as bk


def _apra(root):
    (root / "data").mkdir(parents=True)
    con = sqlite3.connect(root / "data" / "memory.sqlite")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE m (t TEXT)")
    con.execute("INSERT INTO m VALUES ('my project is APRA')")
    con.commit()                                       # left open: still in the WAL file
    (root / "research_library" / "papers").mkdir(parents=True)
    (root / "research_library" / "papers" / "a.pdf").write_bytes(b"%PDF-1.4 paper")
    (root / "report_profile.json").write_text('{"guide": "Dr. X"}', encoding="utf-8")
    (root / "src.py").write_text("code, not backed up", encoding="utf-8")
    return con


def test_round_trip_with_an_open_database(tmp_path):
    root = tmp_path / "APRA"
    con = _apra(root)
    z = bk.backup(root=root, log=lambda *a: None)
    con.close()
    assert bk.verify(z)["files"] == 3
    assert "src.py" not in zipfile.ZipFile(z).namelist()
    (root / "report_profile.json").write_text('{"guide": "changed"}', encoding="utf-8")
    (root / "research_library" / "papers" / "a.pdf").unlink()
    (root / "data" / "memory.sqlite").unlink()
    safety = bk.restore(z, root=root, log=lambda *a: None, ask=lambda q: "y")
    assert "Dr. X" in (root / "report_profile.json").read_text(encoding="utf-8")
    assert (root / "research_library" / "papers" / "a.pdf").read_bytes() == b"%PDF-1.4 paper"
    with sqlite3.connect(root / "data" / "memory.sqlite") as c:
        assert c.execute("SELECT t FROM m").fetchone()[0] == "my project is APRA"
    assert safety.exists() and "changed" in zipfile.ZipFile(safety).read("report_profile.json").decode()


def test_damaged_backup_and_cancel(tmp_path):
    root = tmp_path / "APRA"
    _apra(root).close()
    z = bk.backup(root=root, log=lambda *a: None)
    assert bk.restore(z, root=root, log=lambda *a: None, ask=lambda q: "n") is None
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(z) as src, zipfile.ZipFile(bad, "w") as dst:
        for n in src.namelist():
            dst.writestr(n, b"tampered" if n == "report_profile.json" else src.read(n))
    with pytest.raises(ValueError, match="damaged report_profile.json"):
        bk.verify(bad)
