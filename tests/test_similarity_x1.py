"""Stage X1: similarity self-check."""
from types import SimpleNamespace

from apra.verification.similarity import check, check_report, markdown

SRC = [{"filename": "a.pdf", "page": 3, "text": "The retrieval phase often struggles with precision and recall, "
        "leading to the selection of misaligned chunks."},
       {"filename": "b.pdf", "page": 1, "text": "Dense retrievers are trained with in-batch negatives."}]


def test_flags_copied_wording_not_own_sentences():
    res = check([("The retrieval phase often struggles with precision and recall [1, p. 3].", "Intro", "generated"),
                 ("Our assistant keeps every answer tied to a cited page of the user's own papers.", "Design",
                  "generated"),
                 ("Too short to judge.", "Intro", "generated")], SRC)
    assert res.sentences == 2 and len(res.matches) == 1
    m = res.matches[0]
    assert (m.source, m.page, m.level) == ("a.pdf", 3, "very close") and m.share == 1.0
    assert m.span == "the retrieval phase often struggles with precision and recall"
    assert "1 of 2 sentences match a source" in markdown(res) and res.index == 37.5


def test_report_sentences_skip_appendices_and_use_cited_papers():
    from apra.schemas.report import ReportBlock, ReportSection
    blk = lambda t: ReportBlock(kind="paragraph", provenance="generated", text=t)   # noqa: E731
    report = SimpleNamespace(title="Retrieval", papers=["a.pdf"], sections=[
        ReportSection(heading="Intro", blocks=[blk("The retrieval phase often struggles with precision and recall.")]),
        ReportSection(heading="Audit", part="appendix",
                      blocks=[blk("The retrieval phase often struggles with precision and recall here.")])])
    store = SimpleNamespace(get_sources_by_filename=lambda fn: [s for s in SRC if s["filename"] == fn])
    res = check_report(report, store, nli=False)
    assert res.sentences == 1 and len(res.matches) == 1 and res.papers == ["a.pdf"]


def test_chat_routes_plagiarism_requests():
    from tests.test_documents_i1 import _coord
    c = _coord()
    for msg in ("check my report for plagiarism", "run a similarity check on the research paper",
                "is anything copied from the source papers"):
        assert c.classify(msg).intent == "similarity_check", msg


class FakeNLI:
    """Entailment 0.95 between sentences that name the same two key words, else 0.1."""
    def _score(self, premise, hypothesis):
        key = {"dense", "retrievers"}
        same = key <= set(premise.lower().split()) and key <= set(hypothesis.lower().split())
        return {"entailment": 0.95 if same else 0.1, "neutral": 0.0, "contradiction": 0.0}


def test_paraphrase_and_online_passes():
    from apra.verification.similarity import online, paraphrases
    mine = [("Dense retrievers learn from other questions in the same batch used as negatives.", "Bg", "generated"),
            ("Our assistant keeps every answer tied to a cited page of the user's own papers.", "Design", "generated")]
    res = check(mine, SRC)
    assert not res.matches                                   # no copied wording
    paraphrases(res, mine, FakeNLI(), lambda text, k: [(SRC[1]["text"], {"filename": "b.pdf", "page": 1})])
    assert [(m.how, m.source) for m in res.matches] == [("paraphrase", "b.pdf")]

    abstract = ("We show that our assistant keeps every answer tied to a cited page of the user's own papers "
                "in all cases.")
    cand = SimpleNamespace(abstract=abstract, title="Some Work", publication_year=2024, doi="10.1/x")
    online(res, mine, scholarly=lambda q, k: SimpleNamespace(candidates=[cand]), web=None, log=lambda *a: None)
    m = res.matches[-1]
    assert (m.where, m.source, m.url) == ("OpenAlex", "Some Work (2024)", "https://doi.org/10.1/x")
    res2 = check(mine, [])
    online(res2, mine, scholarly=None, log=lambda *a: None, pause=0,
           web=lambda q: [{"title": "A blog", "url": "https://x", "snippet": "keeps every answer tied to a cited page "
                           "of the user's own papers"}])
    assert res2.matches and res2.matches[0].where == "web" and res2.matches[0].run >= 8
