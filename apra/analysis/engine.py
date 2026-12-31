"""Cross-paper research analysis on verified facts (Stage I1, part 1).

Input: the Citation agent's per-paper dossiers ({paper: {category: [fact, ...]}}), where every fact has its
verbatim quote, page and source id. Facts a paper reports about other work (scope related_work) are left
out: they are not that paper's own findings.

Two kinds of statement come out, and they are never mixed:
  - what a paper says: always with paper, page and source id (Cite);
  - what APRA works out from them (themes, trends, inferred gaps, suggested experiments): labelled as APRA's
    inference or suggestion, with the cited facts it is based on.
Results are called comparable only when they share a metric AND a dataset; APRA never ranks papers
evaluated under different conditions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from apra.utils.text import norm_terms, numbers_in

Dossiers = Dict[str, Dict[str, List[dict]]]

THEME_CATEGORIES = ("objective", "problem", "methodology", "algorithms")
CONTRA_CATEGORIES = ("results", "advantages", "limitations", "methodology", "objective")

GENERIC = set("""paper papers propose proposed proposes proposing approach approaches method methods methodology
result results show shows shown showed used uses based system systems model models study studies work works
novel performance perform performs performed task tasks data also provide provides provided present presents
presented technique techniques framework different various existing better best could might first second
number large small high higher improve improves improved improvement compared compare comparison evaluation
evaluate evaluated experiment experiments experimental research problem problems within without however thus
therefore significant significantly effective effectively efficient author authors section figure table able
allows allow make makes made need needs time while where when which their them they this that these those
more most less such each other than into over under also only well both many much some like given main
approach's existing able across along among achieve achieves achieved obtain obtained further limited
current currently future possible problem success successful successfully""".split())

METRIC_RE = re.compile(
    r"(?i)\b(top-\d+ accuracy|accuracy|precision|recall|f1(?:[- ]score)?|f-score|f-measure|auc|roc(?:-auc)?|"
    r"map|mrr|ndcg(?:@\d+)?|recall@\d+|bleu|rouge(?:-[l12])?|meteor|perplexity|exact match|em score|"
    r"latency|throughput|mse|rmse|mae|r2|iou|dice|wer|cer|error rate|detection rate|false positive rate|"
    r"true positive rate|fps|inference time|training time|memory usage)\b")
_DATASET_RE = re.compile(r"\b(?:[A-Z][A-Za-z]*[A-Z0-9][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*"   # NSL-KDD, SQuAD, CIC-IDS2017
                         r"|[A-Z][a-z]+(?: [A-Z][a-z]+){1,2})\b")                     # Natural Questions
_NOT_DATASETS = {"The", "This", "We", "Our", "Table", "Figure", "Fig", "Section", "AI", "ML", "DL", "NLP", "CPU",
                 "GPU", "RAM", "API", "PDF", "IEEE", "ACM", "In", "It", "To", "On", "For", "Following", "Using",
                 "With", "From", "And", "These", "Experiments", "Results", "All", "Each", "Both", "After", "Before",
                 "When", "As", "By", "At", "An", "A", "LLM", "LLMs", "URL", "HTTP", "JSON", "SQL", "OS"}
_DATA_WORDS = re.compile(r"(?i)\b(datasets?|data ?sets?|corpus|corpora|benchmarks?|evaluated on|trained on|"
                         r"tested on|experiments? (?:on|with)|test set|training set|dev set|validation set|splits?|"
                         r"collected|samples|instances|annotated|labell?ed)\b")
_POS = re.compile(r"(?i)\b(improv\w*|outperform\w*|effective|increas\w*|better|higher|robust|success\w*|"
                  r"reduc\w* (?:error|cost|latency))\b")
_NEG = re.compile(r"(?i)\b(not|no|fails?|failed|worse|lower|decreas\w*|degrad\w*|ineffective|unable|cannot|"
                  r"does not|did not|limited)\b")


# --------------------------------------------------------------------------- data
@dataclass
class Cite:
    """One verified fact as a paper states it."""
    paper: str
    page: int
    source_id: str
    text: str
    quote: str = ""
    status: str = ""                       # proposed / implemented / evaluated / background / unclear
    category: str = ""
    claim_id: str = ""                     # the Citation agent's claim id (documents cite it in the audit)
    ids: List[str] = field(default_factory=list)   # every source id behind the fact

    @property
    def label(self) -> str:
        return Path(self.paper).stem

    def ref(self) -> str:
        return f"({self.label}, p. {self.page})" + (f" `{self.source_id}`" if self.source_id else "")

    def line(self) -> str:
        return f"{self.text.strip().rstrip('.')} {self.ref()}"


@dataclass
class Theme:
    label: str
    terms: List[str]
    papers: List[str]
    examples: List[Cite]
    years: Dict[str, str] = field(default_factory=dict)
    evaluated: int = 0                     # papers with an evaluated fact on this theme
    trend: str = ""                        # APRA's reading of the years, "" when years are unknown


@dataclass
class ResultRow:
    paper: str
    metrics: List[str]
    values: List[str]
    datasets: List[str]
    dataset_known: bool                    # False: the result does not name its dataset (paper-level list used)
    cite: Cite


@dataclass
class PaperProfile:
    paper: str
    year: str
    methods: List[Cite]
    datasets: List[str]
    dataset_facts: List[Cite]
    metrics: List[str]
    results: List[ResultRow]


@dataclass
class Contradiction:
    a: Cite
    b: Cite
    method: str                            # nli / wording
    note: str
    score: float = 0.0


@dataclass
class Gap:
    text: str
    kind: str                              # reported / inferred
    reason: str                            # shared_future_work, limitation, future_work, single_dataset, ...
    basis: List[Cite]
    papers: List[str]
    strength: int = 1


@dataclass
class Experiment:
    title: str
    gap: Gap
    hypothesis: str
    datasets: List[str]
    baselines: List[str]
    metrics: List[str]
    procedure: List[str]
    outcome: str


@dataclass
class Analysis:
    papers: List[str]
    years: Dict[str, str]
    themes: List[Theme]
    profiles: Dict[str, PaperProfile]
    comparable: List[Tuple[str, str, List[ResultRow]]]      # (metric, dataset, rows from >= 2 papers)
    not_comparable: List[Tuple[str, List[ResultRow]]]        # (metric, rows on different datasets)
    contradictions: List[Contradiction]
    gaps: List[Gap]
    experiments: List[Experiment]
    notes: List[str] = field(default_factory=list)

    @property
    def reported_gaps(self) -> List[Gap]:
        return [g for g in self.gaps if g.kind == "reported"]

    @property
    def inferred_gaps(self) -> List[Gap]:
        return [g for g in self.gaps if g.kind == "inferred"]


# --------------------------------------------------------------------------- helpers
def own(facts: List[dict]) -> List[dict]:
    return [f for f in facts or [] if f.get("scope") != "related_work" and (f.get("fact") or "").strip()]


def cite(paper: str, f: dict, category: str = "") -> Cite:
    return Cite(paper=paper, page=int(f.get("page") or (f.get("evidence") or [{}])[0].get("page") or 0),
                source_id=(f.get("ids") or [""])[0], text=f.get("fact", "").strip(),
                quote=(f.get("quote") or (f.get("supporting_quotes") or [""])[0] or "").strip(),
                status=f.get("evidence_status", ""), category=category or f.get("category", ""),
                claim_id=f.get("claim_id", ""), ids=list(f.get("ids") or []))


def key_terms(text: str) -> set:
    return {t for t in norm_terms(text) if t not in GENERIC and len(t) > 3 and not re.fullmatch(r"[\d.]+", t)}


def metrics_in(text: str) -> List[str]:
    out: List[str] = []
    for m in METRIC_RE.finditer(text or ""):
        name = m.group(1).lower().replace("em score", "exact match").replace("f1 score", "f1").replace("f1-score", "f1").replace("f-score", "f1") \
            .replace("f-measure", "f1").replace("roc-auc", "auc")
        if name not in out:
            out.append(name)
    return out


def datasets_in(text: str) -> List[str]:
    out: List[str] = []
    for m in _DATASET_RE.finditer(text or ""):
        words = m.group(0).split()
        while words and words[0] in _NOT_DATASETS:
            words = words[1:]
        name = " ".join(words)
        if name in _NOT_DATASETS or METRIC_RE.fullmatch(name) or len(name) < 2 \
                or re.fullmatch(r"[A-Z]{1,4}\d{2,}", name):            # T0051, LLM01: codes, not datasets
            continue
        if not any(same_dataset(name, o) for o in out):
            out.append(name)
    return out


def canon(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def same_dataset(a: str, b: str) -> bool:
    """'WEBQUESTIONS' = 'WebQuestions'; 'NATURALQUESTIONS-OPEN' = 'Natural Questions' (a variant suffix)."""
    x, y = canon(a), canon(b)
    if not x or not y:
        return False
    if x == y:
        return True
    for s, l in ((a, b), (b, a)):           # 'NQ' = 'Natural Questions', 'TQA' = 'TriviaQA'
        initials = "".join(ch for ch in l if ch.isupper())
        if s.isupper() and 2 <= len(s) <= 5 and len(initials) >= 2 and s == initials:
            return True
    short, long_ = sorted((x, y), key=len)
    return len(short) >= 5 and long_.startswith(short) and len(long_) - len(short) <= 5


def _year_order(papers: List[str], years: Dict[str, str]) -> List[str]:
    return sorted(papers, key=lambda p: (years.get(p) or "9999", p))


# --------------------------------------------------------------------------- themes and trends
def _paper_terms(d: Dict[str, List[dict]]) -> Dict[str, int]:
    """Key term -> number of the paper's own facts that use it (all categories)."""
    tf: Dict[str, int] = {}
    for cat, facts in d.items():
        for f in own(facts):
            for t in key_terms(f["fact"]):
                tf[t] = tf.get(t, 0) + 1
    return tf


