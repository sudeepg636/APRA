"""decompose_claims (spec 5.4, 8.4): turn finished report text into atomic, citable claims.

Deterministic. A line becomes a claim when it carries a citation: a source id (`S01993`,
[S01993], (SRC-DOC...)) or a human citation ([file.pdf, Page 3]). A human citation with no
source id becomes a claim with no source - it cannot be verified, which is the point.
Compound lines are split at semicolons; each part keeps the line's citations.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from apra.schemas.claims import Claim
from apra.tools.evidence.provenance import document_id_for

_ID_RE = re.compile(r"\b(S\d{4,}|SRC-DOC[0-9A-F]{4}-P\d{4,}-C\d{4,}-SPAN\d{2})\b")
_HUMAN_CITE_RE = re.compile(r"\[([^\[\]]+?\.pdf), Page (\d+)\]")
_BOLD_FILE_RE = re.compile(r"\*\*([^*]+?\.pdf)\*\*")
_PAGE_RE = re.compile(r"\bp\.(\d+)\b")
_QUOTE_RE = re.compile(r"[\"“]([^\"”]{12,})[\"”]")
_MARKUP_RE = re.compile(r"`[^`]*`|\*\*[^*]+\*\*|\[[A-Z_-]+\]|\[[^\[\]]+?\.pdf, Page \d+\]|\((?:SRC-[^)]+)\)")


def _clean(text: str) -> str:
    text = _MARKUP_RE.sub(" ", text)
    text = _ID_RE.sub(" ", text)
    text = re.sub(r"\bp\.\d+:?", " ", text)
    text = re.sub(r"^\s*[-*]\s*", "", text)
    text = re.sub(r"\s+—\s*$|\s+-\s*$", "", text.strip())
    text = re.sub(r"\s+", " ", text).strip(" :—-")
    return text


def decompose_claims(markdown: str, section_filter: Optional[set] = None) -> List[Claim]:
    claims: List[Claim] = []
    section = ""
    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            section = line.lstrip("#").strip()
            continue
        if section_filter is not None and section not in section_filter:
            continue
        ids = _ID_RE.findall(line)
        human = _HUMAN_CITE_RE.findall(line)
        if not ids and not human:
            continue
        files = _BOLD_FILE_RE.findall(line) + [f for f, _ in human]
        page = _PAGE_RE.search(line)
        claimed_page = int(page.group(1)) if page else (int(human[0][1]) if human else None)
        quote_m = _QUOTE_RE.search(line)
        quote = quote_m.group(1).strip() if quote_m else ""
        body = quote if quote and not _clean(line.replace(quote_m.group(0), "")) else _clean(line)
        parts = [p.strip() for p in re.split(r";\s+", body) if p.strip()] if not quote else [body]
        for part in parts:
            if len(part.split()) < 3:
                continue
            claims.append(Claim(
                text=part, source_ids=list(dict.fromkeys(ids)),
                paper_ids=sorted({document_id_for(f) for f in files}),
                quote=quote, claimed_page=claimed_page, category=section))
    return claims


def claims_from_facts(filename: str, facts_by_category: Dict[str, List[dict]]) -> List[Claim]:
    """One claim per dossier fact: the structured route (preferred over parsing text)."""
    doc = document_id_for(filename)
    out = []
    for category, facts in facts_by_category.items():
        for f in facts:
            out.append(Claim(text=f["fact"], source_ids=f.get("ids", []), paper_ids=[doc],
                             quote=f.get("quote", ""), claimed_page=f.get("page"), category=category))
    return out
