"""Stage X4: a PPTX deck from a finished report, filled into a ppt-master slide template.

No model: every slide comes from the report's own spec (chapters, headings, lists, paragraphs, figures,
tables, references) and the papers' bibliography. A template is a folder in config.SLIDE_TEMPLATES_DIR:
exports/<name>_template_preview.pptx (its Layouts plus one sample slide per Layout, whose text runs carry
each slot's font, size, colour and alignment) and fill.json (title case, table colours, literature columns).
Every template uses the same Layout names and slot indices, so one plan fills any of them."""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional

from apra import config

COVER, AGENDA, CHAPTER = "APRA Cover", "APRA Agenda", "APRA Chapter Divider"
BULLETS, BULLETS_FIG, FIGURE = "APRA Bullets", "APRA Bullets and Figure", "APRA Full Figure"
TABLE, LIT, REFS, END = "APRA Table", "APRA Literature Survey Table", "APRA References", "APRA Thank You"
TITLE = 0                                        # python-pptx's idx for the title placeholder
MAX_BULLETS = 5                                  # a 10-15 slide review deck: short points only
BULLET_CHARS = 130
MAX_LIT_SLIDES = 2
TABLE_ROWS = 7
# (slide title, section headings it is made from, kind): bullets; "lit"; "figure" (one picture); "table" (one
# table, else bullets); a tuple = the headings whose first figure goes beside the bullets. Missing: no slide.
OUTLINE = [
    ("Introduction", [r"problem statement", r"motivation", r"^(overview|introduction|background)"], "bullets"),
    ("Objectives and Scope", [r"objectives?", r"\baim\b", r"scope"], "bullets"),
    ("Literature Survey", [], "lit"),
    ("Proposed System", [r"research gaps?", r"proposed (system|solution|method|approach|model|framework)"],
     "bullets"),
    ("System Architecture", [r"system architecture", r"architecture", r"system design"],
     (r"system architecture", r"architecture", r"block diagram")),
    ("Methodology", [r"module description", r"methodology", r"working|workflow", r"implementation", r"approach",
                     r"algorithms?"],
     (r"flow ?chart", r"data flow", r"workflow")),
    ("Technology Stack", [r"technology stack", r"software requirements", r"tools", r"technolog",
                          r"hardware requirements"], "table"),
    ("Results", [r"screenshots?", r"results?", r"outputs?", r"evaluation", r"testing|test cases?",
                 r"experiments?", r"performance", r"implementation"], "figure"),
    ("Advantages and Limitations", [r"advantages", r"limitations", r"benefits", r"drawbacks"], "bullets"),
    ("Conclusion and Future Work", [r"^conclusions?", r"future (work|enhancements?|scope)"], "bullets"),
]
_SMALL = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with", "vs"}
_WORDS = {"use", "aim", "key", "how", "why", "new", "our", "all", "not", "can", "may", "its", "two", "one", "set",
          "run", "end", "top", "low", "web", "app", "map", "log", "out", "way", "own"}     # short words, not acronyms
_SKIP_TABLES = re.compile(r"(?i)^(abbreviation|ref|value)")     # abbreviations; survey matrix; reported numbers


def templates() -> List[str]:
    return sorted(d.name for d in config.SLIDE_TEMPLATES_DIR.iterdir()
                  if d.is_dir() and any((d / "exports").glob("*_template_preview.pptx")))


def pick_template(text: str) -> str:
    """The template the message names ('apra_final', 'the final template'), else the default."""
    low = text.lower()
    for t in templates():
        short = t.split("_")[-1]
        if t in low or re.search(rf"\b{short}\b (template|style|theme|design|look)", low) \
                or re.search(rf"\b(template|style|theme|design)\s+{short}\b", low):
            return t
    return config.DEFAULT_SLIDE_TEMPLATE


# ------------------------------------------------------------------ text helpers
def _plain(item) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return _plain(item.get("text", ""))
    if isinstance(item, list):
        return "".join(_plain(x) for x in item)
    return str(item or "")


