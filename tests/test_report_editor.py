"""Chat-driven report edits (apra/reports/report_editor.py + apra/chat/report_tools.py)."""
import json

import pytest

from apra.reports.report_editor import EditError, ReportEditor, list_reports


class FakeLLM:
    model = "fake"

    def __init__(self):
        self.last_user = ""

    def chat_json(self, system, user, schema, validate=None, retries=2):
        self.last_user = user
        props = schema.get("properties", {})
        if "steps" in props:
            d = {"steps": ["Start", "Capture packets", "Classify packet", "Attack? yes->Raise alert, no->End",
                           "Raise alert", "End"]}
        elif "components" in props:
            d = {"components": [{"name": "Sniffer", "layer": "Input"}, {"name": "Model", "layer": "Processing"},
                                {"name": "Dashboard", "layer": "Output"}],
                 "links": [{"from": "Sniffer", "to": "Model", "label": "features"},
                           {"from": "Model", "to": "Dashboard", "label": "alerts"}]}
        elif "Original text" in user:
            d = {"paragraphs": ["The proposed system captures live traffic with a packet sniffer and classifies it "
                                "with a trained model [1]. It reached 99.7% accuracy in tests.",
                                "A previous draft was rejected because it was short.",
                                "Alerts are pushed to a web dashboard so that an administrator sees attacks as "
                                "they happen."]}
        else:
            d = {"paragraphs": ["The dataset used to train the detector contains labelled normal and attack "
                                "traffic, which lets the model learn the difference between the two."]}
        return validate(d) if validate else d


SPEC = {
    "preset": "apra_research",
    "meta": {"title": "Packet Sniffing", "academic_year": "2026-27", "department": "CSE",
             "students": [{"name": "A B", "usn": "1AB23CS001"}],
             "guide": {"name": "Dr. Old", "designation": "Professor", "department": "CSE"}},
    "sections": [
        {"id": "f", "kind": "abstract", "title": "ABSTRACT", "blocks": [{"type": "paragraph", "text": "Abstract text."}]},
        {"id": "toc", "kind": "toc", "title": "CONTENTS"},
        {"id": "c1", "kind": "chapter", "title": "INTRODUCTION", "blocks": [
            {"type": "heading", "level": 1, "text": "PROPOSED SYSTEM"},
            {"type": "paragraph", "text": "The proposed system captures packets and flags attacks [1]."},
            {"type": "table", "id": "t1", "caption": "Modules", "header": ["A", "B"], "rows": [["x", "y"]]},
            {"type": "heading", "level": 1, "text": "SCOPE OF THE PROJECT"},
            {"type": "paragraph", "text": "The scope covers detection of SYN floods."}]},
        {"id": "c2", "kind": "chapter", "title": "SYSTEM DESIGN", "blocks": [
            {"type": "heading", "level": 1, "text": "SYSTEM ARCHITECTURE"},
            {"type": "paragraph", "text": "Three layers."}]},
    ],
    "auto_front_matter": False,
}


@pytest.fixture
def report(tmp_apra, monkeypatch):
    from apra import config
    d = config.REPORTS_DIR / "RPT-test"
    d.mkdir(parents=True)
    (d / "report_spec.json").write_text(json.dumps(SPEC), encoding="utf-8")
    (d / "brief.txt").write_text("A packet sniffer with anomaly detection trained on CIC-IDS2017, Flask dashboard.",
                                 encoding="utf-8")
    rendered = []
    import report_agent.export as ex
    monkeypatch.setattr(ex, "export_all", lambda spec, out, formats=None, **k: (rendered.append(spec) or
                                                                                ({"docx": out / "r.docx"}, [])))
    return d, rendered


def _ed(llm=None):
    e = ReportEditor("latest", llm=llm or FakeLLM(), log=lambda *a: None)
    return e


def _spec(d):
    return json.loads((d / "report_spec.json").read_text(encoding="utf-8"))


def test_find_sections_and_outline(report):
    e = _ed()
    si, a, b = e.find("proposed system")
    assert (si, a, b) == (2, 1, 3)                      # paragraph + table, up to the next heading
    assert e.find("1.2 Scope of the project")[1] == 4    # numbering and case ignored
    with pytest.raises(EditError, match="Sections:"):
        e.find("results")
    out = e.outline()
    assert "Dr. Old" in out and "PROPOSED SYSTEM" in out and "table: Modules" in out
    assert list_reports()[0]["id"] == "RPT-test"


