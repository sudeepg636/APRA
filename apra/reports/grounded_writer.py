"""LLM report writing grounded in verified evidence (spec 5.5, 8.3, 38.4).

The LLM writes the connecting text of a report (introduction, design, discussion, conclusion,
per-paper reviews). It only ever sees *verified* findings, each tagged with its citation
"[n, p. x]". Everything it writes is checked sentence by sentence before it can enter the report:

  * a sentence with a citation must be entailed (NLI >= 0.80) by the verified facts of the cited
    paper and page(s); its block then carries those facts' source ids
  * a citation to a paper/page with no verified fact fails
  * every number must appear in the user's brief or in a verified fact (no invented results)
  * in the literature survey every sentence must carry a citation

Failing sentences are dropped and logged; a section with nothing left is redrafted once with the
reasons, then replaced by an honest note. LLM output is cached on disk (keyed by model + prompt),
the checks always re-run, so changing a threshold never needs the LLM again.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from apra.reports.mermaid_diagrams import MERMAID_KINDS
from apra.reports.diagram_style import (MERMAID_SEQUENCE_INIT, arch_to_dot, dot_block, dot_dfd0, dot_dfd1,  # noqa: F401
                                       dot_usecase)
from apra.reports.evidence_audit import EvidenceBundle
from apra.schemas.report import ReportBlock
from apra.tools.evidence.dossier import facts_for, rank_facts
from apra.utils.text import norm_terms, numbers_in

ENTAIL_MIN = 0.80
WRITER_VERSION = "grounded-writer-v1(e0.80)"
# "[2]", "[2, p. 6]", "[2, pp. 6, 7]" and combined "[1, p. 2; 3, p. 1]"
_ONE = r"\d+(?:\s*,\s*pp?\.\s*\d+(?:\s*[,\-–]\s*\d+)*)?"
CITE_RE = re.compile(rf"\[\s*{_ONE}(?:\s*;\s*{_ONE})*\s*\]")
_PART_RE = re.compile(r"(\d+)(?:\s*,\s*pp?\.\s*([\d,\s\-–]+))?")
_SENT_RE = re.compile(r"(?<=[.!?])(?:\s*\[[^\]]*\])*\s+(?=[A-Z(\"'])")
ALL_CATEGORIES = ["objective", "problem", "methodology", "algorithms", "dataset", "metrics", "results",
                  "advantages", "limitations", "future_work"]

SYSTEM = ("You write one section of a {kind} in formal academic English. Plain prose: no markdown, no "
          "headings, no numbering inside the text. You are given VERIFIED FINDINGS from research papers; each "
          "ends with a citation tag such as [2, p. 6]. When a sentence uses a finding, end that sentence with the "
          "finding's tag copied exactly. A cited sentence must be a close paraphrase of one finding (two at most) "
          "and add nothing to it: no reasons, effects, comparisons or adjectives the finding does not state. Put "
          "your own linking or commentary in separate sentences without a tag. Findings belong to the papers: "
          "never describe the author's own project with a finding or with details only a paper gives (its "
          "speeds, hardware, testbed, tool names); describe the project only from the project brief and do not "
          "tag brief statements. "
          "Never invent papers, authors, citations, numbers or results. Use a number only if it appears in the "
          "project brief or in a finding. When something is not known, write about it in general terms.")
PLAN_SYSTEM = ("You plan chapters of an engineering project report. Each section gets its own points; a point "
               "appears in one section only. Answer only with the requested JSON.")
PLAN_SCHEMA = {"type": "object", "required": ["sections"], "properties": {"sections": {
    "type": "array", "minItems": 1, "maxItems": 20, "items": {
        "type": "object", "required": ["heading", "points"],
        "properties": {"heading": {"type": "string"},
                       "points": {"type": "array", "minItems": 1, "maxItems": 5, "items": {"type": "string"}}}}}}}
# a sentence that names the papers ("the authors propose", "recent studies show") must cite one
_CREDITS_PAPERS = re.compile(r"(?i)\b(?:the|these|its|their) authors?\b|\brecent (?:papers?|studies|work|research|"
                             r"literature)\b|\b(?:researchers|scholars)\s+(?:have\s+)?(?:propos|show|highlight|"
                             r"found|report|argu|demonstrat|stress|note)|\bthe (?:surveyed )?(?:papers?|studies)\s+"
                             r"(?:show|highlight|report|propos|stress|note|find|found|argue)|"
                             r"\b(?:existing|current|recent|prior|previous)?\s*(?:literature|studies|research|work)\s+"
                             r"(?:reports?|indicates?|shows?|suggests?|highlights?|finds?|found|demonstrates?)\b")
# facts phrased about the paper itself read badly in another text: "The section demonstrates ..."
_REPORT_SPEAK = re.compile(r"(?i)^(?:the|this) (?:section|chapter|figure|table|appendix|report)\b")
FACT_SHARE_MIN = 0.6         # share of the fact's words the rejected sentence must contain to be replaced by it
RELEVANT_MIN = 0.30   # cosine (all-minilm) fact vs 'topic. heading'; red-teaming papers 2026-12-07: on-topic 0.34-0.76,
                      # 'benchmarks measure capabilities' 0.11, 'disclosure of vulnerabilities' -0.11


def _validate_plan(d: dict) -> dict:
    secs = [{"heading": str(s.get("heading", "")).strip(),
             "points": [re.sub(r"\s+", " ", str(p)).strip(" -•") for p in s.get("points") or [] if str(p).strip()]}
            for s in d.get("sections") or [] if isinstance(s, dict)]
    secs = [s for s in secs if s["heading"] and s["points"]]
    if not secs:
        raise ValueError("no sections with points")
    return {"sections": secs}


def _cos(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


# a section's first sentence that leans on text it does not have ("Furthermore, ...", "To address these
# gaps, ...", "It integrates ...") - left over when the checks drop the sentences before it
_LEAD_IN = re.compile(
    r"^(?:(?:furthermore|moreover|additionally|in addition|however|consequently|therefore|thus|hence|also|"
    r"similarly|likewise|nevertheless|nonetheless|as a result|in contrast|accordingly|finally|overall)\s*,?\s+|"
    r"(?:to address|to overcome|to solve|in response to|building on|building upon|given|despite|because of|"
    r"beyond|against|with)\s+(?:these|this|those|such|the above|the aforementioned)\b[^,]{0,60},\s*)", re.I)
# "It integrates / It also uses / It was built" - not "It is important to"; "This allows ..." - not "This process"
_IT = re.compile(r"^(?:It\s+(?=(?:also\s+)?(?!is\b)[a-z]+s\b|was\b|has\b|can\b|will\b)|"
                 r"This\s+(?=(?:allows|enables|ensures|makes|helps|provides|lets)\b))")


def fix_opening(text: str, subject: str = "") -> str:
    """'Furthermore, while X ...' -> 'While X ...'; 'It integrates ...' -> '<subject> integrates ...'.
    Returns '' when the opening sentence cannot stand alone and there is no subject to name."""
    t = _LEAD_IN.sub("", text, count=1)
    if t != text and t:
        t = t[0].upper() + t[1:]
    if _IT.match(t):
        if not subject:
            return " ".join(split_sentences(t)[1:])
        t = _IT.sub(subject + " ", t, count=1)
    return t


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", CITE_RE.sub("", text.lower())) if len(w) > 3}


def _seen(words: set, said: Sequence[set], same: float = 0.6) -> bool:
    """True when a sentence with these words was already written (overlap of the smaller set)."""
    return len(words) >= 4 and any(len(words & s) / min(len(words), len(s)) >= same for s in said if len(s) >= 4)


def cap_prose(blocks: List[ReportBlock], max_paragraphs: int, max_words: int = 130) -> List[ReportBlock]:
    """Short prose, the detail in bullets (user, 2026-12-07): at most max_paragraphs paragraphs, each cut
    at a sentence boundary near max_words."""
    out, n = [], 0
    for b in blocks:
        if b.kind != "paragraph":
            out.append(b)
            continue
        n += 1
        if n > max_paragraphs:
            continue
        sents, words = [], 0
        for s in split_sentences(b.text):
            w = len(s.split())
            if sents and words + w > max_words:
                break
            sents.append(s)
            words += w
        out.append(b.model_copy(update={"text": " ".join(sents)}) if len(sents) < len(split_sentences(b.text))
                   else b)
    return out


SECTION_SCHEMA = {"type": "object", "required": ["paragraphs"],
                  "properties": {"paragraphs": {"type": "array", "minItems": 1, "maxItems": 6,
                                                "items": {"type": "string"}},
                                 "bullets": {"type": "array", "maxItems": 12, "items": {"type": "string"}},
                                 "steps": {"type": "array", "maxItems": 12, "items": {"type": "string"}}}}


# ------------------------------------------------------------------ findings available to the writer
@dataclass
class Finding:
    ref: int
    filename: str
    pages: List[int]
    fact: str
    ids: List[str]
    category: str

    @property
    def tag(self) -> str:
        p = self.pages
        return f"[{self.ref}, p. {p[0]}]" if len(p) == 1 else f"[{self.ref}, pp. {', '.join(map(str, p))}]"


class FindingIndex:
    """Verified facts of the report's papers, addressable by citation."""

    def __init__(self, bundle: EvidenceBundle, papers: List[str]):
        self.papers = papers
        self.findings: List[Finding] = []
        seen = set()
        for ref, fn in enumerate(papers, 1):
            for cat in ALL_CATEGORIES:
                for f in rank_facts(facts_for(bundle.papers[fn].shown_dossier, [cat], include_related=False), cat):
                    key = (fn, f["fact"])
                    if key in seen:
                        continue
                    seen.add(key)
                    pages = sorted({int(bundle.source_map[s]["page"]) for s in f.get("ids", [])
                                    if s in bundle.source_map}) or [int(f.get("page", 0))]
                    self.findings.append(Finding(ref, fn, pages, f["fact"], list(f.get("ids", [])), cat))
        self.numbers = {n for f in self.findings for n in numbers_in(f.fact)}

    def select(self, categories: Sequence[str] = (), refs: Sequence[int] = (), per_paper: int = 6) -> List[Finding]:
        out, count = [], {}
        for f in self.findings:
            if (categories and f.category not in categories) or (refs and f.ref not in refs):
                continue
            if count.get(f.ref, 0) >= per_paper:
                continue
            count[f.ref] = count.get(f.ref, 0) + 1
            out.append(f)
        return out

    def for_citation(self, ref: int, pages: Optional[List[int]]) -> List[Finding]:
        return [f for f in self.findings if f.ref == ref and (not pages or set(pages) & set(f.pages))]


