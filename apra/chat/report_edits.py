"""Report edits asked in chat, run without the chat model choosing tools.

    handle_report_edit("change the guide to Mrs. Priya Sharma and make the logo fill the border", llm)

The 4b chat model, given the report tools, often answered "I cannot edit files" instead of calling
them. Here the request becomes a list of edit operations - rules for the common ones (front-matter
details, logo, undo, outline, save for future reports), one small JSON form for the rest (diagrams,
rewrites, new sections, removals, images) - and each operation calls apra/reports/report_editor.py.
"""
from __future__ import annotations

import re
from typing import Callable, List, Optional, Tuple

from apra.reports.report_editor import DETAIL_FIELDS, EditError, ReportEditor

_PEOPLE = {"guide": "guide", "project guide": "guide", "internal guide": "guide", "hod": "hod",
           "head of department": "hod", "head of the department": "hod", "principal": "principal",
           "coordinator": "coordinator", "project coordinator": "coordinator"}
_FIELDS = {**_PEOPLE, "title": "title", "report title": "title", "academic year": "academic_year",
           "year": "academic_year", "college": "institution", "college name": "institution",
           "department": "department", "branch": "branch", "course code": "course_code", "place": "place",
           "students": "students"}
_VERB = r"(?:change|set|update|replace|make|rename)"
_NEXT = r"(?=\s*(?:,|;|\.\s|\band\b|\balso\b)\s*(?:then\s+)?(?:please\s+)?(?:make|change|set|update|add|remove|" \
        r"delete|replace|rewrite|put|insert|undo|save)\b|\s+(?:in|of|for) (?:the |my )?report\b|\s*$)"
_DETAIL_RE = re.compile(
    _VERB + r"\s+(?:the\s+)?(?P<field>" + "|".join(sorted(map(re.escape, _FIELDS), key=len, reverse=True))
    + r")(?:'s)?(?:\s+name)?\s+(?:to|as|with|=|into)\s+(?P<value>.+?)" + _NEXT, re.I)
_REPORT_REF = re.compile(r"\b(RPT-\d{8}-[0-9a-f]{6,})\b|[A-Za-z]:[\\/][^\s\"'<>|]*?(RPT-\d{8}-[0-9a-f]{6,})|"
                         r"\b([\w.-]+?_(?:Project_Report|Literature_Survey)_\d{4}-\d{2}-\d{2}(?:_\d+)?)\b", re.I)

FORM_SYSTEM = (
    "You turn one request to change an existing project report into edit operations. Operations:\n"
    "add_diagram(section, description, diagram_type: flowchart|architecture|block),\n"
    "rewrite_section(section, instruction), add_section(after_section, heading, instruction),\n"
    "remove(section, item: part of a figure/table caption, or empty for the whole section),\n"
    "add_image(section, image_path, caption), set_caption(item: 'Figure 3.1' or words of the current caption, "
    "caption), page_border(mode: off|on|front), unsupported(reason).\n"
    "Use the section names from the outline. Answer only with the JSON.")
FORM_SCHEMA = {"type": "object", "required": ["operations"], "properties": {"operations": {
    "type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "object", "required": ["op"], "properties": {
        "op": {"type": "string", "enum": ["add_diagram", "rewrite_section", "add_section", "remove", "add_image",
                                          "set_caption", "page_border", "unsupported"]},
        "mode": {"type": "string", "enum": ["off", "on", "front"]},
        "section": {"type": "string"}, "after_section": {"type": "string"}, "heading": {"type": "string"},
        "description": {"type": "string"}, "diagram_type": {"type": "string"}, "instruction": {"type": "string"},
        "item": {"type": "string"}, "image_path": {"type": "string"}, "caption": {"type": "string"},
        "reason": {"type": "string"}}}}}}


def report_ref(text: str) -> str:
    m = _REPORT_REF.search(text)
    return (m.group(1) or m.group(2) or m.group(3)) if m else "latest"


# "change the caption of Figure 3.1 to X", "change the caption from 'Login page' to 'Login screen'"
_CAPTION_FROM = re.compile(r"(?i)\b(?:change|rename|update|replace|edit|correct)\s+(?:the\s+)?caption\s+"
                           r"(?:of\s+(?:the\s+)?.+?\s+)?from\s+['\"]?(?P<item>.+?)['\"]?\s+(?:to|with|into)\s+"
                           r"['\"]?(?P<new>.+?)['\"]?\s*$")
