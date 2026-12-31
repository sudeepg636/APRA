"""Stage G: topic -> queries -> providers -> merged, ranked shortlist -> approval. Offline (no network)."""
import pytest

from apra import config
from apra.schemas.common import FullTextState
from apra.schemas.documents import CandidatePaper, ProviderSearchResult


@pytest.fixture
def lib(tmp_apra, monkeypatch):
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_apra / "library")
    monkeypatch.setattr(config, "PAPERS_DIR", tmp_apra / "library" / "papers")
    (tmp_apra / "library" / "papers").mkdir(parents=True)
    return tmp_apra / "library"


def cand(provider, title, query="q", **kw):
    pid = kw.pop("provider_id", title[:20])
    state = FullTextState.OPEN_ACCESS_LINK if kw.get("pdf_url") else FullTextState.METADATA_ONLY
    return CandidatePaper(provider=provider, provider_id=pid, title=title, query=query, full_text_state=state, **kw)


RAG = "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks"


# ------------------------------------------------------------------ queries
def test_query_plan_spells_out_acronyms_and_uses_model_synonyms():
    from apra.tools.discovery.query_planner import plan_queries

    class LLM:
        def chat_json(self, system, user, schema, retries=2):
            return {"queries": ["knowledge grounded text generation", "\"bad\" 2021 query with year 2021"]}
    s = plan_queries("RAG for question answering", llm=LLM())
    assert s.queries[0] == "RAG for question answering"
    assert "retrieval augmented generation for question answering" in s.queries
    assert "knowledge grounded text generation" in s.queries and not any("2021" in q for q in s.queries)
    assert s.key_terms == ["rag|retrieval augmented generation", "question", "answering"]
    assert plan_queries("retrieval augmented generation for question answering").queries[1:] == [
        "retrieval augmented generation", "retrieval augmented generation question answering"]
    long = plan_queries("AI-Based Semi Autonomous Red Teaming Framework with Human-in-the-Loop Feedback")
    assert long.queries[1:] == ["AI Autonomous Red Teaming", "Autonomous Red Teaming Human-in-the-Loop Feedback"]
    assert long.key_terms == ["ai|artificial intelligence", "autonomous", "red", "teaming", "human-in-the-loop",
                              "feedback"]                             # no 'framework', 'based', 'semi'
    assert plan_queries("hallucination in retrieval augmented generation").queries == [
        "hallucination in retrieval augmented generation", "hallucination retrieval augmented generation"]
    assert plan_queries("intrusion detection using ids logs").phrase == "intrusion detection using ids logs"


# ------------------------------------------------------------------ provider parsing
def test_openalex_record_abstract_and_oa_location():
    from apra.tools.discovery.providers import openalex_work
    w = {"id": "https://openalex.org/W1", "display_name": "Active RAG", "publication_year": 2023,
         "doi": "https://doi.org/10.18653/v1/2023.emnlp-main.495", "abstract_inverted_index": {"We": [0], "study": [1]},
         "open_access": {"is_oa": True}, "best_oa_location": {"pdf_url": "https://aclanthology.org/x.pdf",
                                                              "license": "cc-by"},
         "primary_location": {"source": {"display_name": "EMNLP"}}, "cited_by_count": 300,
         "authorships": [{"author": {"display_name": "2026"}}, {"author": {"display_name": "Zhengbao Jiang"}}]}
    c = openalex_work(w, "rag")
    assert c.authors == ["Zhengbao Jiang"]                          # '2026' is not a person
    assert c.abstract == "We study" and c.pdf_url.endswith("x.pdf") and c.license == "cc-by"
    assert c.doi == "10.18653/v1/2023.emnlp-main.495" and c.venue == "EMNLP" and c.provider_id == "W1"
    w["open_access"] = {"is_oa": False}
    assert openalex_work(w, "rag").pdf_url is None                 # closed: never a download location