def digest(findings: List[Finding], max_chars: int = 2400) -> str:
    lines, size = [], 0
    for f in findings:
        line = f"- {f.fact} {f.tag}"
        if size + len(line) > max_chars:
            break
        lines.append(line)
        size += len(line) + 1
    return "\n".join(lines) or "- (no verified findings for this part)"


# ------------------------------------------------------------------ sentence checks
def split_sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENT_RE.split(text.strip()) if s.strip()]


def parse_citations(sentence: str) -> List[Tuple[int, List[int]]]:
    out = []
    for m in CITE_RE.finditer(sentence):
        for part in m.group(0).strip("[] ").split(";"):
            pm = _PART_RE.match(part.strip())
            if not pm:
                continue
            pages: List[int] = []
            for tok in re.split(r"\s*,\s*", (pm.group(2) or "").strip()):
                rng = [int(x) for x in re.split(r"\s*[\-–]\s*", tok) if x.strip().isdigit()]
                pages += list(range(rng[0], rng[-1] + 1)) if len(rng) == 2 and rng[1] - rng[0] < 20 else rng
            out.append((int(pm.group(1)), pages))
    return out


_LEAD_RE = re.compile(r"^(?:in terms of [^,]{1,40}|regarding [^,]{1,40}|with respect to [^,]{1,40}|in addition|"
                      r"additionally|furthermore|moreover|however|consequently|notably|similarly|likewise|"
                      r"overall|specifically|in particular|according to (?:the )?(?:paper|authors|study)[^,]{0,20}),\s*",
                      re.I)
_ATTR_RE = re.compile(r"^(?:the|this|another|one) (?:paper|study|work|survey|article|research|authors?)"
                      r"(?: \[\d+\])? (?:also |further |then )?(?:argues?|notes?|states?|highlights?|reports?|"
                      r"discuss(?:es)?|describes?|proposes?|presents?|shows?|explains?|claims?|emphasi[sz]es|"
                      r"demonstrates?|finds?|observes?|mentions?|points? out|suggests?|addresses|examines?|"
                      r"studies|introduces?|outlines?)(?: that)?\s+", re.I)


def neutral_form(hyp: str) -> str:
    """Drop attribution framing ("The paper notes that ...", "In terms of approach, ..."). The
    citation already says whose finding it is; the source text never says "the paper notes"."""
    h = hyp
    for _ in range(2):
        h = _ATTR_RE.sub("", _LEAD_RE.sub("", h.strip()))
    return h[:1].upper() + h[1:] if h else hyp


@dataclass
class SentenceCheck:
    sentence: str
    ok: bool
    reason: str = ""
    source_ids: List[str] = field(default_factory=list)
    score: float = 0.0