_CAPTION_TO = re.compile(r"(?i)\b(?:change|rename|update|set|edit|correct)\s+(?:the\s+)?caption\s+(?:of|for|on)\s+"
                         r"(?:the\s+)?(?P<item>.+?)\s+(?:to|as|into)\s+['\"]?(?P<new>.+?)['\"]?\s*$")
# "change Figure G.2 to Review 2": a numbered figure or table, the word 'caption' left out
_ITEM_TO = re.compile(r"(?i)\b(?:change|rename|update|set|edit|correct)\s+(?:the\s+)?(?P<item>(?:figure|fig\.?|table)\s+"
                      r"[A-Za-z]?\.?\d+(?:\.\d+)?)(?:'s)?(?:\s+caption)?\s+(?:to|as|into)\s+['\"]?(?P<new>.+?)['\"]?\s*$")
_NOT_CAPTION = re.compile(r"(?i)^(an?\s+)?(bullet|list|table|chart|diagram|flowchart|image|picture|graph|paragraphs?|"
                          r"text|prose|points?)\b")
# "change table 2.3 to a paragraph": a different kind of block, not a caption
_CONVERT = re.compile(r"(?i)\b(?:change|convert|turn|make|rewrite)\s+(?:the\s+)?(?P<item>(?:figure|fig\.?|table)\s+"
                      r"[A-Za-z]?\.?\d+(?:\.\d+)?)\s+(?:to|into|as)\s+(?:an?\s+)?(?P<what>paragraphs?|text|prose|"
                      r"bullets?|bullet points?|bullet list|points?|a list|list)\b")
# "remove the tables 2.2 and 2.3", "delete figure 3.1 and table 2.1"
_NUM = r"(?:[A-Za-z]|\d+)\.\d+"
_REMOVE_ITEMS = re.compile(r"(?i)\b(?:remove|delete|drop|take out|get rid of)\s+(?:the\s+)?(?P<list>(?:tables?|figures?|figs?\.?)"
                           rf"\s+{_NUM}(?:\s*(?:,|&|\band\b)\s*(?:(?:the\s+)?(?:tables?|figures?|figs?\.?)\s+)?{_NUM})*)")
# "remove the chapter 1.11 Organization of the Report", "delete section Feasibility Study"
_REMOVE_SECTION = re.compile(r"(?i)\b(?:remove|delete|drop)\s+(?:the\s+)?(?:(?:whole|entire)\s+)?"
                             rf"(?:(?:chapter|section|sub-?section|heading)\s+(?P<name>.+?)|(?P<num>\d+\.\d+(?:\.\d+)*\b.*?))"
                             r"(?:\s+(?:section|chapter)\b)?\s*(?:from (?:the|my) report)?\s*[.!]?\s*$")
# several changes in one message: "...to Review 1; change Figure G.2 to Review 2, and change ..."
_CLAUSE = re.compile(r"(?i)\s*(?:;|\n|,?\s*\band\s+(?=(?:change|rename|update|set|edit|correct)\b)|"
                     r",\s*(?=(?:change|rename|update|set|edit|correct)\b))\s*")
# "body text 13 pt, headings 15", "make the chapter titles bigger": text sizes (ReportEditor.FONT_TARGETS)
_FONT_TARGET = [("chapter", r"chapter (?:titles?|headings?|names?)"), ("h2", r"sub[- ]?headings?|sub[- ]?titles?"),
                ("h3", r"minor headings?"), ("h1", r"headings?|section (?:titles?|headings?)|titles?"),
                ("caption", r"captions?"), ("table", r"tables?(?: text)?"),
                ("body", r"body(?: text)?|contents?|content text|paragraphs?|text|font")]
_FONT_SIZE = re.compile(r"(?i)\b(\d{1,2}(?:\.5)?)\s*(?:pt|points?|px|size)?\b")
_FONT_MORE = re.compile(r"(?i)\b(bigger|larger|increase|enlarge)\b")
_FONT_LESS = re.compile(r"(?i)\b(smaller|decrease|reduce|shrink)\b")


def font_sizes(text: str) -> dict:
    """{"body": 13.0, "h1": "+1", ...} for the text sizes a message asks for (only when it is about sizes)."""
    if not re.search(r"(?i)\b(font|size|sizes|pt|points?|bigger|larger|smaller|increase|decrease|reduce)\b", text):
        return {}
    out = {}
    for clause in re.split(r"(?i)\s*(?:,|;|\band\b|\.(?=\s|$))\s*", text):
        key = next((k for k, words in _FONT_TARGET if re.search(rf"(?i)\b(?:{words})\b", clause)), None)
        if not key:
            continue
        m = _FONT_SIZE.search(re.sub(r"(?i)\b(?:figure|table|chapter)\s+\d+(\.\d+)?", " ", clause))
        if m:
            out[key] = float(m.group(1))
        elif _FONT_MORE.search(clause):
            out[key] = "+1"
        elif _FONT_LESS.search(clause):
            out[key] = "-1"
    return out


