"""Test fixtures: every test gets its own temp data folder - real data is never touched."""
from pathlib import Path
import os
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ["APRA_REF_LOOKUP"] = "0"         # no Crossref / OpenAlex calls from the offline tests
os.environ["APRA_RERANK"] = "0"              # no reranker download; tests that want it inject one
os.environ["APRA_INTENT_EXAMPLES"] = "0"    # no embedding calls: tests that want it inject an embedder


@pytest.fixture
def tmp_apra(tmp_path, monkeypatch):
    from apra import config
    from apra.storage import evidence_store
    from apra.tools.memory import user_memory

    monkeypatch.setattr(config, "EVIDENCE_DB_PATH", tmp_path / "evidence.sqlite3")
    monkeypatch.setattr(config, "MEMORY_DB_PATH", tmp_path / "memory.sqlite")
    monkeypatch.setattr(config, "AGENT_FILES_DIR", tmp_path / "agent_files")
    monkeypatch.setattr(config, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(config, "AUDIT_DIR", tmp_path / "audits")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(evidence_store, "_STORE", None)
    monkeypatch.setattr(user_memory, "_initialized", False)
    (tmp_path / "agent_files").mkdir()
    return tmp_path
