"""Stage I1 part 1: advanced research analysis on verified facts."""
from apra.analysis import analyse, render_markdown


def F(fact, page=1, sid="S00001", status="evaluated", scope="this_paper", quote=None):
    return {"fact": fact, "page": page, "ids": [sid], "quote": quote or fact, "evidence_status": status,
            "scope": scope}


DOSSIERS = {
    "dense_retrieval.pdf": {
        "objective": [F("Dense passage retrieval for open-domain question answering", 1, "S1")],
        "methodology": [F("A dual encoder retriever trained with in-batch negatives for question answering", 2, "S2")],
        "algorithms": [F("BERT dual encoder retriever", 2, "S3")],
        "dataset": [F("Experiments use Natural Questions and TriviaQA datasets", 4, "S4")],
        "results": [F("The retriever reaches 78.4 top-20 accuracy on Natural Questions", 5, "S5")],
        "limitations": [F("The retriever needs large labelled training pairs for every new domain", 7, "S6")],
        "future_work": [F("Future work will study retrieval augmented generation with joint retriever training",
                          8, "S7")],
    },
    "realm.pdf": {
        "objective": [F("Retrieval augmented language model pre-training for open-domain question answering", 1, "R1")],
        "methodology": [F("The knowledge retriever is trained jointly with the language model during "
                          "pre-training for question answering", 2, "R2")],
        "algorithms": [F("BERT retriever with maximum inner product search", 3, "R3")],
        "dataset": [F("Evaluated on Natural Questions and WebQuestions", 5, "R4")],
        "results": [F("REALM achieves 40.4 exact match on Natural Questions", 6, "R5"),
                    F("Joint retriever training improves accuracy for question answering", 6, "R6")],
        "future_work": [F("Future work could extend joint retriever training to retrieval augmented generation "
                          "for other tasks", 9, "R7")],
        "limitations": [F("Related systems are slow", 2, "R8", scope="related_work")],
    },
    "survey.pdf": {
        "objective": [F("A survey of tabular anomaly detection pipelines", 1, "T1", status="proposed")],
        "methodology": [F("A proposed pipeline for tabular anomaly detection with isolation forest", 2, "T2",
                          status="proposed")],
        "results": [],
    },
}
YEARS = {"dense_retrieval.pdf": "2020", "realm.pdf": "2020", "survey.pdf": "2023"}


class FakeNLI:
    def classify_pair(self, a, sa, b, sb):
        from apra.verification.nli import ComparisonVerdict
        if "improves" in a + b and "needs large" in a + b:
            return ComparisonVerdict.CONTRADICTED, {"nli_contra_max": 0.93}
        return ComparisonVerdict.NEI, {}


def test_themes_compare_gaps_and_experiments():
    a = analyse(DOSSIERS, YEARS)
    assert a.papers[-1] == "survey.pdf"                              # ordered by year
    labels = " ".join(t.label for t in a.themes)
    assert "retriever" in labels or "question" in labels
    top = a.themes[0]
    assert {"dense_retrieval.pdf", "realm.pdf"} <= set(top.papers)
    assert all(c.source_id and c.page for c in top.examples)         # every example is cited
    # comparison: same dataset, different metrics -> nothing comparable; nothing is ranked
    assert a.profiles["realm.pdf"].datasets[:2] == ["Natural Questions", "WebQuestions"]
    assert not a.comparable
    # gaps: shared future work across two papers is a strong reported gap; related_work facts are not used
    shared = [g for g in a.reported_gaps if g.reason == "shared_future_work"]
    assert shared and set(shared[0].papers) == {"dense_retrieval.pdf", "realm.pdf"}
    assert not any("slow" in g.text for g in a.gaps)
    reasons = {g.reason for g in a.inferred_gaps}
    assert "not_evaluated" in reasons                                 # survey.pdf only proposes
    assert a.experiments and all(e.procedure and e.metrics for e in a.experiments)
    md = render_markdown(a)
    for head in ("## 2. Themes and trends", "## 3. Comparison", "## 4. Possible contradictions",
                 "### 5.1 Reported by the papers", "### 5.2 Inferred by APRA", "## 6. Suggested experiments"):
        assert head in md
    assert "APRA inference" in md and "APRA suggestion" in md
    assert "(realm, p. 9) `R7`" in md