def check_sentence(sentence: str, index: FindingIndex, nli, allowed_numbers: set,
                   require_citation: bool = False, default_ref: int = 0) -> SentenceCheck:
    """default_ref: in a review of one paper an untagged sentence is about that paper; it is checked
    against all of that paper's verified facts and then tagged with the supporting page(s)."""
    cites = parse_citations(sentence)
    if not cites and default_ref:
        cites = [(default_ref, [])]
    hyp = re.sub(r"\s+([.,;:])", r"\1", CITE_RE.sub("", sentence)).strip()
    if not 1 <= len(norm_terms(hyp)):
        return SentenceCheck(sentence, False, "empty sentence")
    bad_numbers = [n for n in numbers_in(hyp) if n not in allowed_numbers]
    if bad_numbers:
        return SentenceCheck(sentence, False, f"number(s) {bad_numbers} not in the brief or a verified fact")
    if not cites:
        if require_citation:
            return SentenceCheck(sentence, False, "no citation (every survey sentence must cite its paper)")
        return SentenceCheck(sentence, True, "uncited framing text")
    candidates: List[Finding] = []
    for ref, pages in cites:
        if not 1 <= ref <= len(index.papers):
            return SentenceCheck(sentence, False, f"cites reference [{ref}], which is not in the reference list")
        found = index.for_citation(ref, pages)
        if not found:
            return SentenceCheck(sentence, False, f"cites [{ref}, p. {pages}] where no verified fact exists")
        candidates += found
    if not nli._load():
        return SentenceCheck(sentence, False, "NLI model unavailable: cited sentence cannot be verified")
    terms = norm_terms(hyp)
    candidates.sort(key=lambda f: -len(terms & norm_terms(f.fact)))
    top = candidates[:3]
    premises = [([f], f.fact) for f in top]
    if len(top) > 1:
        premises.append((top, " ".join(f.fact for f in top)))
    best, best_facts = 0.0, []
    hyps = list(dict.fromkeys([hyp, neutral_form(hyp)]))
    for facts, premise in premises:
        for h in hyps:
            e = nli._score(premise, h)["entailment"]
            if e > best:
                best, best_facts = e, facts
        if best >= ENTAIL_MIN:
            break
    if best < ENTAIL_MIN:
        return SentenceCheck(sentence, False, f"not entailed by the cited verified facts (entailment {best:.2f})",
                             score=round(best, 3))
    # Re-cite with exactly the pages whose facts entail the sentence (the model may over-cite).
    by_ref: Dict[int, set] = {}
    for f in best_facts:
        by_ref.setdefault(f.ref, set()).update(f.pages)
    tags = " ".join(Finding(r, "", sorted(p), "", [], "").tag for r, p in sorted(by_ref.items()))
    body = hyp.rstrip()
    end = body[-1] if body and body[-1] in ".!?" else "."
    body = body[:-1].rstrip() if body and body[-1] in ".!?" else body
    return SentenceCheck(f"{body} {tags}{end}", True, "entailed by cited facts",
                         sorted({i for f in best_facts for i in f.ids}), round(best, 3))


# ------------------------------------------------------------------ attribution guard (project mode)
# the model describing its own task ("A previous draft was rejected ...", "the verified findings show")
_META_RE = re.compile(r"\b(?:previous|earlier|first) draft\b|\bdraft was\b|\brejected because\b|"
                      r"\bverified findings\b|\bproject brief\b|\bthe brief\b|\bcitation tags?\b|"
                      r"\b(?:given|provided) (?:findings|tags)\b|\bas an ai\b|"
                      # a project document describing itself: 'The introduction chapter establishes ...'
                      r"\bthe (?:introduction|motivation|problem statement|background|objectives?|conclusion|"
                      r"literature survey|methodology) (?:chapter|section)\b|\bthis (?:chapter|section)\b", re.I)
_NON_CITE_TAG = re.compile(r"\s*\[(?!\s*\d)[^\]]{0,40}\]")          # "[Project Brief]", "[brief]"
_ABOUT_PROJECT = re.compile(r"\b(?:this|the proposed|our|the author'?s|the present)\s+(?:\w+\s+){0,2}?"
                            r"(?:project|system|solution|tool|implementation|architecture|approach|work|"
                            r"dashboard|engine|framework|sniffer|application|backend|prototype)\b", re.I)


def _content_tokens(text: str) -> List[str]:
    from apra.utils.text import norm
    return [t for t in norm(text).split() if len(t) > 2 and t not in _GUARD_STOP]


_GUARD_STOP = {"the", "and", "for", "with", "from", "are", "was", "were", "been", "that", "this", "its", "their",
               "which", "can", "may", "using", "use", "used", "such", "also", "into", "than", "then", "these",
               "those", "has", "have", "had", "not", "but", "all", "any", "each", "both", "per", "via"}


def _names(text: str) -> set:
    """Entities that are written as names in the text (an uppercase letter or a digit): Wireshark, NIC,
    Gigabit Ethernet, CIC-IDS2017. Plain vocabulary such as 'accuracy' is not a name."""
    from apra.verification.nli import extract_entities
    out = set()
    for e in extract_entities(text):
        m = re.search(re.escape(e), text, re.I)
        if m and any(c.isupper() or c.isdigit() for c in m.group(0)):
            out.add(e)
    return out


def _trigrams(tokens: List[str]) -> set:
    return {tuple(tokens[i:i + 3]) for i in range(len(tokens) - 2)}


class AttributionGuard:
    """Keeps paper details and the author's project apart.
    * a sentence about the author's project may not cite a paper (the project is described from the brief)
    * an uncited sentence may not reuse distinctive paper details (named entities, or three-word content
      phrases from a verified finding) that the brief does not contain - those need a citation."""

    def __init__(self, index: FindingIndex, brief: str, topic: str):
        from apra.verification.nli import extract_entities
        own = f"{brief} {topic}"
        self.project_mode = bool(brief.strip())
        self.own_tokens = set(_content_tokens(own))
        own_ents = set(extract_entities(own)) | self.own_tokens
        self.paper_entities = {e for f in index.findings for e in _names(f.fact)} - own_ents
        own_tri = _trigrams(_content_tokens(own))
        self.paper_trigrams = {t for f in index.findings for t in _trigrams(_content_tokens(f.fact))} - own_tri
        self._extract = extract_entities

    def check(self, hyp: str, cited: bool, in_survey: bool, about_project: bool = False) -> str:
        if cited:
            if about_project:
                return "this section describes the author's project, which papers cannot support"
            if self.project_mode and not in_survey and _ABOUT_PROJECT.search(hyp):
                return "attributes a paper's finding to the author's project (describe the project from the brief)"
            return ""
        ents = sorted({e.lower() for e in self._extract(hyp)} & self.paper_entities)
        if ents:
            return f"uses paper details {ents[:3]} without citing the paper"
        tri = _trigrams(_content_tokens(hyp)) & self.paper_trigrams
        # one shared phrase made of the project's own vocabulary ("modern network security") is not copying;
        # two shared phrases, or one with two words the project never uses ("stores rotated pcap"), is
        strong = [t for t in tri if sum(w not in self.own_tokens for w in t) >= 2]
        if len(tri) >= 2 or strong:
            return f"repeats paper wording '{' '.join((strong or sorted(tri))[0])}' without citing the paper"
        return ""


# ------------------------------------------------------------------ the writer
@dataclass
class SectionLog:
    heading: str
    kept: int = 0
    dropped: List[Tuple[str, str]] = field(default_factory=list)   # (sentence, reason)
    from_cache: bool = False
    seconds: float = 0.0
    failed: str = ""
    fallback: str = ""          # e.g. "verified facts shown instead" - designed, not a failure


