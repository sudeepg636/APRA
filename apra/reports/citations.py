"""Render citations only from the source registry map - never from model text."""
from __future__ import annotations

from typing import List


def format_citations(ids: List[str], source_map: dict) -> str:
    """'[file.pdf, Page 5] ...' for each id that resolves; unknown ids are dropped."""
    valid, seen = [], set()
    for sid in ids:
        if sid in source_map and sid not in seen:
            seen.add(sid)
            meta = source_map[sid]
            valid.append(f"[{meta['filename']}, Page {meta['page']}]")
    return " ".join(valid)
