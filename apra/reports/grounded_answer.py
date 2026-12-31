"""Answer a question from retrieved passages, then verify every cited sentence (spec 5.4, 15).

compose_answer  (Report Generation Agent role): the model sees numbered passages [P1]..[Pk] with
                paper and page, and must tag each sentence that uses a passage.
verify_answer   (Citation and Evidence Agent role), deterministic + NLI:
                * a tag must name a passage that was actually given
                * every number in a cited sentence must appear in its cited passage(s)
                * the sentence (attribution framing removed) must be entailed by one of its passages
                  (if a different passage entails it, the citation is moved there)
                * an uncited sentence may not carry numbers or paper-only names (it is the
                  assistant's own explanation, shown as such)
                Failed sentences are removed and listed. The answer is "supported" only if every
                kept finding sentence passed.
render_answer   turns [P3] into [1] and adds a source list "filename, p. x".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from apra.reports.grounded_writer import _META_RE, neutral_form, split_sentences
from apra.utils.text import fact_terms, numbers_in

ANSWER_ENTAIL_MIN = 0.70            # passages are longer than facts: slightly lower than the writer's 0.80
NEAR_MIN, NEAR_WORDS = 0.50, 0.80   # a near miss whose words are the passage's own (I3: correct answers at 0.60)


def _near_miss(plain: str, cited: str, best: float) -> bool:
    """Kept although NLI is under the bar: worded like the passage, or a number read from a table (NLI reads
    table text badly: '44.5 EM on Natural Questions' scored 0.20). Numbers were already checked by the caller."""
    want = fact_terms(plain)
    if len(want) < 6:
        return False
    share = len(want & fact_terms(cited)) / len(want)
    return (best >= NEAR_MIN and share >= NEAR_WORDS) or (bool(numbers_in(plain)) and share == 1.0)
TAG_RE = re.compile(r"\[\s*P\s*(\d+)(?:\s*[,;]\s*P?\s*(\d+))*\s*\]", re.I)
_ALL_TAGS_RE = re.compile(r"\[\s*P\s*\d+(?:\s*[,;]\s*P?\s*\d+)*\s*\]", re.I)

ANSWER_SYSTEM = (
    "You are a careful research assistant. Answer the user's question using ONLY the numbered passages "
    "from their research papers. End every sentence that uses a passage with its tag, e.g. [P2] or "
    "[P1, P3]. A tagged sentence must say only what that passage says - no extra reasons, numbers or "
    "adjectives. You may add short linking or explanatory sentences without a tag, but never put a "
    "paper's findings, numbers or tool names in an untagged sentence. If the passages do not answer the "
    "question, say clearly what is missing instead of guessing. State findings directly (\"Wireshark decodes "
    "...\", not \"The passages mention that ...\") and never write file names. The [P#] tags at the end of "
    "sentences are REQUIRED - an untagged finding is deleted. Plain prose, no markdown headings.")
ANSWER_SCHEMA = {"type": "object", "required": ["paragraphs"], "properties": {
    "paragraphs": {"type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "string"}},
    "answered": {"type": "boolean"}}}


@dataclass
class Passage:
    n: int
    source_id: str
    filename: str
    page: int
    text: str
    section: str = ""

    def label(self) -> str:
        return f"[P{self.n}] {self.filename}, p. {self.page}" + (f" ({self.section[:60]})" if self.section else "")


def passages_from(retrieved: Sequence[dict]) -> List[Passage]:
    return [Passage(i, r["source_id"], r["filename"], int(r["page_number"]), r["text"], r.get("section_heading") or "")
            for i, r in enumerate(retrieved, 1)]


def compose_answer(question: str, passages: List[Passage], llm, mode: str = "answer",
                   context: str = "") -> dict:
    if not passages:
        return {"paragraphs": ["None of your indexed papers contains a passage relevant to this question."],
                "answered": False}
    task = ("State the limitations, open problems and future work the passages report, one tagged sentence each, "
            "in the passage's own terms. Then add ONE untagged closing sentence starting 'Taken together,' that "
            "names the research gap they point to, without numbers or tool names." if mode == "gaps" else
            "Begin with ONE sentence that directly answers exactly what was asked, in the passage's own words, with "
            "its tag (e.g. 'RAG uses BART-large as its generator [P3].'). Then add supporting detail. Answer in 1-3 "
            "short paragraphs.")
    block = "\n\n".join(f"{p.label()}\n{p.text}" for p in passages)
    user = ((f"Conversation context: {context}\n\n" if context else "") +
            f"Question: {question}\n\nPassages:\n{block}\n\n{task}")
    return llm.chat_json(ANSWER_SYSTEM, user, ANSWER_SCHEMA, retries=1)


def _tags(sentence: str) -> List[int]:
    out: List[int] = []
    for m in _ALL_TAGS_RE.finditer(sentence):
        out += [int(x) for x in re.findall(r"\d+", m.group(0))]
    return list(dict.fromkeys(out))


@dataclass
class Verified:
    paragraphs: List[str] = field(default_factory=list)       # with [P#] tags
    kept: int = 0
    cited_kept: int = 0
    removed: List[Tuple[str, str]] = field(default_factory=list)
    used: List[int] = field(default_factory=list)              # passage numbers cited in the kept text
    nli_available: bool = True
    answered: bool = True

    @property
    def status(self) -> str:
        if not self.nli_available:
            return "unverified"
        if self.cited_kept == 0:
            return "no_supported_findings"
        return "supported" if not self.removed else "supported_with_removals"


_ANS_FRAME_RE = re.compile(
    r"^(?:according to [^,]{3,80},\s*|(?:the |these |both |all |several )?(?:indexed |retrieved |available |"
    r"provided |two |three )?(?:papers?|passages?|studies|study|sources?|authors|literature)(?: \[\w+\])? "
    r"(?:also |further )?(?:mention|describe|discuss|note|state|report|highlight|show|explain|propose|list|"
    r"identify|suggest|present|point out)s?(?: that)?\s+|(?:one|a|another|the|a key|a further|an important) "
    r"(?:main |key |major )?(?:limitation|gap|research gap|challenge|finding|future (?:work )?direction|"
    r"open problem|drawback)(?: noted| identified| reported| mentioned| highlighted)? (?:is|was) (?:that )?)", re.I)


def answer_forms(hyp: str) -> set:
    """The sentence, and versions without attribution framing (the citation carries the attribution)."""
    out = {hyp, neutral_form(hyp)}
    bare = _ANS_FRAME_RE.sub("", hyp.strip())
    if bare and bare != hyp.strip():
        bare = bare[:1].upper() + bare[1:]
        out |= {bare, neutral_form(bare)}
    return {h for h in out if h}


def _entail(nli, premise: str, hypothesis: str) -> float:
    return max(nli._score(premise, h)["entailment"] for h in answer_forms(hypothesis))


def _without_filenames(s: str, names: Sequence[str]) -> str:
    for n in sorted(set(names), key=len, reverse=True):
        for form in (n, n.rsplit(".", 1)[0]):
            s = re.sub(r"\b(?:the |this )?" + re.escape(form) + r"(?: (?:paper|study|pdf))?", "this paper", s, flags=re.I)
    return re.sub(r"(^|[.!?]\s+)this paper", lambda m: m.group(1) + "This paper", s)


def verify_answer(draft: dict, passages: List[Passage], nli, paper_names: Sequence[str] = ()) -> Verified:
    by_n: Dict[int, Passage] = {p.n: p for p in passages}
    v = Verified(answered=bool(draft.get("answered", True)))
    v.nli_available = bool(nli is not None and nli._load())
    names = {n.lower() for n in paper_names}
    for para in draft.get("paragraphs", []):
        kept: List[str] = []
        prev_removed = False
        for s in split_sentences(para):
            n_removed = len(v.removed)
            _check_sentence(s, v, kept, by_n, passages, nli, names, paper_names, prev_removed)
            prev_removed = len(v.removed) > n_removed
        if kept:
            v.paragraphs.append(" ".join(kept))
    v.used = list(dict.fromkeys(v.used))
    return v


_DANGLING_RE = re.compile(r"^(?:these|they|it|its|their|such|those|this(?! paper\b))\b", re.I)
_FRAME_WORDS = {"indexed", "papers", "paper", "study", "studies", "mention", "mentions", "mentioned", "include",
                "includes", "including", "such", "tools", "tool", "list", "lists", "name", "names", "named", "also",
                "other", "several", "various", "used", "uses", "among", "them", "these", "examples", "example",
                "popular", "common", "commonly", "widely", "discussed", "describe", "describes", "authors"}


def _list_support(plain: str, cited: str) -> bool:
    """A list sentence ("... mention Wireshark, Ethereal, TCP Dump and Scapy as capture tools"): every named
    item appears in the cited passages and every other content word does too (framing words aside).
    Each item is a fact on its own, which one NLI call over several passages cannot see."""
    if plain.count(",") < 2:
        return False
    body = re.sub(r"^\S+\s*", "", plain)                       # sentence-initial capital is not a name
    items = re.findall(r"[A-Z][\w/+.-]*(?:\s+[A-Z][\w/+.-]*)*|\b\w*[a-z][A-Z]\w*\b", body)
    items = [i.strip(" .") for i in items if i.strip(" .")]
    low = cited.lower()
    if len(items) < 3 or not all(re.sub(r"\s+", " ", i.lower()) in re.sub(r"\s+", " ", low) for i in items):
        return False
    rest = body
    for i in items:
        rest = rest.replace(i, " ")
    words = [w for w in re.findall(r"[a-z]{4,}", rest.lower()) if w not in _FRAME_WORDS]
    return all(w in low or w.rstrip("s") in low for w in words)


def _keep(v: Verified, kept: List[str], plain: str, tags: Sequence[int]) -> None:
    kept.append(_tagged(plain, tags))
    v.kept += 1
    v.cited_kept += 1
    v.used += list(tags)


def _check_sentence(s, v: Verified, kept: List[str], by_n, passages, nli, names, paper_names, prev_removed) -> None:
    """Verify one drafted sentence: keep it in `kept` (re-tagged) or add it to v.removed with the reason."""
    plain = re.sub(r"\s+([.,;:!?])", r"\1", _ALL_TAGS_RE.sub("", s).strip())
    names_paper = any(n in plain.lower() or n.rsplit(".", 1)[0] in plain.lower() for n in names)
    plain = _without_filenames(plain, paper_names)
    if not plain:
        return
    if prev_removed and _DANGLING_RE.match(plain):
        v.removed.append((plain, "refers back to a sentence that was removed"))
        return
    if _META_RE.search(plain):
        v.removed.append((plain, "talks about the instructions, not the question"))
        return
    tags = _tags(s)

    if not tags:                                              # the assistant's own sentence, or an untagged finding
        nums = numbers_in(plain)
        if nums:
            v.removed.append((plain, f"states numbers {nums[:2]} without citing a passage"))
            return
        if v.nli_available:                                   # cite it if a passage says it
            scores = {p.n: _entail(nli, p.text, plain) for p in passages}
            if scores and max(scores.values()) >= ANSWER_ENTAIL_MIN:
                _keep(v, kept, plain, [max(scores, key=scores.get)])
                return
        if names_paper or _ABOUT_PAPERS_RE.search(plain):
            v.removed.append((plain, "states what the papers say without citing a passage"))
            return
        kept.append(plain)
        v.kept += 1
        return

    bad = [t for t in tags if t not in by_n]
    if bad:
        v.removed.append((plain, f"cites passage(s) {bad} that were not retrieved"))
        return
    cited_text = " ".join(by_n[t].text for t in tags)
    missing = [x for x in numbers_in(plain) if x not in numbers_in(cited_text)]
    if missing:
        v.removed.append((plain, f"number(s) {missing[:2]} not in the cited passage"))
        return
    if not v.nli_available:
        _keep(v, kept, plain, tags)
        return

    scores = {t: _entail(nli, by_n[t].text, plain) for t in tags}
    best_t, best = max(scores.items(), key=lambda kv: kv[1])
    if best >= ANSWER_ENTAIL_MIN:
        _keep(v, kept, plain, [t for t, sc in scores.items() if sc >= ANSWER_ENTAIL_MIN])
        return
    if _list_support(plain, cited_text):                      # a list of named items, each in the passages
        named = re.findall(r"[A-Z]\w+", plain[1:])
        _keep(v, kept, plain, [t for t in tags if any(w.lower() in by_n[t].text.lower() for w in named)] or tags)
        return
    if len(tags) > 1:                                         # a synthesis across its cited passages
        joint = _entail(nli, cited_text, plain)
        if joint >= ANSWER_ENTAIL_MIN:
            _keep(v, kept, plain, tags)
            return
        best = max(best, joint)
    if _near_miss(plain, cited_text, best):
        _keep(v, kept, plain, tags)
        return
    others = {p.n: _entail(nli, p.text, plain) for p in passages if p.n not in scores
              and not [x for x in numbers_in(plain) if x not in numbers_in(p.text)]}
    if others:                                                # maybe another retrieved passage supports it
        o_t, o = max(others.items(), key=lambda kv: kv[1])
        if o >= ANSWER_ENTAIL_MIN:
            _keep(v, kept, plain, [o_t])
            return
    v.removed.append((plain, f"not supported by the cited passage (entailment {best:.2f})"))


_ABOUT_PAPERS_RE = re.compile(r"\b(?:the|these|both|all|indexed|retrieved) (?:indexed )?(?:papers?|stud(?:y|ies)|"
                              r"passages?|authors|sources)\b|\bthis paper\b", re.I)


def _tagged(plain: str, tags: Sequence[int]) -> str:
    end = plain[-1] if plain[-1:] in ".!?" else "."
    body = plain[:-1] if plain[-1:] in ".!?" else plain
    return f"{body} {_fmt(tags)}{end}"


def _fmt(tags: Sequence[int]) -> str:
    return "[" + ", ".join(f"P{t}" for t in tags) + "]"


def render_answer(v: Verified, passages: List[Passage]) -> Tuple[str, List[str]]:
    """-> (answer text with [1], [2] ..., numbered source lines)."""
    by_n = {p.n: p for p in passages}
    order: List[Tuple[str, int]] = []                  # (filename, page) in first-use order
    num_of: Dict[int, int] = {}
    for t in v.used:
        key = (by_n[t].filename, by_n[t].page)
        if key not in order:
            order.append(key)
        num_of[t] = order.index(key) + 1

    def sub(m):
        nums = sorted({num_of[int(x)] for x in re.findall(r"\d+", m.group(0)) if int(x) in num_of})
        return "[" + ", ".join(str(n) for n in nums) + "]" if nums else ""
    text = "\n\n".join(_ALL_TAGS_RE.sub(sub, p) for p in v.paragraphs)
    sources = [f"[{i}] {fn}, p. {pg}" for i, (fn, pg) in enumerate(order, 1)]
    return text, sources