class GroundedWriter:
    def __init__(self, llm, nli, index: FindingIndex, *, kind: str, topic: str, brief: str = "",
                 results: str = "", cache_dir: Optional[Path] = None, log=print, docs=None, embed=None):
        """docs: ProjectDocs - the brief plus the author's project documents; each section about the
        project gets the passages relevant to it (a short brief alone gives thin chapters)."""
        self.llm, self.nli, self.index = llm, nli, index
        self.kind, self.topic, self.brief, self.results = kind, topic, brief.strip(), results.strip()
        self.docs = docs if docs is not None and getattr(docs, "chunks", None) else None
        own = self.docs.all_text if self.docs else self.brief
        self.allowed_numbers = index.numbers | set(numbers_in(f"{own} {self.results}"))
        self.cache_dir = cache_dir
        self.log = log
        self.logs: List[SectionLog] = []
        self.guard = AttributionGuard(index, own, topic)
        self.embed = embed                     # text -> vector; ranks paper findings by meaning (optional)
        self._vecs: Dict[str, list] = {}
        self.plan: Dict[str, List[str]] = {}   # section heading -> its planned points (plan_chapter)
        self._said: List[set] = []             # word sets of sentences already in the report
        self.no_repeats = True                 # drop sentences an earlier section already said

    # ---------------------------------------------------------------- chapter plan
    def plan_chapter(self, chapter: str, sections: Sequence[Tuple[str, ...]]) -> Dict[str, List[str]]:
        """One call before a chapter: 2-4 distinct points per section, so sections do not repeat each other
        (user, 2026-12-07: 'smarter reports'). Guidance only: every written sentence is still checked.
        sections: [(heading, what it should cover)]. Failure = no plan, the chapter is written as before."""
        if len(sections) < 2:
            return {}
        listing = "\n".join(f"- {s[0]}{' (reviews the research field, from the papers)' if s[2:] and s[2] else ''}: "
                            f"{s[1][:160]}" for s in sections)
        user = (f"Report topic: {self.topic}\nAbout the author's project:\n"
                f"{self.project_context(chapter + ' ' + ' '.join(s[0] for s in sections), 3000)}\n\n"
                f"Plan the chapter '{chapter}'. Its sections:\n{listing}\n\nFor EACH section give 2-4 key points "
                "it must make (5-15 words each). No two sections may make the same point. Points of a section "
                "that reviews the research field are about the field (what researchers do, what is missing), not "
                "about this project; the other points are specific to this project and use only what the project "
                "description gives.")
        try:
            data, _ = self._ask(user, PLAN_SCHEMA, _validate_plan, PLAN_SYSTEM)
        except Exception as e:                 # noqa: BLE001 - a plan is an improvement, never a requirement
            self.log(f"  (no chapter plan for {chapter}: {str(e)[:80]})")
            return {}
        known = {s[0].lower(): s[0] for s in sections}
        plan = {known[s["heading"].strip().lower()]: s["points"][:4] for s in data["sections"]
                if s["heading"].strip().lower() in known}
        self.plan.update(plan)
        return plan

    # ---------------------------------------------------------------- findings by meaning
    def _vec(self, text: str):
        if text not in self._vecs:
            self._vecs[text] = self.embed(text)
        return self._vecs[text]

    def relevant(self, findings: List[Finding], query: str, per_paper: int) -> List[Finding]:
        """The findings closest in meaning to the section (topic + heading), at most per_paper per paper.
        Off-topic facts (another domain's benchmarks, 'maritime platforms') go last or out."""
        keep = findings
        if findings and self.embed is not None:
            try:
                q = self._vec(query)
                scored = sorted(((_cos(q, self._vec(f.fact)), f) for f in findings), key=lambda x: -x[0])
                # all-minilm: a fact about another subject scores below this against the section
                keep = [f for i, (s, f) in enumerate(scored) if s >= RELEVANT_MIN or i < 4]
            except Exception:                   # noqa: BLE001 - embeddings down: the outline's order
                keep = findings
        out, count = [], {}
        for f in keep:
            if count.get(f.ref, 0) < per_paper:
                count[f.ref] = count.get(f.ref, 0) + 1
                out.append(f)
        return out

    def project_context(self, query: str, max_chars: int = 4500) -> str:
        """What the writer may say about the author's project, for this section."""
        if self.docs:
            return self.docs.context(f"{self.topic} {query}", max_chars)
        return self.brief

    # ---------------------------------------------------------------- llm + cache
    def _ask(self, user: str, schema: dict = SECTION_SCHEMA, validate=None, system: str = "") -> Tuple[dict, bool]:
        system = system or SYSTEM.format(kind=self.kind)
        validate = validate or _shape
        model = getattr(self.llm, "model", "llm")
        key = hashlib.sha256(json.dumps([model, system, user, schema]).encode()).hexdigest()[:24]
        path = self.cache_dir / f"{key}.json" if self.cache_dir else None
        if path and path.exists():
            return validate(json.loads(path.read_text(encoding="utf-8"))), True   # today's rules apply to cache too
        from apra.services.stop import check
        check()                                    # Stop while writing: no more parts (drafted ones stay cached)
        data = self.llm.chat_json(system, user, schema, validate)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        return data, False

    def _prompt(self, chapter: str, heading: str, words: int, findings: List[Finding], instruction: str,
                avoid: Sequence[str], bullets: str = "", steps: str = "", paragraphs: str = "1-3") -> str:
        parts = [f"Report topic: {self.topic}"]
        own = self.project_context(f"{heading} {instruction} {bullets} {steps}")
        if own:
            parts.append("About the author's project (the brief and the relevant parts of the project documents; "
                         f"the only source about the author's own system):\n{own}")
        if self.results:
            parts.append(f"Results provided by the author:\n{self.results}")
        if findings:
            parts.append(f"VERIFIED FINDINGS from the surveyed papers:\n{digest(findings)}")
        shape = (f"Write about {words} words of prose as {paragraphs} paragraphs in 'paragraphs', each at most "
                 "100 words. Do not list features, steps, components or requirements inside a paragraph: they "
                 "go in the list. The first sentence must make sense on its own (no 'Furthermore', 'It', "
                 "'These'). ")
        if bullets:
            shape += (f"Also give 'bullets': {bullets} Start each bullet with the name of the specific thing it "
                      "describes (two to five words: the module, feature, requirement or benefit), a colon, then "
                      "one or two sentences of explanation. ")
        if steps:
            shape += f"Also give 'steps', an ordered list: {steps} Each step one full sentence. "
        if not bullets and not steps:
            shape += "Add 'bullets' only if a list is natural for this section. "
        parts.append(f"Chapter: {chapter}\nSection: {heading}\n\n{shape}{instruction}")
        points = self.plan.get(heading)
        if points:
            # only its own: shown other sections' points "to avoid", the 4b wrote them (2026-12-07)
            parts.append("Planned points for this section (make each one, in your own words): "
                         + "; ".join(points) + ".")
        if avoid:
            parts.append("These sections are written elsewhere; do not repeat them: " + ", ".join(avoid[-12:]) + ".")
        return "\n\n".join(parts)

    # ---------------------------------------------------------------- checking
    def _clean(self, data: dict, require_citation: bool, log: SectionLog, default_ref: int = 0,
               about_project: bool = False) -> List[ReportBlock]:
        blocks: List[ReportBlock] = []

        def check_all(text: str) -> Tuple[List[str], List[str]]:
            kept, ids = [], []
            for s in split_sentences(_NON_CITE_TAG.sub("", text)):
                if _META_RE.search(s):
                    log.dropped.append((s, "talks about the writing process, not the topic"))
                    continue
                cited = bool(parse_citations(s)) or bool(default_ref)
                why = self.guard.check(CITE_RE.sub("", s), cited, in_survey=bool(default_ref),
                                       about_project=about_project)
                if why and not cited and not about_project and "without citing" in why:
                    rescued = self._attribute(s, require_citation)      # paper detail, tag forgotten
                    if rescued:
                        kept.append(rescued.sentence)
                        ids += rescued.source_ids
                        continue
                if why:
                    log.dropped.append((s, why))
                    continue
                if not cited and not about_project and _CREDITS_PAPERS.search(s):
                    rescued = self._attribute(s, require_citation)      # 'The authors propose ...' uncited
                    if rescued:
                        kept.append(rescued.sentence)
                        ids += rescued.source_ids
                    else:
                        log.dropped.append((s, "credits the papers without a citation"))
                    continue
                c = check_sentence(s, self.index, self.nli, self.allowed_numbers, require_citation, default_ref)
                if not c.ok and c.reason.startswith("not entailed"):
                    c = self._fact_instead(s) or c        # padded paraphrase of one fact: the fact itself
                if c.ok:
                    kept.append(c.sentence)
                    ids += c.source_ids
                else:
                    log.dropped.append((s, c.reason))
            return kept, ids

        data = _unpack_lists(data)
        for para in data.get("paragraphs", []):
            kept, ids = check_all(para)
            text = " ".join(kept)
            if len(text.split()) >= 12:
                blocks.append(ReportBlock(kind="paragraph", provenance="generated", text=text, source_ids=ids))
                log.kept += len(kept)
        for kind, key in (("bullet", "bullets"), ("numbered", "steps")):
            for b in data.get(key, []) or []:
                b = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", str(b)).strip()
                # a format word copied from the instructions is not a lead-in
                b = re.sub(r"(?i)^(short term|term|name|key point|point|item|title|heading|bullet)\s*:\s*", "",
                           b).strip()
                if not b:
                    continue
                if not re.search(r"[.!?]\s*(?:\[[^\]]*\])?\s*$", b):
                    b += "."
                kept, ids = check_all(b)
                if kept and len(kept) == len(split_sentences(b)):
                    blocks.append(ReportBlock(kind=kind, provenance="generated", text=" ".join(kept), source_ids=ids))
                    log.kept += len(kept)
        return blocks

    def _tidy(self, blocks: List[ReportBlock], heading: str, about_project: bool,
              paragraphs: str) -> List[ReportBlock]:
        """A section must not open mid-thought (its first sentences may have been dropped by the checks),
        and its prose stays short: the requested number of paragraphs at most."""
        i = next((k for k, b in enumerate(blocks) if b.kind == "paragraph"), None)
        if i is not None and i == 0:
            mine = about_project or re.search(r"(?i)propos|system|architecture|design|module|implement", heading)
            text = fix_opening(blocks[0].text, "The proposed system" if mine else "")
            if len(text.split()) >= 12:
                blocks = [blocks[0].model_copy(update={"text": text})] + blocks[1:]
            else:
                blocks = blocks[1:]
        top = max((int(x) for x in re.findall(r"\d+", paragraphs or "")), default=3)
        blocks = cap_prose(blocks, top)
        if self.no_repeats and not re.search(r"(?i)abstract|summary|conclusion", heading):  # those restate on purpose
            blocks = self._unrepeated(blocks)
        return blocks

    def _unrepeated(self, blocks: List[ReportBlock]) -> List[ReportBlock]:
        """Drop sentences the report already said (an earlier section, or this section's own list):
        the 4b repeats a good line in every section and restates its bullets as prose (2026-12-07)."""
        lists = [_words(b.text) for b in blocks if b.kind in ("bullet", "numbered")]
        out = []
        for b in blocks:
            if b.kind == "paragraph":
                keep = [x for x in split_sentences(b.text)
                        if not _seen(_words(x), self._said) and not _seen(_words(x), lists)]
                if len(" ".join(keep).split()) < 12:
                    continue
                b = b.model_copy(update={"text": " ".join(keep)})
            elif b.kind in ("bullet", "numbered") and _seen(_words(b.text), self._said):
                continue
            out.append(b)
        for b in out:
            if b.kind in ("paragraph", "bullet", "numbered"):
                self._said += [_words(x) for x in split_sentences(b.text)]
        return out

    def _fact_instead(self, sentence: str):
        """A cited sentence the NLI rejects because the model padded it ('Current research identifies X as Y
        that requires rigorous evaluation'): when it clearly restates one verified fact of the cited page,
        that fact is used instead, with its tag - the paper's point survives, the padding does not."""
        cites = parse_citations(sentence)
        words = norm_terms(CITE_RE.sub("", sentence))
        best, best_share = None, 0.0
        for ref, pages in cites:
            for f in self.index.for_citation(ref, pages):
                fw = norm_terms(f.fact)
                share = len(fw & words) / len(fw) if fw else 0.0
                if share > best_share and not _REPORT_SPEAK.match(f.fact):
                    best, best_share = f, share
        if best is None or best_share < FACT_SHARE_MIN:
            return None
        body = best.fact.rstrip().rstrip(".")
        return SentenceCheck(f"{body} {best.tag}.", True, f"replaced by the verified fact it restates "
                             f"({best_share:.0%} of its words)", sorted(best.ids), 1.0)

    def _attribute(self, sentence: str, require_citation: bool):
        """An uncited sentence that uses paper details: cite the paper whose verified facts entail it
        (the same NLI check as a cited sentence), else None."""
        refs = sorted({f.ref for f in self.index.findings})
        for ref in refs:
            c = check_sentence(sentence, self.index, self.nli, self.allowed_numbers, True, ref)
            if c.ok:
                return c
        return None

    def write(self, chapter: str, heading: str, *, words: int = 160, categories: Sequence[str] = (),
              refs: Sequence[int] = (), instruction: str = "", require_citation: bool = False,
              avoid: Sequence[str] = (), per_paper: int = 6, default_ref: int = 0,
              about_project: bool = False, bullets: str = "", steps: str = "",
              paragraphs: str = "1-3") -> List[ReportBlock]:
        """about_project: the section describes the author's own system - the model gets no paper findings
        and any paper citation or paper detail is dropped. categories=() with about_project=False = all.
        bullets / steps: what the section's list / numbered steps should contain (empty = optional list)."""
        t = time.time()
        log = SectionLog(heading)
        self.logs.append(log)
        findings = [] if about_project else self.relevant(self.index.select(categories, refs, per_paper * 3),
                                                          f"{self.topic}. {heading}", per_paper)
        if about_project:
            instruction += (" This section is about the author's own project only: use the project brief, "
                            "cite no paper, and do not add specifics (hardware, speeds, tools) the brief does not give.")
        user = self._prompt(chapter, heading, words, findings, instruction, avoid, bullets, steps, paragraphs)
        try:
            said = len(self._said)
            data, log.from_cache = self._ask(user)
            blocks = self._clean(data, require_citation, log, default_ref, about_project)
            blocks = self._tidy(blocks, heading, about_project, paragraphs)
            first_kept = log.kept
            prose = sum(len(b.text.split()) for b in blocks)
            thin = prose < 0.35 * words and len(log.dropped) > log.kept     # most of the draft failed the checks
            if not blocks or thin:               # one redraft, told why the first draft failed; the longer stays
                reasons = "; ".join(sorted({r for _, r in log.dropped}))[:400]
                first, first_said = blocks, self._said[said:]
                del self._said[said:]            # the redraft is not a repeat of the rejected draft
                data, _ = self._ask(user + f"\n\nA previous draft was rejected because: {reasons}. "
                                           "Cite only with the exact tags given, and only state what the finding says.")
                blocks = self._tidy(self._clean(data, require_citation, log, default_ref, about_project),
                                    heading, about_project, paragraphs)
                if sum(len(b.text.split()) for b in blocks) <= prose:
                    blocks, log.kept = first, first_kept
                    self._said[said:] = first_said
                else:
                    log.kept -= first_kept
            if blocks and (bullets or steps) and not any(b.kind in ("bullet", "numbered") for b in blocks):
                key = "bullets" if bullets else "steps"     # the list was asked for and is missing: ask once
                try:
                    data, _ = self._ask(user + f"\n\nNow give ONLY the list '{key}' for this section: "
                                               f"{bullets or steps}", LIST_SCHEMA, _list_only)
                    extra = self._clean({"paragraphs": [], key: data["items"]}, require_citation, log, default_ref,
                                        about_project)
                    extra = [b for b in extra if b.kind != "paragraph"]
                    blocks += self._unrepeated(extra) if self.no_repeats else extra
                except Exception as e:           # noqa: BLE001 - the section stands without its list
                    log.dropped.append(("(list)", f"list not written: {str(e)[:80]}"))
        except Exception as e:                   # noqa: BLE001 - LLM down/invalid: report it, keep going
            log.failed = f"{type(e).__name__}: {e}"[:300]
            blocks = []
        log.seconds = round(time.time() - t, 1)
        self.log(f"  wrote {chapter} / {heading}: {log.kept} sentences kept, {len(log.dropped)} dropped"
                 f"{' (cache)' if log.from_cache else ''} [{log.seconds}s]")
        if not blocks and not log.failed:
            log.failed = "no sentence passed the evidence checks"
        return blocks

    # ---------------------------------------------------------------- figures (author's system only)
    def _figure_context(self, query: str = "") -> str:
        return (f"Project topic: {self.topic}\nAbout the project (the only source about this system):\n"
                f"{self.project_context(query or 'architecture components modules workflow', 4000)}\n"
                + (f"Results provided by the author:\n{self.results}\n" if self.results else ""))

    def _figure(self, heading: str, kind: str, user: str, schema: dict, validate, build) -> List[ReportBlock]:
        from apra.config import settings
        if not settings.diagrams_enabled:      # the user chose a report without diagrams
            return []
        t = time.time()
        log = SectionLog(f"{heading} ({kind})")
        self.logs.append(log)
        try:
            data, log.from_cache = self._ask(user, schema, validate, FIGURE_SYSTEM)
            bad = [n for n in numbers_in(json.dumps(data)) if n not in self.allowed_numbers]
            if bad:
                raise ValueError(f"numbers {bad} are not in the brief")
            block = build(data)
            log.kept = 1
        except Exception as e:                   # noqa: BLE001
            log.failed = f"{type(e).__name__}: {e}"[:300]
            block = None
        log.seconds = round(time.time() - t, 1)
        self.log(f"  drew {heading} ({kind}){' (cache)' if log.from_cache else ''}"
                 f"{': FAILED ' + log.failed if log.failed else ''} [{log.seconds}s]")
        return [block] if block else []

    def flowchart(self, heading: str, caption: str = "Flowchart of the proposed system",
                  what: str = "the system's main process") -> List[ReportBlock]:
        from report_agent.drafting import FLOW_SCHEMA, _validate_steps
        user = (self._figure_context(f"{heading} {what} workflow process steps") + f"\nSection: {heading}\n\n"
                f"List the steps of {what} as a flowchart, in order, one short step per item (2-6 words). First "
                "item 'Start', last item 'End'. Include at least one decision: a question and its branches, for "
                "example: 'Claim supported? yes->Add to report, no->Drop claim'. Branch targets must be the exact "
                "text of another step. Use only steps the project description gives.")
        return self._figure(heading, "flowchart", user, FLOW_SCHEMA, _validate_steps,
                            lambda d: ReportBlock(kind="figure", provenance="generated", caption=caption,
                                                  steps=d["steps"]))

    def architecture(self, heading: str, caption: str = "Architecture of the proposed system",
                     what: str = "the system architecture") -> List[ReportBlock]:
        user = (self._figure_context(f"{heading} {what} architecture components layers") + f"\nSection: {heading}\n\n"
                f"Describe {what} as 5-10 components (short names, 1-4 words, each with a layer such as "
                "'Interface', 'Agents', 'Processing', 'Storage', 'Output') and the data flows between them (from, "
                "to, a 1-3 word label). Use only components the project description gives.")
        return self._figure(heading, "architecture", user, ARCH_SCHEMA, _validate_arch,
                            lambda d: ReportBlock(kind="figure", provenance="generated", caption=caption,
                                                  engine="graphviz", diagram_source=arch_to_dot(d)))

    def diagram(self, heading: str, kind: str, caption: str) -> List[ReportBlock]:
        """kind: dfd0 (context diagram), dfd1, usecase (graphviz); sequence, block, mindmap, class, state,
        er (mermaid). Drawn from the project only."""
        spec = DIAGRAMS[kind]
        user = (self._figure_context(f"{heading} {spec['query']}") + f"\nSection: {heading}\n\n{spec['ask']} "
                "Use short names (1-4 words) and only what the project description gives.")
        return self._figure(heading, kind, user, spec["schema"], spec["validate"],
                            lambda d: ReportBlock(kind="figure", provenance="generated", caption=caption,
                                                  engine=spec["engine"], diagram_source=spec["render"](d)))

    def table(self, heading: str, columns: Sequence[str], caption: str, instruction: str,
              rows: Tuple[int, int] = (3, 10), allow_numbers: bool = False) -> List[ReportBlock]:
        """A table about the author's own system (requirements, modules ...), from the brief only.
        A row is dropped when a cell holds a paper-only detail, or a number outside the brief unless
        allow_numbers (hardware sizes are design suggestions, listed for review in the trace file)."""
        t = time.time()
        log = SectionLog(f"{heading} (table)")
        self.logs.append(log)
        n = len(columns)
        schema = {"type": "object", "required": ["rows"], "properties": {"rows": {
            "type": "array", "minItems": rows[0], "maxItems": rows[1],
            "items": {"type": "array", "minItems": n, "maxItems": n, "items": {"type": "string"}}}}}

        def validate(d: dict) -> dict:
            got = [[re.sub(r"\s+", " ", str(c)).strip() for c in r] for r in d.get("rows", []) if isinstance(r, list)]
            head = [c.lower() for c in columns]
            got = [r for r in got if len(r) == n and all(r) and [c.lower() for c in r] != head]  # no echoed header
            if len(got) < rows[0]:
                raise ValueError(f"need at least {rows[0]} rows of {n} non-empty cells")
            return {"rows": got[:rows[1]]}

        user = (self._figure_context(f"{heading} {instruction}") + f"\nSection: {heading}\n\nFill a table with the columns: "
                + " | ".join(columns) + f". {instruction} Give {rows[0]}-{rows[1]} rows, short cells (under 20 "
                "words), plain text. Describe only this project"
                + (". Typical sizes and versions are allowed." if allow_numbers
                   else "; use a number only if the brief gives it."))
        out: List[List[str]] = []
        try:
            data, log.from_cache = self._ask(user, schema, validate, FIGURE_SYSTEM)
            for r in data["rows"]:
                text = " ".join(r)
                bad = [] if allow_numbers else [x for x in numbers_in(text) if x not in self.allowed_numbers]
                why = f"numbers {bad} are not in the brief" if bad else self.guard.check(text, False, False, True)
                if why:
                    log.dropped.append((" | ".join(r), why))
                else:
                    out.append([_NON_CITE_TAG.sub("", CITE_RE.sub("", c)).strip() for c in r])
            log.kept = len(out)
        except Exception as e:                   # noqa: BLE001
            log.failed = f"{type(e).__name__}: {e}"[:300]
        log.seconds = round(time.time() - t, 1)
        self.log(f"  table {heading}: {len(out)} rows kept, {len(log.dropped)} dropped"
                 f"{' (cache)' if log.from_cache else ''} [{log.seconds}s]")
        if len(out) < 2:
            log.failed = log.failed or "fewer than 2 rows passed the checks"
            return []
        return [ReportBlock(kind="table", provenance="generated", caption=caption, header=list(columns), rows=out)]

    def respond(self, heading: str, items: Sequence[str], instruction: str) -> List[str]:
        """One short answer about the author's project per item (e.g. how it addresses each research
        gap). An answer that fails the checks becomes "" (the caller shows a neutral default)."""
        t = time.time()
        log = SectionLog(f"{heading} (responses)")
        self.logs.append(log)
        n = len(items)
        schema = {"type": "object", "required": ["answers"], "properties": {"answers": {
            "type": "array", "minItems": n, "maxItems": n, "items": {"type": "string"}}}}

        def validate(d: dict) -> dict:
            a = [re.sub(r"\s+", " ", str(x)).strip() for x in d.get("answers", [])]
            if len(a) != n:
                raise ValueError(f"give exactly {n} answers, one per item, in order")
            return {"answers": a}

        listing = "\n".join(f"{i}. {CITE_RE.sub('', x).strip()}" for i, x in enumerate(items, 1))
        user = (self._figure_context(f"{heading} {' '.join(items)}") + f"\nSection: {heading}\n\n{instruction}\n\n"
                f"Items:\n{listing}\n\nGive 'answers': exactly {n} answers in the same order, each 1-2 sentences "
                "(under 35 words) about the author's project only; use a number only if the project description "
                "gives it.")
        out: List[str] = []
        try:
            data, log.from_cache = self._ask(user, schema, validate, FIGURE_SYSTEM)
            for a in data["answers"]:
                a = _NON_CITE_TAG.sub("", CITE_RE.sub("", a)).strip()
                bad = [x for x in numbers_in(a) if x not in self.allowed_numbers]
                why = f"numbers {bad} are not in the project description" if bad else \
                    self.guard.check(a, False, False, True)
                if why:
                    log.dropped.append((a, why))
                    out.append("")
                else:
                    out.append(a)
            log.kept = sum(1 for a in out if a)
        except Exception as e:                   # noqa: BLE001
            log.failed = f"{type(e).__name__}: {e}"[:300]
            log.fallback = "responses not written"
            out = []
        log.seconds = round(time.time() - t, 1)
        self.log(f"  answered {heading}: {log.kept}/{n} kept [{log.seconds}s]")
        return out

    def summary(self) -> Dict[str, object]:
        return {"version": WRITER_VERSION, "sections": len(self.logs),
                "sentences_kept": sum(l.kept for l in self.logs),
                "sentences_dropped": sum(len(l.dropped) for l in self.logs),
                "failed_sections": [l.heading for l in self.logs if l.failed and not l.fallback],
                "fallback_sections": [f"{l.heading}: {l.fallback}" for l in self.logs if l.fallback]}


