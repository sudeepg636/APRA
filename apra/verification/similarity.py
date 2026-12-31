"""Stage X1: plagiarism / similarity check before submission (VTU runs a plagiarism checker).

Three passes over the sentences a reader sees (body and front sections, prose and lists):
1. wording   - against every indexed paper: share of the sentence's 5-word sequences found in one passage,
               or 12+ identical words in a row;
2. paraphrase - same meaning in other words: the closest passages by embedding (ChromaDB), then the NLI
               model must find entailment both ways with one source sentence;
3. online    - (on request) OpenAlex abstracts (250M+ works) and a quoted-phrase web search, for sources
               that were never downloaded. Sends sentences / phrases to those services.
The similarity index is the share of judged words in matched sentences, like a commercial checker's.
Not covered: paywalled full texts and student-submission databases (only the university's checker has them).
"""
from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

N = 5                       # words per shingle
MIN_WORDS = 8               # shorter sentences ('Results are shown in Table 2.') are not judged
CLOSE, VERY_CLOSE, RUN = 0.5, 0.8, 12     # share of shingles; longest identical run (words)
PARA = 0.8                  # NLI entailment both ways: the same statement in other words
SNIPPET_RUN = 8             # web snippets are short: 8 identical words in a row is a match
ONLINE_LIMIT = 40           # sentences searched online per run

_WORD = re.compile(r"[a-z0-9]+(?:['-][a-z0-9]+)*")
_TAGS = re.compile(r"\[[^\]]{0,60}\]")    # [1, 2] / [S00012, p. 3] / [brief]
_STOP = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "with", "by", "is", "are", "was", "were",
         "be", "that", "this", "it", "as", "at", "from", "its", "their", "which", "can", "has", "have"}

Sentence = Tuple[str, str, str]           # (sentence, section heading, provenance)


def words(text: str) -> List[str]:
    return _WORD.findall(_TAGS.sub(" ", text or "").lower())


@dataclass
class Match:
    sentence: str
    section: str
    provenance: str
    source: str             # paper filename, or a work's / page's title
    page: int               # 0 when not a library paper
    share: float            # wording: share of 5-word sequences; paraphrase: NLI entailment (lower direction)
    run: int                # longest identical run, in words
    span: str               # that run, or the source sentence for a paraphrase
    how: str = "wording"    # wording | paraphrase
    where: str = "library"  # library | OpenAlex | web
    url: str = ""

    @property
    def level(self) -> str:
        if self.how == "paraphrase":
            return "paraphrase"
        return "very close" if self.share >= VERY_CLOSE or self.run >= 2 * RUN else "close"

    @property
    def label(self) -> str:
        return f"{self.source}, p. {self.page}" if self.page else self.source


@dataclass
class SimilarityResult:
    sentences: int = 0
    words: int = 0
    matches: List[Match] = field(default_factory=list)
    papers: List[str] = field(default_factory=list)
    passes: List[str] = field(default_factory=list)       # what ran, e.g. 'paraphrase (NLI)'
    notes: List[str] = field(default_factory=list)        # what did not run, and why

    @property
    def percent(self) -> float:
        return round(100 * len(self.matches) / self.sentences, 1) if self.sentences else 0.0

    @property
    def index(self) -> float:
        """Share of judged words that sit in matched sentences (each sentence counted once)."""
        seen = {m.sentence: len(words(m.sentence)) for m in self.matches}
        return round(100 * sum(seen.values()) / self.words, 1) if self.words else 0.0

    def sources(self, top: int = 8) -> List[Tuple[str, str, float]]:
        """(source, where, % of judged words) for the sources with the most matched words."""
        by: Counter = Counter()
        where = {}
        for m in self.matches:
            by[m.source] += len(words(m.sentence))
            where[m.source] = m.where
        return [(s, where[s], round(100 * n / self.words, 1)) for s, n in by.most_common(top)] if self.words else []

    def matched(self, sentence: str) -> bool:
        return any(m.sentence == sentence for m in self.matches)


def _longest_run(a: List[str], b: List[str]) -> Tuple[int, int]:
    """Length and start (in a) of the longest run of words a and b share."""
    best, start = 0, 0
    prev = [0] * (len(b) + 1)
    for i, wa in enumerate(a, 1):
        cur = [0] * (len(b) + 1)
        for j, wb in enumerate(b, 1):
            if wa == wb:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, start = cur[j], i - cur[j]
        prev = cur
    return best, start


def _wording(w: List[str], other: List[str]) -> Tuple[float, int, str]:
    grams = {tuple(w[i:i + N]) for i in range(len(w) - N + 1)}
    theirs = {tuple(other[i:i + N]) for i in range(len(other) - N + 1)}
    share = len(grams & theirs) / len(grams) if grams else 0.0
    run, start = _longest_run(w, other)
    return share, run, " ".join(w[start:start + run])


