"""Report edits from chat: rules -> operations -> ReportEditor (no tool choice by the chat model)."""
import pytest

from apra.chat.report_edits import handle_report_edit, report_ref, rule_operations


@pytest.mark.parametrize("text,ops", [
    ("change the guide to Mrs. Priya Sharma and make the east point logo in the starting pages fill properly in "
     "the border", [("set_detail", "guide", "Mrs. Priya Sharma"), ("logo",)]),
    ("change the guide to Mrs. Priya Sharma", [("set_detail", "guide", "Mrs. Priya Sharma")]),
    (r"change the guide to Mrs. Priya Sharma in the report C:\SG\APRA\outputs\reports\RPT-20261207-695af7a4",
     [("set_detail", "guide", "Mrs. Priya Sharma")]),
    ("set the coordinator to Mrs. Lakshmi Hegde Asst prof and change the hod to Dr. X",
     [("set_detail", "coordinator", "Mrs. Lakshmi Hegde, Assistant Professor"), ("set_detail", "hod", "Dr. X")]),
    ("undo", [("undo",)]),
    ("save these details for future reports", [("save_profile",)]),
])
def test_rule_operations(text, ops):
    got, rest = rule_operations(text)
    assert [tuple(v for k, v in o.items()) for o in got] == ops
    assert len(rest.split()) < 3, rest


def test_report_ref():
    assert report_ref(r"... in the report C:\SG\APRA\outputs\reports\RPT-20261207-695af7a4") == "RPT-20261207-695af7a4"
    assert report_ref("change the guide") == "latest"


class FakeEditor:
    def __init__(self):
        self.calls = []
        self.dir = type("D", (), {"name": "RPT-1"})()
        self.data = {"meta": {"guide": {"name": "Dr. Komala CR", "designation": "Professor"}}}

    def set_detail(self, field, value):
        self.calls.append(("set_detail", field, value))
        self.data["meta"][field] = {"name": value.split(",")[0], "designation": "Professor"}
        return f"Changed {field} to '{value}'. Saved: x.docx"

    def save_and_render(self, what):
        self.calls.append(("render",))
        return what

    def add_diagram(self, section, description, diagram_type="flowchart", caption=""):
        self.calls.append(("add_diagram", section, diagram_type))
        return f"Added a {diagram_type} to {section}"

    def outline(self):
        return "Sections: Introduction, System Design"


class FormLLM:
    def chat_json(self, system, user, schema, validate=None, retries=2):
        assert "add a flowchart of the login process" in user
        return {"operations": [{"op": "add_diagram", "section": "System Design", "description": "login process",
                                "diagram_type": "flowchart"}]}


def test_handle_edit_runs_every_operation():
    ed = FakeEditor()
    out = handle_report_edit("change the guide to Mrs. Priya Sharma and make the east point logo fill the border "
                             "and add a flowchart of the login process to System Design", llm=FormLLM(), editor=ed)
    assert [c[0] for c in ed.calls] == ["set_detail", "render", "add_diagram"]
    assert "Designation kept as 'Professor'" in out and "logo" in out and "Added a flowchart" in out


@pytest.mark.parametrize("text", ["what are your capabilities and tools you have", "who are you", "what can you do",
                                  "help", "what tools do you have", "how do I use apra"])
def test_questions_about_apra_are_help(text):
    from test_report_requests import _coord
    assert _coord(lambda t, ps: {}).classify(text).intent == "help"


@pytest.mark.parametrize("text", ["what tools are used to detect sniffing", "what is the capital of france"])
def test_not_help(text):
    from test_report_requests import _coord
    assert _coord(lambda t, ps: {}).classify(text).intent != "help"


