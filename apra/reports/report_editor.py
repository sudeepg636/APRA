"""Edit a generated report after the fact (chat tools in apra/chat/report_tools.py).

Every report folder holds report_spec.json - the exact source the DOCX/PDF were rendered from. The
editor changes that spec and renders again; the language model never edits the file itself:

* front-matter details (guide, HoD, students, title ...)         deterministic
* add a flowchart / architecture / block diagram to a section   LLM fills a small JSON form, Python draws it
* add an image, remove a figure/table/section, undo             deterministic
* rewrite a section / add a new section                         LLM text, then checked: no numbers that are
                                                                not already in the section or the brief, no
                                                                citation the section did not already carry,
                                                                no talk about the drafting process

Before every change the previous spec is kept in history/, so any edit can be undone. Changes are
listed in edits.json. Text written here is NOT re-verified against the papers' facts; the edit log
says so, and evidence_trace.md still describes the original generated text.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from apra import config
from apra.reports.grounded_writer import CITE_RE, _META_RE, _validate_arch, ARCH_SCHEMA, arch_to_dot, split_sentences
from apra.utils.text import numbers_in

DETAIL_FIELDS = {
    "title": "the report title",
    "guide": "guide name", "guide_designation": "guide designation (e.g. Professor)",
    "hod": "HoD name", "principal": "principal name",
    "coordinator": "project coordinator name", "coordinator_designation": "coordinator designation",
    "students": "students as 'Name USN; Name USN' (replaces the list)",
    "academic_year": "e.g. 2026-27", "institution": "college name", "department": "department",
    "branch": "branch, e.g. CSE (IoT & CSBT)", "course_code": "e.g. BIC685", "place": "city",
}
DIAGRAM_TYPES = ("flowchart", "architecture", "block")

EDIT_SYSTEM = ("You edit one section of an engineering project report. Formal academic English, plain prose, no "
               "markdown, no headings. Keep every fact of the original that the instruction does not ask to "
               "change. Do not invent numbers, results, tools or citations. A citation tag like [2] may only be "
               "kept where the original had it. Never mention drafts, instructions or the brief.")
TEXT_SCHEMA = {"type": "object", "required": ["paragraphs"],
               "properties": {"paragraphs": {"type": "array", "minItems": 1, "maxItems": 5, "items": {"type": "string"}},
                              "bullets": {"type": "array", "maxItems": 8, "items": {"type": "string"}}}}


class EditError(ValueError):
    """A problem the user can fix (unknown section, bad value ...); the message says how."""


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _text_of(block: dict) -> str:
    t = block.get("text", "")
    if isinstance(t, list):
        return "".join(r.get("text", "") for r in t)
    if block.get("type") == "list":
        return " ".join(i if isinstance(i, str) else "".join(r.get("text", "") for r in i) for i in block["items"])
    return t or ""


# ------------------------------------------------------------------ finding reports
def list_reports(limit: int = 10) -> List[dict]:
    out = []
    root = config.REPORTS_DIR
    if not root.exists():
        return out
    for d in sorted((p for p in root.iterdir() if (p / "report_spec.json").exists()),
                    key=lambda p: (p / "report_spec.json").stat().st_mtime, reverse=True)[:limit]:
        try:
            title = json.loads((d / "report_spec.json").read_text(encoding="utf-8"))["meta"]["title"]
        except Exception:                     # noqa: BLE001 - a broken folder is just skipped
            continue
        try:
            info = json.loads((d / "report_info.json").read_text(encoding="utf-8"))
        except Exception:                     # noqa: BLE001 - reports from before 2026-12-07 have none
            info = {}
        out.append({"id": d.name, "title": title, "folder": str(d), "name": info.get("name", d.name),
                    "report_id": info.get("report_id", d.name),
                    "modified": datetime.fromtimestamp((d / "report_spec.json").stat().st_mtime).isoformat(" ", "minutes")})
    return out


def resolve_report(report_id: str = "latest") -> Path:
    rid = (report_id or "latest").strip()
    if rid.lower() in ("latest", "last", "current", ""):
        reps = list_reports(1)
        if not reps:
            raise EditError("There is no generated report yet. Write one first.")
        return Path(reps[0]["folder"])
    p = config.REPORTS_DIR / rid
    if (p / "report_spec.json").exists():
        return p
    matches = [r for r in list_reports(50) if any(rid.lower() in r[k].lower() for k in ("id", "title", "name",
                                                                                         "report_id"))]
    if len(matches) == 1:
        return Path(matches[0]["folder"])
    raise EditError(f"Report '{rid}' not found. Recent reports: " +
                    "; ".join(f"{r['id']} ({r['title']})" for r in list_reports(5)))


# ------------------------------------------------------------------ the editor
class ReportEditor:
    def __init__(self, report_id: str = "latest", llm=None, log=print):
        self.dir = resolve_report(report_id)
        self.spec_path = self.dir / "report_spec.json"
        self.data = json.loads(self.spec_path.read_text(encoding="utf-8"))
        self._llm = llm
        self.log = log
        self.formats = ["docx", "pdf"]

    # ---------------------------------------------------------------- llm + context
    @property
    def llm(self):
        if self._llm is None:
            from apra.agents.report_generation import default_llm
            self._llm = default_llm()
        return self._llm

    def context(self) -> str:
        """What the report knows about the project: brief.txt if saved, else the abstract + proposed system."""
        brief = self.dir / "brief.txt"
        if brief.exists():
            return brief.read_text(encoding="utf-8").strip()
        parts = []
        for sec in self.data["sections"]:
            if sec["kind"] == "abstract":
                parts += [_text_of(b) for b in sec["blocks"]]
        for name in ("PROPOSED SYSTEM", "SYSTEM ARCHITECTURE"):
            try:
                si, a, b = self.find(name)
                parts += [_text_of(x) for x in self.data["sections"][si]["blocks"][a:b] if x["type"] == "paragraph"]
            except EditError:
                pass
        return CITE_RE.sub("", " ".join(parts))[:3000]

    # ---------------------------------------------------------------- sections
    def headings(self) -> List[Tuple[int, int, int, str]]:
        """(section index, block index or -1 for the chapter itself, level, text)."""
        out = []
        for si, sec in enumerate(self.data["sections"]):
            if sec["kind"] in ("chapter", "abstract"):
                out.append((si, -1, 0, sec.get("title") or sec["kind"].upper()))
                for bi, b in enumerate(sec["blocks"]):
                    if b["type"] == "heading":
                        out.append((si, bi, b["level"], b["text"]))
        return out

    def numbers(self) -> dict:
        """(section index, heading block index) -> "1.11", as the renderer numbers headings (analysis.py)."""
        out, ch = {}, 0
        for si, sec in enumerate(self.data["sections"]):
            if sec["kind"] != "chapter":
                continue
            ch += 1
            out[(si, -1)] = str(ch)
            n1 = n2 = n3 = 0
            for bi, b in enumerate(sec["blocks"]):
                if b["type"] != "heading" or not b.get("numbered", True):
                    continue
                if b["level"] == 1:
                    n1 += 1; n2 = n3 = 0
                elif b["level"] == 2:
                    n2 += 1; n3 = 0
                else:
                    n3 += 1
                out[(si, bi)] = ".".join(str(x) for x in (ch, n1, n2, n3)[:b["level"] + 1] if x)
        return out

    def find(self, name: str) -> Tuple[int, int, int]:
        """-> (section index, first block, end block) of a chapter or heading; the range is the heading's
        own content up to the next heading of the same or a higher level."""
        heads = self.headings()
        num = re.match(r"(?i)^\s*(?:chapter|section|sub-?section)?\s*(\d+(?:\.\d+)+)\b", name or "")
        if num:                                     # "1.11" / "section 1.11 Organization...": the number decides
            label = self.numbers()
            hits = [h for h in heads if label.get((h[0], h[1])) == num.group(1)]
            if not hits:
                raise EditError(f"No section numbered {num.group(1)}. " + self._names())
            heads = hits
        q = _norm(re.sub(r"(?i)^\s*(chapter\s*:?\s*|section\s+)?\d*(\.\d+)*\s*", "", name or ""))
        if num and not q:
            q = _norm(heads[0][3])
        if not q:
            raise EditError("Which section? " + self._names())
        exact = [h for h in heads if _norm(h[3]) == q]
        part = [h for h in heads if q in _norm(h[3])]
        hits = exact or part
        if len(hits) != 1:
            raise EditError((f"'{name}' matches {len(hits)} sections: {[h[3] for h in hits][:6]}. " if hits else
                             f"No section called '{name}'. ") + self._names())
        si, bi, level, _ = hits[0]
        blocks = self.data["sections"][si]["blocks"]
        if bi == -1:
            return si, 0, len(blocks)
        end = next((j for j in range(bi + 1, len(blocks))
                    if blocks[j]["type"] == "heading" and blocks[j]["level"] <= level), len(blocks))
        return si, bi + 1, end

    def _names(self) -> str:
        return "Sections: " + ", ".join(h[3].title() if h[3].isupper() else h[3] for h in self.headings())

    def outline(self) -> str:
        m = self.data["meta"]
        lines = [f"Report {self.dir.name}: {m['title']}", f"Folder: {self.dir}"]
        g = m.get("guide") or {}
        lines.append("Guide: " + (f"{g.get('name')} ({g.get('designation')})" if g else "not set") +
                     f" | HoD: {(m.get('hod') or {}).get('name', 'not set')} | Principal: {m.get('principal') or 'not set'}")
        st = m.get("students") or []
        lines.append("Students: " + ("; ".join(f"{s['name']} {s['usn']}" for s in st) or "none (no cover page)"))
        for si, bi, level, text in self.headings():
            blocks = self.data["sections"][si]["blocks"]
            if bi == -1:
                lines.append(("" if self.data["sections"][si]["kind"] == "abstract" else "CHAPTER: ") + text)
                continue
            _, a, b = si, bi + 1, next((j for j in range(bi + 1, len(blocks)) if blocks[j]["type"] == "heading"),
                                       len(blocks))
            items = [f"{x['type']}: {x.get('caption', '')}" for x in blocks[a:b] if x["type"] in ("figure", "diagram", "table")]
            n_par = sum(x["type"] in ("paragraph", "list") for x in blocks[a:b])
            lines.append("  " * level + f"- {text} ({n_par} paragraphs" + (f"; {', '.join(items)}" if items else "") + ")")
        return "\n".join(lines)

    # ---------------------------------------------------------------- saving + rendering
    def _checkpoint(self, what: str) -> None:
        hist = self.dir / "history"
        hist.mkdir(exist_ok=True)
        n = len(list(hist.glob("spec_*.json"))) + 1
        shutil.copy2(self.spec_path, hist / f"spec_{n:03d}.json")
        log_path = self.dir / "edits.json"
        edits = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else []
        edits.append({"at": datetime.now().isoformat(timespec="seconds"), "change": what,
                      "backup": f"history/spec_{n:03d}.json"})
        log_path.write_text(json.dumps(edits, indent=1, ensure_ascii=False), encoding="utf-8")

    def save_and_render(self, what: str, formats: Optional[List[str]] = None) -> str:
        from report_agent.export import export_all, safe_stem
        from report_agent.spec import ReportSpec
        spec = ReportSpec.model_validate(self.data)          # refuse to save a spec that would not render
        self._checkpoint(what)
        self.spec_path.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        old = [p for p in self.dir.glob("*.docx")]
        stem = old[0].stem if old else safe_stem(spec.meta.title)
        files, warnings = export_all(spec, self.dir, formats=formats or self.formats, base_dir=self.dir, stem=stem)
        bad = [w for w in warnings if "diagram" in w.lower() or "failed" in w.lower()]
        return (f"{what}. Saved: " + ", ".join(str(p) for p in files.values())
                + (f". Warnings: {'; '.join(bad[:3])}" if bad else ""))

    def undo(self) -> str:
        hist = sorted((self.dir / "history").glob("spec_*.json")) if (self.dir / "history").exists() else []
        if not hist:
            raise EditError("Nothing to undo for this report.")
        last = hist[-1]
        self.data = json.loads(last.read_text(encoding="utf-8"))
        last.unlink()
        from report_agent.export import export_all
        from report_agent.spec import ReportSpec
        spec = ReportSpec.model_validate(self.data)
        self.spec_path.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        stem = next(iter(self.dir.glob("*.docx")), None)
        files, _ = export_all(spec, self.dir, formats=self.formats, base_dir=self.dir,
                              stem=stem.stem if stem else None)
        log_path = self.dir / "edits.json"
        edits = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else []
        undone = edits.pop()["change"] if edits else "last change"
        log_path.write_text(json.dumps(edits, indent=1, ensure_ascii=False), encoding="utf-8")
        return f"Undone: {undone}. Saved: " + ", ".join(str(p) for p in files.values())

    # ---------------------------------------------------------------- front-matter details
    def set_detail(self, field: str, value: str) -> str:
        f = field.strip().lower().replace(" ", "_").replace("-", "_")
        f = {"guide_name": "guide", "hod_name": "hod", "students_list": "students", "year": "academic_year",
             "college": "institution", "report_title": "title", "name_of_guide": "guide"}.get(f, f)
        if f not in DETAIL_FIELDS:
            raise EditError(f"Unknown detail '{field}'. Choose one of: {', '.join(DETAIL_FIELDS)}")
        value = value.strip()
        if not value:
            raise EditError("Give the new value.")
        m = self.data["meta"]
        dept = m.get("department", "")
        if f in ("guide", "hod", "coordinator"):
            cur = m.get(f) or {"designation": "Professor" if f == "guide" else "", "department": dept}
            name, _, desig = value.partition(",")       # "Dr. X, Associate Professor"
            m[f] = {**cur, "name": name.strip()}
            if desig.strip():
                m[f]["designation"] = desig.strip()
        elif f in ("guide_designation", "coordinator_designation"):
            who = f.split("_")[0]
            if not m.get(who):
                raise EditError(f"Set the {who}'s name first.")
            m[who]["designation"] = value
        elif f == "students":
            studs = []
            for part in re.split(r"[;\n]+", value):
                mm = re.match(r"\s*(.+?)[\s,:(-]+([0-9][A-Z0-9]{5,})\)?\s*$", part.strip(), re.I)
                if not mm:
                    raise EditError(f"Could not read '{part.strip()}'. Write students as 'Name USN; Name USN'.")
                studs.append({"name": mm.group(1).strip(), "usn": mm.group(2).upper()})
            m["students"] = studs
        else:
            m[f] = value
        return self.save_and_render(f"Changed {DETAIL_FIELDS[f].split(' (')[0]} to '{value}'")

    def items(self) -> List[dict]:
        """Figures and tables in order, numbered per chapter as VTU layouts show them (Figure 3.1, Table 2.1)."""
        out, ch = [], 0
        for sec in self.data["sections"]:
            ch += sec["kind"] == "chapter"
            nf = nt = 0
            for b in sec.get("blocks", []):
                if b["type"] == "gallery":              # each photo is a figure: Figure G.1 ...
                    for it in b.get("items", []):
                        nf += 1
                        out.append({"label": f"Figure G.{nf}", "kind": "photo", "caption": it.get("caption", ""),
                                    "block": it})
                    continue
                if b["type"] in ("figure", "diagram"):
                    nf += 1
                    kind, n = "Figure", nf
                elif b["type"] == "table" and b.get("caption"):
                    nt += 1
                    kind, n = "Table", nt
                else:
                    continue
                label = (f"{kind} {ch}.{n}" if sec["kind"] == "chapter"
                         else f"{kind} in {sec.get('title') or sec['kind'].title()}")
                out.append({"label": label, "kind": b["type"], "caption": b.get("caption", ""), "block": b})
        return out

    def set_caption(self, item: str, caption: str) -> str:
        """item: 'Figure 3.1' / 'table 2.1', or words of the current caption ('the login page image')."""
        return self.save_and_render(self._caption(item, caption))

    def set_captions(self, pairs: List[Tuple[str, str]]) -> str:
        """Several captions in one message: one render, one undo step."""
        return self.save_and_render("; ".join(self._caption(i, c) for i, c in pairs))

    def _caption(self, item: str, caption: str) -> str:
        caption = caption.strip().strip("'\"")
        if not caption:
            raise EditError("Give the new caption.")
        its = self.items()
        m = re.match(r"(?i)\s*(fig(?:ure)?s?\.?|tables?)\s*(?:no\.?\s*)?([0-9g]+\.\d+)\b", item)
        if m:
            kind = "Table" if m.group(1).lower().startswith("t") else "Figure"
            hits = [i for i in its if i["label"] == f"{kind} {m.group(2).upper()}"]
        else:
            words = _norm(re.sub(r"(?i)\b(the|a|an|of|image|picture|photo|screenshot|figure|fig|diagram|table|"
                                 r"caption)\b", " ", item.strip("'\""))).split()
            hits = [i for i in its if words and all(w in _norm(i["caption"]) for w in words)]
            exact = [i for i in hits if _norm(i["caption"]) == " ".join(words)]
            hits = exact or hits
        if len(hits) != 1:
            listing = "; ".join(f"{i['label']}: {i['caption']}" for i in its) or "none"
            raise EditError(f"{'No' if not hits else 'More than one'} figure or table matches '{item}'. "
                            f"They are: {listing}")
        old = hits[0]["block"].get("caption", "")
        hits[0]["block"]["caption"] = caption
        return f"Changed the caption of {hits[0]['label']} from '{old}' to '{caption}'"

    FONT_TARGETS = {"chapter": "chapter titles", "h1": "headings", "h2": "sub-headings", "h3": "minor headings",
                    "body": "body text", "caption": "captions", "table": "table text"}

    def fonts(self) -> List[dict]:
        """The text sizes this report uses: the template's, changed by any this report sets."""
        from report_agent.presets import load_preset
        styles = load_preset(self.data.get("preset") or "vtu_mini_project").get("styles", {})
        own = self.data.get("style_overrides") or {}
        return [{"key": k, "label": label, "size": (own.get(k) or {}).get("size_pt") or styles.get(k, {}).get("size_pt"),
                 "template": styles.get(k, {}).get("size_pt")} for k, label in self.FONT_TARGETS.items()]

    def set_fonts(self, sizes: dict) -> str:
        """sizes: {"body": 13, "h1": "+1", ...}; a size equal to the template's drops this report's own size."""
        now = {f["key"]: f for f in self.fonts()}
        own = self.data.setdefault("style_overrides", {})
        done = []
        for key, val in sizes.items():
            if key not in self.FONT_TARGETS:
                raise EditError(f"Unknown text '{key}'. Choose from: {', '.join(self.FONT_TARGETS.values())}.")
            cur = float(now[key]["size"] or 12)
            size = cur + float(val) if isinstance(val, str) and val[:1] in "+-" else float(val)
            if not 8 <= size <= 28:
                raise EditError(f"{size:g} pt is outside 8-28 pt for {self.FONT_TARGETS[key]}.")
            st = own.setdefault(key, {})
            if now[key]["template"] is not None and size == float(now[key]["template"]):
                st.pop("size_pt", None)
            else:
                st["size_pt"] = size
            if not st:
                own.pop(key)
            done.append(f"{self.FONT_TARGETS[key]} {size:g} pt")
        if not own:
            self.data.pop("style_overrides", None)
        if not done:
            raise EditError("Which text, and what size? For example: 'body text 13 pt, headings 15 pt'.")
        return self.save_and_render("Text sizes: " + ", ".join(done))

    def page_border(self, mode: str) -> str:
        """off: no page border; on: the template's border again; front: border on the front pages only."""
        page = self.data.setdefault("page_overrides", {})
        if mode == "off":
            page.pop("border_sections", None)
            page["border"] = {"style": "nil"}
            what = "Removed the page borders"
        elif mode == "front":
            page.pop("border", None)
            page["border_sections"] = "front"
            what = "Page borders now only on the front pages (cover to contents)"
        elif mode == "on":
            page.pop("border", None)
            page.pop("border_sections", None)
            what = "Page borders back as the template draws them"
        else:
            raise EditError("Say 'remove the page borders', 'put the borders back' or 'borders only on the front pages'.")
        if not page:
            self.data.pop("page_overrides")
        return self.save_and_render(what)

    PEOPLE = ("guide", "hod", "coordinator", "principal")

    def people(self) -> List[str]:
        """Every name on the front pages: the students, then the guide, HoD, coordinator, principal."""
        m = self.data["meta"]
        names = [s.get("name", "") for s in m.get("students") or []]
        for f in self.PEOPLE:
            v = m.get(f)
            names.append(v.get("name", "") if isinstance(v, dict) else str(v or ""))
        return [n for n in names if n.strip()]

    def rename(self, old: str, new: str) -> str:
        """'change the student name from Rahul Nair to Devamsh K': that one person, USN / designation kept."""
        m, key, hits = self.data["meta"], _norm(old), []
        new = new.strip().strip("'\"")
        if not new:
            raise EditError("Give the new name.")
        for s in m.get("students") or []:
            if _norm(s.get("name", "")) == key:
                s["name"] = new
                hits.append("student")
        for f in self.PEOPLE:
            v = m.get(f)
            if isinstance(v, dict) and _norm(v.get("name", "")) == key:
                v["name"] = new
                hits.append(f)
            elif isinstance(v, str) and _norm(v) == key:
                m[f] = new
                hits.append(f)
        if not hits:
            raise EditError(f"No one named '{old}' is on the front pages. Names there: "
                            f"{', '.join(self.people()) or 'none yet'}.")
        return self.save_and_render(f"Changed {old} to {new} ({', '.join(hits)})")

    # ---------------------------------------------------------------- figures
    def _new_id(self, prefix: str) -> str:
        used = {b.get("id") for s in self.data["sections"] for b in s.get("blocks", [])}
        n = 1
        while f"{prefix}_edit_{n}" in used:
            n += 1
        return f"{prefix}_edit_{n}"

    def _insert(self, section: str, block: dict, position: str = "end") -> str:
        si, a, b = self.find(section)
        blocks = self.data["sections"][si]["blocks"]
        at = a if position == "start" else b
        if a == 0 and position == "end":            # a whole chapter: before its closing "Summary", if any
            last = max((i for i, x in enumerate(blocks) if x["type"] == "heading" and x["level"] == 1), default=None)
            if last is not None and _norm(blocks[last]["text"]) == "summary":
                at = last
        blocks.insert(at, block)
        prev = max((i for i in range(at) if blocks[i]["type"] == "heading"), default=None)
        return blocks[prev]["text"] if prev is not None else self.data["sections"][si].get("title", "")

    def save_profile(self) -> str:
        """Copy this report's front-matter details into report_profile.json (used by new reports)."""
        from apra.agents.report_generation import PROFILE_PATH
        prof = json.loads(PROFILE_PATH.read_text(encoding="utf-8")) if PROFILE_PATH.exists() else {}
        keys = [k for k in DETAIL_FIELDS if k != "title" and not k.endswith("_designation")]
        for k in keys:
            if self.data["meta"].get(k):
                prof[k] = self.data["meta"][k]
        PROFILE_PATH.write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
        return f"Saved this report's details ({', '.join(k for k in keys if self.data['meta'].get(k))}) for future reports."

    def _label(self, si: int, a: int) -> str:
        blocks = self.data["sections"][si]["blocks"]
        if a > 0 and blocks[a - 1]["type"] == "heading":
            return blocks[a - 1]["text"]
        return self.data["sections"][si].get("title", "")

    def add_diagram(self, section: str, description: str, diagram_type: str = "flowchart",
                    caption: str = "") -> str:
        kind = diagram_type.strip().lower()
        kind = {"flow": "flowchart", "flow chart": "flowchart", "process": "flowchart", "activity": "flowchart",
                "arch": "architecture", "system architecture": "architecture", "data flow": "block",
                "dfd": "block", "block diagram": "block", "component": "block"}.get(kind, kind)
        if kind not in DIAGRAM_TYPES:
            raise EditError(f"Diagram type must be one of {DIAGRAM_TYPES}.")
        self.find(section)                                  # fail before spending an LLM call
        from report_agent.drafting import FLOW_SCHEMA, _validate_steps
        from apra.reports.grounded_writer import FIGURE_SYSTEM
        ctx = f"Project: {self.data['meta']['title']}\nAbout the project:\n{self.context()}\n\n"
        want = description.strip() or f"the main process of the system for section {section}"
        if kind == "flowchart":
            user = (ctx + f"Draw a flowchart of: {want}.\nList the steps in order, one short step per item (2-6 "
                    "words). First 'Start', last 'End'. For a decision write a question and its branches, e.g. "
                    "'Anomaly detected? yes->Raise alert, no->Capture packets'. Branch targets must be the exact "
                    "text of another step.")
            d = self.llm.chat_json(FIGURE_SYSTEM, user, FLOW_SCHEMA, _validate_steps)
            block = {"type": "diagram", "id": self._new_id("fig"), "caption": caption or f"Flowchart: {want}"[:90],
                     "steps": d["steps"], "width_cm": 11.0}
        else:
            layer_hint = ("layers such as 'Capture', 'Processing', 'Detection', 'Presentation'" if kind == "architecture"
                          else "groups such as 'Input', 'Processing', 'Output'")
            user = (ctx + f"Draw a {'system architecture' if kind == 'architecture' else 'block / data-flow'} diagram "
                    f"of: {want}.\nGive 4-9 components (short names, 1-4 words, each with a layer: {layer_hint}) "
                    "and the data flows between them (from, to, a 1-3 word label).")
            d = self.llm.chat_json(FIGURE_SYSTEM, user, ARCH_SCHEMA, _validate_arch)
            block = {"type": "diagram", "id": self._new_id("fig"), "engine": "graphviz", "source": arch_to_dot(d),
                     "caption": caption or (f"{'Architecture' if kind == 'architecture' else 'Block diagram'}: {want}")[:90],
                     "width_cm": 15.0}
        where = self._insert(section, block)
        return self.save_and_render(f"Added a {kind} ('{block['caption']}') to {where}")

    def add_image(self, section: str, image_path: str, caption: str) -> str:
        p = Path(image_path.strip().strip('"'))
        if not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp", ".gif"):
            raise EditError(f"Image not found or not a picture: {p}")
        if not caption.strip():
            raise EditError("Give a caption for the image.")
        dest = self.dir / "images"
        dest.mkdir(exist_ok=True)
        target = dest / p.name
        if p.resolve() != target.resolve():
            shutil.copy2(p, target)                         # the report folder keeps its own copy
        block = {"type": "figure", "id": self._new_id("img"), "caption": caption.strip(), "path": str(target),
                 "width_cm": 14.0}
        where = self._insert(section, block)
        return self.save_and_render(f"Added image '{caption.strip()}' to {where}")

    def remove(self, section: str, item: str = "") -> str:
        """item = part of a figure/table caption, or empty to remove the whole section (heading + content)."""
        si, a, b = self.find(section)
        blocks = self.data["sections"][si]["blocks"]
        if item.strip():
            q = _norm(item)
            hits = [i for i in range(a, b) if blocks[i]["type"] in ("figure", "diagram", "table")
                    and (q in _norm(blocks[i].get("caption") or "") or q in ("figure", "table", "diagram", "image")
                         and blocks[i]["type"] in {"figure": ("figure", "diagram"), "image": ("figure",),
                                                   "diagram": ("diagram",), "table": ("table",)}[q])]
            if len(hits) != 1:
                items = [blocks[i].get("caption") for i in range(a, b) if blocks[i]["type"] in ("figure", "diagram", "table")]
                raise EditError(f"{'No' if not hits else 'More than one'} item matching '{item}' in this section. "
                                f"Items there: {items or 'none'}")
            cap = blocks[hits[0]].get("caption")
            del blocks[hits[0]]
            return self.save_and_render(f"Removed '{cap}' from {self._label(si, a)}")
        if a == 0:                                          # a whole chapter
            title = self.data["sections"][si].get("title")
            del self.data["sections"][si]
            return self.save_and_render(f"Removed chapter {title}")
        title = blocks[a - 1]["text"]
        del blocks[a - 1:b]
        return self.save_and_render(f"Removed section {title}")

    def remove_items(self, labels: List[str]) -> str:
        """'Table 2.2', 'Figure 3.1': numbered figures/tables, all removed in one render and one undo step."""
        its, gone = {i["label"].lower(): i for i in self.items()}, []
        for lab in labels:
            it = its.get(re.sub(r"(?i)^fig(?:ure)?\.?\s*", "figure ", lab.strip()).lower())
            if not it:
                raise EditError(f"No {lab} in this report. Figures and tables: "
                                + "; ".join(f"{i['label']}: {i['caption']}" for i in its.values()))
            gone.append(it)
        for it in gone:                             # by identity: numbers shift once one is removed
            for sec in self.data["sections"]:
                for b in sec.get("blocks", []):
                    if it["kind"] == "photo" and b["type"] == "gallery" and it["block"] in b.get("items", []):
                        b["items"] = [x for x in b["items"] if x is not it["block"]]
                if "blocks" in sec:
                    sec["blocks"] = [b for b in sec["blocks"] if b is not it["block"]]
        return self.save_and_render("Removed " + ", ".join(f"{i['label']} ('{i['caption']}')" for i in gone))

    def table_to_text(self, label: str, form: str = "bullets") -> str:
        """'Table 2.3' as bullet points (one per row) or one paragraph: the table's own words, no model, so
        nothing new is claimed. Each row reads 'first cell – Header: value; Header: value.'"""
        hit = [i for i in self.items() if i["label"].lower() == label.strip().lower() and i["kind"] == "table"]
        if not hit:
            raise EditError(f"No {label} in this report. Tables: "
                            + "; ".join(f"{i['label']}: {i['caption']}" for i in self.items() if i["kind"] == "table"))
        b = hit[0]["block"]
        head = [str(h) for h in b.get("header") or []]

        def text(x) -> str:                   # a cell: plain text, a run {"text": ...} or a list of runs
            return x if isinstance(x, str) else text(x.get("text", "")) if isinstance(x, dict) else \
                "".join(text(y) for y in x) if isinstance(x, list) else str(x or "")

        def cell(x) -> str:
            return re.sub(r"\s+", " ", text(x)).strip().rstrip(".")
        rows = [[cell(x) for x in r] for r in b.get("rows") or []]
        lines = [(r[0] + (" – " if len(r) > 1 else "")
                  + "; ".join(f"{h}: {v}" for h, v in zip(head[1:], r[1:]) if v) + ".") for r in rows if any(r)]
        if not lines:
            raise EditError(f"{label} has no rows to turn into text.")
        new = ({"type": "paragraph", "text": " ".join(lines)} if form == "paragraph"
               else {"type": "list", "ordered": False, "items": lines})
        for sec in self.data["sections"]:
            if "blocks" in sec:
                sec["blocks"] = [new if x is b else x for x in sec["blocks"]]
        return self.save_and_render(f"Turned {label} ('{hit[0]['caption']}') into "
                                    + ("a paragraph" if form == "paragraph" else f"{len(lines)} bullet points"))

    # ---------------------------------------------------------------- text
    def _check_text(self, data: dict, old_text: str) -> Tuple[List[str], List[str], List[Tuple[str, str]]]:
        allowed_nums = set(numbers_in(old_text + " " + self.context() + " " + self.data["meta"]["title"]))
        allowed_tags = {m.group(0) for m in CITE_RE.finditer(old_text)}
        dropped: List[Tuple[str, str]] = []

        def ok(s: str) -> bool:
            if _META_RE.search(s):
                dropped.append((s, "talks about the drafting process")); return False
            bad_tags = [m.group(0) for m in CITE_RE.finditer(s) if m.group(0) not in allowed_tags]
            if bad_tags:
                dropped.append((s, f"citation {bad_tags[0]} was not in the original section")); return False
            bad = [n for n in numbers_in(CITE_RE.sub("", s)) if n not in allowed_nums]
            if bad:
                dropped.append((s, f"number {bad[0]} is not in the original text or the project details")); return False
            return True

        paras = [" ".join(x for x in split_sentences(p) if ok(x)) for p in data.get("paragraphs", [])]
        bullets = [b for b in data.get("bullets", []) or [] if all(ok(x) for x in split_sentences(b))]
        return [p for p in paras if len(p.split()) >= 8], bullets, dropped

    def _text_blocks(self, paras: List[str], bullets: List[str]) -> List[dict]:
        out = [{"type": "paragraph", "text": p} for p in paras]
        if bullets:
            out.append({"type": "list", "items": bullets})
        return out

    def rewrite_section(self, section: str, instruction: str) -> str:
        si, a, b = self.find(section)
        blocks = self.data["sections"][si]["blocks"]
        text_idx = [i for i in range(a, b) if blocks[i]["type"] in ("paragraph", "list")]
        old = "\n\n".join(_text_of(blocks[i]) for i in text_idx)
        if not old.strip():
            raise EditError("That section has no text to rewrite; use add_report_section to write new text.")
        user = (f"Project: {self.data['meta']['title']}\nAbout the project:\n{self.context()}\n\n"
                f"Section: {self._label(si, a)}\nOriginal text:\n{old}\n\nInstruction: {instruction.strip()}\n"
                "Return the new text of the section as 1-5 paragraphs (and 'bullets' only if a list is natural).")
        data = self.llm.chat_json(EDIT_SYSTEM, user, TEXT_SCHEMA)
        paras, bullets, dropped = self._check_text(data, old)
        if not paras and not bullets:
            raise EditError("The rewrite did not pass the checks, the old text was kept. Reasons: "
                            + "; ".join(r for _, r in dropped[:3]))
        new = self._text_blocks(paras, bullets)
        out: List[dict] = []
        for i, blk in enumerate(blocks):        # new text where the old text started; figures/tables stay
            if i == text_idx[0]:
                out += new
            if i not in text_idx:
                out.append(blk)
        self.data["sections"][si]["blocks"] = out
        note = f" ({len(dropped)} sentence(s) dropped by the checks)" if dropped else ""
        return self.save_and_render(f"Rewrote {self._label(si, a)}{note}")

    def add_section(self, after_section: str, heading: str, instruction: str) -> str:
        si, a, b = self.find(after_section)
        blocks = self.data["sections"][si]["blocks"]
        level = blocks[a - 1]["level"] if a > 0 and blocks[a - 1]["type"] == "heading" else 1
        if not heading.strip():
            raise EditError("Give the new section's heading.")
        user = (f"Project: {self.data['meta']['title']}\nAbout the project:\n{self.context()}\n\n"
                f"Write a new report section titled '{heading.strip()}'. {instruction.strip()}\n"
                "About 150-250 words as 1-3 paragraphs (and 'bullets' only if a list is natural). Describe only "
                "this project; general background is fine, invented results are not.")
        data = self.llm.chat_json(EDIT_SYSTEM, user, TEXT_SCHEMA)
        paras, bullets, dropped = self._check_text(data, "")
        if not paras and not bullets:
            raise EditError("No text passed the checks: " + "; ".join(r for _, r in dropped[:3]))
        title = heading.strip() if level >= 2 else heading.strip().upper()
        new = [{"type": "heading", "level": level, "text": title}] + self._text_blocks(paras, bullets)
        blocks[b:b] = new
        return self.save_and_render(f"Added section '{heading.strip()}' after {self._label(si, a)}")