def _judged(sentences: Iterable[Sentence]) -> List[Sentence]:
    return [s for s in sentences if len(words(s[0])) >= MIN_WORDS]


# --------------------------------------------------------------------------- 1. wording (library)
def check(sentences: Iterable[Sentence], passages: Iterable[dict]) -> SimilarityResult:
    """Wording pass. passages: {'filename', 'page', 'text'}."""
    index: Dict[tuple, set] = {}
    store: List[Tuple[dict, List[str]]] = []
    for p in passages:
        w = words(p.get("text", ""))
        k = len(store)
        store.append((p, w))
        for i in range(len(w) - N + 1):
            index.setdefault(tuple(w[i:i + N]), set()).add(k)
    res = SimilarityResult(papers=sorted({p.get("filename", "") for p, _ in store}), passes=["wording"])
    for sent, section, prov in _judged(sentences):
        w = words(sent)
        res.sentences += 1
        res.words += len(w)
        grams = [tuple(w[i:i + N]) for i in range(len(w) - N + 1)]
        hits: Dict[int, int] = {}
        for g in grams:
            for k in index.get(g, ()):
                hits[k] = hits.get(k, 0) + 1
        if not hits:
            continue
        k = max(hits, key=hits.get)
        share = hits[k] / len(grams)
        run, start = _longest_run(w, store[k][1])
        if share >= CLOSE or run >= RUN:
            p = store[k][0]
            res.matches.append(Match(sent.strip(), section, prov, p.get("filename", ""), int(p.get("page", 0)),
                                     round(share, 2), run, " ".join(w[start:start + run])))
    return res


# --------------------------------------------------------------------------- 2. paraphrase (library)
def _same_meaning(nli, a: str, b: str) -> float:
    """Entailment both ways (the lower one): 1.0 = each sentence states the other."""
    return min(nli._score(a, b)["entailment"], nli._score(b, a)["entailment"])


def paraphrases(res: SimilarityResult, sentences: Iterable[Sentence], nli,
                nearest: Callable[[str, int], List[Tuple[str, dict]]], per_sentence: int = 4) -> None:
    """nearest(sentence, k) -> [(passage text, {'filename', 'page'})], closest by meaning."""
    from apra.reports.grounded_writer import split_sentences
    found = 0
    for sent, section, prov in _judged(sentences):
        if res.matched(sent):
            continue
        mine = {t for t in words(sent) if t not in _STOP}
        cands = []
        for text, meta in nearest(sent, 3):
            for src in split_sentences(text):
                theirs = {t for t in words(src) if t not in _STOP}
                overlap = len(mine & theirs) / len(mine | theirs) if mine and theirs else 0.0
                if overlap >= 0.2:
                    cands.append((overlap, src, meta))
        for _, src, meta in sorted(cands, key=lambda c: -c[0])[:per_sentence]:
            score = _same_meaning(nli, src, sent)
            if score >= PARA:
                run, _ = _longest_run(words(sent), words(src))
                res.matches.append(Match(sent.strip(), section, prov, meta.get("filename", ""),
                                         int(meta.get("page", 0) or 0), round(score, 2), run, src.strip()[:300],
                                         how="paraphrase"))
                found += 1
                break
    res.passes.append("paraphrase (embedding + NLI)")