def test_comparable_only_with_same_metric_and_dataset():
    d = {"a.pdf": {"dataset": [F("We use the NSL-KDD dataset", 3, "A1")],
                   "results": [F("The model reaches 97.1 accuracy on NSL-KDD", 4, "A2")]},
         "b.pdf": {"dataset": [F("Experiments on NSL-KDD and CIC-IDS2017", 2, "B1")],
                   "results": [F("Accuracy of 95.0 on NSL-KDD", 5, "B2"),
                               F("Accuracy of 99.2 on CIC-IDS2017", 5, "B3")]},
         "c.pdf": {"dataset": [F("Data from UNSW-NB15", 2, "C1")],
                   "results": [F("An accuracy of 93.3 was obtained", 6, "C2")]}}
    for k, x in enumerate(d.values()):          # one topic: intrusion detection
        x["objective"] = [F("Intrusion detection classifiers for network traffic anomalies", 1, f"O{k}")]
    a = analyse(d)
    assert [(m, ds, sorted(r.paper for r in rows)) for m, ds, rows in a.comparable] == \
        [("accuracy", "NSL-KDD", ["a.pdf", "b.pdf"])]
    nc = a.not_comparable[0]
    assert nc[0].startswith("accuracy (papers on") and {r.paper for r in nc[1]} == {"b.pdf", "c.pdf"}
    assert analyse({"q.pdf": {"dataset": [F("Natural Questions dataset", 2, "Q1")]},
                    "r.pdf": {"dataset": [F("Evaluated on TriviaQA", 2, "R1")],
                              "results": [F("RAG gets 44.5 exact match on NQ", 3, "R2")]}}
                   ).profiles["r.pdf"].results[0].datasets == ["Natural Questions"]     # NQ = Natural Questions
    assert any(g.reason == "single_dataset" and g.papers == ["a.pdf"] for g in a.inferred_gaps)
    exp = next(e for e in a.experiments if e.gap.reason == "single_dataset")
    assert exp.datasets[0] == "NSL-KDD" and "CIC-IDS2017" in exp.datasets


def test_contradictions_with_nli_and_conditions_note():
    d = {"x.pdf": {"results": [F("Joint retriever training improves accuracy on open domain questions", 3, "X1")],
                   "dataset": [F("Natural Questions benchmark", 2, "X0")]},
         "y.pdf": {"limitations": [F("Joint retriever training needs large compute and gives no accuracy gain on "
                                     "open domain questions", 6, "Y1")],
                   "dataset": [F("TriviaQA benchmark", 2, "Y0")]}}
    plain = analyse(d)                                                # no NLI: opposite wording
    assert plain.contradictions and plain.contradictions[0].method == "wording"
    assert "NLI model was not used" in " ".join(plain.notes)
    c = plain.contradictions[0]
    assert "different conditions" in c.note and "TriviaQA" in c.note


def test_one_paper_and_no_facts_do_not_crash():
    a = analyse({"only.pdf": {"methodology": [F("A proposed method", status="proposed")]}})
    assert not a.contradictions and "Only one paper" in a.notes[0]
    md = render_markdown(analyse({"e.pdf": {}, "f.pdf": {}}))
    assert "No theme is shared" in md and "None found" in md


def _coord():
    from apra.agents.coordinator import Coordinator

    class Router:                      # the model would say chat: the rules must decide
        def chat_json(self, system, user, schema, validate=None, retries=2):
            return {"intent": "chat", "request": user.rsplit("User message: ", 1)[-1]}
    return Coordinator(llm=Router(), library=lambda: ["a.pdf", "b.pdf"], covers=lambda t: False,
                       log=lambda *x: None, relevance=lambda t, ps: {})


def test_routing_plan_and_help():
    c = _coord()
    for msg in ("analyse my papers", "do a deep analysis of the library", "find contradictions between the papers",
                "plan experiments for the gaps", "what are the trends in my papers", "suggest some experiments"):
        assert c.classify(msg).intent == "analyse_papers", msg
    assert c.classify("what are the research gaps").intent == "research_gaps"     # the quick cited answer
    assert c.classify("compare the papers").intent == "compare_papers"
    plan = c.plan(c.classify("analyse my papers"))            # in the chat: a cited overview
    assert [s.subroutine for s in plan.steps] == ["search", "compose_answer", "verify_answer"]
    plan = c.plan(c.classify("analyse my papers and save it as a report"))   # asked for a file: the document
    assert [s.subroutine for s in plan.steps] == ["check_library", "analyse"]
    from apra.chat.manual import topic_of, topic_text
    assert "contradictions" in topic_text(topic_of("how do i find contradictions"))


def test_analyse_task_writes_files(tmp_path, monkeypatch):
    import apra.analysis as an
    from apra import config
    from apra.graph import tasks
    monkeypatch.setattr(config, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(an, "analyse_library", lambda papers, log=None, nli=None: (analyse(DOSSIERS, YEARS), None))

    class Svc:
        log = staticmethod(lambda *a: None)
        nli = None
    ctx = tasks.TaskContext(request={}, params={}, inputs={"s1": {"scope": list(DOSSIERS)}}, run_dir=tmp_path,
                            services=Svc())
    out = tasks.t_analyse(ctx)
    assert out.checks[0].status.value == "passed"
    assert (tmp_path / "analysis.json").exists() and out.data["path"].endswith(".md")
    assert "Themes (APRA inference)" in out.data["preview"] and out.data["counts"]["papers"] == 3
