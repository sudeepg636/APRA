"""Validate the real library against the Stage C contracts (no LLM calls).

    python scripts/check_contracts.py

Checks that every stored source converts to an EvidenceItem, every manifest to a
SourceDocument, and every fact in every cached dossier to ExtractedFact + ResearchFinding.
Exit code 1 if anything fails validation.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import ValidationError  # noqa: E402

from apra import config  # noqa: E402
from apra.schemas import (EvidenceItem, ExtractedFact, ResearchFinding, SourceDocument)  # noqa: E402
from apra.storage.evidence_store import get_evidence_store  # noqa: E402
from apra.tools.evidence.provenance import resolve_source_id  # noqa: E402


def main() -> int:
    problems: Counter = Counter()
    examples: dict = {}

    def fail(kind: str, err: Exception) -> None:
        problems[kind] += 1
        examples.setdefault(kind, str(err).splitlines()[:3])

    store = get_evidence_store()
    n_src = 0
    for fn in store.list_stored_filenames():
        for rec in store.get_sources_by_filename(fn):
            n_src += 1
            try:
                EvidenceItem.from_source(resolve_source_id(rec["source_id"]))
            except Exception as e:      # noqa: BLE001
                fail("source", e)

    n_man = 0
    for path in sorted(config.MANIFEST_DIR.glob("*.manifest.json")):
        n_man += 1
        try:
            SourceDocument.from_manifest(json.loads(path.read_text(encoding="utf-8")))
        except ValidationError as e:
            fail("manifest", e)

    n_dossier = n_fact = 0
    con = sqlite3.connect(config.EVIDENCE_DB_PATH)
    for (raw,) in con.execute("SELECT dossier_text FROM dossiers"):
        n_dossier += 1
        for facts in json.loads(raw).values():
            for f in facts:
                n_fact += 1
                try:
                    ResearchFinding.from_fact(ExtractedFact.model_validate(f))
                except ValidationError as e:
                    fail("fact", e)
    con.close()

    print(f"sources={n_src} manifests={n_man} dossiers={n_dossier} facts={n_fact}")
    for kind, count in problems.items():
        print(f"FAILED {kind}: {count}  e.g. {examples[kind]}")
    print("OK" if not problems else "CONTRACT VIOLATIONS")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