# --------------------------------------------------------------------------- 3. online
def _phrase(sent: str, n: int = 10) -> str:
    """The middle n words: a quoted phrase a search engine can match exactly."""
    w = _TAGS.sub(" ", sent).split()
    start = max(0, (len(w) - n) // 2)
    return " ".join(w[start:start + n]).strip(" ,.;:")


def online(res: SimilarityResult, sentences: Iterable[Sentence], *, scholarly=None, web=None, nli=None,
           limit: int = ONLINE_LIMIT, log: Callable = print, pause: float = 1.0) -> None:
    """scholarly(query, k) -> ProviderSearchResult (OpenAlex); web(query) -> [{title, url, snippet}].
    The paper's own facts ('reported' blocks) come from the library and are not searched online."""
    from apra.reports.grounded_writer import split_sentences
    todo = [s for s in _judged(sentences) if s[2] != "reported" and not res.matched(s[0])
            and len(words(s[0])) >= 12]
    todo = sorted(todo, key=lambda s: -len(s[0]))[:limit]
    errors: Counter = Counter()
    for n, (sent, section, prov) in enumerate(todo, 1):
        if n % 10 == 1:
            log(f"  online: sentence {n}-{min(n + 9, len(todo))} of {len(todo)}...")
        w = words(sent)
        hit = None
        if scholarly is not None:
            try:
                for c in scholarly(sent[:300], 5).candidates:
                    if not c.abstract:
                        continue
                    share, run, span = _wording(w, words(c.abstract))
                    title = f"{c.title} ({c.publication_year or 'n.d.'})"
                    url = f"https://doi.org/{c.doi}" if c.doi else ""
                    if share >= CLOSE or run >= RUN:
                        hit = Match(sent.strip(), section, prov, title, 0, round(share, 2), run, span,
                                    where="OpenAlex", url=url)
                    elif nli is not None:             # NLI on CPU is slow: only the 2 most similar sentences
                        mine = {t for t in w if t not in _STOP}
                        near = sorted(((len(mine & set(words(s))) / (len(mine) or 1), s)
                                       for s in split_sentences(c.abstract) if len(words(s)) >= MIN_WORDS),
                                      reverse=True)[:2]
                        for overlap, src in near:
                            if overlap >= 0.3 and _same_meaning(nli, src, sent) >= PARA:
                                hit = Match(sent.strip(), section, prov, title, 0, PARA, run, src[:300],
                                            how="paraphrase", where="OpenAlex", url=url)
                                break
                    if hit:
                        break
            except Exception as e:                # noqa: BLE001 - one failed search does not stop the check
                errors[f"OpenAlex: {type(e).__name__}"] += 1
        if hit is None and web is not None:
            try:
                for r in web(_phrase(sent, 14)) or []:
                    run, start = _longest_run(w, words(f"{r.get('snippet', '')} {r.get('content', '')[:3000]}"))
                    if run >= SNIPPET_RUN:
                        hit = Match(sent.strip(), section, prov, r.get("title") or r.get("url", ""), 0,
                                    round(run / len(w), 2), run, " ".join(w[start:start + run]), where="web",
                                    url=r.get("url", ""))
                        break
                time.sleep(pause)                 # search engines refuse rapid repeated queries
            except Exception as e:                # noqa: BLE001
                errors["web search refused by the search engines (OpenAlex still checked)"
                       if "unavailable" in str(e) or "Timeout" in type(e).__name__ else f"web: {type(e).__name__}"] += 1
        if hit:
            res.matches.append(hit)
    res.passes.append(f"online ({len(todo)} sentences: "
                      + " + ".join(x for x, on in (("OpenAlex", scholarly), ("web", web)) if on) + ")")
    if errors:
        res.notes.append("some online searches failed: " + ", ".join(f"{k} x{v}" for k, v in errors.items()))


# --------------------------------------------------------------------------- the report
def report_sentences(report) -> List[Sentence]:
    """The sentences a reader sees: body and front sections (not the audit appendices), prose and lists."""
    from apra.reports.grounded_writer import split_sentences
    out = []
    for sec in report.sections:
        if sec.part not in ("front", "body"):
            continue
        for b in sec.blocks:
            if b.kind in ("paragraph", "bullet", "numbered") and b.text:
                out += [(s, sec.heading, b.provenance) for s in split_sentences(b.text)]
    return out


def _library(report, store) -> List[str]:
    """Every indexed paper except the report's own text indexed as a paper (APRA_..._Assistant.pdf for an
    APRA paper): matching a document against itself is not plagiarism."""
    from apra.agents.coordinator import own_report
    mine = [report.title]
    try:                                       # the user's saved projects: their reports are their own text
        from apra.agents.report_generation import load_projects
        for p in load_projects():
            mine += [p.get("title", "")] + list(p.get("aliases", []))
    except Exception:                          # noqa: BLE001
        pass
    names = list(store.list_stored_filenames()) if hasattr(store, "list_stored_filenames") else []
    return [f for f in dict.fromkeys(list(report.papers) + names) if not own_report(f, mine)]


def _nearest(papers: List[str], embed):
    from apra.storage.chroma_store import get_collection
    col = get_collection()

    def nearest(text: str, k: int) -> List[Tuple[str, dict]]:
        r = col.query(query_embeddings=[embed(text)], n_results=k, include=["documents", "metadatas"],
                      where={"filename": {"$in": papers}})
        return list(zip((r.get("documents") or [[]])[0], (r.get("metadatas") or [[]])[0]))
    return nearest


def _web():
    """One plain quoted-phrase search per sentence (no extra rounds, pages not opened): snippets only."""
    try:
        from ddgs import DDGS
        from apra.tools.web.web_search import text_search
        ddgs = DDGS(timeout=8)
    except Exception:                          # noqa: BLE001 - no web search: OpenAlex still runs
        return None
    failed = [0]

    def search(query: str) -> List[dict]:
        if failed[0] >= 3:                     # engines refusing: stop instead of waiting on every sentence
            raise RuntimeError("web search unavailable")
        found = text_search(ddgs, query, 3, rounds=1, budget=12)       # APRA's backend/region rotation
        failed[0] = 0 if found else failed[0] + 1
        return [{"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")}
                for r in found]
    return search