def _weights(dossiers: Dossiers) -> Dict[str, Dict[str, float]]:
    """TF-IDF per paper. Terms most papers use ('aims', 'process') say nothing about a theme: with four or
    more papers, a term in more than 60% of them is dropped."""
    import math
    tfs = {fn: _paper_terms(d) for fn, d in dossiers.items()}
    n = len(tfs)
    df: Dict[str, int] = {}
    for tf in tfs.values():
        for t in tf:
            df[t] = df.get(t, 0) + 1
    limit = n if n < 4 else max(2, int(0.6 * n))

    def idf(k: int) -> float:              # small libraries: every shared term still counts (smoothed idf)
        return math.log((n + 1) / (k + 1)) + 1 if n < 4 else math.log((n + 1) / (k + 0.5))
    return {fn: {t: (1 + math.log(c)) * idf(df[t])
                 for t, c in tf.items() if df[t] <= limit} for fn, tf in tfs.items()}


def _cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
    import math
    dot = sum(v * b.get(t, 0.0) for t, v in a.items())
    na, nb = math.sqrt(sum(v * v for v in a.values())), math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def cluster_papers(dossiers: Dossiers, threshold: float = 0.08) -> List[List[str]]:
    """Papers grouped by the terms that set them apart (average-link agglomerative clustering)."""
    w = _weights(dossiers)
    groups = [[fn] for fn in sorted(dossiers)]
    sim = {(a, b): _cosine(w[a], w[b]) for a in w for b in w if a < b}

    def link(g1, g2):
        pairs = [sim[(min(a, b), max(a, b))] for a in g1 for b in g2]
        return sum(pairs) / len(pairs)

    while len(groups) > 1:
        best, i, j = max((link(groups[i], groups[j]), i, j)
                         for i in range(len(groups)) for j in range(i + 1, len(groups)))
        if best < threshold:
            break
        groups[i] = sorted(groups[i] + groups[j])
        del groups[j]
    return sorted(groups, key=lambda g: (-len(g), g))