FIGURE_SYSTEM = ("You design diagrams for an engineering project report. Answer only with the requested JSON. "
                 "Short plain-English labels, no markdown. Describe only what the project brief states; "
                 "never invent components, numbers or results.")
ARCH_SCHEMA = {"type": "object", "required": ["components", "links"], "properties": {
    "components": {"type": "array", "minItems": 3, "maxItems": 10, "items": {
        "type": "object", "required": ["name", "layer"],
        "properties": {"name": {"type": "string"}, "layer": {"type": "string"}}}},
    "links": {"type": "array", "minItems": 2, "maxItems": 14, "items": {
        "type": "object", "required": ["from", "to"],
        "properties": {"from": {"type": "string"}, "to": {"type": "string"}, "label": {"type": "string"}}}}}}


def _label(x, n: int = 40) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\"<>{}|\\]", "", str(x or ""))).strip()[:n]


def _validate_arch(d: dict) -> dict:
    comps, seen = [], set()
    for c in d.get("components", []):
        name = _label(c.get("name"))
        if name and name.lower() not in seen:
            seen.add(name.lower())
            comps.append({"name": name, "layer": re.sub(r"[\"<>{}|\\]", "", str(c.get("layer", ""))).strip()[:30]})
    if len(comps) < 3:
        raise ValueError("give at least 3 components with distinct names")
    names = {c["name"].lower(): c["name"] for c in comps}
    links = []
    for l in d.get("links", []):
        a, b = names.get(_label(l.get("from")).lower()), names.get(_label(l.get("to")).lower())
        if not a or not b:
            raise ValueError(f"link {l} must use the exact names of two components")
        if a != b:
            links.append({"from": a, "to": b, "label": re.sub(r"[\"<>{}|\\]", "", str(l.get("label", "")))[:30]})
    if len(links) < 2:
        raise ValueError("give at least 2 links between components")
    return {"components": comps, "links": links}


