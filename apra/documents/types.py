"""The I1 document types (user, 2026-12-07: all six; IEEE only for the research paper).

A DocumentType is everything APRA needs to write one kind of document: how the user asks for it (chat
phrases), what it needs (papers, a project brief, the user's own results), its layout preset, and its outline.
The outline reuses research_report.Part:
  - a normal Part is written by the grounded writer from verified findings (every sentence that names a
    paper finding passes NLI, numbers are checked), exactly as in the reports;
  - a Part with fixed="..." is built by APRA itself, with no LLM, from the research analysis (apra/analysis):
      analysis:library        table of the papers: year, methods, datasets, metrics
      analysis:themes         one subsection per theme, each paper's cited fact
      analysis:comparison     results side by side, comparable only on the same metric and dataset
      analysis:contradictions possible contradictions, both quotes cited
      analysis:reported_gaps  the papers' own limitations and future work, cited
      analysis:inferred_gaps  gaps APRA infers (labelled as APRA's inference)
      analysis:experiments    suggested experiments (labelled as APRA's suggestion)
      annotations             annotated bibliography entries (reference, summary, relevance)
      matrix                  the literature summary matrix of the reports
      search                  PRISMA search and screening counts (Stage G discovery logs)
      timeline                proposal work plan (Gantt table)
Part 3 of I1 refines each type (IEEE two-column preset, PRISMA flow diagram, Gantt chart, project paper).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from apra.reports.research_report import Part, _tbl

Outline = List[Tuple[str, List[Part]]]


@dataclass
class DocumentType:
    key: str
    title: str                              # shown on the document and in chat
    phrases: str                            # regex over the user's message
    outline: Outline
    preset: str = "apra_document"
    abstract_words: int = 0                 # 0 = no abstract
    toc: bool = False
    min_papers: int = 1
    brief: str = "no"                       # no | optional | required: the user's project brief
    results: str = "no"                     # no | optional | required: the user's own measured results
    minutes: int = 6                        # rough time on the 4b model
    describe: str = ""                      # one line for help and the menu
    layout: Dict[str, object] = field(default_factory=dict)

    def needs_text(self) -> str:
        bits = [f"at least {self.min_papers} indexed paper{'s' if self.min_papers > 1 else ''}"]
        if self.brief == "required":
            bits.append("a brief of your project")
        if self.results == "required":
            bits.append("your measured results")
        return ", ".join(bits)


def _fixed(heading: str, key: str, level: int = 2) -> Part:
    return Part(heading, level=level, fixed=key)


_INTRO = Part("Introduction", words=200, paragraphs="2", categories=("objective", "problem"),
              instruction="Introduce the topic: why it matters, the problem the papers address and what this "
                          "document covers.")
_CONCLUSION = Part("Conclusion", words=160, paragraphs="1-2", categories=("results", "future_work"),
                   instruction="Conclude: the main findings across the papers and the most important open "
                               "questions. No new facts.")

TYPES: Dict[str, DocumentType] = {}


def _add(t: DocumentType) -> DocumentType:
    TYPES[t.key] = t
    return t


_IEEE = {"columns": 2, "ieee_abstract": True, "subtitle": False,
         "title_style": {"size_pt": 24, "bold": False, "space_after_pt": 8},
         "line_style": {"size_pt": 10, "italic": False, "space_after_pt": 16}}

PROJECT_PAPER = _add(DocumentType(
    key="project_paper", title="Project Paper (IEEE)", preset="apra_ieee", abstract_words=170, min_papers=1,
    brief="required", results="optional", layout=dict(_IEEE), minutes=12,
    phrases=r"\b(paper|article)\b[^.?!]{0,40}\b(my|our) (own )?(project|system|work|tool|app)\b"
            r"|\b(my|our) (own )?(project|system|work)\b[^.?!]{0,30}\b(as|into|in) (an? )?(ieee |conference |journal |research )?paper\b"
            r"|\bproject paper\b",
    describe="An IEEE conference paper about your own project, like a paper you would submit: written from "
             "your project brief, with related work from your verified papers. The results section uses only "
             "the numbers you give; without them it says none were measured.",
    outline=[
        ("Introduction", [Part("Introduction", words=260, paragraphs="2-3", categories=("objective", "problem"),
                               instruction="The problem the project addresses and why it matters, citing the "
                                           "papers for the context. Do not describe the project's design yet."),
                          Part("Contributions", level=2, words=70, paragraphs="1", about_project=True,
                               instruction="What this project contributes, from the brief.",
                               bullets="3-5 contributions of the project, each one sentence, from the brief.")]),
        ("Related Work", [_fixed("Related Work", "analysis:themes")]),
        ("System Architecture", [Part("System Architecture", words=220, paragraphs="2", about_project=True,
                                      instruction="The layers of the system and how a request flows through them, "
                                                  "as the project documents describe.",
                                      figures=(("architecture", "Architecture of the system", ""),))]),
        ("Agent Design", [Part("Agents and Responsibilities", level=2, words=160, paragraphs="1-2",
                               about_project=True,
                               instruction="Each agent or module: its one responsibility, what it reads and what it "
                                           "produces, from the project documents.",
                               table=_tbl(["Agent", "Responsibility", "Output"], "Agents of the system",
                                          "One row per agent or main module named in the project documents.",
                                          rows=(3, 8))),
                          Part("Workflow", level=2, words=180, paragraphs="1-2", about_project=True,
                               instruction="The order in which the agents work on one request, including retries "
                                           "and checks, as the project documents describe.",
                               steps="5-8 steps of one request from question to verified output.")]),
        ("Retrieval and Evidence", [Part("Retrieval and Evidence", words=220, paragraphs="2", about_project=True,
                                         instruction="How sources are ingested, retrieved and checked before "
                                                     "anything is reported, as the project documents describe.")]),
        ("Implementation", [Part("Implementation", words=200, paragraphs="2", about_project=True,
                                 instruction="How the project is built: tools, models, storage and deployment, as "
                                             "the project documents give them; general terms where they do not.",
                                 bullets="4-6 technologies used and what each is used for.")]),
        ("Evaluation Plan", [Part("Evaluation Plan", words=150, paragraphs="1-2", about_project=True,
                                  instruction="How the project is or will be evaluated: the measures and the test "
                                              "setup the project documents name. State no result values.")]),
        ("Results and Discussion", [Part("Results and Discussion", words=200, needs="results",
                                         categories=("results", "metrics"),
                                         instruction="Report ONLY the author's own results given above. You may "
                                                     "relate them to findings from the papers, citing them, but "
                                                     "do not claim one is better: conditions differ.")]),
        ("Limitations and Future Work", [Part("Limitations and Future Work", words=150, paragraphs="1-2",
                                              categories=("future_work", "limitations"),
                                              instruction="Limitations of the project and the next steps. When an "
                                                          "idea comes from a paper's future work or limitation, "
                                                          "cite that paper.")]),
        ("Conclusion", [Part("Conclusion", words=130, paragraphs="1", about_project=True,
                             instruction="Conclude: what the project does and what it achieves.")]),
    ]))

RESEARCH_PAPER = _add(DocumentType(
    key="research_paper", title="Research Paper (IEEE)", preset="apra_ieee", abstract_words=180, min_papers=2,
    layout=dict(_IEEE),
    phrases=r"\b(research|review|survey|conference|journal|ieee)\s+paper\b|\bpaper in ieee\b"
            r"|\bdraft (a|an|my) (research |review )?paper\b|\bwrite (a|an|my) paper\b",
    describe="A review paper drafted from your verified papers in IEEE conference style: two columns, "
             "'Abstract—' and 'Index Terms—', small-caps section heads, 'TABLE I' tables, 8 pt references.",
    minutes=12,
    outline=[
        ("Introduction", [_INTRO]),
        ("Background", [Part("Background", words=200, paragraphs="2", categories=("methodology", "algorithms"),
                             instruction="Explain the concepts and methods a reader needs for the review.")]),
        ("Thematic Review", [_fixed("Thematic Review", "analysis:themes")]),
        ("Comparative Analysis", [_fixed("Comparison of Reported Results", "analysis:comparison"),
                                  _fixed("Possible Contradictions", "analysis:contradictions")]),
        ("Open Challenges and Future Directions", [_fixed("Challenges Reported by the Papers", "analysis:reported_gaps"),
                                                  _fixed("Gaps Identified in This Review", "analysis:inferred_gaps")]),
        ("Conclusion", [_CONCLUSION]),
    ]))

EXECUTIVE_SUMMARY = _add(DocumentType(
    key="executive_summary", title="Executive Summary", min_papers=1, minutes=5,
    phrases=r"\bexecutive summary\b|\bresearch brief\b|\b(one|two|1|2)[- ]page(r| summary)\b|\bbrief(ing)? note\b",
    describe="A 2-4 page research brief: key findings, implications, recommendations and one summary table.",
    outline=[
        ("Overview", [Part("Overview", words=130, paragraphs="1", categories=("objective", "problem"),
                           instruction="State in one paragraph what was reviewed and why it matters.")]),
        ("Key Findings", [Part("Key Findings", words=120, paragraphs="1", categories=("results", "advantages"),
                               bullets="5-7 key findings across the papers, each as 'Finding: what it means', "
                                       "each from a verified finding."),
                          _fixed("Papers at a Glance", "analysis:library")]),
        ("Implications", [Part("Implications", words=120, paragraphs="1", categories=("results", "limitations"),
                               bullets="3-5 implications for someone applying this research.")]),
        ("Recommendations", [_fixed("Recommended Next Steps", "analysis:experiments")]),
    ]))

SYSTEMATIC_REVIEW = _add(DocumentType(
    key="systematic_review", title="Systematic Literature Review", min_papers=3, abstract_words=200, toc=True,
    minutes=15,
    phrases=r"\bsystematic (literature )?review\b|\bprisma\b|\bslr\b",
    describe="A PRISMA-style systematic review: research questions, search and screening, extraction, synthesis.",
    outline=[
        ("Introduction", [_INTRO,
                          Part("Research Questions", words=80, paragraphs="1",
                               steps="3-4 research questions this review answers, as questions.")]),
        ("Methodology", [_fixed("Search Strategy and Screening", "search"),
                         Part("Inclusion and Exclusion Criteria", words=90, paragraphs="1",
                              bullets="Inclusion criteria and exclusion criteria, each as 'Criterion: reason'.")]),
        ("Data Extraction", [_fixed("Included Studies", "analysis:library"),
                             _fixed("Extraction Matrix", "matrix")]),
        ("Synthesis", [_fixed("Themes", "analysis:themes"), _fixed("Results with Their Conditions", "analysis:comparison"),
                       _fixed("Possible Contradictions", "analysis:contradictions")]),
        ("Research Gaps", [_fixed("Gaps Reported by the Studies", "analysis:reported_gaps"),
                           _fixed("Gaps Identified by This Review", "analysis:inferred_gaps")]),
        ("Conclusion", [_CONCLUSION]),
    ]))

PROPOSAL = _add(DocumentType(
    key="proposal", title="Research Proposal", min_papers=1, brief="optional", toc=True, minutes=10,
    phrases=r"\b(research |project )?(proposal|synopsis)\b",
    describe="A research proposal / synopsis: problem, objectives, literature, methodology, work plan, outcomes.",
    outline=[
        ("Introduction", [_INTRO,
                          Part("Problem Statement", words=130, paragraphs="1", categories=("problem", "limitations"),
                               instruction="State the problem the proposed work addresses, grounded in the "
                                           "limitations the papers report.")]),
        ("Objectives", [Part("Objectives", words=60, paragraphs="1",
                             steps="4-5 objectives of the proposed work, each starting with a verb.")]),
        ("Literature Review", [_fixed("Related Work", "analysis:themes"),
                               _fixed("Research Gaps", "analysis:reported_gaps")]),
        ("Proposed Methodology", [Part("Proposed Methodology", words=200, paragraphs="2", about_project=True,
                                       steps="5-7 steps of the proposed method.",
                                       figures=(("flowchart", "Proposed methodology", ""),)),
                                  _fixed("Planned Experiments", "analysis:experiments")]),
        ("Work Plan", [_fixed("Timeline", "timeline")]),
        ("Expected Outcomes", [Part("Expected Outcomes", words=100, paragraphs="1", about_project=True,
                                    bullets="3-5 expected outcomes, each as 'Outcome: how it will be shown'.")]),
    ]))

COMPARATIVE_ANALYSIS = _add(DocumentType(
    key="comparative_analysis", title="Comparative Analysis Report", min_papers=2, minutes=8,
    phrases=r"\bcomparative (analysis|study|report)\b|\bcomparison report\b",
    describe="Methods, datasets, metrics and experimental conditions of the papers side by side.",
    outline=[
        ("Introduction", [_INTRO]),
        ("Papers Compared", [_fixed("Papers Compared", "analysis:library")]),
        ("Methods", [Part("Methods", words=180, paragraphs="1-2", categories=("methodology", "algorithms"),
                          bullets="The method of each paper, one item per paper, as 'Paper: method'.")]),
        ("Results and Conditions", [_fixed("Results and Their Conditions", "analysis:comparison"),
                                    _fixed("Possible Contradictions", "analysis:contradictions")]),
        ("Discussion", [Part("Discussion", words=180, paragraphs="2", categories=("advantages", "limitations"),
                             instruction="Discuss the strengths and weaknesses of the approaches. Do not rank "
                                         "results measured on different data or metrics.")]),
        ("Conclusion", [_CONCLUSION]),
    ]))

ANNOTATED_BIBLIOGRAPHY = _add(DocumentType(
    key="annotated_bibliography", title="Annotated Bibliography", min_papers=1, minutes=4,
    phrases=r"\bannotated bibliograph(y|ies)\b|\bannotations? (of|for) (the |my )?papers\b",
    describe="Each paper's reference, a short summary from its verified facts, and its relevance to the topic.",
    outline=[
        ("Introduction", [Part("Introduction", words=90, paragraphs="1", categories=("objective",),
                               instruction="Say what topic the bibliography covers and how the papers were chosen.")]),
        ("Annotated Entries", [_fixed("Annotated Entries", "annotations")]),
    ]))

_ORDER = ["project_paper", "research_paper", "executive_summary", "systematic_review", "proposal", "comparative_analysis",
          "annotated_bibliography"]


def all_types() -> List[DocumentType]:
    return [TYPES[k] for k in _ORDER]


def get(key: str) -> DocumentType:
    if key not in TYPES:
        raise KeyError(f"unknown document type '{key}' (known: {', '.join(_ORDER)})")
    return TYPES[key]


def detect(text: str) -> Optional[DocumentType]:
    """The document type a message asks for, or None."""
    for key in _ORDER:
        if re.search(TYPES[key].phrases, text, re.I):
            return TYPES[key]
    return None


_TOPIC = re.compile(r"(?i)\b(?:on|about|for|of|regarding|covering)\s+(?:the\s+topic\s+)?['\"]?(.+?)['\"]?\s*[.?!]*$")


def topic_of(text: str, doc: Optional[DocumentType] = None) -> str:
    """'write an executive summary on retrieval augmented generation' -> 'retrieval augmented generation'.
    '' when the message names no topic (the document then covers the library)."""
    t = re.sub(r"[A-Za-z]:[\\/]\S*", " ", text).strip()          # file / folder paths are not a topic
    t = re.sub(r"(?i)\b(based on|from|using|with)\s+(this|that|the|my)\s+(report|document|file|folder)\b.*$", "",
               t).strip()
    if doc is not None:
        m = re.search(doc.phrases, t, re.I)
        if m:
            t = t[m.end():]
    m = _TOPIC.search(t)
    topic = m.group(1).strip() if m else ""
    topic = re.sub(r"(?i)\b(my|the|these|all)\s+(indexed\s+)?(papers|pdfs|library)\b.*$", "", topic).strip(" ,.-")
    return topic[:150]


_SMALL = {"a", "an", "the", "of", "on", "in", "for", "and", "or", "with", "to", "by", "via", "vs", "at", "from"}


def display_title(text: str) -> str:
    """'retrieval augmented generation' -> 'Retrieval Augmented Generation'; a title the user already
    capitalised ('APRA - Agentic ...', 'RAG for QA') is kept as written."""
    t = " ".join(text.split())
    if not t or t != t.lower():
        return t
    from apra.reports.research_report import COMMON_ABBREVIATIONS
    acronyms = {a.lower() for a in COMMON_ABBREVIATIONS} | {"qa", "iot", "dl", "cnn", "rnn", "gan", "nlp", "rl",
                                                             "llms", "dpr", "realm", "slr", "prisma"}

    def word(i: int, w: str) -> str:
        parts = w.split("-")                  # 'open-domain' -> 'Open-Domain'
        out = []
        for j, p in enumerate(parts):
            if p in acronyms:
                out.append({"llms": "LLMs", "iot": "IoT"}.get(p, p.upper()))
            elif (i or j) and p in _SMALL:
                out.append(p)
            else:
                out.append(p[:1].upper() + p[1:])
        return "-".join(out)
    return " ".join(word(i, w) for i, w in enumerate(t.split(" ")))


_MEASURE = re.compile(r"(?i)\d[\d.,]*\s*(%|percent|ms|s\b|sec|seconds|minutes|x\b|points?)|"
                      r"\b(accuracy|precision|recall|f1|bleu|rouge|latency|throughput|exact match|mrr|ndcg|auc|"
                      r"error rate|score)\b[^.]{0,40}\d")


def results_in(brief: str) -> str:
    """The sentences of a project brief that state measurements ('Recall@8 was 0.82 ...'): the only numbers
    a results section may report."""
    from apra.reports.grounded_writer import split_sentences
    return " ".join(s for s in split_sentences(brief or "") if _MEASURE.search(s))


def project_title(brief: str) -> str:
    """'APRA - Agentic Personal Research Assistant is a multi-agent ...' -> 'APRA - Agentic Personal Research
    Assistant'; '' when the brief does not open with a name."""
    first = re.split(r"(?<=[.!?])\s", (brief or "").strip(), 1)[0]
    m = re.match(r"\s*(?:(?:my|our|the) project,?\s*)?(?:is called\s+)?(.{3,90}?)\s+(?:is|are|was|will be)\b", first,
                 re.I)
    name = (m.group(1) if m else "").strip(" ,:-")
    return name if name and len(name.split()) <= 12 and not name.lower().startswith(("it", "this", "we", "i ")) else ""