_WHO = r"(?P<who>students?|guide|project guide|hod|principal|coordinator)"
# "change the student name (in the title page) from Rahul Nair to Devamsh K"
_FROM_TO = re.compile(r"(?i)\b(?:change|replace|rename|update|correct)\b[^.;]*?\bfrom\s+(?P<old>.+?)\s+(?:to|with|into)\s+"
                      r"(?P<new>.+?)(?=\s*(?:$|[.;,](?:\s|$)|\band\b))")
# "change the guide name" - no new value given: ask for it
_ASK = re.compile(r"(?i)\b(?:change|update|set|edit|correct)\s+(?:the\s+)?" + _WHO + r"(?:'s)?\s*(?:names?|details?)?(?:\s+(?:in|of|on)(?:\s+(?:the|my|this))?(?:\s+report)?)?\W*$")


def rule_operations(text: str) -> Tuple[List[dict], str]:
    """-> (operations found by rules, the rest of the request that still needs reading)."""
    ops: List[dict] = []
    rest = _REPORT_REF.sub(" ", text)
    rest = re.sub(r"(?i)^\W*(?:please\s+)?(?:edit|open|in|update|change)\s+(?:the|my)\s+(?:[\w.-]+\s+){0,3}?report\b\W*",
                  " ", rest)                       # "edit the APRA report ..." names the report, it is not a change
    sizes = font_sizes(rest) if not re.search(r"(?i)\bcaption\s+(of|from|for|on)\b", rest) else {}
    if sizes:                                      # text sizes: the layout, not the text
        ops.append({"op": "set_fonts", "sizes": sizes})
        rest = " and ".join(c for c in re.split(r"(?i)\s*(?:,|;|\band\b|\.(?=\s|$))\s*", rest)   # other requests stay
                            if not font_sizes("size " + c))
    if re.search(r"(?i)\bborders?\b", rest):           # page borders: the layout, not the text
        front = re.search(r"(?i)\bborders?\b[^.;]{0,40}\b(only|just)\b[^.;]{0,25}\b(front|cover|first|title)", rest)
        off = re.search(r"(?i)\b(remove|delete|drop|no|without|hide|turn off|take off|get rid of|don'?t want)\b"
                        r"[^.;]{0,30}\bborders?\b", rest)
        on = re.search(r"(?i)\b(add|restore|put|bring|show|turn on|want)\b[^.;]{0,30}\bborders?\b", rest)
        mode = "front" if front else "off" if off else "on" if on else ""
        if mode:
            ops.append({"op": "page_border", "mode": mode})
            rest = " and ".join(c for c in re.split(r"(?i)\s+and\s+|[.;](?=\s|$)", rest)     # that clause only
                                if not re.search(r"(?i)\bborders?\b", c))
    for clause in _CLAUSE.split(rest):             # numbered figures/tables and sections to remove
        m = _REMOVE_ITEMS.search(clause)
        if m:
            labels, kind = [], "Table"
            for k, n in re.findall(rf"(?i)(?:(tables?|figures?|figs?\.?)\s+)?({_NUM})", m.group("list")):
                kind = ("Table" if k.lower().startswith("t") else "Figure") if k else kind
                labels.append(f"{kind} {n.upper()}")
            ops.append({"op": "remove_items", "labels": labels})
            rest = rest.replace(clause, " ", 1)
            continue
        m = _CONVERT.search(clause)
        if m and m.group("item").lower().startswith("t"):
            num = re.search(r"[A-Za-z]?\.?\d+(?:\.\d+)?$", m.group("item")).group(0)
            ops.append({"op": "table_to_text", "label": f"Table {num.upper()}",
                        "form": "paragraph" if re.match(r"(?i)paragraph|text|prose", m.group("what")) else "bullets"})
            rest = rest.replace(clause, " ", 1)
            continue
        m = _REMOVE_SECTION.search(clause)
        if m and not re.search(r"(?i)\b(border|logo|caption)", clause):
            ops.append({"op": "remove", "section": (m.group("name") or m.group("num")).strip(" '\""), "item": ""})
            rest = rest.replace(clause, " ", 1)
    for clause in _CLAUSE.split(rest):             # captions before 'from A to B', which renames a person
        m = _CAPTION_FROM.search(clause) or _CAPTION_TO.search(clause) or _ITEM_TO.search(clause)
        if m and not (m.re is _ITEM_TO and _NOT_CAPTION.search(m.group("new"))):
            ops.append({"op": "set_caption", "item": m.group("item").strip(), "caption": m.group("new").strip()})
            rest = rest.replace(clause, " ", 1)
    for m in _FROM_TO.finditer(rest):
        ops.append({"op": "rename", "old": m.group("old").strip(" '\""), "new": m.group("new").strip(" '\"")})
    rest = _FROM_TO.sub(" ", rest)
    m = _ASK.search(rest)
    if m and not _DETAIL_RE.search(rest):
        who = m.group("who").lower().replace("project ", "").rstrip("s")
        return ops + [{"op": "ask", "field": "students" if who == "student" else who}], ""
    for m in _DETAIL_RE.finditer(rest):
        value = re.sub(r"\s+", " ", m.group("value")).strip(" ,;\"'")
        if not re.search(r"\b[A-Z]\.$", value):          # keep the period of an initial ("D.B.")
            value = value.rstrip(". ")
        field = _FIELDS[m.group("field").lower()]
        if field in ("guide", "hod", "coordinator"):
            value = _person(value)
        ops.append({"op": "set_detail", "field": field, "value": value})
    rest = _DETAIL_RE.sub(" ", rest)
    # "students are : A (USN); B (USN) and Guide is Dr. X professor" - no 'change ... to' needed
    from apra.chat.report_details import segments
    found = segments(rest)
    for field, value, _ in found:
        if not any(o.get("field") == field for o in ops):
            ops.append({"op": "set_detail", "field": field, "value": value})
    for _, _, (a, b) in sorted(found, key=lambda x: -x[2][0]):
        rest = rest[:a] + " " + rest[b:]
    rest = re.sub(r"(?i)\b(add|include|insert|put|fix|correct)\b( all)?( the)?( names of)?\s*$", " ", rest.strip())
    if re.search(r"\blogo\b", rest, re.I):
        ops.append({"op": "logo"})
        rest = re.sub(r"(?:\b(?:make|set|fix|resize|adjust|change|fit)\b[^.;]*?)?\blogo\b.*?" + _NEXT, " ", rest,
                      count=1, flags=re.I)
    if re.search(r"\b(undo|revert)\b", rest, re.I):
        ops.append({"op": "undo"})
        rest = ""
    if re.search(r"\bsave\b.*\b(details|future)\b", rest, re.I):
        ops.append({"op": "save_profile"})
        rest = re.sub(r"\bsave\b.*\b(details|future reports?)\b", " ", rest, flags=re.I)
    if re.search(r"\b(outline|sections|structure) of (my|the) report\b|\bshow (me )?(my|the) report\b", rest, re.I):
        ops.append({"op": "outline"})
        rest = ""
    rest = re.sub(r"\b(and|also|please|bro|then|in (the|my) report|of (the|my) report)\b|[,;.]", " ", rest, flags=re.I)
    rest = re.sub(r"\s+", " ", rest).strip()
    if ops and re.fullmatch(r"(?i)((add|include|insert|put|fix|correct|change|update|all|the|names?|of|them|it|"
                            r"details?|these|new|now|again|i|asked|said|you|to|in)\b\s*)*", rest):
        rest = ""                                  # only the words around the details: nothing more to do
    return ops, rest


