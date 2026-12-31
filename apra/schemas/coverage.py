"""Coverage reporting (spec 9.6). Each measure is separate and must never be conflated:
processing 100% of chunks does not mean 100% of their information reached the report.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class PaperCoverage(BaseModel):
    filename: str
    quality_mode: str
    indexed_chunks: int                # available in the index for this paper
    selected_chunks: int               # chosen for this task (FAST samples, DEEP takes all)
    processed_chunks: int              # extraction completed (cache hit or new)
    failed_chunks: int                 # extraction failed after retries
    chunks_with_evidence: int          # produced >= 1 verified fact
    facts_retained: int                # facts in the per-paper dossier after dedup
    chunks_retained_in_dossier: int    # distinct source passages backing those facts
    sources_cited_in_report: Optional[int] = None   # distinct passages actually cited in the output
    page_count: Optional[int] = None
    low_text_pages: List[int] = Field(default_factory=list)

    @property
    def selected_pct(self) -> float:
        return 100.0 * self.selected_chunks / self.indexed_chunks if self.indexed_chunks else 0.0

    @property
    def processed_pct(self) -> float:
        return 100.0 * self.processed_chunks / self.selected_chunks if self.selected_chunks else 0.0

    def labels(self) -> List[str]:
        """Honest status labels for this paper's coverage."""
        out = []
        if self.quality_mode == "FAST" or self.selected_chunks < self.indexed_chunks:
            out.append("EXPLORATORY (partial source coverage)")
        if self.failed_chunks or self.processed_chunks < self.selected_chunks:
            out.append("INCOMPLETE (some passages not processed)")
        if self.low_text_pages:
            out.append("LOW-TEXT PAGES (figures, or scans OCR could not read)")
        return out