def test_arxiv_atom_parsing():
    from apra.tools.discovery.providers import arxiv_query, parse_arxiv
    xml = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom"><entry>
      <id>http://arxiv.org/abs/2005.11401v4</id><title>Retrieval-Augmented Generation for
      Knowledge-Intensive NLP Tasks</title><summary>Large pre-trained models...</summary>
      <published>2020-05-22T17:26:28Z</published><author><name>Patrick Lewis</name></author>
      <link title="pdf" href="https://arxiv.org/pdf/2005.11401v4" rel="related"/></entry></feed>"""
    [c] = parse_arxiv(xml, "rag")
    assert c.provider_id == "2005.11401" and c.title == RAG and c.publication_year == 2020
    assert c.pdf_url == "https://arxiv.org/pdf/2005.11401" and c.authors == ["Patrick Lewis"]
    assert arxiv_query("retrieval augmented generation") == 'all:"retrieval augmented generation"'
    assert arxiv_query("retrieval augmented generation for question answering") == (
        "all:retrieval AND all:augmented AND all:generation AND all:question AND all:answering")


def test_failed_provider_is_recorded_not_raised():
    from apra.tools.discovery.http import RateLimited
    from apra.tools.discovery.providers import _result

    def limited():
        raise RateLimited("HTTP 429")
    r = _result("semantic_scholar", "q", limited)
    assert r.status == "rate_limited" and r.result_count == 0
    assert _result("openalex", "q", lambda: 1 / 0).status == "error"


# ------------------------------------------------------------------ merging and ranking
def test_merge_keeps_provenance_of_preprint_and_published_version():
    from apra.tools.discovery.screening import merge
    works = merge([
        cand("arxiv", RAG, provider_id="2005.11401", publication_year=2020, pdf_url="https://arxiv.org/pdf/2005.11401",
             is_open_access=True, abstract="short"),
        cand("openalex", RAG, provider_id="W3", publication_year=2020, doi="10.5555/neurips.2020.rag",
             citation_count=5000, landing_url="https://arxiv.org/abs/2005.11401", abstract="a longer abstract"),
        cand("semantic_scholar", RAG.upper(), provider_id="S9"),
        cand("openalex", "Dense Passage Retrieval for Open-Domain Question Answering", provider_id="W4"),
    ])
    assert len(works) == 2
    rag = works[0]
    assert rag.providers == ["openalex", "semantic_scholar", "arxiv"] or set(rag.providers) == {
        "openalex", "semantic_scholar", "arxiv"}
    assert rag.provider_ids == {"arxiv": "2005.11401", "openalex": "W3", "semantic_scholar": "S9"}
    assert rag.doi == "10.5555/neurips.2020.rag" and rag.arxiv_id == "2005.11401" and rag.key.startswith("doi:")
    assert rag.citation_count == 5000 and rag.abstract == "a longer abstract" and rag.title == RAG
    assert [loc.provider for loc in rag.pdf_locations] == ["arxiv"]


def test_rank_explains_and_screens():
    from apra.tools.discovery.screening import Criteria, merge, rank
    works = merge([
        cand("openalex", "Retrieval augmented generation survey", abstract="retrieval augmented generation for LLMs",
             publication_year=2024, citation_count=900, pdf_url="https://x.org/a.pdf", is_open_access=True),
        cand("openalex", "Cooking pasta at home", abstract="boil water", publication_year=2024),
        cand("openalex", "Retrieval augmented generation in 2015", abstract="retrieval augmented generation",
             publication_year=2015),
        cand("openalex", "Retrieval augmented generation for law", abstract="retrieval augmented generation legal",
             publication_year=2023),
    ])
    ranked = rank(works, ["retrieval", "augmented", "generation"], "retrieval augmented generation",
                  Criteria(from_year=2020, exclude_terms=["law"]), now_year=2026)
    by = {w.title: w for w in ranked}
    top = ranked[0]
    assert top.title == "Retrieval augmented generation survey" and top.decision.include
    assert "title has 3/3 key words" in top.decision.reasons and "cited 900 times" in top.decision.reasons
    assert "few of the topic's key words" in by["Cooking pasta at home"].decision.reasons[0]
    assert "before 2020" in by["Retrieval augmented generation in 2015"].decision.reasons[0]
    assert "excluded term: law" in by["Retrieval augmented generation for law"].decision.reasons[0]
    assert set(top.score_parts) == {"title", "abstract", "recency", "citations"}    # no embedder given


def test_meaning_similarity_used_when_embedder_given():
    from apra.tools.discovery.screening import Criteria, merge, rank
    works = merge([cand("openalex", "Knowledge-grounded text generation", abstract="external memory for LMs")])
    w = rank(works, ["retrieval", "augmented"], "retrieval augmented generation", Criteria(),
             embed=lambda t: [1.0, 0.0], now_year=2026)[0]
    assert w.score_parts["meaning"] == 1.0 and w.decision.include        # no shared word, but same meaning


# ------------------------------------------------------------------ the whole discovery run
def fake_search(hits):
    def make(provider):
        def search(query, limit, from_year, oa_only):
            cs = [c.model_copy(update={"query": query}) for c in hits.get(provider, [])]
            return ProviderSearchResult(provider=provider, query=query, status="ok" if cs else "empty",
                                        result_count=len(cs), candidates=cs)
        return search
    search = {p: make(p) for p in ("openalex", "arxiv")}
    search["semantic_scholar"] = lambda q, *a: ProviderSearchResult(provider="semantic_scholar", query=q,
                                                                    status="rate_limited", error="HTTP 429")
    return search


def test_discover_marks_papers_already_in_the_library(lib):
    from apra.agents.discovery import discover
    (config.PAPERS_DIR / "2005.11401.pdf").write_bytes(b"%PDF-1.4 held")
    hits = {"arxiv": [cand("arxiv", RAG, provider_id="2005.11401", abstract="retrieval augmented generation",
                           pdf_url="https://arxiv.org/pdf/2005.11401", is_open_access=True, publication_year=2020)],
            "openalex": [cand("openalex", "Active retrieval augmented generation", provider_id="W1",
                              abstract="retrieval augmented generation actively", publication_year=2023,
                              pdf_url="https://aclanthology.org/a.pdf", is_open_access=True)]}
    run = discover("retrieval augmented generation", search=fake_search(hits), embed=None, log=lambda *a: None)
    assert len(run.shortlist) == 2
    held = {w.title: w.in_library for w in run.shortlisted()}
    assert held[RAG] == "2005.11401.pdf" and held["Active retrieval augmented generation"] is None
    assert {r["status"] for r in run.provider_results} == {"ok", "rate_limited"}
    assert (lib / "discovery" / f"{run.run_id}.json").exists()               # reproducible: queries + statuses


# ------------------------------------------------------------------ chat
@pytest.mark.parametrize("text,topic,crit", [
    ("find papers on retrieval augmented generation since 2021", "retrieval augmented generation",
     {"from_year": 2021}),
    ("bro search for recent research papers about packet sniffing, open access only", "packet sniffing",
     {"open_access_only": True}),
    ("find 5 papers on dense retrieval from the last 3 years excluding medical", "dense retrieval",
     {"shortlist_size": 5, "from_year": 2024, "exclude_terms": ["medical"]}),
    ("download papers about graph neural networks after 2019", "graph neural networks", {"from_year": 2020}),
])
def test_parse_request(text, topic, crit):
    from apra.chat.discovery_chat import parse_request
    t, c = parse_request(text, now_year=2026)
    assert t == topic
    assert c.model_dump(exclude_defaults=True) == crit


@pytest.mark.parametrize("text,picks", [
    ("download 1,3", [1, 3]), ("1 and 2", [1, 2]), ("2-4", [2, 3, 4]), ("download all", [1, 2, 3, 4, 5]),
    ("yes", [1, 2, 3, 4, 5]), ("cancel", []), ("no", []), ("get 9", []),
    ("what is RAG?", None), ("tell me more about paper 2", None),
])
def test_parse_approval(text, picks):
    from apra.chat.discovery_chat import parse_approval
    assert parse_approval(text, 5) == picks


@pytest.mark.parametrize("text,intent", [
    ("find papers on retrieval augmented generation", "discover"),
    ("can you search for recent papers about federated learning", "discover"),
    ("download 3 open access papers on packet sniffing", "discover"),
    ("which papers do I have", "list_papers"),
    ("find the paper in my library about REALM", None),
    ("search the web for latest news", "web_search"),
    ("ingest the new pdfs", "ingest"),
])
def test_discovery_routing(text, intent):
    from test_report_requests import _coord
    got = _coord(lambda t, ps: {}).classify(text).intent
    if intent is None:
        assert got != "discover"
    else:
        assert got == intent


def test_chat_flow_needs_approval_before_download(lib):
    from test_memory_files_modes import _assistant
    from apra.agents.discovery import discover

    a = _assistant("chat")
    hits = {"openalex": [cand("openalex", "Retrieval augmented generation survey", provider_id="W1",
                              abstract="retrieval augmented generation", publication_year=2024,
                              pdf_url="https://x.org/a.pdf", is_open_access=True)]}
    out = a.discover_papers("find papers on retrieval augmented generation",
                            discover=lambda t, c, llm=None, log=None: discover(t, c, search=fake_search(hits),
                                                                               embed=None, log=lambda *x: None))
    assert "1. Retrieval augmented generation survey" in out and "Nothing is downloaded until you choose" in out
    assert "Not available right now: semantic_scholar" in out
    assert a.pending_discovery is not None and not list(config.PAPERS_DIR.glob("*.pdf"))
    asked = []
    a.acquire_papers = lambda run, picks, on_event=None: asked.append(picks) or "DONE"
    assert a.ask("download 1").answer == "DONE" and asked == [[1]] and a.pending_discovery is None   # all of 1


def test_shortlist_stays_open_for_a_second_download(lib):
    from types import SimpleNamespace
    from test_memory_files_modes import _assistant
    a = _assistant("chat")
    run = SimpleNamespace(shortlist=[1, 2, 3, 4, 5])
    a.pending_discovery = run
    asked = []
    a.acquire_papers = lambda run, picks, on_event=None: asked.append(picks) or "DONE"
    assert a.ask("download 1").answer.startswith("DONE\n\nThe list is still open")
    assert a.ask("download 4").answer.startswith("DONE") and asked == [[1], [4]]
    a.ask("cancel")
    assert a.pending_discovery is None


# ------------------------------------------------------------------ search -> folder -> names -> report
USER_MSG = ('i need you to conduct a detailed research on the topic "AI-Based Semi Autonomous Red Teaming Framework '
            'with Human-in-the-Loop Feedback" search for intended research papers, download them in a new folder '
            'and before generating the report ask me because i need to change the names of students and guide in '
            'the report')


def test_users_research_request_is_a_search_with_followups():
    from test_report_requests import _coord
    from apra.chat.discovery_chat import parse_followup, parse_request
    assert _coord(lambda t, ps: {}).classify(USER_MSG).intent == "discover"      # was: report_edit
    assert parse_request(USER_MSG)[0] == "AI-Based Semi Autonomous Red Teaming Framework with Human-in-the-Loop " \
                                         "Feedback"
    assert parse_followup(USER_MSG) == {"folder": "new", "report": True, "confirm": True}
    assert parse_request("conduct a detailed research on federated learning for healthcare, download the papers "
                         "and then write a vtu report")[0] == "federated learning for healthcare"
    assert _coord(lambda t, ps: {}).classify("find papers on RAG and then write a vtu report").intent == "discover"
    assert _coord(lambda t, ps: {}).classify(r"get the papers from C:\SG\apra_research_papers").intent != "discover"


def test_names_reply_parsed_into_profile_format():
    from apra.chat.report_details import parse, reply_kind
    prof = {"department": "CSE", "guide": {"name": "Mrs. Old", "designation": "Assistant Professor",
                                          "department": "CSE"}}
    t = ("students are Ravi K 1AB23CS010, Anu S 1AB23CS011 and Vikram J (1AB23CS025); guide is Dr. Meena R, "
         "Associate Professor")
    assert reply_kind(t) == "changes"
    assert parse(t, prof) == {
        "students": [{"name": "Ravi K", "usn": "1AB23CS010"}, {"name": "Anu S", "usn": "1AB23CS011"},
                     {"name": "Vikram J", "usn": "1AB23CS025"}],
        "guide": {"name": "Dr. Meena R", "designation": "Associate Professor", "department": "CSE"}}
    assert reply_kind("go ahead") == "go" and reply_kind("no report") == "stop" and reply_kind("what is RAG") == \
        "other"


def test_full_chain_folder_then_names_then_report(lib, monkeypatch):
    from test_memory_files_modes import _assistant
    from apra.agents import report_generation
    from apra.agents.discovery import discover
    from apra.tools.acquisition.pdf_downloader import DownloadResult

    monkeypatch.setattr(report_generation, "load_profile", lambda: {
        "department": "CSE", "students": [{"name": "Asha Rao", "usn": "1AB23CS006"}],
        "guide": {"name": "Mrs. Priya Sharma", "designation": "Assistant Professor", "department": "CSE"}})
    a = _assistant("chat")
    hits = {"openalex": [cand("openalex", "Human-in-the-loop red teaming of language models", provider_id="W1",
                              abstract="semi autonomous red teaming framework with human feedback for AI",
                              publication_year=2025, pdf_url="https://x.org/a.pdf", is_open_access=True)]}
    out = a.discover_papers(USER_MSG, discover=lambda t, c, llm=None, log=None: discover(
        t, c, search=fake_search(hits), embed=None, log=lambda *x: None))
    assert "put this topic's papers in their own folder" in out and "wait for your OK" in out
    (config.PAPERS_DIR / "redteam.pdf").write_bytes(b"%PDF-1.4 x")
    fake = lambda run, picks, log=None: [DownloadResult(key="k", title="T", status="downloaded",   # noqa: E731
                                                         filename="redteam.pdf", bytes=2048,
                                                         source_url="https://x.org/a.pdf")]
    out = a.acquire_papers(a.pending_discovery, [1], acquire=fake, indexer=lambda: "Ready: redteam.pdf\n Pages: 1 "
                                                                                    "Indexed pieces: 3")
    folder = lib / "collections" / "AI_Based_Semi_Autonomous_Red_Teaming_Framework_with_Human_in_the_Loop_Feedback"
    assert (folder / "redteam.pdf").exists() and str(folder) in out
    assert "Asha Rao (1AB23CS006)" in out and "Mrs. Priya Sharma, Assistant Professor" in out
    assert a.pending_report_details.startswith("AI-Based Semi Autonomous")
    t = a.ask("students are Ravi K 1AB23CS010, Anu S 1AB23CS011; guide is Dr. Meena R, Associate Professor")
    # no project description saved for this new topic: the report path asks for one and keeps the names
    assert t.route == "clarification" and "brief" in t.answer
    pend = a.pending
    assert pend.intent == "project_report" and pend.topic.startswith("AI-Based Semi Autonomous")
    assert pend.detail_changes["guide"]["name"] == "Dr. Meena R"
    assert [s["usn"] for s in pend.detail_changes["students"]] == ["1AB23CS010", "1AB23CS011"]


def test_no_report_reply_stops(lib):
    from test_memory_files_modes import _assistant
    a = _assistant("chat")
    a.pending_report_details = "Some topic"
    assert a.ask("no report").route == "report_details" and a.pending_report_details is None


def test_coverage_whole_short_words_and_acronym_forms():
    from apra.tools.discovery.screening import _coverage
    terms = ["ai|artificial intelligence", "red", "teaming", "human-in-the-loop"]
    assert _coverage(terms, "Artificial intelligence red teaming with human in the loop review") == 1.0
    assert _coverage(["red"], "methods to reduce errors") == 0.0          # 'red' is not 'reduce'
    assert _coverage(["ai|artificial intelligence"], "AI agents") == 1.0