def test_change_guide_students_and_undo(report):
    d, rendered = report
    msg = _ed().set_detail("guide", "Dr. Komala CR")
    assert "Changed guide" in msg and _spec(d)["meta"]["guide"]["name"] == "Dr. Komala CR"
    assert _spec(d)["meta"]["guide"]["designation"] == "Professor" and rendered
    _ed().set_detail("students", "Asha Rao 1AB23CS006; Kiran Kumar 1ep23ic019")
    assert _spec(d)["meta"]["students"][1] == {"name": "Kiran Kumar", "usn": "1AB23CS019"}
    _ed().set_detail("hod", "Dr. N A, Professor and Head")
    assert _spec(d)["meta"]["hod"]["name"] == "Dr. N A" and _spec(d)["meta"]["hod"]["designation"] == "Professor and Head"
    _ed().undo()
    with pytest.raises(EditError, match="Unknown detail"):
        _ed().set_detail("favourite colour", "blue")
    assert "Undone" in _ed().undo()
    assert _spec(d)["meta"]["students"][0]["name"] == "A B"          # back to before the students change
    assert _spec(d)["meta"]["guide"]["name"] == "Dr. Komala CR"
    assert len(json.loads((d / "edits.json").read_text(encoding="utf-8"))) == 1


def test_add_diagrams(report):
    d, _ = report
    llm = FakeLLM()
    _ed(llm).add_diagram("System Architecture", "how a packet is classified", "flowchart")
    assert "CIC-IDS2017" in llm.last_user                     # the saved brief is the context
    _ed().add_diagram("system architecture", "the layers", "block diagram")
    blocks = _spec(d)["sections"][3]["blocks"]
    assert blocks[2]["steps"][0] == "Start" and blocks[3]["engine"] == "graphviz" and "->" in blocks[3]["source"]
    # a diagram added to a whole chapter goes before the chapter's Summary
    data = _spec(d)
    data["sections"][3]["blocks"] += [{"type": "heading", "level": 1, "text": "SUMMARY"},
                                      {"type": "paragraph", "text": "Summary."}]
    (d / "report_spec.json").write_text(json.dumps(data), encoding="utf-8")
    assert "SYSTEM ARCHITECTURE" in _ed().add_diagram("System Design", "the process", "flowchart")
    assert _spec(d)["sections"][3]["blocks"][-3]["type"] == "diagram"
    with pytest.raises(EditError, match="Diagram type"):
        _ed().add_diagram("system architecture", "x", "pie chart")


def test_rewrite_keeps_tables_and_refuses_new_numbers(report):
    d, _ = report
    msg = _ed().rewrite_section("Proposed System", "make it longer")
    blocks = _spec(d)["sections"][2]["blocks"]
    text = " ".join(b.get("text", "") for b in blocks if b["type"] == "paragraph")
    assert "99.7" not in text and "previous draft" not in text      # invented number + meta sentence dropped
    assert "dashboard" in text and "[1]" in text                    # allowed: tag was in the original
    assert any(b["type"] == "table" for b in blocks) and "dropped" in msg
    assert blocks[0]["text"] == "PROPOSED SYSTEM" and blocks[-2]["text"] == "SCOPE OF THE PROJECT"


def test_add_section_image_and_remove(report, tmp_path):
    d, _ = report
    _ed().add_section("Scope of the Project", "Dataset Description", "Describe the training dataset.")
    blocks = _spec(d)["sections"][2]["blocks"]
    assert (blocks[-2]["type"], blocks[-2]["level"], blocks[-2]["text"]) == ("heading", 1, "DATASET DESCRIPTION")
    from PIL import Image
    img = tmp_path / "shot.png"
    Image.new("RGB", (20, 20)).save(img)
    _ed().add_image("dataset description", str(img), "Dashboard screenshot")
    assert (d / "images" / "shot.png").exists()
    _ed().remove("Proposed System", "modules")
    assert not any(b["type"] == "table" for b in _spec(d)["sections"][2]["blocks"])
    _ed().remove("Dataset Description")
    assert not any(b.get("text") == "DATASET DESCRIPTION" for b in _spec(d)["sections"][2]["blocks"])
    with pytest.raises(EditError, match="Image not found"):
        _ed().add_image("scope", str(tmp_path / "none.png"), "x")


