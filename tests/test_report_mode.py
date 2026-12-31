"""Report Studio: the step-by-step setup page -> one report intent, run past chat routing; templates by name."""
import json
import urllib.error

import pytest

from apra.chat import report_setup as rs
from apra.schemas.plan import Intent

PAPERS = ["a.pdf", "b.pdf", "c.pdf"]
BRIEF = "A packet sniffer that captures campus traffic, dissects protocols and flags anomalies with a model. " * 2


def form(**kw):
    return {"type": "b", "title": "Packet Sniffing with Anomaly Detection", "brief": BRIEF, "chapters": 6,
            "template": "vtu_mini_project", "diagrams": False, "image_folder": "", "papers": ["a.pdf", "b.pdf"],
            "students": [{"name": "Devamsh K", "usn": "1ep23ic010"}], "guide": {"name": "Dr. Rao", "designation": "Professor"},
            **kw}


def test_form_becomes_a_report_intent():
    i = rs.from_form(form(), PAPERS)
    assert (i.intent, i.topic, i.chapters, i.outline, i.template, i.diagrams) == (
        "project_report", "Packet Sniffing with Anomaly Detection", 6, "full", "vtu_mini_project", False)
    assert i.papers == ["a.pdf", "b.pdf"] and i.excluded_papers == ["c.pdf"] and i.continue_anyway
    assert i.detail_changes["students"] == [{"name": "Devamsh K", "usn": "1AB23CS010"}]
    assert i.detail_changes["guide"]["name"] == "Dr. Rao"
    doc = rs.from_form(form(type="c", papers=None, brief=""), PAPERS)     # IEEE paper: own layout, no names
    assert (doc.intent, doc.doc_type, doc.template, doc.chapters, doc.detail_changes, doc.papers) == (
        "write_document", "research_paper", "", None, {}, [])


@pytest.mark.parametrize("change,problem", [
    ({"title": " "}, "title"), ({"brief": "too short"}, "brief"), ({"papers": []}, "at least one paper"),
    ({"students": [{"name": "X", "usn": ""}]}, "USN"), ({"image_folder": "Z:/no/such/folder"}, "picture folder"),
    ({"chapters": 12}, "4 to 10"), ({"template": "nope"}, "no template"), ({"type": "z"}, "kind of report")])
def test_form_problems_are_explained(change, problem):
    with pytest.raises(ValueError, match=problem):
        rs.from_form(form(**change), PAPERS)


def test_chat_setup_names_the_template_and_carries_into_report_mode():
    text = "generate a vtu mini project template report on packet sniffing"
    i = rs.initial(Intent(intent="project_report", request=text, topic="packet sniffing"), text, PAPERS)
    assert i.template == "vtu_mini_project"
    q = rs.question(i, PAPERS)
    assert "7. Template: VTU mini project" in q and "Report Studio" in q
    assert rs.to_form(i)["template"] == "vtu_mini_project" and rs.to_form(i)["type"] == "b"
    got, problem = rs.apply(i, "template: plain", PAPERS)
    assert problem == "" and got.template == "apra_research"


def test_report_mode_skips_chat_routing_and_plans_with_the_template(tmp_apra):
    from test_orchestration import FakeChat, LIB, _coord, _orch
    from apra.chat.assistant import APRAAssistant
    bot = APRAAssistant(chat=FakeChat(), coordinator=_coord(), orchestrator=_orch(tmp_apra))
    assert bot.ask("write a project report for my project").route == "report_setup"
    plans = []
    start = rs.from_form(form(papers=None), LIB)
    bot.ask('Report Studio: Project report on "Packet Sniffing"', confirm=lambda p: plans.append(p) or False, start=start)
    assert bot.pending_setup is None and len(plans) == 1          # straight to the plan; the chat setup is gone
    write = next(s for s in plans[0].steps if s.subroutine == "draft_report")
    assert write.params["template"] == "vtu_mini_project" and write.params["chapters"] == 6


def test_server_runs_a_report_mode_form_and_refuses_a_bad_one(ui):
    from test_web_ui import call
    base, app, _ = ui
    events = [json.loads(x) for x in call(base + "/api/ask", {"text": "Report Studio", "report": form(papers=None)}).splitlines()]
    assert events[-1]["kind"] == "answer" and app.bot.started.template == "vtu_mini_project"
    events = [json.loads(x) for x in call(base + "/api/ask", {"text": "Report Studio", "report": form(title="")}).splitlines()]
    assert events == [{"kind": "error", "text": "Give the report a title."}]
    opts = json.loads(call(base + "/api/report/options"))
    assert [t["code"] for t in opts["types"]][:2] == ["a", "b"] and opts["pending"] is None
    assert "vtu_mini_project" in [t["name"] for t in opts["templates"]]


def test_template_upload_takes_only_word_files(ui):
    import urllib.request
    base, _, _ = ui
    req = urllib.request.Request(base + "/api/templates/upload", data=b"not word", headers={
        "Content-Type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "X-Filename": "x.txt"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 400


def test_studio_chat_edits_that_report_and_detail_refuses_unknown_ones(ui):
    from test_web_ui import call
    base, app, _ = ui
    events = [json.loads(x) for x in call(base + "/api/ask", {"text": "Undo", "edit": "../RPT-1"}).splitlines()]
    assert events[-1]["text"] == "edited RPT-1" and app.bot.edited == ("RPT-1", "Undo")   # a folder name only
    with pytest.raises(urllib.error.HTTPError) as e:
        call(base + "/api/report/detail?id=..%2Fnope")
    assert e.value.code == 404


@pytest.fixture
def ui(tmp_apra, monkeypatch):
    import test_web_ui
    from types import SimpleNamespace

    class Bot(test_web_ui.FakeBot):
        pending_setup = pending_report_details = None
        coord = SimpleNamespace(library=lambda: PAPERS)
        started = None

        def edit_report(self, rid, text, on_event=None):
            self.edited = (rid, text)
            return SimpleNamespace(answer=f"edited {rid}", route="report_edit")

        def ask(self, text, confirm, on_event, start=None):
            self.started = start
            return super().ask(text, confirm, on_event)
    monkeypatch.setattr(test_web_ui, "FakeBot", Bot)
    yield from test_web_ui.ui.__wrapped__(tmp_apra, monkeypatch)