def _short(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


_CLAUSE_END = re.compile(r"(?:,|;|:| –| -| —)\s+|\s+(?=(?:which|where|while|because|whereas|so that|such as|"
                         r"including|by|using|through|with|within|without|for|from|across|into|that|and|in|on|"
                         r"to|via|under|over|between|against|than|despite|after|before)\b)")


def _point(text: str, n: int) -> str:
    """A slide point of at most n characters: whole, else up to the last clause break that keeps most of it
    ('RAG combines a retriever with a generator, which ...' -> 'RAG combines a retriever with a generator.');
    a cut word with '…' only when no clause break fits."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= n:
        return text
    cuts = [m.start() for m in _CLAUSE_END.finditer(text) if n // 2 <= m.start() <= n - 1]
    if cuts:
        return text[:cuts[-1]].rstrip(" ,;:–—-") + "."
    return _short(text, n)


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s+(?=[A-Z(\[])", re.sub(r"\s+", " ", text).strip())[0]


def _case(text: str, how: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if how == "upper":
        return text.upper()
    if not text.isupper():
        return text
    words = text.split(" ")                       # ALL-CAPS report heading -> Title Case, short acronyms kept
    return " ".join(w.lower() if i and w.lower() in _SMALL
                    else w if (len(w) <= 3 or re.search(r"\d|&", w)) and w.lower() not in _SMALL | _WORDS
                    else w.capitalize() for i, w in enumerate(words))


def _walk(blocks):
    for b in blocks or []:
        yield b
        for k in ("blocks", "children"):
            if isinstance(b.get(k), list):
                yield from _walk(b[k])


def _pack(items: List[str], cap) -> List[List[str]]:
    """Bullets into slides: each bullet takes ceil(len / chars per line) lines of the slot's line budget."""
    per_line, lines = cap
    out, cur, used = [], [], 0
    for it in items:
        need = max(1, math.ceil(len(it) / per_line))
        if cur and used + need > lines:
            out.append(cur)
            cur, used = [], 0
        cur.append(it)
        used += need
    return out + [cur] if cur else out


# ------------------------------------------------------------------ plan (template-independent)
def _logos(spec: dict) -> Dict[int, str]:
    meta, out = spec.get("meta", {}), {}
    try:
        from report_agent.frontmatter import _logo
        from report_agent.presets import load_preset
        preset = load_preset(spec.get("preset") or "")
        for idx, key, default in ((1, "university", "vtu_emblem.png"), (2, "college", "college_logo.png")):
            p = _logo(meta.get(f"logo_{key}"), default, preset, key)
            if p and Path(p).is_file():
                out[idx] = p
    except Exception:  # noqa: BLE001 - no logo is fine: the slot is removed
        pass
    return out


def _figure_path(block: dict, report_dir: Path) -> Optional[str]:
    if block["type"] == "diagram":
        hit = sorted(report_dir.glob(f"diagrams/{block.get('id')}*.png"))
        return str(hit[0]) if hit else None
    p = Path(block.get("path") or "")
    if p.is_file():
        return str(p)
    moved = config.ROOT_DIR / "images" / p.name          # report written on another PC / folder
    return str(moved) if p.name and moved.is_file() else None


def _literature(spec: dict, papers: List[str]) -> List[dict]:
    """One row per paper: title/authors/year from the bibliography, methodology and drawbacks from the
    report's survey matrix, improvements from its research-gaps table ('how the proposed system addresses it')."""
    from apra.reports.bibliography import references
    tables = [b for s in spec.get("sections", []) for b in _walk(s.get("blocks")) if b["type"] == "table"]

    def col(header, word):
        return next((i for i, h in enumerate(header) if word in str(h).lower()), None)

    def by_ref(t, ref_col):
        out = {}
        for r in t["rows"]:
            n = re.sub(r"\D", "", str(r[ref_col])) if ref_col is not None and ref_col < len(r) else ""
            out.setdefault(n, []).append(r)
        return out

    matrix = next((t for t in tables if col(t["header"], "methodolog") is not None
                   and col(t["header"], "ref") is not None), None)
    gaps = next((t for t in tables if col(t["header"], "address") is not None), None)
    mrows = by_ref(matrix, col(matrix["header"], "ref")) if matrix else {}
    grows = by_ref(gaps, col(gaps["header"], "ref")) if gaps else {}
    rows = []
    for i, e in enumerate(references(papers), 1):
        m = (mrows.get(str(i)) or [[]])[0]
        mi, li = (col(matrix["header"], "methodolog"), col(matrix["header"], "limitation")) if matrix else (None, None)
        ai = col(gaps["header"], "address") if gaps else None
        fixes = [str(g[ai]) for g in grows.get(str(i), []) if ai is not None and ai < len(g)
                 and not re.search(r"(?i)not (be )?address", str(g[ai]))]
        last = [_surname(a) for a in e.authors if a.split()]
        rows.append({"sl": str(i), "title": _short(e.title or Path(e.filename).stem.replace("_", " "), 90),
                     "authors": (f"{last[0]} et al." if len(last) > 2 else " and ".join(last)),
                     "year": e.year or "n.d.",              # IEEE: no date
                     "methodology": _point(str(m[mi]) if mi is not None and mi < len(m) else "", 140),
                     "drawbacks": _point(str(m[li]) if li is not None and li < len(m) else "", 140),
                     "improvements": _point("; ".join(fixes), 140)})
    return rows


def _surname(name: str) -> str:
    """'Pooja D Pandit' -> Pandit; 'Hemachithambaram B A' -> Hemachithambaram (trailing initials);
    'Lewis, Patrick' -> Lewis."""
    if "," in name:
        return name.split(",")[0].strip()
    words = [w for w in name.split() if len(w.rstrip(".")) > 2 or not w.rstrip(".").isalpha()]
    return (words or name.split())[-1]


def _lit_key(column: str) -> str:
    c = column.lower()
    return next((k for w, k in (("sl", "sl"), ("title", "title"), ("author", "authors"), ("year", "year"),
                                ("method", "methodology"), ("drawback", "drawbacks"), ("limitation", "drawbacks"),
                                ("improve", "improvements")) if w in c), "title")


def _groups(spec: dict, report_dir: Path) -> List[dict]:
    """Every level-1 section of every chapter: heading, points (first sentence of each paragraph, list items),
    figures (path, 'Figure c.n - caption') and tables (block, 'Table c.n: caption'), numbered like the report."""
    out = []
    chapters = [s for s in spec.get("sections", []) if s.get("kind") == "chapter"]
    for c, s in enumerate(chapters, 1):
        cur = {"head": s.get("title", ""), "bullets": [], "figures": [], "tables": []}
        fig_n = tab_n = 0
        for b in _walk(s.get("blocks")):
            t = b["type"]
            if t == "heading" and int(b.get("level") or 1) == 1:
                out.append(cur)
                cur = {"head": _plain(b.get("text")), "bullets": [], "figures": [], "tables": []}
            elif t == "paragraph" and _plain(b.get("text")).strip():
                cur["bullets"].append(_first_sentence(_plain(b.get("text"))))
            elif t == "list":
                cur["bullets"] += [_plain(i) for i in b.get("items") or [] if _plain(i).strip()]
            elif t in ("diagram", "figure"):
                fig_n += 1
                path = _figure_path(b, report_dir)
                if path:
                    cur["figures"].append((path, f"Figure {c}.{fig_n} – {b.get('caption') or ''}".rstrip(" –")))
            elif t == "table":
                tab_n += 1
                if b.get("rows") and not _SKIP_TABLES.match(str((b.get("header") or [""])[0])):
                    cur["tables"].append((b, f"Table {c}.{tab_n}: {b.get('caption') or ''}".rstrip(" :")))
        out.append(cur)
    return out


def plan(spec: dict, papers: List[str], report_dir: Path, fill: dict, cap: Callable) -> List[dict]:
    """The deck as a list of slides: {layout, text: {idx: str | [lines]}, bullets: {idx: [..]},
    pictures: {idx: path}, table: {header, rows, widths}}."""
    meta, how = spec.get("meta", {}), fill.get("title_case", "title")
    title, year = meta.get("title") or "Project", meta.get("academic_year") or ""
    dept = f"Department of {meta.get('branch_full') or meta.get('department') or ''}".strip()
    inst = meta.get("institution") or ""
    chrome = {10: title, 11: year, 12: dept}
    guide = meta.get("guide") or {}
    slides: List[dict] = []

    def add(layout, **kw):
        slides.append({"layout": layout, "text": {**chrome, **kw.pop("text", {})}, **kw})

    team = ["By"] + [f"{s.get('name', '')} – {s.get('usn', '')}".strip(" –") for s in meta.get("students") or []]
    who = [p for p in (meta.get("hod"), meta.get("coordinator")) if isinstance(p, dict) and p.get("name")]
    guide_text = ([f"Under the guidance of {guide.get('name', '')}".upper()] if fill.get("guide") == "line" else
                  ["Under the guidance of", guide.get("name", ""),
                   ", ".join(x for x in (guide.get("designation"), guide.get("department") and
                                         f"Dept. of {guide['department']}") if x)]) if guide.get("name") else []
    add(COVER, text={TITLE: title, 3: " – ".join(x for x in (meta.get("course_code"), meta.get("course_name")) if x),
                     4: team, 5: guide_text, 6: ", ".join(x for x in (dept, inst) if x), 7: year,
                     8: ["Project Committee:"] + [f"{p['name']}, {p.get('designation', '')}".rstrip(", ")
                                                  for p in who] if who else "",
                     9: inst.upper()},
        pictures=_logos(spec))

    groups = _groups(spec, Path(report_dir))
    pics = Path(report_dir) / "images.json"     # the vision model's check: pictures not about this report
    off_topic = {Path(str(i.get("path", ""))).name for i in (json.loads(pics.read_text(encoding="utf-8"))
                 if pics.is_file() else []) if i.get("on_topic") is False}
    used: List[dict] = []

    def pick(pats):
        """Sections whose heading matches, in pattern order (the first pattern's sections first)."""
        out = []
        for pat in pats:
            out += [g for g in groups if all(g is not o for o in out) and re.search(pat, g["head"], re.I)]
        return out

    def points(gs, n=MAX_BULLETS):
        """Round robin over the sections (the first point of each, then the second, ...), points that fit
        whole first; n at most, in that order."""
        out, k = [], 0
        while any(k < len(g["bullets"]) for g in gs):
            out += [g["bullets"][k] for g in gs if k < len(g["bullets"])]
            k += 1
        keep = sorted(sorted(range(len(out)), key=lambda i: len(out[i]) > BULLET_CHARS)[:n])
        return [_point(out[i], BULLET_CHARS) for i in keep]

    body: List[dict] = []
    for head, pats, kind in OUTLINE:
        gs = pick(pats)
        if kind == "lit":
            if papers and any("literature" in x.get("title", "").lower() for x in spec.get("sections", [])):
                cols = fill.get("lit_columns") or ["Title", "Authors", "Year", "Methodology", "Drawbacks", "Improvements"]
                rows = [[r[_lit_key(h)] for h in cols] for r in _literature(spec, papers)]
                per = int(fill.get("lit_rows_per_slide", 3))
                parts = [rows[i:i + per] for i in range(0, len(rows), per)][:MAX_LIT_SLIDES]
                for n, part in enumerate(parts, 1):
                    body.append({"layout": LIT, "text": {TITLE: _case(head, how),
                                                         3: f"{n} of {len(parts)}" if len(parts) > 1 else ""},
                                 "table": {"header": cols, "rows": part, "widths": fill.get("lit_widths")}})
            continue
        if kind == "figure":                      # results: the first screenshot or output figure on the topic
            fig = next((f for g in gs for f in g["figures"] if Path(f[0]).name not in off_topic), None)
            if fig:
                body.append({"layout": FIGURE, "text": {TITLE: _case(head, how), 3: fig[1]}, "pictures": {2: fig[0]}})
                continue                          # else: the results sections' points
        if kind == "table":                       # tools: the first table, cut short, else its points
            tab = next((t for g in gs for t in g["tables"]), None)
            if tab:
                b, cap_text = tab
                body.append({"layout": TABLE, "text": {TITLE: _case(head, how), 3: cap_text},
                             "table": {"header": [_plain(h) for h in b.get("header") or []],
                                       "rows": [[_short(_plain(x), 60) for x in r] for r in b["rows"][:TABLE_ROWS]],
                                       "widths": b.get("col_widths_pct")}})
                continue
        gs = [g for g in gs if all(g is not u for u in used)]
        used += gs
        pts = points(gs)
        fig = next((f for g in pick(kind) for f in g["figures"]), None) if isinstance(kind, tuple) else None
        if fig:
            body.append({"layout": BULLETS_FIG, "text": {TITLE: _case(head, how), 3: fig[1]},
                         "bullets": {1: (_pack(pts[:4], cap(BULLETS_FIG, 1)) or [[]])[0]}, "pictures": {2: fig[0]}})
        elif pts:
            body.append({"layout": BULLETS, "text": {TITLE: _case(head, how)},
                         "bullets": {1: (_pack(pts, cap(BULLETS, 1)) or [[]])[0]}})

    heads = list(dict.fromkeys(b["text"][TITLE] for b in body))
    add(AGENDA, text={TITLE: _case("Agenda", how)},
        lines={1: [f"{i:02d}   {t}" for i, t in enumerate(heads + [_case("References", how)], 1)]})
    for b in body:
        add(b.pop("layout"), **b)

    refs = []
    if papers:
        from apra.reports.bibliography import references
        refs = [e.ieee() for e in references(papers)]
    refs = refs or [_plain(r) for r in spec.get("references") or []]
    if refs:
        chunk = _pack([_short(f"[{i}] {r}", 160) for i, r in enumerate(refs, 1)], cap(REFS, 1))[0]
        if len(chunk) < len(refs):                 # one slide: the rest are in the report
            chunk = chunk[:-1] + [f"... and {len(refs) - len(chunk) + 1} more in the report."]
        add(REFS, text={TITLE: _case("References", how)}, lines={1: chunk})
    add(END, text={TITLE: _case("Thank You", how), 1: "Any Questions?",
                   2: "  |  ".join(s.get("name", "") for s in meta.get("students") or [])})
    return slides


# ------------------------------------------------------------------ render (python-pptx)
class _Template:
    def __init__(self, name: str):
        from pptx import Presentation
        from pptx.oxml.ns import qn
        self.qn = qn
        d = config.SLIDE_TEMPLATES_DIR / name
        found = sorted((d / "exports").glob("*_template_preview.pptx"))
        if not found:
            raise FileNotFoundError(f"slide template '{name}' not found (have: {', '.join(templates())})")
        self.fill = json.loads((d / "fill.json").read_text(encoding="utf-8")) if (d / "fill.json").is_file() else {}
        self.prs = Presentation(str(found[0]))
        self.layouts = {lay.name: lay for lay in self.prs.slide_layouts}
        self.proto = {}                          # (layout, idx) -> (bodyPr, first a:p) of the sample slide
        for s in self.prs.slides:
            for ph in s.placeholders:
                if ph.has_text_frame and ph._element.txBody.findall(qn("a:p")):
                    tb = ph._element.txBody
                    self.proto[(s.slide_layout.name, ph.placeholder_format.idx)] = (
                        copy.deepcopy(tb.bodyPr), copy.deepcopy(tb.findall(qn("a:p"))[0]))
        ids = self.prs.slides._sldIdLst          # the sample slides go; their Layouts stay
        for sid in list(ids):
            self.prs.part.drop_rel(sid.rId)
            ids.remove(sid)

    def cap(self, layout: str, idx: int):
        """(characters per line, lines) a text slot holds at its sample font size."""
        ph = next((p for p in self.layouts[layout].placeholders if p.placeholder_format.idx == idx), None)
        proto = self.proto.get((layout, idx))
        rpr = proto[1].find(f"{self.qn('a:r')}/{self.qn('a:rPr')}") if proto is not None else None
        size_px = (int(rpr.get("sz")) / 100 if rpr is not None and rpr.get("sz") else 16) * 96 / 72
        w, h = (ph.width / 9525, ph.height / 9525) if ph is not None else (1100, 480)
        return max(20, int(w / (0.47 * size_px)) - 3), max(3, int(h / (1.32 * size_px)))


def _ensure(slide, layout, idx):
    """The slide's placeholder idx; python-pptx does not copy date/footer/number placeholders, so copy it."""
    ph = next((p for p in slide.placeholders if p.placeholder_format.idx == idx), None)
    if ph is not None:
        return ph
    src = next((p for p in layout.placeholders if p.placeholder_format.idx == idx), None)
    if src is None:
        return None
    el = copy.deepcopy(src._element)
    el.nvSpPr.cNvPr.id = slide.shapes._next_shape_id
    slide.shapes._spTree.append(el)
    return next((p for p in slide.placeholders if p.placeholder_format.idx == idx), None)


def _write(tpl: _Template, ph, layout: str, idx: int, lines: List[str], bullets: bool = False):
    qn = tpl.qn
    proto = tpl.proto.get((layout, idx))
    if proto is None:
        ph.text_frame.text = "\n".join(lines)
        return
    body, p0 = proto
    tb = ph._element.get_or_add_txBody()
    tb.replace(tb.bodyPr, copy.deepcopy(body))
    for p in tb.findall(qn("a:p")):
        tb.remove(p)
    for line in lines:
        p = copy.deepcopy(p0)
        runs = p.findall(qn("a:r"))
        for extra in runs[1:] + p.findall(qn("a:br")) + p.findall(qn("a:fld")):
            p.remove(extra)
        lead, rest = (line.split(": ", 1) if bullets and 0 < line.find(": ") <= 40 else ("", line))
        runs[0].find(qn("a:t")).text = rest
        if lead:                                  # 'Term: explanation' -> bold term
            bold = copy.deepcopy(runs[0])
            bold.find(qn("a:t")).text = lead + ": "
            bold.find(qn("a:rPr")).set("b", "1")
            runs[0].addprevious(bold)
        ppr = p.find(qn("a:pPr"))
        if bullets and ppr is not None:
            from lxml import etree
            for old in ppr.findall(qn("a:buNone")):
                ppr.remove(old)
            ppr.set("marL", "285750")
            ppr.set("indent", "-285750")
            if tpl.fill.get("body_align"):
                ppr.set("algn", tpl.fill["body_align"])
            spc = etree.SubElement(ppr, qn("a:spcBef"))
            etree.SubElement(spc, qn("a:spcPts")).set("val", "600")
            ppr.insert(0, spc)
            etree.SubElement(ppr, qn("a:buFont")).set("typeface", "Arial")
            etree.SubElement(ppr, qn("a:buChar")).set("char", "•")
        tb.append(p)


def _picture(ph, path: str, widen: float = 1.0):
    """Fits inside the slot frame, centred, never cropped. widen: a wide picture (a college logo in a square
    slot) may grow sideways up to widen x the slot width, still centred on it (fill.json "logo_widen", cover logos only)."""
    pic = ph.insert_picture(path)
    x, y, w, h = pic.left, pic.top, pic.width, pic.height
    if widen > 1:
        x, w = x - int(w * (widen - 1) / 2), int(w * widen)
    pic.crop_left = pic.crop_right = pic.crop_top = pic.crop_bottom = 0
    iw, ih = pic.image.size
    k = min(w / iw, h / ih)
    pic.width, pic.height = int(iw * k), int(ih * k)
    pic.left, pic.top = x + (w - pic.width) // 2, y + (h - pic.height) // 2


def _table(tpl: _Template, slide, ph, table: dict):
    from pptx.dml.color import RGBColor
    from pptx.util import Pt
    header, rows = table["header"], table["rows"]
    x, y, w, h = ph.left, ph.top, ph.width, ph.height
    ph._element.getparent().remove(ph._element)
    n = len(rows) + 1
    shape = slide.shapes.add_table(n, len(header), x, y, w, min(h, n * 330000))
    t = shape.table
    widths = table.get("widths") or []
    if len(widths) == len(header) and sum(widths):
        for i, pct in enumerate(widths):
            t.columns[i].width = int(w * pct / sum(widths))
    fill = tpl.fill
    bands = fill.get("table_bands") or ["FFFFFF", "F2F2F2"]
    for r, values in enumerate([header] + rows):
        for c in range(len(header)):
            cell = t.cell(r, c)
            cell.text = str(values[c]) if c < len(values) else ""
            cell.margin_left = cell.margin_right = 60000
            cell.margin_top = cell.margin_bottom = 30000
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor.from_string(fill.get("table_header", "0F4761") if r == 0
                                                            else bands[(r - 1) % len(bands)])
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(fill.get("table_font_pt", 11))
                    run.font.bold = r == 0
                    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if r == 0 else RGBColor(0x1F, 0x29, 0x37)


def build(report_dir, template: Optional[str] = None, out: Optional[Path] = None) -> Path:
    """Write the deck for the report in `report_dir`; returns the .pptx path."""
    report_dir = Path(report_dir)
    spec = json.loads((report_dir / "report_spec.json").read_text(encoding="utf-8"))
    rr = report_dir / "research_report.json"
    papers = (json.loads(rr.read_text(encoding="utf-8")).get("papers") or []) if rr.is_file() else []
    name = template or config.DEFAULT_SLIDE_TEMPLATE
    tpl = _Template(name)
    deck = plan(spec, papers, report_dir, tpl.fill, tpl.cap)
    for number, s in enumerate(deck, 1):
        layout = tpl.layouts[s["layout"]]
        slide = tpl.prs.slides.add_slide(layout)
        texts = {**s.get("text", {}), 13: str(number)}
        filled = set()
        for idx, value in texts.items():
            lines = value if isinstance(value, list) else [value] if value else []
            ph = _ensure(slide, layout, idx) if lines else None
            if ph is not None and ph.has_text_frame:
                _write(tpl, ph, s["layout"], idx, [str(x) for x in lines])
                filled.add(idx)
        for kind, values in (("bullets", s.get("bullets", {})), ("lines", s.get("lines", {}))):
            for idx, lines in values.items():
                ph = _ensure(slide, layout, idx)
                if ph is not None and lines:
                    _write(tpl, ph, s["layout"], idx, lines, bullets=kind == "bullets")
                    filled.add(idx)
        for idx, path in s.get("pictures", {}).items():
            ph = _ensure(slide, layout, idx)
            if ph is not None:
                _picture(ph, path, float(tpl.fill.get("logo_widen", 1)) if s["layout"] == COVER else 1.0)
                filled.add(idx)
        if s.get("table"):
            ph = _ensure(slide, layout, 2)
            if ph is not None:
                _table(tpl, slide, ph, s["table"])
                filled.add(2)
        for ph in list(slide.placeholders):     # an empty slot shows PowerPoint's 'Click to add text': drop it
            if ph.placeholder_format.idx not in filled:
                ph._element.getparent().remove(ph._element)
    if out is None:
        stem = next((p.stem for p in report_dir.glob("*.docx")), "report")
        out = report_dir / f"{stem}_slides{'' if name == config.DEFAULT_SLIDE_TEMPLATE else '_' + name}.pptx"
    tpl.prs.save(str(out))
    return Path(out)


if __name__ == "__main__":
    import sys
    print(build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None))