def _person(value: str) -> str:
    """'Mrs. Priya Sharma Asst prof' -> 'Mrs. Priya Sharma, Assistant Professor' (the editor's format)."""
    from apra.agents.coordinator import normalize_designation
    m = re.search(r"\b(asst\.?|assistant|assoc\.?|associate|prof\.?|professor|hod)\b.*$", value, re.I)
    if m and m.start() > 0:
        name, desig = value[:m.start()].strip(" ,"), normalize_designation(m.group(0))
        return f"{name}, {desig}" if desig else name
    return value


def handle_report_edit(text: str, llm=None, log: Callable[[str], None] = print,
                       editor: Optional[ReportEditor] = None) -> str:
    try:
        ed = editor or ReportEditor(report_ref(text), llm=llm, log=log)
    except EditError as e:
        return str(e)
    ops, rest = rule_operations(text)
    if len(rest.split()) >= 3 and llm is not None:          # something the rules did not cover
        try:
            d = llm.chat_json(FORM_SYSTEM, f"Report outline:\n{ed.outline()[:2500]}\n\nRequest: {rest}", FORM_SCHEMA,
                              retries=1)
            ops += d.get("operations", [])
        except Exception as e:                    # noqa: BLE001
            log(f"(could not read the rest of the request: {str(e)[:80]})")
            ops.append({"op": "unsupported", "reason": f"I could not work out how to do: '{rest}'"})
    if not ops:
        return ("I did not find a change to make. Examples: 'change the guide to Dr. X, Associate Professor', "
                "'add a flowchart of the login process to System Design', 'rewrite the Motivation section to be "
                "shorter', 'remove the table from Data and Storage Design', 'undo'.\n\n" + ed.outline())
    out = [f"Report {ed.dir.name}:"]
    conv = [op for op in ops if op.get("op") == "table_to_text"]
    if len(conv) > 1:                              # last table first: the numbers of the earlier ones stay
        key = lambda o: [int(n) if n.isdigit() else n for n in re.findall(r"\w+", o.get("label", ""))[1:]]
        ops = [op for op in ops if op.get("op") != "table_to_text"] + sorted(conv, key=key, reverse=True)
    caps = [op for op in ops if op.get("op") == "set_caption"]
    if len(caps) > 1:                              # one render and one undo step for all of them
        ops = [{"op": "set_captions", "pairs": [(o.get("item", ""), o.get("caption", "")) for o in caps]}] + \
              [op for op in ops if op.get("op") != "set_caption"]
    for op in ops:
        out.append("- " + _run(ed, op))
    if len(ops) >= 3:
        out.append("\nMany changes at once? Report Studio sets up a new report step by step (type, template, names, "
                   "papers, figures).")
    return "\n".join(out)


