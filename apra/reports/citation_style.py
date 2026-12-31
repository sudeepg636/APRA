"""How citations look in the delivered document.

Internally every checked sentence carries its own tag "[2, p. 6]" so that it can be traced to the
page it came from (that trace is written to evidence_trace.md). The document itself uses plain IEEE
style: one "[2]" (or "[1, 3]") at the end of a paragraph, no page numbers, nothing in table cells.
"""
from __future__ import annotations

import re
from typing import List, Tuple

from apra.reports.grounded_writer import CITE_RE, parse_citations

_SPACE_PUNCT = re.compile(r"\s+([.,;:!?)])")


def strip_citations(text: str) -> Tuple[str, List[int]]:
    """-> (text without citation tags, reference numbers in first-use order)."""
    refs: List[int] = []
    for m in CITE_RE.finditer(text):
        for ref, _ in parse_citations(m.group(0)):
            if ref not in refs:
                refs.append(ref)
    body = _SPACE_PUNCT.sub(r"\1", re.sub(r"\s{2,}", " ", CITE_RE.sub("", text))).strip()
    return body, refs


def paragraph_style(text: str, n_papers: int) -> str:
    """'A [1, p. 2]. B [1, p. 3]. C [3, p. 1].' -> 'A. B. C [1, 3].' (out-of-range numbers are the
    paper's own references inside a quoted fact and are simply removed)."""
    body, refs = strip_citations(text)
    refs = [r for r in refs if 1 <= r <= n_papers]
    if not refs:
        return body
    tag = f" [{', '.join(str(r) for r in sorted(refs))}]"
    m = re.search(r"([.!?][\"'”]?)$", body)
    return body[:m.start()] + tag + m.group(1) if m else body + tag


def cell_style(text: str) -> str:
    return strip_citations(text)[0]
