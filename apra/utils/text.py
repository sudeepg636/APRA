"""Shared deterministic text helpers (normalisation, tokens, quote/number checks)."""
from __future__ import annotations

import re
from typing import List
import unicodedata

# Run-local source IDs as written into prompts, e.g. [S00012]
SOURCE_ID_PATTERN = re.compile(r"\[(S\d{4,})\]")

_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with",
    "by", "from", "is", "are", "was", "were", "be", "been", "that", "this",
    "it", "their", "its", "as", "at", "which", "can", "may", "using", "use",
    "paper", "authors", "study", "studies", "system",
}


def norm(s: str) -> str:
    """Case-fold, unify quotes/dashes, keep word-like tokens (incl. 1.5, don't)."""
    s = unicodedata.normalize("NFKC", str(s)).casefold()
    s = s.replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-")
    return " ".join(re.findall(r"[a-z0-9]+(?:[.'-][a-z0-9]+)*", s))


def tokenize(text: str) -> List[str]:
    """Plain alphanumeric tokens, used by BM25 and fact-term matching."""
    return re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text).lower())


def fact_terms(text: str) -> set:
    """Content words of a fact (stopwords and <=2-char tokens removed)."""
    return {t for t in tokenize(text) if len(t) > 2 and t not in _STOPWORDS}


def norm_terms(text: str) -> set:
    """Like fact_terms but over `norm` tokens (keeps 1.5 / don't as one token).

    Used by the cross-paper comparison layer.
    """
    return {t for t in norm(text).split() if len(t) > 2 and t not in _STOPWORDS}


def quote_in_passage(quote: str, passage: str, min_words: int = 6) -> bool:
    """True when `quote` (>= min_words words) occurs verbatim (normalised) in `passage`."""
    q, p = norm(quote), norm(passage)
    if len(q.split()) < min_words:
        return False
    return bool(q and re.search(r"(?<![a-z0-9])" + re.escape(q) + r"(?![a-z0-9])", p))


_ANY_SOURCE_ID = re.compile(r"\[?\b(?:S\d{4,}|SRC-DOC[0-9A-F]{4}-P\d{4,}-C\d{4,}-SPAN\d{2})\b\]?")


def numbers_in(text: str) -> List[str]:
    """Numbers in text, ignoring the digits inside source IDs (S00012, SRC-DOC...-SPAN01)."""
    plain = _ANY_SOURCE_ID.sub("", text)
    return re.findall(r"\d+(?:\.\d+)?", plain)


def numbers_ok(fact_text: str, passage: str) -> bool:
    """Every number in the fact must appear in the passage."""
    passage_nums = set(re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", passage)))
    return all(n in passage_nums for n in numbers_in(fact_text))
