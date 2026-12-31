"""Before the Report agent starts: one message of choices (type, title, papers, length, diagrams, pictures).

The user asked for this: a report is a long job, so it begins only after they have seen what it will be and
said "go" (or changed a choice). The choices are read from a plain reply such as
"b, 6 chapters, no diagrams" - letters, words, or both.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

REPORT_INTENTS = ("project_report", "literature_survey", "write_document")
# (letter, label, intent, doc_type, words that pick it)
TYPES = [
    ("a", "Literature survey", "literature_survey", "", r"literature survey|survey|literature review"),
    ("b", "Project report (about your own project: needs its brief)", "project_report", "", r"project report"),
    ("c", "Research paper (IEEE)", "write_document", "research_paper", r"research paper|ieee paper"),
    ("d", "Project paper (IEEE)", "write_document", "project_paper", r"project paper"),
    ("e", "Comparative analysis report", "write_document", "comparative_analysis", r"compar"),
    ("f", "Systematic literature review", "write_document", "systematic_review", r"systematic"),
    ("g", "Research proposal", "write_document", "proposal", r"proposal"),
    ("h", "Executive summary", "write_document", "executive_summary", r"executive"),
    ("i", "Annotated bibliography", "write_document", "annotated_bibliography", r"bibliograph"),
]
# layouts for project reports and surveys: (saved name, label, words in a message that pick it)
TEMPLATES = [
    ("vtu_phase1", "VTU major project, Phase 1", r"major project|vtu phase|phase[- ]?(1|i|one) template"),
    ("vtu_mini_project", "VTU mini project", r"mini[- ]?project"),
    ("apra_phase1", "APRA Phase-I (your final APRA report)", r"apra (phase|template|layout)"),
    ("apra_research", "Plain research report", r"\bplain\b"),
]
LAYOUT_INTENTS = ("project_report", "literature_survey")      # the other types have their own fixed layout


def templates() -> List[dict]:
    """The layouts above that exist on this machine, then the user's uploaded Word templates."""
    try:
        from report_agent.templates import list_templates
        have = {t["name"]: t for t in list_templates()}
    except Exception:                        # noqa: BLE001 - report package missing: defaults only
        have = {}
    ours = {n for n, _, _ in TEMPLATES}
    return ([{"name": n, "label": label, "uploaded": False} for n, label, _ in TEMPLATES if n in have] +
            [{"name": n, "label": f"{t.get('source_file') or n} (uploaded)", "uploaded": True}
             for n, t in have.items() if not t.get("builtin") and n not in ours])


def template_in(text: str) -> str:
    return next((n for n, _, words in TEMPLATES if re.search(rf"(?i){words}", text)), "")


def template_label(name: str) -> str:
    return next((t["label"] for t in templates() if t["name"] == name), name) if name else "default for the type"


DRAFT = re.compile(r"(?i)^\s*(?:please\s+)?(?:draft|write|make|create|generate|prepare|do)\s+(?:me\s+)?(?:a|an|the)?\s*"
                   r"(?:full\s+)?report\s+(?:on|about|for|of)\s+(.+?)\s*[.?!]*$")
GO = re.compile(r"(?i)^\W*(go|yes|ok(ay)?|start|sure|fine|proceed|run( it)?|default|looks good|do it)\W*$")
CANCEL = re.compile(r"(?i)^\W*(cancel|stop|no|nope|never ?mind|not now)\W*$")


def _type_of(intent) -> str:
    for letter, _, it, doc, _w in TYPES:
        if intent.intent == it and (it != "write_document" or intent.doc_type == doc):
            return letter
    return "a"


def initial(intent, text: str, papers: List[str] = ()):
    """The intent the setup starts from: a bare 'report on X' is a survey unless it says 'project'; a report on
    one paper's file is about that paper, titled with its real title."""
    if intent.intent == "project_report" and not re.search(r"(?i)\bproject\b", text):
        intent = intent.model_copy(update={"intent": "literature_survey"})
    named = [f for f in papers if f.lower() in (intent.topic or text).lower()]
    if named:
        title = ""
        try:
            from apra.reports.bibliography import read_entry
            title = read_entry(named[0]).title if len(named) == 1 else ""
        except Exception:                    # noqa: BLE001 - the file name is still a usable title
            pass
        intent = intent.model_copy(update={"papers": named, "topic": title or " and ".join(
            f.rsplit(".", 1)[0].replace("_", " ") for f in named)})
    tpl = template_in(text)                  # "a vtu mini project template report on X"
    if tpl and intent.intent in LAYOUT_INTENTS:
        intent = intent.model_copy(update={"template": tpl})
    return intent


