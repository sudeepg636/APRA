"""Front-page edits by name: 'from X to Y', and a question when no new value is given."""
from pathlib import Path

from apra.chat.report_edits import rule_operations


def test_rename_and_ask_are_read_by_rules():
    ops, rest = rule_operations("edit the APRA report change the student name in the report title page from "
                                "Rahul Nair to Devamsh K")
    assert ops == [{"op": "rename", "old": "Rahul Nair", "new": "Devamsh K"}] and rest.strip() == ""
    assert rule_operations("edit the APRA report change the guide name")[0] == [{"op": "ask", "field": "guide"}]
    assert rule_operations("change the guide name in RPT-20261207-0a327e23")[0] == [{"op": "ask", "field": "guide"}]
    assert rule_operations("change the students")[0] == [{"op": "ask", "field": "students"}]
    ops, _ = rule_operations("change the guide to Dr. Rao, Professor")       # the old form still works
    assert ops[0]["op"] == "set_detail" and ops[0]["field"] == "guide"


def test_editor_renames_one_person_and_keeps_the_usn(monkeypatch):
    from apra.reports import report_editor as re_
    ed = re_.ReportEditor.__new__(re_.ReportEditor)
    ed.data = {"meta": {"students": [{"name": "SUDEEP G", "usn": "1AB21CS001"}, {"name": "Anu R", "usn": "1AB21CS002"}],
                        "guide": {"name": "Dr. Rao", "designation": "Professor"}}}
    monkeypatch.setattr(re_.ReportEditor, "save_and_render", lambda self, what, formats=None: what)
    assert ed.rename("Rahul Nair", "Devamsh K") == "Changed Rahul Nair to Devamsh K (student)"
    assert ed.data["meta"]["students"][0] == {"name": "Devamsh K", "usn": "1AB21CS001"}
    try:
        ed.rename("Nobody", "X")
        raise AssertionError("expected EditError")
    except re_.EditError as e:
        assert "Devamsh K" in str(e) and "Dr. Rao" in str(e)


def test_caption_changes_are_read_by_rules():
    ops, rest = rule_operations("change the caption of Figure 3.1 to Packet capture flow")
    assert ops == [{"op": "set_caption", "item": "Figure 3.1", "caption": "Packet capture flow"}] and not rest.strip()
    ops, _ = rule_operations("change the caption from 'Login page' to 'Login screen'")
    assert ops == [{"op": "set_caption", "item": "Login page", "caption": "Login screen"}]   # not a person's name


def test_editor_sets_a_caption_by_number_or_words(monkeypatch):
    from apra.reports import report_editor as re_
    ed = re_.ReportEditor.__new__(re_.ReportEditor)
    ed.data = {"meta": {}, "sections": [
        {"kind": "abstract", "blocks": []},
        {"kind": "chapter", "title": "Introduction", "blocks": [{"type": "paragraph", "text": "x"}]},
        {"kind": "chapter", "title": "Design", "blocks": [
            {"type": "diagram", "caption": "Flowchart: packet capture"},
            {"type": "table", "caption": "Data stores"},
            {"type": "figure", "caption": "Login page screenshot"}]}]}
    monkeypatch.setattr(re_.ReportEditor, "save_and_render", lambda self, what, formats=None: what)
    assert [i["label"] for i in ed.items()] == ["Figure 2.1", "Table 2.1", "Figure 2.2"]
    assert ed.set_caption("figure 2.2", "Login screen") ==         "Changed the caption of Figure 2.2 from 'Login page screenshot' to 'Login screen'"
    assert "Table 2.1" in ed.set_caption("the data stores table", "Where data is kept")
    try:
        ed.set_caption("figure 9.9", "x")
        raise AssertionError("expected EditError")
    except re_.EditError as e:
        assert "Figure 2.1: Flowchart: packet capture" in str(e)          # tells what there is


def test_page_border_requests():
    assert rule_operations("remove the page borders")[0] == [{"op": "page_border", "mode": "off"}]
    assert rule_operations("put the page borders back")[0] == [{"op": "page_border", "mode": "on"}]
    assert rule_operations("keep the borders only on the front pages")[0] == [{"op": "page_border", "mode": "front"}]
    ops, rest = rule_operations("remove the page border and change the caption of Figure 2.1 to X")
    assert ops == [{"op": "page_border", "mode": "off"}, {"op": "set_caption", "item": "Figure 2.1", "caption": "X"}]