def test_chat_tools_registered(report):
    from apra.chat.prompts import SYSTEM_PROMPT
    from apra.chat.tools import ALL_TOOLS
    from apra.chat.report_tools import change_report_details
    names = {t.name for t in ALL_TOOLS}
    assert {"write_report", "change_report_details", "add_report_diagram", "undo_report_change"} <= names
    assert "show_report_outline" in SYSTEM_PROMPT
    out = change_report_details.invoke({"detail": "hod", "new_value": "Dr. Ramesh Iyer"})
    assert "Changed HoD" in out
    assert change_report_details.invoke({"detail": "guide", "new_value": "X", "report_id": "nope"}).startswith(
        "Not changed")


def test_remove_by_number(report):
    """User, 2026-12-09: 'Remove the tables 2.2 and 2.3' and 'Remove the chapter 1.11 Organization of the Report'
    went to the LLM, which named chapters ('CHAPTER: Literature Survey') instead of the items."""
    from apra.chat.report_edits import rule_operations
    d, rendered = report
    assert rule_operations("Remove the tables 2.2 and 2.3")[0] == [{"op": "remove_items",
                                                                    "labels": ["Table 2.2", "Table 2.3"]}]
    assert rule_operations("delete figure G.1 and table 2.1")[0][0]["labels"] == ["Figure G.1", "Table 2.1"]
    assert rule_operations("Remove the chapter 1.11 Organization of the Report")[0] == [
        {"op": "remove", "section": "1.11 Organization of the Report", "item": ""}]
    assert rule_operations("change the table 2.3 to a paragraph")[0] == [      # not a caption 'a paragraph'
        {"op": "table_to_text", "label": "Table 2.3", "form": "paragraph"}]
    with pytest.raises(EditError, match="No Table 1.2"):
        _ed().remove_items(["Table 1.1", "Table 1.2"])
    assert any(b["type"] == "table" for b in _spec(d)["sections"][2]["blocks"])  # nothing removed on an error
    _ed().remove_items(["Table 1.1"])
    assert not any(b["type"] == "table" for b in _spec(d)["sections"][2]["blocks"]) and len(rendered) == 1
    assert _ed().numbers()[(2, 2)] == "1.2"          # the table above it is gone
    with pytest.raises(EditError, match="No section numbered 1.5"):
        _ed().remove("1.5")
    _ed().remove("1.2 Scope of the Project")
    assert [b.get("text") for b in _spec(d)["sections"][2]["blocks"]] == ["PROPOSED SYSTEM", "The proposed system "
                                                                         "captures packets and flags attacks [1]."]


def test_table_to_text(report):
    """User, 2026-12-09: 'change the table 2.3 to a paragraph' - the table's own words, no model."""
    from apra.chat.report_edits import rule_operations
    d, _ = report
    assert rule_operations("convert table 1.1 into bullet points")[0] == [
        {"op": "table_to_text", "label": "Table 1.1", "form": "bullets"}]
    with pytest.raises(EditError, match="No Table 9.9"):
        _ed().table_to_text("Table 9.9")
    msg = _ed().table_to_text("Table 1.1", "bullets")
    blocks = _spec(d)["sections"][2]["blocks"]
    assert "1 bullet points" in msg and not any(b["type"] == "table" for b in blocks)
    assert {"type": "list", "ordered": False, "items": ["x – B: y."]}.items() <= next(
        b for b in blocks if b["type"] == "list").items()
    _ed().undo()
    _ed().table_to_text("Table 1.1", "paragraph")
    assert any(b["type"] == "paragraph" and b["text"] == "x – B: y." for b in _spec(d)["sections"][2]["blocks"])


def test_two_tables_to_text_in_one_message(report):
    """Converting a table renumbers the later ones: one message naming two converts the later one first."""
    from apra.chat.report_edits import handle_report_edit
    import copy
    d, _ = report
    spec = _spec(d)
    t2 = copy.deepcopy(next(b for b in spec["sections"][2]["blocks"] if b["type"] == "table"))
    t2.update(id="t2", caption="Second", rows=[[[{"text": "p"}, {"text": "q"}], "r"]])   # a rich-text cell
    spec["sections"][2]["blocks"].append(t2)
    (d / "report_spec.json").write_text(json.dumps(spec), encoding="utf-8")
    out = handle_report_edit("change table 1.1 to a paragraph and change table 1.2 to bullet points", editor=_ed())
    blocks = _spec(d)["sections"][2]["blocks"]
    assert "Turned Table 1.2 ('Second')" in out and "Turned Table 1.1 ('Modules')" in out
    assert any(b["type"] == "paragraph" and b["text"] == "x – B: y." for b in blocks)
    assert any(b["type"] == "list" and b["items"] == ["pq – B: r."] for b in blocks)