def question(intent, papers: List[str]) -> str:
    t = _type_of(intent)
    lines = [f"Before the Report agent starts, here is the plan for the report on "
             f"'{intent.topic or intent.request[:80]}'. Reply 'go' to start, change any choice "
             "(e.g. 'b, 6 chapters, no diagrams'), or 'cancel'.", "", "1. Type:"]
    lines += [f"   {letter}) {label}" + ("   <- chosen" if letter == t else "") for letter, label, *_ in TYPES]
    scope = ", ".join(intent.papers) if intent.papers else f"all {len(papers)} indexed papers"
    length = (f"{intent.chapters} chapters" if intent.chapters else
              "full outline" if intent.outline == "full" else "Phase 1 (4 chapters)")
    lines += ["", f"2. Title: {intent.topic or intent.request[:80]}   (change with: title: <new title>)",
              f"3. Papers: {scope}   (or name them, e.g. realm.pdf, 1000.pdf)",
              f"4. Length: {length}   (literature survey / project report: 'full' or '<4-10> chapters')",
              f"5. Diagrams: {'yes' if intent.diagrams else 'no'}   ('no diagrams' leaves out the drawn figures)",
              f"6. Pictures: {intent.image_folder or 'none'}   (give a folder path to caption and include its images)"]
    if intent.intent in LAYOUT_INTENTS:
        lines.append(f"7. Template: {template_label(intent.template)}   ('template: mini project', 'major project' "
                     "or 'plain')")
    lines += ["", "More to set (front-page names, which papers to skip, your own Word template)? "
                  "Open Report Studio to go through it step by step."]
    return "\n".join(lines)


_SKIP = r"\b(?:skip|exclude|leave out|ignore|without|except|not|no|don'?t use|do not use|dont use|remove)\b[^.;\n]{0,40}?"


def skipped_papers(text: str, papers: List[str]) -> List[str]:
    """Papers the message says to leave out: 'don't use this paper realm.pdf', 'skip 1000.pdf'."""
    return [f for f in papers if re.search(_SKIP + re.escape(f), text, re.I)]


def apply(intent, reply: str, papers: List[str]) -> Tuple[Optional[object], str]:
    """(the intent with the reply's choices, a problem to ask about or ''); (None, '') when cancelled."""
    r = reply.strip()
    if CANCEL.match(r):
        return None, ""
    if GO.match(r):
        return intent, ""
    up: dict = {}
    m = re.search(r"(?i)\btitle\s*[:=]\s*(.+?)\s*(?:$|;|\n)", r)
    if m:
        up["topic"] = m.group(1).strip(" '\"")
    rest = r[:m.start()] + r[m.end():] if m else r
    pick = next(((it, doc) for _, _, it, doc, words in TYPES if re.search(rf"(?i){words}", rest)), None)
    letter = re.match(r"(?i)\s*(?:type\s*)?([a-i])\)?(?=$|[\s,;.])", rest) or \
        re.search(r"(?i)\btype\s*[:=]?\s*([a-i])\b", rest)          # 'b, 6 chapters' / 'type b' - not 'a' or 'i' in a sentence
    if pick is None and letter:
        pick = next((it, doc) for code, _, it, doc, _w in TYPES if code == letter.group(1).lower())
    if pick:
        up.update(intent=pick[0], doc_type=pick[1])
    tpl = template_in(rest)
    if tpl:
        up["template"] = tpl
    m = re.search(r"(?i)\b(\d{1,2})\s*chapters?\b", rest)
    if m:
        n = int(m.group(1))
        if not 4 <= n <= 10:
            return intent, "A report can have 4 to 10 chapters. How many should it have?"
        up.update(chapters=n, outline="full" if n > 4 else "phase1")
    elif re.search(r"(?i)\bfull\b", rest):
        up["outline"] = "full"
    elif re.search(r"(?i)\bphase ?1\b", rest):
        up["outline"] = "phase1"
    if re.search(r"(?i)\b(no|without)\s+(diagrams?|figures?|flowcharts?)\b|\bdiagrams?\s*[:=]?\s*no\b", rest):
        up["diagrams"] = False
    elif re.search(r"(?i)\b(with|add|yes)\s+diagrams?\b|\bdiagrams?\s*[:=]?\s*yes\b", rest):
        up["diagrams"] = True
    skip = skipped_papers(rest, papers)
    if skip:
        up["excluded_papers"] = list(dict.fromkeys(list(intent.excluded_papers) + skip))
    named = [f for f in papers if f.lower() in rest.lower() and f not in skip]
    if named:
        up["papers"] = named
    elif re.search(r"(?i)\ball (the |my |indexed )?papers\b", rest):
        up["papers"] = []
    m = re.search(r'(?i)"([a-z]:[\\/][^"]+)"|\b([a-z]:[\\/][^\n,;"]+)', rest)
    if m:
        folder = (m.group(1) or m.group(2)).strip()
        if not Path(folder).is_dir():
            return intent, f"I cannot find the folder {folder}. Check the path and send it again."
        up["image_folder"] = folder
    elif re.search(r"(?i)\bno (pictures|images|photos)\b", rest):
        up["image_folder"] = ""
    if not up:
        return intent, ("I did not catch a choice there. Reply 'go' to start with the plan above, a change such as "
                        "'b, 6 chapters, no diagrams', or 'cancel'.")
    return intent.model_copy(update=up), ""