def test_chat_overridden_only_when_close_to_a_passage():
    from apra.agents.coordinator import Coordinator

    class Router:
        def chat_json(self, system, user, schema, validate=None, retries=2):
            return {"intent": "chat", "request": user.rsplit("User message: ", 1)[-1]}
    # measured distances: paper questions <= 0.473, chat >= 0.544
    dist = {"tell me a joke about computers": 0.753, "how does a sniffer detect promiscuous mode": 0.246}
    c = Coordinator(llm=Router(), library=lambda: ["Packetsniffing.pdf"], log=lambda *a: None,
                    covers=lambda t: dist[t] < 0.50)
    assert c.classify("tell me a joke about computers").intent == "chat"
    assert c.classify("how does a sniffer detect promiscuous mode").intent == "paper_question"


def test_capabilities_text_is_factual():
    from apra.chat.assistant import APRAAssistant
    from test_report_requests import _coord
    asst = APRAAssistant.__new__(APRAAssistant)
    asst.coord = _coord(lambda t, ps: {})
    text = asst.capabilities()                     # overview: live state + topics
    assert "Packetsniffing.pdf" in text and "help edits" in text and "help papers" in text
    assert "change the guide" in asst.capabilities("help edits")
    assert "ingest the papers in" in asst.capabilities("how do i add papers")


def test_assistant_routes_report_edit_without_chat_model(monkeypatch):
    import apra.chat.report_edits as re_mod
    from apra.chat.assistant import APRAAssistant
    from test_report_requests import _coord
    seen = {}
    monkeypatch.setattr(re_mod, "handle_report_edit", lambda text, llm=None, log=None: seen.setdefault("t", text)
                        and "edited")

    class Chat:
        def record(self, *a):
            pass

        def history(self, n):
            return []

        def ask(self, text):
            raise AssertionError("the chat model must not handle report edits")
    asst = APRAAssistant.__new__(APRAAssistant)
    asst.coord, asst.chat, asst.pending, asst.log = _coord(lambda t, ps: {}), Chat(), None, lambda *a: None
    t = asst.ask("change the guide to Mrs. Priya Sharma")
    assert t.route == "report_edit" and t.answer == "edited"


# ------------------------------------------------------------------ names as the user actually wrote them (2026-12-07)
REPLY = ("students are : Arjun M (1AB23CS060); Popuri Jithendra (1AB23CS045); Uday M (1AB23CS061); "
         "Umesh Kumawat (1AB23CS062) and Guide is Dr. Komala C R professor")
AGAIN = ("add all the students(4 of them):  Arjun M (1AB23CS060); Popuri Jithendra (1AB23CS045); Uday M "
         "(1AB23CS061); Umesh Kumawat (1AB23CS062) and Guide is Dr. Komala C R")


def test_all_students_kept_when_separated_by_semicolons():
    from apra.chat.report_details import parse
    out = parse(REPLY, {"department": "CSE"})
    assert [s["usn"] for s in out["students"]] == ["1AB23CS060", "1AB23CS045", "1AB23CS061", "1AB23CS062"]
    assert out["students"][1]["name"] == "Popuri Jithendra"
    assert out["guide"]["name"] == "Dr. Komala C R" and out["guide"]["designation"] == "Professor"


def test_add_students_after_the_report_is_an_edit():
    from test_report_requests import _coord
    from apra.chat.report_edits import rule_operations
    assert _coord(lambda t, ps: {}).classify(AGAIN).intent == "report_edit"
    ops, rest = rule_operations(AGAIN)
    assert rest == ""
    assert ops[0] == {"op": "set_detail", "field": "students", "value": "Arjun M 1AB23CS060; Popuri Jithendra "
                      "1AB23CS045; Uday M 1AB23CS061; Umesh Kumawat 1AB23CS062"}
    assert ops[1] == {"op": "set_detail", "field": "guide", "value": "Dr. Komala C R"}
    ops, _ = rule_operations("the guide is Mrs. Priya Sharma and the coordinator is Mrs. Latha, asst prof")
    assert ops[0]["value"] == "Mrs. Priya Sharma" and ops[1]["value"] == "Mrs. Latha, Assistant Professor"