def check_report(report, store=None, *, nli=None, embed=None, online_check: bool = False,
                 log: Callable = print) -> SimilarityResult:
    """Wording against the library always; paraphrase when the NLI and embedding models load;
    OpenAlex + web when online_check."""
    if store is None:
        from apra.storage.evidence_store import get_evidence_store
        store = get_evidence_store()
    papers = _library(report, store)
    sentences = report_sentences(report)
    res = check(sentences, [r for fn in papers for r in store.get_sources_by_filename(fn)])
    if nli is None:
        try:
            from apra.verification.nli import NLIVerifier
            nli = NLIVerifier(device="cpu")
            nli = nli if nli._load() else None
        except Exception:                         # noqa: BLE001
            nli = None
    if embed is None and nli:
        try:
            from apra.agents.report_generation import report_embedder
            embed = report_embedder()
        except Exception:                         # noqa: BLE001
            embed = None
    if nli and embed is not None and papers:      # nli=False: wording only (tests, fast runs)
        try:
            paraphrases(res, sentences, nli, _nearest(papers, embed))
        except Exception as e:                    # noqa: BLE001 - the wording pass still stands
            res.notes.append(f"paraphrase pass failed: {str(e)[:120]}")
    else:
        res.notes.append("paraphrase pass not run (NLI or embedding model unavailable)")
    if online_check:
        from apra.tools.discovery.providers import search_openalex
        online(res, sentences, scholarly=lambda q, k: search_openalex(q, k), nli=nli or None, log=log, web=_web())
    order = {"very close": 0, "paraphrase": 1, "close": 2}
    res.matches.sort(key=lambda m: (order[m.level], -m.share, -m.run))
    return res


# --------------------------------------------------------------------------- output
def markdown(res: SimilarityResult, title: str = "") -> str:
    lines = [f"# Similarity check{': ' + title if title else ''}", "",
             f"**Similarity index: {res.index}%** of the judged words ({len(res.matches)} of {res.sentences} "
             f"sentences match a source).", "",
             f"Checks run: {', '.join(res.passes)}. Library: {len(res.papers)} indexed paper(s)."]
    lines += [f"Not run / limits: {n}." for n in res.notes]
    lines += ["", "A match is copied wording (half of a sentence's 5-word sequences, or 12+ identical words in a "
              "row; 8+ in a web snippet) or a paraphrase (the same statement in other words, checked by the NLI "
              "model both ways). Rephrase in your own words, or quote with the citation. 'Paper fact' sentences "
              "restate a cited finding: cited, but a plagiarism checker still counts the wording.",
              "Not covered: paywalled full texts and student-submission databases - only the university's "
              "checker has those; use it for the final check.", ""]
    src = res.sources()
    if src:
        lines += ["## Sources", "", "| Source | Where | % of words |", "|---|---|---|"]
        lines += [f"| {s} | {w} | {p} |" for s, w, p in src] + [""]
    for i, m in enumerate(res.matches, 1):
        kind = "paper fact" if m.provenance == "reported" else "written"
        what = (f"{int(m.share * 100)}% of its 5-word sequences, longest identical run {m.run} words"
                if m.how == "wording" else f"same meaning (NLI {m.share:.2f} both ways)")
        lines += [f"## {i}. {m.level} - {m.section} ({kind})", "", f"> {m.sentence}", "",
                  f"- source ({m.where}): {m.label}" + (f" - {m.url}" if m.url else ""), f"- {what}",
                  ("- source sentence: " if m.how == "paraphrase" else "- shared: ") + f"\"{m.span}\"", ""]
    if not res.matches:
        lines.append("No sentence matches a source.")
    return "\n".join(lines) + "\n"


def save(res: SimilarityResult, folder: Path, title: str = "") -> Path:
    path = Path(folder) / "similarity_check.md"
    path.write_text(markdown(res, title), encoding="utf-8")
    return path


def summary(res: SimilarityResult, limit: int = 5, path: Optional[Path] = None) -> str:
    head = (f"Similarity index {res.index}%: {len(res.matches)} of {res.sentences} sentences match a source "
            f"({', '.join(res.passes)}).")
    src = [f"  {s} ({w}): {p}% of words" for s, w, p in res.sources(4)]
    rows = [f"  {i}. [{m.level}, {m.where}: {m.label}] {m.sentence[:130]}" for i, m in enumerate(res.matches[:limit], 1)]
    tail = [f"Full list with the shared words and sources: {path}"] if path else []
    return "\n".join([head] + (["Top sources:"] + src if src else []) + (["Matches:"] + rows if rows else [])
                     + [f"Note: {n}" for n in res.notes] + tail)
