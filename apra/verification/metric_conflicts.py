"""Within-paper metric inconsistencies (spec 15.4).

Finds a percentage that one paper reports under two different metric names, e.g.
2026-AdvancedNetwork.pdf: 94.1% is "accuracy" on p.6 and "recall" on p.7. That is an
inconsistency in the *source*, not an APRA error - but a report must not repeat either
label as settled fact without flagging it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Dict, Iterable, List, Optional, Set, Tuple

_METRICS = [  # longest first, so "false positive rate" wins over "rate"
    ("false positive rate", r"false[\s-]*positive(?:s)?(?:\s+rate|\s+ratio)?"),
    ("false negative rate", r"false[\s-]*negative(?:s)?(?:\s+rate|\s+ratio)?"),
    ("true positive rate", r"true[\s-]*positive\s+rate"),
    ("detection rate", r"detection\s+rate"),
    ("packet loss", r"(?:packet|capture)?\s*loss(?:\s+percentage|\s+rate)?"),
    ("precision", r"precision"),
    ("recall", r"recall"),
    ("f1", r"f1(?:[\s-]*score)?|f[\s-]*score|f[\s-]*measure"),
    ("accuracy", r"accura(?:cy|te)"),
    ("error rate", r"error\s+rate"),
    ("cpu usage", r"cpu(?:\s+usage|\s+utili[sz]ation)?"),
]
_METRIC_RES = [(name, re.compile(rf"\b(?:{pat})\b", re.I)) for name, pat in _METRICS]
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(%|percent\b)", re.I)


@dataclass
class MetricMention:
    value: str
    label: str
    text: str
    page: Optional[int]
    source_ids: List[str]


@dataclass
class MetricConflict:
    value: str
    labels: List[str]
    mentions: List[MetricMention] = field(default_factory=list)

    def describe(self, filename: str) -> str:
        where = " and ".join(f"as {m.label} on p.{m.page} ({', '.join(m.source_ids[:1])})" for m in self.mentions)
        return f"{filename} reports {self.value}% {where} - check which metric is meant"


def label_for_number(text: str, start: int, prev_end: int) -> Optional[str]:
    """Metric named closest before the number, without crossing the previous number."""
    window = text[max(prev_end, start - 90):start]
    best: Tuple[int, Optional[str]] = (-1, None)
    for name, rx in _METRIC_RES:
        for m in rx.finditer(window):
            if m.start() > best[0]:
                best = (m.start(), name)
    if best[1] is None:   # "... 94.1% accuracy" - metric right after the number
        after = text[start:start + 40]
        for name, rx in _METRIC_RES:
            if rx.search(after.split(",")[0]):
                return name
    return best[1]


def metric_mentions(text: str, page: Optional[int], source_ids: List[str]) -> List[MetricMention]:
    out, prev_end = [], 0
    for m in _PCT_RE.finditer(text):
        label = label_for_number(text, m.start(), prev_end)
        if label:
            out.append(MetricMention(m.group(1), label, text, page, list(source_ids)))
        prev_end = m.end()
    return out


def find_metric_conflicts(items: Iterable[Tuple[str, Optional[int], List[str]]]) -> List[MetricConflict]:
    """items: (text, page, source_ids) for every fact of ONE paper."""
    by_value: Dict[str, List[MetricMention]] = {}
    for text, page, ids in items:
        for mention in metric_mentions(text, page, ids):
            by_value.setdefault(mention.value, []).append(mention)
    conflicts = []
    for value, mentions in by_value.items():
        labels: Set[str] = {m.label for m in mentions}
        if len(labels) > 1:
            first_per_label = {}
            for m in mentions:
                first_per_label.setdefault(m.label, m)
            conflicts.append(MetricConflict(value, sorted(labels), list(first_per_label.values())))
    return conflicts