def _run(ed: ReportEditor, op: dict) -> str:
    kind = op.get("op")
    try:
        if kind == "set_detail":
            if op["field"] not in DETAIL_FIELDS:
                return f"Cannot change '{op['field']}'."
            msg = ed.set_detail(op["field"], op["value"])
            who = ed.data["meta"].get(op["field"])
            if isinstance(who, dict) and "," not in op["value"]:
                msg += (f" Designation kept as '{who.get('designation', '')}' - say e.g. 'change the "
                        f"{op['field']} to {who['name']}, Assistant Professor' if it is different.")
            return msg + " (This report only; say 'save these details for future reports' to keep them.)"
        if kind == "set_fonts":
            return ed.set_fonts(op.get("sizes") or {})
        if kind == "page_border":
            return ed.page_border(op.get("mode", ""))
        if kind == "set_caption":
            return ed.set_caption(op.get("item", ""), op.get("caption", ""))
        if kind == "set_captions":
            return ed.set_captions(op["pairs"])
        if kind == "rename":
            return ed.rename(op["old"], op["new"])
        if kind == "ask":
            f = op["field"]
            now = ", ".join(ed.people()) if f == "students" else (
                (ed.data["meta"].get(f) or {}).get("name", "") if isinstance(ed.data["meta"].get(f), dict)
                else str(ed.data["meta"].get(f) or ""))
            example = ("change the student name from <old name> to <new name>" if f == "students"
                       else f"change the {f} to Dr. X, Associate Professor")
            return (f"What should it be? Now: {now or 'not set'}. Say e.g. '{example}'.")
        if kind == "logo":
            return ed.save_and_render("Re-rendered the front pages with the college logo across the full width "
                                      "inside the border (15.4 cm, as in your PROJECT_PHASE_1 template)")
        if kind == "undo":
            return ed.undo()
        if kind == "save_profile":
            return ed.save_profile()
        if kind == "outline":
            return ed.outline()
        if kind == "add_diagram":
            return ed.add_diagram(op.get("section", ""), op.get("description", ""), op.get("diagram_type") or "flowchart",
                                  op.get("caption", ""))
        if kind == "rewrite_section":
            return ed.rewrite_section(op.get("section", ""), op.get("instruction", ""))
        if kind == "add_section":
            return ed.add_section(op.get("after_section") or op.get("section", ""), op.get("heading", ""),
                                  op.get("instruction", ""))
        if kind == "remove":
            return ed.remove(op.get("section", ""), op.get("item", ""))
        if kind == "table_to_text":
            return ed.table_to_text(op.get("label", ""), op.get("form", "bullets"))
        if kind == "remove_items":
            return ed.remove_items(op.get("labels") or [])
        if kind == "add_image":
            return ed.add_image(op.get("section", ""), op.get("image_path", ""), op.get("caption", ""))
        return f"Not done: {op.get('reason') or 'this kind of change is not supported yet'}."
    except EditError as e:
        return f"Not done: {e}"
    except Exception as e:                        # noqa: BLE001 - one failed edit must not lose the others
        return f"Not done ({kind}): {str(e)[:200]}"