def test_gallery_photos_are_figures(monkeypatch):
    from apra.reports import report_editor as re_
    ed = re_.ReportEditor.__new__(re_.ReportEditor)
    ed.data = {"meta": {}, "sections": [
        {"kind": "chapter", "title": "Design", "blocks": [{"type": "figure", "caption": "Login page"}]},
        {"kind": "gallery", "title": "PROJECT GALLERY", "blocks": [
            {"type": "gallery", "items": [{"path": "a.jpg", "caption": "First review"}, {"path": "b.jpg", "caption": "Expo"}]}]}]}
    monkeypatch.setattr(re_.ReportEditor, "save_and_render", lambda self, what, formats=None: what)
    assert [i["label"] for i in ed.items()] == ["Figure 1.1", "Figure G.1", "Figure G.2"]
    ed.set_caption("figure g.2", "Project expo, 2026")
    assert ed.data["sections"][1]["blocks"][0]["items"][1]["caption"] == "Project expo, 2026"
    assert ed.page_border("off").startswith("Removed") and ed.data["page_overrides"] == {"border": {"style": "nil"}}
    ed.page_border("on")
    assert "page_overrides" not in ed.data


def test_several_captions_in_one_message(monkeypatch):
    """User 2026-12-09: only Figure G.1 changed, and it got the rest of the message as its caption."""
    from apra.chat import report_edits
    from apra.reports import report_editor as re_
    msg = "change caption of Figure G.1 to Review 1; change Figure G.2 to Review 2; change Figure G.3 to Final Review"
    ops, rest = rule_operations(msg)
    assert [(o["item"], o["caption"]) for o in ops] == [("Figure G.1", "Review 1"), ("Figure G.2", "Review 2"),
                                                        ("Figure G.3", "Final Review")] and not rest
    assert rule_operations("change table 2 to a bullet list")[0] == [          # not a caption: the table as points
        {"op": "table_to_text", "label": "Table 2", "form": "bullets"}]
    ed = re_.ReportEditor.__new__(re_.ReportEditor)
    ed.dir = Path("RPT-x")
    ed.data = {"meta": {}, "sections": [{"kind": "gallery", "title": "PROJECT GALLERY", "blocks": [
        {"type": "gallery", "items": [{"path": f"{n}.jpg", "caption": n} for n in "abc"]}]}]}
    renders = []
    monkeypatch.setattr(re_.ReportEditor, "save_and_render", lambda self, what, formats=None: renders.append(what) or what)
    report_edits.handle_report_edit(msg, editor=ed)
    assert [i["caption"] for i in ed.data["sections"][0]["blocks"][0]["items"]] == ["Review 1", "Review 2", "Final Review"]
    assert len(renders) == 1                                                  # one render, one undo step


def test_text_size_requests():
    from apra.chat.report_edits import font_sizes
    assert font_sizes("make the body text 13 pt and headings 15") == {"body": 13.0, "h1": 15.0}
    assert font_sizes("Text sizes: chapter titles 18 pt, sub-headings 12.5 pt, captions 11 pt") == \
        {"chapter": 18.0, "h2": 12.5, "caption": 11.0}
    assert font_sizes("make the headings bigger") == {"h1": "+1"}
    assert font_sizes("change the caption of Figure 3.1 to Packet flow") == {}            # no size words
    assert rule_operations("increase the font size of the content to 13")[0] == [{"op": "set_fonts", "sizes": {"body": 13.0}}]
    assert rule_operations("change the caption of Figure 3.1 to Font sizes")[0][0]["op"] == "set_caption"


def test_editor_text_sizes(monkeypatch):
    from apra.reports import report_editor as re_
    ed = re_.ReportEditor.__new__(re_.ReportEditor)
    ed.data = {"preset": "vtu_mini_project", "meta": {}, "sections": []}
    monkeypatch.setattr(re_.ReportEditor, "save_and_render", lambda self, what, formats=None: what)
    sizes = {f["key"]: f["size"] for f in ed.fonts()}
    assert sizes["body"] == 12 and sizes["h1"] == 14 and sizes["chapter"] == 16
    assert ed.set_fonts({"body": 13, "h1": "+1"}) == "Text sizes: body text 13 pt, headings 15 pt"
    assert ed.data["style_overrides"] == {"body": {"size_pt": 13.0}, "h1": {"size_pt": 15.0}}
    ed.set_fonts({"body": 12, "h1": 14})                     # back to the template's: nothing of its own left
    assert "style_overrides" not in ed.data
    try:
        ed.set_fonts({"body": 40})
        raise AssertionError("expected EditError")
    except re_.EditError as e:
        assert "8-28" in str(e)


def test_caption_number_forms(monkeypatch):
    from apra.reports import report_editor as re_
    ed = re_.ReportEditor.__new__(re_.ReportEditor)
    ed.data = {"meta": {}, "sections": [{"kind": "gallery", "title": "G", "blocks": [
        {"type": "gallery", "items": [{"path": "a.jpg", "caption": "Review"}]}]}]}
    monkeypatch.setattr(re_.ReportEditor, "save_and_render", lambda self, what, formats=None: what)
    ed.set_caption("figures G.1", "First review")
    assert ed.data["sections"][0]["blocks"][0]["items"][0]["caption"] == "First review"
    ed.set_caption("Fig. no. g.1", "Expo")
    assert ed.data["sections"][0]["blocks"][0]["items"][0]["caption"] == "Expo"