# ------------------------------------------------------------------ more diagram kinds (JSON -> validated -> code)
_NODE = {"type": "string"}
_EDGE = {"type": "object", "required": ["from", "to"],
         "properties": {"from": _NODE, "to": _NODE, "label": _NODE}}


def _names_list(items, minimum: int, what: str) -> List[str]:
    out, seen = [], set()
    for x in items or []:
        n = _label(x if isinstance(x, str) else (x or {}).get("name", ""))
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    if len(out) < minimum:
        raise ValueError(f"give at least {minimum} distinct {what}")
    return out


def _resolver(names: Sequence[str]):
    low = {n.lower(): n for n in names}

    def get(x) -> Optional[str]:
        k = _label(x).lower()
        if k in low:
            return low[k]
        hits = [n for l, n in low.items() if k and (k in l or l in k)]
        return hits[0] if len(hits) == 1 else None
    return get


def _edges(raw, names: Sequence[str], minimum: int, a: str = "from", b: str = "to") -> List[dict]:
    get, out, seen = _resolver(names), [], set()
    for e in raw or []:
        x, y = get(e.get(a)), get(e.get(b))
        if not x or not y:
            raise ValueError(f"{e} must use the exact names listed ({', '.join(names)})")
        key = (x, y, _label(e.get("label"), 30))
        if x != y and key not in seen:
            seen.add(key)
            out.append({a: x, b: y, "label": key[2]})
    if len(out) < minimum:
        raise ValueError(f"give at least {minimum} links")
    return out