def to_form(intent) -> dict:
    """A setup waiting in chat, as Report Studio's form (so 'Open Report Studio' carries on from it)."""
    return {"type": _type_of(intent), "title": intent.topic or "", "brief": intent.brief or intent.draft_brief,
            "brief_drafted": intent.brief_drafted or bool(intent.draft_brief), "chapters": intent.chapters or 4,
            "template": intent.template, "diagrams": intent.diagrams, "image_folder": intent.image_folder,
            "papers": list(intent.papers) or None, "excluded": list(intent.excluded_papers)}


def from_form(form: dict, papers: List[str]):
    """Report Studio's answers -> the report intent. ValueError (shown to the user) for a missing or bad answer."""
    from apra.schemas.plan import Intent
    row = next((t for t in TYPES if t[0] == str(form.get("type", ""))), None)
    if row is None:
        raise ValueError("Choose what kind of report to write.")
    _, label, it, doc, _ = row
    title = str(form.get("title") or "").strip()
    if len(title) < 3:
        raise ValueError("Give the report a title.")
    brief = str(form.get("brief") or "").strip()
    if (it == "project_report" or doc == "project_paper") and len(brief.split()) < 15:
        raise ValueError("A report about your project needs a brief of a few sentences: what it does, how it works, "
                         "the tools used. Write one or press 'Draft it for me'.")
    chosen = form.get("papers")
    if chosen is not None:
        chosen = [p for p in chosen if p in papers]
        if not chosen:
            raise ValueError("Pick at least one paper.")
    left_out = [p for p in papers if p not in chosen] if chosen else []
    folder = str(form.get("image_folder") or "").strip().strip('"')
    if folder and not Path(folder).is_dir():
        raise ValueError(f"I cannot find the picture folder {folder}.")
    chapters, tpl = None, ""
    if it in LAYOUT_INTENTS:
        chapters = int(form.get("chapters") or 4)
        if not 4 <= chapters <= 10:
            raise ValueError("A report can have 4 to 10 chapters.")
        tpl = str(form.get("template") or "")
        if tpl and tpl not in {t["name"] for t in templates()}:
            raise ValueError(f"There is no template named '{tpl}'.")
    changes: dict = {}
    if it == "project_report":
        studs = [{"name": str(s.get("name", "")).strip(), "usn": str(s.get("usn", "")).strip().upper()}
                 for s in form.get("students") or [] if str(s.get("name", "")).strip()]
        bad = [s["name"] for s in studs if not re.fullmatch(r"[0-9][A-Z0-9]{5,}", s["usn"])]
        if bad:
            raise ValueError(f"Add a USN for {', '.join(bad)} (for example 1AB23CS060).")
        if studs:
            changes["students"] = studs
        g = form.get("guide") or {}
        if str(g.get("name", "")).strip():
            changes["guide"] = {"name": str(g["name"]).strip(), "designation": str(g.get("designation", "")).strip(),
                                "department": str(g.get("department", "")).strip()}
    return Intent(intent=it, doc_type=doc, request=f"{label.split(' (')[0]} on '{title}'", topic=title, brief=brief,
                  brief_drafted=bool(form.get("brief_drafted")), chapters=chapters,
                  outline="full" if (chapters or 4) > 4 else "phase1", papers=chosen if left_out else [],
                  excluded_papers=left_out, continue_anyway=bool(left_out), diagrams=bool(form.get("diagrams", True)),
                  image_folder=folder, template=tpl, detail_changes=changes, method="clarification")
