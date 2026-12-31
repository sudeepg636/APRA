"""Sentence-aware chunking bounded by the embedder's input size."""
from __future__ import annotations

import re
from typing import List

from apra import config


def split_text(text: str, chunk_size: int | None = None, overlap: int | None = None,
               min_chars: int | None = None) -> List[str]:
    chunk_size = chunk_size or config.CHUNK_SIZE
    overlap = config.CHUNK_OVERLAP if overlap is None else overlap
    min_chars = config.MIN_CHUNK_CHARS if min_chars is None else min_chars

    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\[])", text)
    pieces = []
    for s in sentences:
        while len(s) > chunk_size:
            cut = s.rfind(" ", 0, chunk_size)
            cut = cut if cut > 0 else chunk_size
            pieces.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            pieces.append(s)

    chunks, current = [], ""
    for s in pieces:
        if current and len(current) + len(s) + 1 > chunk_size:
            chunks.append(current.strip())
            tail = current[-overlap:]
            tail = tail[tail.find(" ") + 1:] if " " in tail else tail
            current = (tail + " " + s).strip()
        else:
            current = (current + " " + s).strip()
    if current.strip():
        chunks.append(current.strip())
    return [c for c in chunks if len(c) >= min_chars]