def _v_dfd0(d: dict) -> dict:
    system = _label(d.get("system")) or "System"
    ents = _names_list(d.get("entities"), 1, "external entities")
    return {"system": system, "entities": ents, "flows": _edges(d.get("flows"), ents + [system], 2)}


def _v_dfd1(d: dict) -> dict:
    ents = _names_list(d.get("entities"), 1, "external entities")
    procs = _names_list(d.get("processes"), 3, "processes")
    stores = _names_list(d.get("stores"), 0, "data stores")
    return {"entities": ents, "processes": procs, "stores": stores,
            "flows": _edges(d.get("flows"), ents + procs + stores, 4)}


def _v_usecase(d: dict) -> dict:
    actors = _names_list(d.get("actors"), 1, "actors")
    cases = _names_list(d.get("use_cases"), 3, "use cases")
    links = _edges(d.get("links"), actors + cases, 3, "actor", "use_case")
    if any(l["actor"] not in actors or l["use_case"] not in cases for l in links):
        raise ValueError("each link joins an actor to a use case")
    return {"actors": actors, "use_cases": cases, "links": links}


def _v_sequence(d: dict) -> dict:
    parts = _names_list(d.get("participants"), 3, "participants")
    msgs = _edges([{"from": m.get("from"), "to": m.get("to"), "label": m.get("text") or m.get("label")}
                   for m in d.get("messages", []) or []], parts, 4)
    if any(not m["label"] for m in msgs):
        raise ValueError("every message needs its text")
    return {"participants": parts, "messages": msgs}