def find_themes(dossiers: Dossiers, years: Optional[Dict[str, str]] = None, max_themes: int = 8) -> List[Theme]:
    """Themes = groups of two or more papers with distinctive terms in common, labelled by those terms;
    each paper is shown by its own cited fact that uses them most."""
    years = years or {}
    if len(dossiers) < 2:
        return []
    w = _weights(dossiers)
    known_years = sorted({y for y in years.values() if y})
    themes: List[Theme] = []
    groups = [g for g in cluster_papers(dossiers) if len(g) >= 2]
    shared = not groups                     # a focused set (all on one topic): the distinctive terms differ
    if shared:                              # per paper, but the papers share the topic's own terms -> one theme
        groups = [sorted(dossiers)]
        tf = {fn: _paper_terms(d) for fn, d in dossiers.items()}
        need = max(2, -(-3 * len(dossiers) // 4))           # used by three quarters of the papers or more
        w = {fn: {t: float(c) for t, c in tf[fn].items()
                  if sum(t in tf[o] for o in dossiers) >= need} for fn in dossiers}
    for group in groups:
        score: Dict[str, float] = {}
        for t in set().union(*(w[fn] for fn in group)):
            present = [fn for fn in group if t in w[fn]]
            if len(present) >= 2:
                score[t] = sum(w[fn][t] for fn in present) * len(present)
        terms = []                          # 'documents, document' -> 'documents'
        for t in sorted(score, key=lambda t: -score[t]):
            if not any(t.rstrip("s") == u.rstrip("s") for u in terms):
                terms.append(t)
        terms = terms[:6]
        if not terms:
            continue
        papers = _year_order(group, years)
        examples, evaluated = [], 0
        for fn in papers:
            cands = [(cat, f) for cat in THEME_CATEGORIES for f in own(dossiers[fn].get(cat, []))] or \
                [(cat, f) for cat in dossiers[fn] for f in own(dossiers[fn][cat])]
            if not cands:
                continue
            cat, f = max(cands, key=lambda cf: (len(key_terms(cf[1]["fact"]) & set(terms)),
                                                cf[0] in ("objective", "problem"), -len(cf[1]["fact"])))
            examples.append(cite(fn, f, cat))
            if any(f2.get("evidence_status") == "evaluated" for c2 in dossiers[fn] for f2 in own(dossiers[fn][c2])):
                evaluated += 1
        ys = {fn: years[fn] for fn in papers if years.get(fn)}
        trend = ""
        if len(set(ys.values())) >= 2:
            trend = f"in your library from {min(ys.values())} to {max(ys.values())} ({len(ys)} dated papers)"
        if len(known_years) >= 3 and ys and len(ys) == len(papers) and \
                min(ys.values()) >= known_years[len(known_years) // 2]:
            trend = (trend + "; " if trend else "") + "only in the more recent papers of your library"
        themes.append(Theme(label=", ".join(terms[:3]), terms=terms, papers=papers, examples=examples,
                            years=ys, evaluated=evaluated, trend=trend))
    return themes[:max_themes]


def theme_of(paper: str, themes: List[Theme]) -> Optional[Theme]:
    return next((t for t in themes if paper in t.papers), None)


# --------------------------------------------------------------------------- comparison with conditions
def profile(fn: str, d: Dict[str, List[dict]], year: str = "", library_datasets: tuple = ()) -> PaperProfile:
    """library_datasets: names other papers list ('NQ' in this paper's result = their 'Natural Questions')."""
    methods = [cite(fn, f, "algorithms") for f in own(d.get("algorithms", []))][:4] or \
        [cite(fn, f, "methodology") for f in own(d.get("methodology", []))][:2]
    dataset_facts = [cite(fn, f, "dataset") for f in own(d.get("dataset", []))]
    results_text = " ".join(f["fact"] + " " + (f.get("quote") or "") for f in own(d.get("results", [])))
    method_text = " ".join(f["fact"] for cat in ("methodology", "algorithms", "objective")
                           for f in own(d.get(cat, [])))
    datasets: List[str] = []
    for c in dataset_facts:             # a name counts when its fact is about data, or the results name it too
        about_data = bool(_DATA_WORDS.search(c.text + " " + c.quote))
        for name in datasets_in(c.text + " " + c.quote):
            in_results = re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", results_text) is not None
            a_method = len(re.findall(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", method_text)) >= 2
            if (about_data or in_results) and not a_method and not any(same_dataset(name, o) for o in datasets):
                datasets.append(name)
    metrics: List[str] = []
    for cat in ("metrics", "results"):
        for f in own(d.get(cat, [])):
            for m in metrics_in(f["fact"] + " " + (f.get("quote") or "")):
                if m not in metrics:
                    metrics.append(m)
    results = []
    for f in own(d.get("results", [])):
        c = cite(fn, f, "results")
        ms, vals = metrics_in(c.text), numbers_in(c.text)
        if not ms or not vals:
            continue
        known = datasets + [x for x in library_datasets if not any(same_dataset(x, o) for o in datasets)]
        named = [next(o for o in known if same_dataset(x, o)) for x in datasets_in(c.text + " " + c.quote)
                 if any(same_dataset(x, o) for o in known)]          # only datasets a paper lists
        named = list(dict.fromkeys(named))
        results.append(ResultRow(paper=fn, metrics=ms, values=vals[:4], datasets=named or datasets[:3],
                                 dataset_known=bool(named), cite=c))
    return PaperProfile(fn, year, methods, datasets, dataset_facts, metrics, results)


def compare_results(profiles: Dict[str, PaperProfile], themes: Optional[List[Theme]] = None):
    """(comparable, not_comparable): results of two or more papers on the same metric AND dataset are
    comparable; the same metric on different datasets is listed with the reason it is not - only within one
    theme (accuracy of anomaly detection and of question answering are not even candidates)."""
    by_metric: Dict[str, List[ResultRow]] = {}
    for p in profiles.values():
        for r in p.results:
            for m in r.metrics:
                by_metric.setdefault(m, []).append(r)
    comparable, not_comparable = [], []
    for metric, rows in sorted(by_metric.items()):
        if len({r.paper for r in rows}) < 2:
            continue
        by_ds: Dict[str, List[ResultRow]] = {}
        shown: Dict[str, str] = {}
        for r in rows:
            for ds in (r.datasets if r.dataset_known else []):
                key = next((k for k in by_ds if same_dataset(k, ds)), ds)
                by_ds.setdefault(key, []).append(r)
                shown.setdefault(key, ds)
        matched = set()
        for ds, group in sorted(by_ds.items()):
            if len({r.paper for r in group}) >= 2:
                comparable.append((metric, shown[ds], group))
                matched |= {id(r) for r in group}
        rest = [r for r in rows if id(r) not in matched]
        groups: Dict[str, List[ResultRow]] = {}
        for r in rest:
            th = theme_of(r.paper, themes or [])
            groups.setdefault(th.label if th else "", []).append(r)
        for label, grp in sorted(groups.items()):
            if label and len({r.paper for r in grp}) >= 2:
                not_comparable.append((f"{metric} (papers on '{label}')", grp))
    return comparable, not_comparable


# --------------------------------------------------------------------------- contradictions
def find_contradictions(dossiers: Dossiers, profiles: Dict[str, PaperProfile], nli=None,
                        max_checks: int = 60) -> List[Contradiction]:
    """Pairs of facts from different papers about the same thing that disagree. With the NLI model the
    verdict is its; without it only opposite wording on two or more shared key terms is reported."""
    cands = []
    for fa_name, fb_name in combinations(sorted(dossiers), 2):
        A = [(c, f) for c in CONTRA_CATEGORIES for f in own(dossiers[fa_name].get(c, []))]
        B = [(c, f) for c in CONTRA_CATEGORIES for f in own(dossiers[fb_name].get(c, []))]
        for ca, fa in A:
            ta = key_terms(fa["fact"])
            for cb, fb in B:
                tb = key_terms(fb["fact"])
                shared = ta & tb
                if len(shared) < 2:
                    continue
                j = len(shared) / max(len(ta | tb), 1)
                if j >= 0.2:
                    cands.append((j, (fa_name, ca, fa), (fb_name, cb, fb)))
    cands.sort(key=lambda x: -x[0])
    out: List[Contradiction] = []
    for j, (na, ca, fa), (nb, cb, fb) in cands[:max_checks]:
        a, b = cite(na, fa, ca), cite(nb, fb, cb)
        method, score = "", 0.0
        if nli is not None:
            try:
                verdict, meta = nli.classify_pair(a.text, a.quote or a.text, b.text, b.quote or b.text)
                if getattr(verdict, "value", verdict) == "contradicted":
                    method, score = "nli", float(meta.get("nli_contra_max", 0.0))
            except Exception:                 # noqa: BLE001 - a failed check is not a contradiction
                pass
        else:
            pa, pb = bool(_POS.search(a.text)), bool(_POS.search(b.text))
            na_, nb_ = bool(_NEG.search(a.text)), bool(_NEG.search(b.text))
            if (pa and not na_ and nb_) or (pb and not nb_ and na_):
                method, score = "wording", round(j, 2)
        if not method:
            continue
        da, db = profiles[na].datasets if na in profiles else [], profiles[nb].datasets if nb in profiles else []
        if da and db and not set(da) & set(db):
            note = (f"They may test different conditions: {a.label} uses {', '.join(da[:3])}, "
                    f"{b.label} uses {', '.join(db[:3])}.")
        else:
            note = "Check both quotes: the setups (data, settings, scale) may differ."
        out.append(Contradiction(a, b, method, note, score))
        if len(out) >= 10:
            break
    return out


# --------------------------------------------------------------------------- gaps
_LIMIT_WORDS = re.compile(r"(?i)\b(limit\w*|drawbacks?|challeng\w*|cannot|can't|fails?|failed|lacks?|lacking|bias\w*|"
                          r"costly|expensive|slow|latency|requires?|depends? on|difficult|hard to|only|not yet|"
                          r"suboptimal|insufficient|vulnerab\w*|risk\w*|weakness\w*|issues?|problems?)\b")
_FUTURE_WORDS = re.compile(r"(?i)\b(future|further|remains?|open|unexplored|need(?:s|ed)? (?:to|for)|could be|"
                           r"should be|promising|direction|extend\w*|investigat\w*|explor\w*)\b")


def gap_clarity(c: Cite, reason: str) -> int:
    """How plainly a fact states a limitation or a direction (wording only)."""
    words = _FUTURE_WORDS if reason == "future_work" else _LIMIT_WORDS
    return len(words.findall(c.text)) + (1 if c.status in ("evaluated", "implemented") else 0)


def find_gaps(dossiers: Dossiers, profiles: Dict[str, PaperProfile], themes: List[Theme],
              per_paper: int = 3) -> List[Gap]:
    gaps: List[Gap] = []
    # reported: the papers' own future work and limitations; the same direction in two papers is stronger
    fw = [(fn, cite(fn, f, "future_work")) for fn, d in dossiers.items() for f in own(d.get("future_work", []))]
    used = set()
    for (na, a), (nb, b) in combinations(fw, 2):
        if na != nb and len(key_terms(a.text) & key_terms(b.text)) >= 2 and id(a) not in used and id(b) not in used:
            gaps.append(Gap(text=a.text, kind="reported", reason="shared_future_work", basis=[a, b],
                            papers=sorted({na, nb}), strength=5))
            used |= {id(a), id(b)}
    limits = [(fn, cite(fn, f, "limitations")) for fn, d in dossiers.items() for f in own(d.get("limitations", []))]
    for fn in dossiers:
        mine = [(c, "future_work") for f, c in fw if f == fn and id(c) not in used] + \
               [(c, "limitation") for f, c in limits if f == fn]
        mine.sort(key=lambda cr: -gap_clarity(*cr))
        for c, reason in mine[:per_paper]:
            gaps.append(Gap(text=c.text, kind="reported", reason=reason, basis=[c], papers=[fn],
                            strength=2 + min(gap_clarity(c, reason), 2)))

    inferred: List[Gap] = []
    # a clearly-worded limitation that no other paper on the same theme speaks to
    for fn in dossiers:
        th = theme_of(fn, themes)
        if not th:
            continue
        others = [f for o in th.papers if o != fn
                  for cat in ("methodology", "algorithms", "advantages", "results") for f in own(dossiers[o].get(cat, []))]
        cands = sorted(((c, gap_clarity(c, "limitation")) for f, c in limits if f == fn), key=lambda x: -x[1])
        n = 0
        for c, clarity in cands:
            terms = key_terms(c.text)
            if clarity < 1 or len(terms) < 2 or any(len(terms & key_terms(f["fact"])) >= 2 for f in others):
                continue
            inferred.append(Gap(text=f"No other paper on '{th.label}' in your library addresses this limitation of "
                                     f"{c.label}: {c.text.rstrip('.')}.", kind="inferred",
                                reason="unaddressed_limitation", basis=[c], papers=[fn], strength=3))
            n += 1
            if n >= 1:
                break
    # evaluated on a single dataset
    for fn, p in profiles.items():
        if p.results and len(p.datasets) == 1:
            inferred.append(Gap(text=f"{Path(fn).stem} reports results on one dataset only ({p.datasets[0]}); "
                                     "how well the method carries over to other data is untested in your library.",
                                kind="inferred", reason="single_dataset", basis=[p.results[0].cite], papers=[fn],
                                strength=3))
    # papers sharing a theme report no common metric
    for th in themes:
        withm = [p for p in th.papers if profiles.get(p) and profiles[p].metrics]
        if len(withm) >= 2:
            common = set.intersection(*(set(profiles[p].metrics) for p in withm))
            if not common:
                desc = "; ".join(f"{Path(p).stem}: {', '.join(profiles[p].metrics[:3])}" for p in withm)
                inferred.append(Gap(text=f"Papers on '{th.label}' report no common metric ({desc}), so their "
                                         "results cannot be compared; a shared evaluation is missing.",
                                    kind="inferred", reason="no_common_metric", basis=th.examples[:3],
                                    papers=withm, strength=3))
        # a theme none of whose papers reports an evaluation
        if th.evaluated == 0 and len(th.papers) >= 2:
            inferred.append(Gap(text=f"None of the papers on '{th.label}' has an evaluated result in the verified "
                                     "evidence: the approaches are described but their effect is not measured.",
                                kind="inferred", reason="theme_not_evaluated", basis=th.examples[:3],
                                papers=list(th.papers), strength=3))
    # a single paper that proposes without evaluating
    for fn, d in dossiers.items():
        th = theme_of(fn, themes)
        if th and th.evaluated == 0:
            continue                          # already said for the whole theme
        meth = own(d.get("methodology", [])) + own(d.get("algorithms", []))
        any_eval = any(f.get("evidence_status") == "evaluated" for cat in d for f in own(d.get(cat, [])))
        if meth and not any_eval and not own(d.get("results", [])):
            c = cite(fn, meth[0], "methodology")
            inferred.append(Gap(text=f"{c.label} proposes its approach, but the verified evidence holds no "
                                     "evaluation of it: its effect is not yet shown.", kind="inferred",
                                reason="not_evaluated", basis=[c], papers=[fn]))
    seen = set()
    for g in inferred:
        if g.text not in seen:
            seen.add(g.text)
            gaps.append(g)
    gaps.sort(key=lambda g: (g.kind != "reported", -g.strength))
    return gaps


# --------------------------------------------------------------------------- experiments
def method_name(fn: str) -> str:
    return f"the method of {Path(fn).stem}"


def plan_experiments(gaps: List[Gap], profiles: Dict[str, PaperProfile], max_plans: int = 4) -> List[Experiment]:
    """APRA's suggested experiments for the strongest gaps, at most one per paper. Datasets, baselines and
    metrics come from the papers in the library; where the library has none, the plan says so."""
    priority = {"shared_future_work": 0, "single_dataset": 1, "no_common_metric": 2, "future_work": 3,
                "theme_not_evaluated": 4, "unaddressed_limitation": 5, "limitation": 6, "not_evaluated": 7}
    out: List[Experiment] = []
    used: set = set()
    for g in sorted(gaps, key=lambda g: (priority.get(g.reason, 9), -g.strength)):
        if len(out) >= max_plans:
            break
        main = g.papers[0] if g.papers else ""
        if main in used:
            continue
        p = profiles.get(main)
        metrics = (p.metrics[:3] if p and p.metrics else []) or ["a task metric (the paper names none: choose one first)"]
        if g.reason == "single_dataset" and p:
            others = [d for x in profiles.values() if x.paper != main for d in x.datasets
                      if not any(same_dataset(d, own_) for own_ in p.datasets)]
            others = list(dict.fromkeys(others))
            ds = p.datasets[:1] + (others[:2] or ["a second public dataset of the same task (to choose)"])
            exp = Experiment(
                title=f"Does {Path(main).stem}'s result hold on other data?", gap=g,
                hypothesis=f"The {metrics[0]} of {method_name(main)} stays close to its reported value on {ds[1]}.",
                datasets=ds, baselines=[method_name(main)], metrics=metrics,
                procedure=[f"Reproduce the reported {metrics[0]} on {ds[0]} with the paper's settings.",
                           f"Run the same method, unchanged, on {', '.join(ds[1:])}.",
                           "Report the difference per dataset with the same split and metric definition."],
                outcome="A large drop on the new data would confirm the gap; a small one would not.")
        elif g.reason in ("no_common_metric", "theme_not_evaluated", "shared_future_work") and len(g.papers) >= 2:
            ds = list(dict.fromkeys(d for x in g.papers if profiles.get(x) for d in profiles[x].datasets))[:2] or \
                ["one dataset all the methods can run on (to choose: your library names none)"]
            ms = list(dict.fromkeys(m for x in g.papers if profiles.get(x) for m in profiles[x].metrics))[:4] or metrics
            title = {"no_common_metric": "Evaluate the methods under one protocol",
                     "theme_not_evaluated": "Measure what the papers only describe",
                     "shared_future_work": "Follow the direction two papers point to"}[g.reason]
            hyp = {"no_common_metric": "Measured on the same data with the same metrics, the methods' relative "
                                       "order can be stated; today it cannot.",
                   "theme_not_evaluated": "The described approaches give a measurable effect over a simple baseline "
                                          "on the same task.",
                   "shared_future_work": f"Doing what both papers propose ({g.text.rstrip('.')[:120]}) improves "
                                         f"{ms[0]} over both original methods."}[g.reason]
            exp = Experiment(
                title=title, gap=g, hypothesis=hyp, datasets=ds, baselines=[method_name(x) for x in g.papers[:3]],
                metrics=ms,
                procedure=["Fix one dataset and split for all methods.", "Run every method with its published settings.",
                           f"Report all of: {', '.join(ms)}.", "Repeat with 3 seeds and give the spread."],
                outcome="Differences larger than the seed-to-seed spread answer the question; smaller ones do not.")
        elif g.reason == "future_work":
            ds = (p.datasets[:2] if p and p.datasets else []) or ["the data of the original paper (it names none)"]
            point = g.text.rstrip(".")
            exp = Experiment(
                title=f"Try the paper's own next step: {point[:80]}" + ("..." if len(point) > 80 else ""), gap=g,
                hypothesis=f"Doing what the paper proposes improves {metrics[0]} over {method_name(main)}.",
                datasets=ds, baselines=[method_name(main)], metrics=metrics,
                procedure=["Reproduce the original method as the baseline.",
                           "Implement the proposed extension; keep data, split and budget fixed.",
                           f"Compare on {', '.join(ds)} using {', '.join(metrics)}.",
                           "Report the spread over 3 seeds and the extra cost (time, memory)."],
                outcome="A gain larger than the seed-to-seed spread, at an acceptable cost, supports the direction.")
        else:
            ds = (p.datasets[:2] if p and p.datasets else []) or ["the data of the original paper (it names none)"]
            point = (g.basis[0].text if g.basis else g.text).rstrip(".")
            exp = Experiment(
                title=f"Address: {point[:90]}" + ("..." if len(point) > 90 else ""), gap=g,
                hypothesis=f"A change to {method_name(main)} aimed at this point improves {metrics[0]} without "
                           "hurting the other measures.",
                datasets=ds, baselines=[method_name(main)], metrics=metrics,
                procedure=["Reproduce the original method as the baseline.",
                           "Design one change aimed at this point; keep everything else fixed.",
                           f"Compare against the baseline on {', '.join(ds)} using {', '.join(metrics)}.",
                           "Run an ablation (with and without the change) and report the spread over 3 seeds."],
                outcome="A gain larger than the seed-to-seed spread supports the change; otherwise it does not.")
        out.append(exp)
        used |= set(g.papers[:1])
    return out


def _unify_dataset_names(profiles: Dict[str, PaperProfile]) -> None:
    """One spelling per dataset across the library: 'NATURALQUESTIONS-OPEN' (realm) -> 'Natural Questions'
    when another paper writes the same dataset in normal case."""
    names = [d for p in profiles.values() for d in p.datasets]

    def nice(d: str) -> str:
        if d.isupper() and len(d) > 5:
            better = [o for o in names if o != d and not o.isupper() and same_dataset(d, o)]
            if better:
                return max(set(better), key=names.count)
        return d
    for p in profiles.values():
        p.datasets = list(dict.fromkeys(nice(d) for d in p.datasets))
        for r in p.results:
            r.datasets = list(dict.fromkeys(nice(d) for d in r.datasets))


# --------------------------------------------------------------------------- entry points
def analyse(dossiers: Dossiers, years: Optional[Dict[str, str]] = None, nli=None) -> Analysis:
    years = {k: str(v) for k, v in (years or {}).items() if v}
    papers = _year_order(list(dossiers), years)
    themes = find_themes(dossiers, years)
    first = {fn: profile(fn, dossiers[fn], years.get(fn, "")) for fn in papers}
    lib_ds = tuple(dict.fromkeys(x for p in first.values() for x in p.datasets))
    profiles = {fn: profile(fn, dossiers[fn], years.get(fn, ""), lib_ds) for fn in papers}
    _unify_dataset_names(profiles)
    comparable, not_comparable = compare_results(profiles, themes)
    contradictions = find_contradictions(dossiers, profiles, nli) if len(papers) >= 2 else []
    gaps = find_gaps(dossiers, profiles, themes)
    experiments = plan_experiments(gaps, profiles)
    notes = []
    if len(papers) < 2:
        notes.append("Only one paper: themes, comparisons and contradictions need two or more.")
    if nli is None and len(papers) >= 2:
        notes.append("The NLI model was not used: contradictions come from opposite wording only.")
    if not any(years.values()):
        notes.append("No publication years were found, so there is no trend over time.")
    return Analysis(papers, years, themes, profiles, comparable, not_comparable, contradictions, gaps,
                    experiments, notes)


def analyse_library(filenames: List[str], log: Callable = print, nli=None, agent=None) -> Tuple[Analysis, object]:
    """Verified evidence for the papers (cached extraction + Citation agent), then analyse(). Returns the
    analysis and the evidence bundle (its source map and audit are needed by the documents built on it)."""
    from apra.agents.citation_agent import CitationAgent
    from apra.reports.bibliography import read_entry
    from apra.reports.evidence_audit import collect_verified_evidence
    if nli is None:
        try:
            from apra.verification.nli import NLIVerifier
            nli = NLIVerifier(device="cpu")
        except Exception:                     # noqa: BLE001
            nli = None
    agent = agent or (CitationAgent(nli=nli) if nli is not None else CitationAgent())
    bundle = collect_verified_evidence(filenames, agent, log=log)
    dossiers = {fn: p.shown_dossier for fn, p in bundle.papers.items()}
    years = {}
    for fn in filenames:
        try:
            years[fn] = read_entry(fn).year
        except Exception:                     # noqa: BLE001 - a missing year only removes the trend
            years[fn] = ""
    log("\nAnalysing: themes, comparison, contradictions, gaps, experiments...")
    return analyse(dossiers, years, nli), bundle
