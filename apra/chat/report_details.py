"""Front-matter names before a report is written: show them, read the user's changes.

    "students are Ravi K 1AB23CS010, Anu S 1AB23CS011; guide is Dr. Meena R, Associate Professor"
    -> {"students": [{"name": "Ravi K", "usn": "1AB23CS010"}, ...], "guide": {"name": "Dr. Meena R", ...}}

The result has the shape of report_profile.json, so it goes straight into Intent.detail_changes
(the report uses it and saves it for later reports).
"""
from __future__ import annotations

import re
from typing import Optional

from apra.agents.coordinator import normalize_designation, people_changes

_ROLES = r"(students?|team members?|members|guide|internal guide|project guide|coordinator|project coordinator|hod|" \
         r"head of (?:the )?department|principal)"
_SAYS = r"(?:'s)?(?: names?)?(?:\s*\([^)]{0,30}\))?\s*(?:is|are|:|=|-|to|should be|will be|as)"
# a segment runs to the next role that starts a new value ("...; guide is X", "... and Guide is X"), a new line
# or the end. A ';' alone does NOT end it: users separate students with ';' (2026-12-07: only the first of four
# students was kept).
_SEGMENT = re.compile(
    r"(?i)\b" + _ROLES + _SAYS + r"\s*(.+?)"
    r"(?=\s*(?:[;,]\s*)?(?:\band\s+)?(?:\bthe\s+)?(?:\bnew\s+)?\b" + _ROLES + _SAYS + r"|\s*\n|\s*$|"
    r"\s+(?:in|of|for|on) (?:the |my |this |that )?(?:report|cover|certificate|front page)\b)")
_DESIGNATION_TAIL = re.compile(r"(?i)[,\s]+((?:assistant|associate|asst\.?|assoc\.?)?\s*prof(?:essor)?\.?|hod|"
                               r"head of (?:the )?department|lecturer|senior lecturer)\s*$")
USN = r"\d[A-Z]{2}\d{2}[A-Z]{2,3}\d{3}"
_GO = re.compile(r"(?i)^\W*(go ahead|ok|okay|yes|yep|sure|proceed|continue|fine|looks good|all good|good|correct|"
                 r"no changes?|nothing to change|same|keep (them|it|the same|these)|use (them|these)|start)\b")
_STOP = re.compile(r"(?i)^\W*(no report|don'?t (write|generate|make)|stop|cancel|skip( the report)?|not now|later)\b")


def show(profile: dict) -> str:
    st = profile.get("students") or []
    lines = ["  Students: " + ("; ".join(f"{s.get('name')} ({s.get('usn')})" for s in st) or "none")]
    for role in ("guide", "coordinator", "hod"):
        p = profile.get(role) or {}
        if p.get("name"):
            lines.append(f"  {role.title() if role != 'hod' else 'HoD'}: {p['name']}"
                         + (f", {p['designation']}" if p.get("designation") else ""))
    if profile.get("principal"):
        lines.append(f"  Principal: {profile['principal']}")
    return "\n".join(lines)


def _students(value: str) -> list:
    pairs = re.findall(r"([A-Za-z][A-Za-z. ]{0,40}?)\s*[(,:\-]?\s*(" + USN + r")\)?", value, re.I)
    if pairs:
        return [{"name": re.sub(r"(?i)^(and|&)\s+", "", n.strip(" ,.-")).strip(), "usn": u.upper()}
                for n, u in pairs]
    names = [n.strip(" .") for n in re.split(r",|\band\b|&", value) if n.strip(" .")]
    return [{"name": n, "usn": ""} for n in names]


def _clean(value: str) -> str:
    v = value.strip(" ,;:")
    return v if re.search(r"\b[A-Z]\.$", v) else v.rstrip(". ")      # keep the period of an initial ("D.B.")


def _role_key(role: str) -> str:
    r = role.lower()
    if r.startswith(("student", "team", "member")):
        return "students"
    return "hod" if r.startswith(("hod", "head")) else r.split()[-1]


def split_designation(value: str):
    """'Dr. Komala C R, Associate Professor' or 'Dr. Komala C R professor' -> (name, designation)."""
    name, comma, designation = value.partition(",")
    if comma:
        return name.strip(), designation.strip()
    m = _DESIGNATION_TAIL.search(value)
    if m and m.start() > 0:
        return value[:m.start()].strip(" ,"), m.group(1).strip()
    return value.strip(), ""


def segments(text: str) -> list:
    """[(field, value for ReportEditor.set_detail, (start, end))]: students as 'Name USN; Name USN',
    people as 'Name, Designation'. Used by report edits after the report exists."""
    out = []
    for m in _SEGMENT.finditer(text):
        key, value = _role_key(m.group(1)), _clean(m.group(2))
        if not value:
            continue
        if key == "students":
            value = "; ".join(f"{s['name']} {s['usn']}".strip() for s in _students(value))
        else:
            name, designation = split_designation(value)
            designation = normalize_designation(designation) if designation else ""
            value = f"{name}, {designation}" if designation else name
        out.append((key, value, m.span()))
    return out


def parse(text: str, profile: dict) -> Optional[dict]:
    """None = the reply has no names (it is 'go ahead' or something else); else the changes."""
    changes: dict = {}
    people = []
    for m in _SEGMENT.finditer(text):
        role = m.group(1).lower()
        key, value = _role_key(m.group(1)), _clean(m.group(2))
        if not value:
            continue
        if key == "students":
            changes["students"] = _students(value)
            continue
        name, designation = split_designation(value)
        people.append({"role": key, "name": name, "designation": designation, "same_department": True})
    changes.update(people_changes(people, profile))
    return changes or None


def reply_kind(text: str) -> str:
    """'stop' | 'go' | 'changes' | 'other'."""
    if _STOP.search(text):
        return "stop"
    if _SEGMENT.search(text):
        return "changes"
    if _GO.search(text):
        return "go"
    return "other"