def _v_block(d: dict) -> dict:
    return {"inputs": _names_list(d.get("inputs"), 1, "inputs"),
            "stages": _names_list(d.get("stages"), 3, "processing stages"),
            "outputs": _names_list(d.get("outputs"), 1, "outputs")}


_LIST_DUMP = re.compile(r"^\s*(bullets|steps)?\s*[=:]?\s*\[\s*(\".*\")\s*,?\s*\]\s*$", re.S | re.I)


def _unpack_lists(data: dict) -> dict:
    """The small model sometimes writes its list as code inside a paragraph ('bullets=[ "a", "b" ]'):
    move those items to the list they belong to instead of printing the code."""
    paras, extra = [], {"bullets": [], "steps": []}
    for p in data.get("paragraphs", []) or []:
        m = _LIST_DUMP.match(str(p))
        if not m:
            paras.append(p)
            continue
        items = [re.sub(r"\s+", " ", x).strip() for x in re.findall(r"\"((?:[^\"\\]|\\.)*)\"", m.group(2))]
        extra["steps" if (m.group(1) or "").lower() == "steps" else "bullets"] += [x for x in items if x]
    if not any(extra.values()):
        return data
    out = dict(data, paragraphs=paras)
    for k, v in extra.items():
        if v:
            out[k] = list(data.get(k) or []) + v
    return out


def _mmd(s: str) -> str:
    return re.sub(r"[;:#\"<>{}\[\]]", " ", s).strip()


def _mermaid_sequence(d: dict) -> str:
    ids = {p: f"P{i}" for i, p in enumerate(d["participants"])}
    out = [MERMAID_SEQUENCE_INIT, "sequenceDiagram", "    autonumber"] + [f"    participant {ids[p]} as {_mmd(p)}"
                                                          for p in d["participants"]]
    out += [f"    {ids[m['from']]}->>{ids[m['to']]}: {_mmd(m['label'])}" for m in d["messages"]]
    return "\n".join(out)


def _arr(minimum: int, maximum: int, item=None) -> dict:
    return {"type": "array", "minItems": minimum, "maxItems": maximum, "items": item or _NODE}


DIAGRAMS = {
    "dfd0": {"engine": "graphviz", "validate": _v_dfd0, "render": dot_dfd0,
             "query": "users inputs outputs external interfaces data flow",
             "schema": {"type": "object", "required": ["system", "entities", "flows"], "properties": {
                 "system": _NODE, "entities": _arr(1, 6), "flows": _arr(2, 12, _EDGE)}},
             "ask": "Draw the Level-0 data flow diagram (context diagram): the whole system as one process "
                    "('system', its name), the external entities (users, external sources, services) and the data "
                    "that flows between each entity and the system ('flows': from, to, label = the data)."},
    "dfd1": {"engine": "graphviz", "validate": _v_dfd1, "render": dot_dfd1,
             "query": "processes modules data stores storage database flow",
             "schema": {"type": "object", "required": ["entities", "processes", "stores", "flows"], "properties": {
                 "entities": _arr(1, 4), "processes": _arr(3, 8), "stores": _arr(0, 5), "flows": _arr(4, 18, _EDGE)}},
             "ask": "Draw the Level-1 data flow diagram: the external entities, the main processes inside the "
                    "system (verb phrases, e.g. 'Retrieve passages'), the data stores (files, databases, indexes) "
                    "and the data flows between them ('flows': from, to, label = the data)."},
    "usecase": {"engine": "graphviz", "validate": _v_usecase, "render": dot_usecase,
                "query": "user actor use case functional requirements features",
                "schema": {"type": "object", "required": ["actors", "use_cases", "links"], "properties": {
                    "actors": _arr(1, 4), "use_cases": _arr(3, 10),
                    "links": _arr(3, 16, {"type": "object", "required": ["actor", "use_case"], "properties": {
                        "actor": _NODE, "use_case": _NODE}})}},
                "ask": "Draw the use case diagram: the actors (people or external systems) and the use cases "
                       "(verb phrases such as 'Generate report'), and which actor takes part in which use case."},
    "sequence": {"engine": "mermaid", "validate": _v_sequence, "render": _mermaid_sequence,
                 "query": "request workflow agents interaction sequence steps",
                 "schema": {"type": "object", "required": ["participants", "messages"], "properties": {
                     "participants": _arr(3, 7),
                     "messages": _arr(4, 16, {"type": "object", "required": ["from", "to", "text"], "properties": {
                         "from": _NODE, "to": _NODE, "text": _NODE}})}},
                 "ask": "Draw the sequence diagram of one typical request: the participants (the user and the "
                        "system's components) and the messages between them in time order (from, to, text of "
                        "2-5 words)."},
}
DIAGRAMS.update(MERMAID_KINDS)   # mermaid: block, mindmap, class (UML), state (UML), er


LIST_SCHEMA = {"type": "object", "required": ["items"],
               "properties": {"items": {"type": "array", "minItems": 3, "maxItems": 10, "items": {"type": "string"}}}}


def _list_only(d: dict) -> dict:
    items = [re.sub(r"[*#`]+", "", str(b)).strip() for b in (d.get("items") or d.get("bullets") or d.get("steps")
                                                              or []) if str(b).strip()]
    if len(items) < 3:
        raise ValueError("need at least 3 list items")
    return {"items": items}


def _shape(d: dict) -> dict:
    paras = [re.sub(r"[*#`]+", "", p).strip() for p in d.get("paragraphs", []) if str(p).strip()]
    if not paras:
        raise ValueError("at least one non-empty paragraph is required")
    if re.search(r"[Ѐ-ӿऀ-ॿ぀-ヿ一-鿿]", " ".join(paras)):
        raise ValueError("answer in English only")
    def items(key):
        return [re.sub(r"[*#`]+", "", str(b)).strip() for b in d.get(key, []) or [] if str(b).strip()]
    return {"paragraphs": paras, "bullets": items("bullets"), "steps": items("steps")}
