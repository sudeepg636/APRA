"""Prompt screening for new reports, and leaving out papers the user names."""
from types import SimpleNamespace

from apra.agents.coordinator import Coordinator
from apra.chat.report_setup import apply, skipped_papers
from apra.schemas.plan import Intent


def test_new_report_with_later_edit_words_is_a_new_report(monkeypatch):
    c = Coordinator(llm=None, library=lambda: [])
    monkeypatch.setattr(Coordinator, "projects", lambda self: [])
    i = c.classify("generate a vtu mini project template report on the topic PACKET SNIFFING WITH ANOMALY "
                   "DETECTION and i need to change the students name in the report")
    assert i.intent == "project_report" and i.topic == "PACKET SNIFFING WITH ANOMALY DETECTION"
    assert c.classify("change the guide name in the report").intent == "report_edit"


def test_skipping_papers():
    lib = ["realm.pdf", "rag.pdf", "1000.pdf"]
    assert skipped_papers("ok but dont use this paper realm.pdf", lib) == ["realm.pdf"]
    assert skipped_papers("use rag.pdf and skip 1000.pdf", lib) == ["1000.pdf"]
    intent = Intent(intent="literature_survey", request="r", topic="t")
    got, problem = apply(intent, "6 chapters, skip realm.pdf, use rag.pdf", lib)
    assert problem == "" and got.excluded_papers == ["realm.pdf"] and got.papers == ["rag.pdf"]
