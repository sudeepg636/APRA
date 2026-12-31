"""Stage 2 - DOCX engine. Reads a ReportSpec + preset, writes a Word file.
Real Word structure: heading styles, SEQ caption fields, TOC field, section-based page numbering."""
from __future__ import annotations
import re
from pathlib import Path
from typing import Callable, Optional
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.shared import Pt, Cm, Emu, RGBColor, Twips
from docx.oxml.ns import qn

from .spec import (ReportSpec, Section, Heading, Paragraph, ListBlock, TableBlock, Figure, Diagram, ImageBlock, Gallery, SignatureBlock,
                   CodeBlock, Equation, PageBreak, Spacer, Run, TextStyle)
from .presets import load_preset
from .analysis import analyze, resolve_refs, Analysis, Entry, DEFAULT_TITLES, FRONT_KINDS, chapter_title
from . import docx_utils as U

ALIGN = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
         "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}
A4_W, A4_H = Cm(21.0), Cm(29.7)

DiagramRenderer = Callable[[Diagram], Optional[str]]   # returns a PNG path (Stage 4 plugs in here)

# ---------------------------------------------------------------- style helpers
def _merge(*dicts) -> dict:
    out: dict = {}
    for d in dicts:
        if d:
            out.update({k: v for k, v in d.items() if v is not None})
    return out

def _ts(t: Optional[TextStyle]) -> dict:
    return t.model_dump(exclude_none=True) if t else {}

def _roman(n: int) -> str:
    out, vals = "", [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"),
                     (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    for v, r in vals:
        while n >= v:
            out += r; n -= v
    return out


def fmt_run(run, s: dict, fonts: dict):
    f = run.font
    if s.get("font"): U.force_font(f, s["font"])
    if s.get("size_pt"): f.size = Pt(s["size_pt"])
    if "bold" in s: f.bold = s["bold"]
    if "italic" in s: f.italic = s["italic"]
    if "underline" in s: f.underline = s["underline"]
    if s.get("color"): f.color.rgb = RGBColor.from_string(s["color"].upper())
    if s.get("all_caps"): f.all_caps = True
    if s.get("small_caps"): f.small_caps = True

def fmt_para(p, s: dict):
    pf = p.paragraph_format
    if s.get("align"): pf.alignment = ALIGN[s["align"]]
    if s.get("line_spacing") is not None: pf.line_spacing = s["line_spacing"]
    if s.get("space_before_pt") is not None: pf.space_before = Pt(s["space_before_pt"])
    if s.get("space_after_pt") is not None: pf.space_after = Pt(s["space_after_pt"])
    if s.get("first_line_indent_cm") is not None: pf.first_line_indent = Cm(s["first_line_indent_cm"])
    if s.get("left_indent_cm") is not None: pf.left_indent = Cm(s["left_indent_cm"])
    for pos in s.get("tab_stops_cm") or []:
        pf.tab_stops.add_tab_stop(Cm(pos))

def fmt_style(style, s: dict, fonts: dict, default_font: str):
    U.force_font(style.font, s.get("font") or default_font)
    if s.get("size_pt"): style.font.size = Pt(s["size_pt"])
    style.font.bold = s.get("bold", False)
    style.font.italic = s.get("italic", False)
    style.font.underline = s.get("underline", False)
    style.font.color.rgb = RGBColor.from_string((s.get("color") or "000000").upper())
    if s.get("all_caps"): style.font.all_caps = True
    if s.get("small_caps"): style.font.small_caps = True
    pf = style.paragraph_format
    pf.alignment = ALIGN[s["align"]] if s.get("align") else None
    if s.get("line_spacing") is not None: pf.line_spacing = s["line_spacing"]
    if s.get("space_before_pt") is not None: pf.space_before = Pt(s["space_before_pt"])
    if s.get("space_after_pt") is not None: pf.space_after = Pt(s["space_after_pt"])
    if s.get("first_line_indent_cm") is not None: pf.first_line_indent = Cm(s["first_line_indent_cm"])


class DocxRenderer:
    def __init__(self, spec: ReportSpec, diagram_renderer: DiagramRenderer | None = None,
                 base_dir: str | Path = "."):
        self.spec = spec
        self.preset = load_preset(spec.preset)
        if spec.page_overrides:                         # a report's own page settings (e.g. no border)
            self.preset = {**self.preset, "page": {**self.preset["page"], **spec.page_overrides}}
        self.fonts = self.preset["fonts"]
        self.base_dir = Path(base_dir)
        self.diagram_renderer = diagram_renderer
        self.warnings: list[str] = []
        self.styles = {k: _merge(v, _ts(spec.style_overrides.get(k)))
                       for k, v in self.preset["styles"].items()}
        for k, v in spec.style_overrides.items():
            self.styles.setdefault(k, _ts(v))
        depth = self.preset.get("toc", {}).get("depth", 2)
        self.a: Analysis = analyze(spec, depth, caps_h1=bool(self.styles["h1"].get("all_caps")),
                                   captions=self.preset.get("captions"))
        self.page_numbers: dict[tuple[str, int], int] = {}   # filled by pass 2: ("toc"|"figure"|"table", index)
        self.pending_break = False

    # ------------------------------------------------------------ public
    def render(self, out_path: str | Path) -> list[str]:
        self.doc = Document()
        self._setup_styles()
        self._first_section = True
        prev: Section | None = None
        for i, s in enumerate(self.a.sections):
            new_word_section = i > 0 and (s.page_numbering != prev.page_numbering or s.restart_numbering
                                          or s.layout != prev.layout or s.columns != prev.columns)
            if i == 0 or new_word_section:
                only_columns = (i > 0 and s.columns != prev.columns and not s.new_page and not s.restart_numbering
                                and s.page_numbering == prev.page_numbering and s.layout == prev.layout)
                start = WD_SECTION.CONTINUOUS if only_columns else WD_SECTION.NEW_PAGE
                sec = self.doc.sections[0] if i == 0 else self.doc.add_section(start)
                self._columns = s.columns
                self._config_section(sec, s, first=(i == 0))
                self.pending_break = False
            else:
                self.pending_break = s.new_page
            self._section(s)
            prev = s
        zoom = self.doc.settings.element.find(qn("w:zoom"))      # python-docx's template omits the required attribute
        if zoom is not None and zoom.get(qn("w:percent")) is None:
            zoom.set(qn("w:percent"), "100")
        self.doc.core_properties.title = self.spec.meta.title
        self.doc.core_properties.subject = self.spec.meta.document_type
        self.doc.core_properties.author = ", ".join(st.name for st in self.spec.meta.students)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(str(out_path))
        return self.warnings + self.a.warnings

    # ------------------------------------------------------------ styles
    def _setup_styles(self):
        st = self.doc.styles
        body_font, head_font = self.fonts["body"], self.fonts["heading"]
        U.force_font(st["Normal"].font, body_font)
        st["Normal"].font.size = Pt(self.styles["body"].get("size_pt", 12))
        fmt_style(st["Body Text"], self.styles["body"], self.fonts, body_font)
        for name, key in (("Heading 1", "chapter"), ("Heading 2", "h1"), ("Heading 3", "h2"),
                          ("Heading 4", "h3"), ("Heading 5", "h3")):
            fmt_style(st[name], self.styles[key], self.fonts, head_font)
            st[name].paragraph_format.keep_with_next = True
            st[name].paragraph_format.keep_together = True
        fmt_style(st["Caption"], self.styles["caption"], self.fonts, body_font)
        list_look = {k: v for k, v in self.styles["body"].items() if k != "first_line_indent_cm"}
        for name in ("List Bullet", "List Number"):               # bullets keep their own hanging indent
            fmt_style(st[name], list_look, self.fonts, body_font)
        # custom styles
        ft = st.add_style("Front Title", WD_STYLE_TYPE.PARAGRAPH)
        ft.base_style = st["Normal"]
        fmt_style(ft, _merge({"size_pt": 14, "bold": True, "align": "center", "space_after_pt": 12}), self.fonts, head_font)
        code = st.add_style("Code Block", WD_STYLE_TYPE.PARAGRAPH)
        code.base_style = st["Normal"]
        fmt_style(code, _merge(self.styles.get("code", {}), {"font": self.fonts["code"], "align": "left",
                                                              "space_after_pt": 0}), self.fonts, self.fonts["code"])
        for name, ind in (("toc 1", 0), ("toc 2", 0.6), ("toc 3", 1.2), ("table of figures", 0)):
            s = st.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            s.base_style = st["Normal"]
            fmt_style(s, {"size_pt": self.styles["body"].get("size_pt", 12), "space_after_pt": 4,
                          "bold": name == "toc 1"}, self.fonts, body_font)
            s.paragraph_format.left_indent = Cm(ind)
        for name in ("Header", "Footer"):
            fmt_style(st[name], {"size_pt": 10}, self.fonts, body_font)
            pPr = st[name].element.get_or_add_pPr()          # drop Word's default centre/right tab stops
            for tabs in pPr.findall(qn("w:tabs")):
                pPr.remove(tabs)

    # ------------------------------------------------------------ page setup
    PAGE_SIZES = {"A4": (21.0, 29.7), "Letter": (21.59, 27.94), "Legal": (21.59, 35.56)}

    def _page_size(self):
        pg = self.preset["page"]
        if pg.get("size") == "custom" and pg.get("size_cm"):
            return Cm(pg["size_cm"]["width"]), Cm(pg["size_cm"]["height"])
        w, h = self.PAGE_SIZES.get(pg.get("size", "A4"), self.PAGE_SIZES["A4"])
        return Cm(w), Cm(h)

    def _text_width_emu(self, sec) -> int:
        return int(sec.page_width - sec.left_margin - sec.right_margin)

    def _column_width_emu(self, sec) -> int:
        """The width content can use: one column of a multi-column section."""
        n = getattr(self, "_columns", 1) or 1
        gap = int(Cm(self.preset["page"].get("column_gap_cm", 0.5)))
        return (self._text_width_emu(sec) - gap * (n - 1)) // n

    def _config_section(self, sec, s: Section, first: bool):
        pg = self.preset["page"]
        m = dict(pg["margins_cm"])
        if s.layout == "cover" and pg.get("cover_margins_cm"):
            m.update(pg["cover_margins_cm"])
        sec.page_width, sec.page_height = self._page_size()
        sec.top_margin, sec.bottom_margin = Cm(m["top"]), Cm(m["bottom"])
        sec.left_margin, sec.right_margin = Cm(m["left"]), Cm(m["right"])
        sec.header_distance, sec.footer_distance = Cm(m["header"]), Cm(m["footer"])
        sectPr = sec._sectPr
        # page.border_sections: "all" (default) or "front" = cover/front matter only, chapters unboxed
        boxed = pg.get("border_sections", "all") == "all" or s.page_numbering != "arabic"
        U.set_page_border(sectPr, pg.get("border") if boxed else {"style": "nil"})   # explicit: LibreOffice
                                                                                       # would carry it over
        fmt = "lowerRoman" if s.page_numbering == "roman" else "decimal"
        start = 1 if (first or s.restart_numbering) else None
        U.set_page_numbering(sectPr, fmt, start)
        U.set_columns(sectPr, s.columns, pg.get("column_gap_cm", 0.5))
        # header / footer: unlink so each section can differ
        sec.header.is_linked_to_previous = False
        sec.footer.is_linked_to_previous = False
        width = self._text_width_emu(sec)
        self._fill_header(sec, show=(s.page_numbering == "arabic"), width=width)
        self._fill_footer(sec, show_number=(s.page_numbering != "none"), width=width,
                          front=(s.page_numbering != "arabic"))     # cover too (numbering "none")

    def _tokens(self, template: str, page_cb) -> None:
        meta = self.spec.meta
        branch_short = re.sub(r"\s*-\s*", "", meta.branch).replace(" ", "")
        vals = {"title": meta.title, "academic_year": meta.academic_year, "branch": meta.branch,
                "branch_short": branch_short, "department": meta.department, "institution": meta.institution,
                "dept_short": "Dept. of " + re.sub(r"(?i)^\s*(department|dept\.?)\s+of\s+", "",
                                                   meta.department or meta.branch or "").replace(" (", "(")}
        pos = 0
        for m in re.finditer(r"\{([a-z_]+)(?:\|(upper|lower))?\}", template):
            yield ("text", template[pos:m.start()])
            key, mod = m.group(1), m.group(2)
            if key == "page":
                yield ("page", "")
            else:
                v = str(vals.get(key, ""))
                yield ("text", v.upper() if mod == "upper" else v.lower() if mod == "lower" else v)
            pos = m.end()
        yield ("text", template[pos:])

    def _hf_paragraph(self, container, left: str, right: str, width_emu: int, rule: str, cfg: dict | None = None):
        """cfg (preset header/footer): italic, size_pt, color, rule_pt (default 0.75), rule: false = no line."""
        cfg = cfg or {}
        p = container.paragraphs[0]
        for r in list(p.runs):
            r._r.getparent().remove(r._r)
        p.paragraph_format.tab_stops.add_tab_stop(Emu(width_emu), WD_TAB_ALIGNMENT.RIGHT)
        look = {k: cfg[k] for k in ("italic", "bold", "size_pt", "color") if k in cfg}

        def put(text: str):
            if text:
                run = p.add_run(text)
                if look: fmt_run(run, look, self.fonts)
        for kind, txt in self._tokens(left, None):
            if kind == "page": U.add_field(p, "PAGE", "1")
            else: put(txt)
        p.add_run("\t")
        for kind, txt in self._tokens(right, None):
            if kind == "page": U.add_field(p, "PAGE", "1")
            else: put(txt)
        if cfg.get("rule", True):
            U.para_border(p, [rule], "single", cfg.get("rule_pt", 0.75), "000000", space=3)

    def _fill_header(self, sec, show: bool, width: int):
        h = self.preset.get("header", {})
        if show and h:
            self._hf_paragraph(sec.header, h.get("left", ""), h.get("right", ""), width, "bottom", h)
        else:
            sec.header.paragraphs[0].text = ""

    def _fill_footer(self, sec, show_number: bool, width: int, front: bool = False):
        f = self.preset.get("footer", {})
        ff = self.preset.get("footer_front")
        if front and isinstance(ff, dict):                  # e.g. {"center": "{academic_year}", "color": ...}
            p = sec.footer.paragraphs[0]                    # front matter: one centred line, no page number
            for r in list(p.runs): r._r.getparent().remove(r._r)
            p.paragraph_format.alignment = ALIGN["center"]
            look = {k: ff[k] for k in ("italic", "bold", "size_pt", "color") if k in ff}
            for kind, txt in self._tokens(ff.get("center", ""), None):
                if kind == "page": U.add_field(p, "PAGE", "1")
                elif txt:
                    run = p.add_run(txt)
                    if look: fmt_run(run, look, self.fonts)
        elif show_number and front and ff == "centered_page":
            p = sec.footer.paragraphs[0]                    # template: front matter shows only a centred roman numeral
            for r in list(p.runs): r._r.getparent().remove(r._r)
            p.paragraph_format.alignment = ALIGN["center"]
            U.add_field(p, "PAGE", "1")
        elif show_number and f:
            self._hf_paragraph(sec.footer, f.get("left", ""), f.get("right", "{page}"), width, "top", f)
        else:
            sec.footer.paragraphs[0].text = ""

    # ------------------------------------------------------------ paragraph factory
    def _p(self, style: str = "Body Text"):
        p = self.doc.add_paragraph(style=style)
        if self.pending_break:
            p.paragraph_format.page_break_before = True
            self.pending_break = False
        return p

    def _rich(self, p, text, base: dict):
        runs = [Run(text=text)] if isinstance(text, str) else text
        for r in runs:
            t = resolve_refs(r.text, self.a)
            run = p.add_run(t)
            fmt_run(run, _merge(base, _ts(r.style)), self.fonts)
            if r.superscript: run.font.superscript = True
            if r.subscript: run.font.subscript = True

    def _text_width_twips(self) -> int:
        sec = self.doc.sections[-1]
        return int(Emu(self._column_width_emu(sec)).twips)

    # ------------------------------------------------------------ sections
    def _section(self, s: Section):
        kind = s.kind
        title = (s.title or DEFAULT_TITLES.get(kind, "")).strip() if s.show_title else ""
        if kind == "chapter":
            p = self._p("Heading 1")
            one_line = self.preset.get("numbering", {}).get("chapter_title_format")   # "{label}: {TITLE}"
            if one_line:
                p.add_run(chapter_title(one_line, self.a.chapter_label[s.id], title))
            else:
                p.add_run(self.a.chapter_label[s.id])
                p.add_run().add_break()
                p.add_run(title.upper())
        elif kind in ("references", "appendix", "gallery") or (kind == "custom" and title):
            p = self._p("Heading 1")
            p.add_run(title.upper() if self.styles["chapter"].get("all_caps", True) else title)
        elif title:
            p = self._p("Front Title")
            ft = self.preset.get("front_matter_titles", {}).get(kind, {})
            run = p.add_run(title.upper())
            fmt_run(run, ft, self.fonts)
            if ft.get("align"): p.paragraph_format.alignment = ALIGN[ft["align"]]
        elif self.pending_break:
            self._p("Body Text")     # carries the page break

        if kind == "toc" and self.preset.get("toc", {}).get("style") == "table":
            self._toc_table()
        elif kind == "toc":
            self._toc_field(self.a.toc, 'TOC \\o "1-%d" \\h \\z \\u' % self.preset.get("toc", {}).get("depth", 2), "toc")
        elif kind == "list_of_figures":
            self._toc_field(self.a.figures, 'TOC \\h \\z \\c "Figure"', "figure", style="table of figures")
        elif kind == "list_of_tables":
            self._toc_field(self.a.tables, 'TOC \\h \\z \\c "Table"', "table", style="table of figures")
        for b in s.blocks:
            self._block(b, s)
        if kind == "references":
            self._references()

    def _toc_table(self):
        """VTU contents page as a table: Chapter No. | Description | Page No.

        Detailed (user, 2026-12-07): every chapter row is followed by its sections (1.1, 1.2 ...) and, at
        toc depth 3, their sub-sections (1.2.1 ...), each with its own page number (pass 2). Chapter rows are
        bold and lightly shaded; section rows are plain, the description indented by level. preset
        toc.detailed = false gives the old chapters-only page."""
        cfg = self.preset.get("toc", {})
        detailed = cfg.get("detailed", True)
        rows, levels = [], []
        for i, e in enumerate(self.a.toc):
            if e.level != 1 and not detailed:
                continue
            pg = self.page_numbers.get(("toc", i))
            if e.level == 1:
                m = re.match(r"^(CHAPTER\s+([IVXLCM]+|\d+))[.:]?\s+(.*)$", e.text, re.I | re.S)  # IV / 4 / 4:
                num, title = (m.group(2), m.group(3)) if m else ("", e.text)
            else:
                m = re.match(r"^(\d+(?:\.\d+)+)\s+(.*)$", e.text, re.S)                      # 1.2 / 1.2.3
                num, title = (m.group(1), m.group(2)) if m else ("", e.text)
            rows.append([num, " ".join(title.split()), str(pg) if pg else ""])
            levels.append(e.level)
        if not rows:
            p = self._p("Body Text"); p.add_run("(none)"); return
        tb = TableBlock(id="__toc_table", header=cfg.get("columns", ["CHAPTER", "ACTIVITIES", "PAGE NO."]), rows=rows,
                        col_widths_pct=cfg.get("col_widths_pct", [20, 55, 25]), col_align=["center", "left", "center"],
                        header_bg=None, style=TextStyle(bold=False),
                        borders={"style": cfg.get("borders", "single")})     # "none": the APRA report's layout
        self._table(tb)
        from docx.enum.table import WD_ROW_HEIGHT_RULE
        table = self.doc.tables[-1]
        shade = cfg.get("chapter_row_bg", "EEF2F7")
        chapter_pt, section_pt = cfg.get("chapter_size_pt"), cfg.get("section_size_pt")
        for r_i, row in enumerate(table.rows):
            lvl = levels[r_i - 1] if r_i else 0
            row.height = Cm(0.95 if lvl <= 1 else 0.7)                # chapter rows roomier, like the template
            row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
            if r_i == 0:
                continue
            for c_i, cell in enumerate(row.cells):
                for run in cell.paragraphs[0].runs:
                    run.bold = lvl == 1 and bool(cfg.get("all_bold", True))
                    size = chapter_pt if lvl == 1 else section_pt
                    if size: run.font.size = Pt(size)
                if lvl == 1 and shade:
                    U.cell_shade(cell, shade)
            row.cells[1].paragraphs[0].paragraph_format.left_indent = Cm(0.6 * max(0, lvl - 1))
            if not detailed or lvl == 1:
                row.cells[1].paragraphs[0].paragraph_format.alignment = ALIGN["left" if detailed else "center"]

    # ------------------------------------------------------------ TOC & lists (cached result + real field)
    def _toc_field(self, entries: list[Entry], instr: str, key: str, style: str | None = None):
        if not entries:
            p = self._p("Body Text"); p.add_run("(none)"); return
        width = Emu(self._text_width_emu(self.doc.sections[-1]))
        for i, e in enumerate(entries):
            p = self._p(style or f"toc {min(e.level, 3)}")
            p.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
            if i == 0:
                U._fld(p, "begin")
                ir = p.add_run(); it = U.el("w:instrText"); it.set(qn("xml:space"), "preserve")
                it.text = f" {instr} "; ir._r.append(it)
                U._fld(p, "separate")
            p.add_run(e.text)
            pg = self.page_numbers.get((key, i))
            p.add_run("\t" + (str(pg) if pg else ""))
            if i == len(entries) - 1:
                U._fld(p, "end")

    # ------------------------------------------------------------ blocks
    def _block(self, b, s: Section):
        if isinstance(b, Heading): self._heading(b)
        elif isinstance(b, Paragraph): self._paragraph(b)
        elif isinstance(b, ListBlock): self._list(b)
        elif isinstance(b, TableBlock): self._table(b)
        elif isinstance(b, (Figure, Diagram)): self._figure(b)
        elif isinstance(b, ImageBlock): self._image(b)
        elif isinstance(b, Gallery): self._gallery(b)
        elif isinstance(b, SignatureBlock): self._signatures(b)
        elif isinstance(b, CodeBlock): self._code(b)
        elif isinstance(b, Equation): self._equation(b)
        elif isinstance(b, PageBreak): self.pending_break = True
        elif isinstance(b, Spacer):
            for _ in range(b.lines): self._p("Body Text")

    def _heading(self, b: Heading):
        style = {1: "Heading 2", 2: "Heading 3", 3: "Heading 4", 4: "Heading 5"}[b.level]
        p = self._p(style)
        label = self.a.heading_label.get(id(b), "")
        key = {1: "h1", 2: "h2", 3: "h3", 4: "h3"}[b.level]
        text = b.text.upper() if self.styles[key].get("all_caps") else b.text
        gap = " " if self.preset.get("numbering", {}).get("heading_style") == "ieee" else "  "
        run = p.add_run((label + gap if label else "") + text)
        s = _ts(b.style)
        if s:
            fmt_run(run, s, self.fonts); fmt_para(p, s)
        if not b.in_toc:
            p._p.get_or_add_pPr().append(U.el("w:outlineLvl", w_val=9))

    def _paragraph(self, b: Paragraph):
        p = self._p("Body Text")
        s = _ts(b.style)
        self._rich(p, b.text, s)
        fmt_para(p, s)
        if b.border:
            U.para_border(p, ["top", "left", "bottom", "right"], b.border.style, b.border.width_pt, b.border.color, 4)

    def _list(self, b: ListBlock):
        style = "List Number" if b.ordered else "List Bullet"
        nid = U.new_list_instance(self.doc) if b.ordered else None
        s = _ts(b.style)
        for item in b.items:
            p = self._p(style)
            if nid:
                numPr = p._p.get_or_add_pPr().get_or_add_numPr()
                numPr.get_or_add_ilvl().val = 0
                numPr.get_or_add_numId().val = nid
            self._rich(p, item, s)
            fmt_para(p, s)

    def _caption(self, b, kind: str, keep_next: bool, p=None):
        """p: write into this paragraph (a gallery photo's cell) instead of a new one."""
        lab = self.a.caption_label[id(b)]
        _, n, prefix = self.a.caption_seq[id(b)]
        word = self.a.cap_fmt.get(kind, (kind,))[0]
        if p is None:
            p = self._p("Caption")
        p.paragraph_format.keep_with_next = keep_next
        caps = self.preset.get("captions", {})
        roman = caps.get(f"{kind.lower()}_numbering") == "roman"              # IEEE: TABLE IV
        p.add_run(f"{word} " + (f"{prefix}." if prefix else ""))
        U.add_field(p, f"SEQ {kind} \\* {'ROMAN' if roman else 'ARABIC'} \\r {n}", _roman(n) if roman else str(n))
        p.add_run(f"{self.a.sep(kind)}{resolve_refs(b.caption, self.a)}")      # a "\n" separator = line break
        look = caps.get(f"{kind.lower()}_style")                              # e.g. figures bold italic
        if look:
            for run in p.runs:                                                # includes the SEQ number's runs
                fmt_run(run, look, self.fonts)
            fmt_para(p, look)

    def _table(self, b: TableBlock):
        base = _merge(self.styles["table"], _ts(b.style))
        if b.caption and b.caption_position == "above":
            self._caption(b, "Table", keep_next=True)
        ncol = len(b.header)
        total = self._text_width_twips()
        pct = b.col_widths_pct or [100 / ncol] * ncol
        scale = total / sum(pct)
        cols = [int(p * scale) for p in pct]
        cols[-1] += total - sum(cols)
        t = self.doc.add_table(rows=1 + len(b.rows), cols=ncol)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        rules = self.styles["table"].get("rules")                            # IEEE: three horizontal rules
        U.table_borders(t, "nil" if rules else b.borders.style, b.borders.width_pt, b.borders.color)
        if rules:
            U.table_rules(t, b.borders.width_pt or 0.5)
        U.table_layout(t, total, cols)
        aligns = b.col_align or ["left"] * ncol
        size = base.get("size_pt", 12)
        for r_i, row in enumerate([b.header] + b.rows):
            tr = t.rows[r_i]
            U.row_flags(tr, header=(r_i == 0))
            for c_i, val in enumerate(row):
                cell = tr.cells[c_i]
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                p = cell.paragraphs[0]
                p.style = self.doc.styles["Normal"]
                p.paragraph_format.space_after = Pt(0)
                head_align = self.styles["table"].get("header_align", "center")
                p.paragraph_format.alignment = ALIGN[head_align if r_i == 0 else aligns[c_i]]
                run = p.add_run(resolve_refs(val, self.a))
                head_bold = self.styles["table"].get("header_bold", True)
                fmt_run(run, {"size_pt": size, "bold": (r_i == 0 and head_bold) or bool(base.get("bold"))},
                        self.fonts)
                if r_i == 0 and b.header_bg:
                    U.cell_shade(cell, b.header_bg)
        if b.caption and b.caption_position == "below":
            self._caption(b, "Table", keep_next=False)
        else:
            sp = self.doc.add_paragraph(); sp.paragraph_format.space_after = Pt(6)   # breathing room after table

    def _resolve_path(self, path: str | None) -> Path | None:
        if not path: return None
        p = Path(path)
        if not p.is_absolute(): p = self.base_dir / p
        return p if p.exists() else None

    MAX_IMG_H_CM = 17.0      # keeps tall diagrams on one A4 page together with their caption

    def _fit_width(self, img: Path, width_cm: float) -> float:
        """width_cm is a maximum: shrink (keeping aspect ratio) if the image would be taller than MAX_IMG_H_CM."""
        try:
            from PIL import Image
            w, h = Image.open(img).size
            width_cm = min(width_cm, Emu(self._column_width_emu(self.doc.sections[-1])).cm)
            return min(width_cm, self.MAX_IMG_H_CM * w / h) if h else width_cm
        except Exception:
            return min(width_cm, Emu(self._column_width_emu(self.doc.sections[-1])).cm)

    def _figure(self, b):
        img = None
        if isinstance(b, Diagram):
            if self.diagram_renderer:
                try:
                    out = self.diagram_renderer(b)
                    img = self._resolve_path(out) if out else None
                except Exception as e:
                    self.warnings.append(f"diagram '{b.id}' failed to render: {e}")
            if img is None:
                # the renderer itself already recorded WHY (tool missing, syntax error...) in its own warnings
                self.warnings.append(f"diagram '{b.id}': no image, placeholder used")
        else:
            img = self._resolve_path(b.path)
            if img is None:
                self.warnings.append(f"figure '{b.id}': image not found ({b.path})")
        p = self._p("Body Text")
        p.paragraph_format.alignment = ALIGN[getattr(b, "align", "center")]
        p.paragraph_format.keep_with_next = True
        if img:
            p.add_run().add_picture(str(img), width=Cm(self._fit_width(img, b.width_cm)))
        else:
            r = p.add_run(f"[ image placeholder: {b.id} ]")
            r.italic = True
            U.para_border(p, ["top", "left", "bottom", "right"], "dashed", 0.75, "808080", 8)
            p.paragraph_format.alignment = ALIGN["center"]
        border = getattr(b, "border", None)
        if border and img:
            U.para_border(p, ["top", "left", "bottom", "right"], border.style, border.width_pt, border.color, 2)
        self._caption(b, "Figure", keep_next=False)

    def _image(self, b: ImageBlock):
        img = self._resolve_path(b.path)
        p = self._p("Body Text")
        p.paragraph_format.alignment = ALIGN[b.align]
        p.paragraph_format.space_after = Pt(b.space_after_pt)
        p.paragraph_format.space_before = Pt(b.space_before_pt)
        p.paragraph_format.line_spacing = 1.0
        if img:
            p.add_run().add_picture(str(img), width=Cm(self._fit_width(img, b.width_cm)))
        else:
            self.warnings.append(f"image not found: {b.path}")

    def _gallery(self, b: Gallery):
        """Photos in a borderless grid, optional group title above and a short caption under each photo."""
        if b.title:
            p = self._p("Body Text")
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.alignment = ALIGN["left"]
            fmt_run(p.add_run(b.title), {"bold": True, "size_pt": self.styles["body"].get("size_pt", 12) + 1}, self.fonts)
        elif self.pending_break:
            self._p("Body Text")
        items = [(it, self._resolve_path(it.path)) for it in b.items]
        for it, img in items:
            if img is None: self.warnings.append(f"gallery photo not found: {it.path}")
        items = [(it, img) for it, img in items if img]
        if not items:
            return
        cols = min(b.columns, len(items))
        total = self._text_width_twips()
        cw = total // cols
        cell_cm = cw / 567 - 0.4
        nrows = -(-len(items) // cols)
        t = self.doc.add_table(rows=nrows, cols=cols)
        t.autofit = False
        U.table_layout(t, total, [cw] * cols, cell_margin_twips=(60, 80))
        for i, (it, img) in enumerate(items):
            cell = t.rows[i // cols].cells[i % cols]
            p = cell.paragraphs[0]
            p.style = self.doc.styles["Normal"]
            p.paragraph_format.alignment = ALIGN["center"]
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.0
            w = cell_cm
            try:
                from PIL import Image
                iw, ih = Image.open(img).size
                w = min(cell_cm, b.max_height_cm * iw / ih) if ih else cell_cm
            except Exception:
                pass
            p.add_run().add_picture(str(img), width=Cm(w))
            c = cell.add_paragraph()                    # "Figure G.1: caption" - in the list of figures
            c.style = self.doc.styles["Caption"]
            c.paragraph_format.alignment = ALIGN["center"]
            c.paragraph_format.space_after = Pt(4)
            c.paragraph_format.line_spacing = 1.0
            self._caption(it, "Figure", keep_next=False, p=c)
        for row in t.rows:
            U.row_flags(row, header=False, cant_split=True)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(6)

    def _signatures(self, b: SignatureBlock):
        """Signers side by side with a gutter between them; a rule above each name."""
        n = len(b.signers)
        total = self._text_width_twips()
        gutter = int(total * 0.08) if n > 1 else 0
        cell_w = (total - gutter * (n - 1)) // n
        cols = []
        for i in range(n):
            cols.append(cell_w)
            if i < n - 1: cols.append(gutter)
        t = self.doc.add_table(rows=1, cols=len(cols))
        t.autofit = False
        U.table_layout(t, total, cols)
        for i, sg in enumerate(b.signers):
            cell = t.rows[0].cells[i * 2]
            lines = [(sg.label, False), (sg.name, True), (sg.designation, False), (sg.department, False)]
            first = True
            for text, _bold in [x for x in lines if x[0]]:
                p = cell.paragraphs[0] if first else cell.add_paragraph()
                p.style = self.doc.styles["Normal"]
                p.paragraph_format.alignment = ALIGN["center"]
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.line_spacing = 1.0
                if first: U.para_border(p, ["top"], "single", 0.75, "000000", space=4)
                run = p.add_run(text)
                fmt_run(run, {"size_pt": 11, "bold": True}, self.fonts)
                first = False
        U.row_flags(t.rows[0], header=False, cant_split=True)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(4)

    def _code(self, b: CodeBlock):
        if b.caption:
            c = self._p("Caption"); c.paragraph_format.keep_with_next = True
            c.add_run(b.caption)
        lines = b.code.rstrip("\n").split("\n")
        for i, line in enumerate(lines):
            p = self._p("Code Block")
            p.add_run(line if line else " ")
            p.paragraph_format.keep_together = True
            U.para_shade(p, "F2F2F2")
            U.para_border(p, ["left", "right"] + (["top"] if i == 0 else []) + (["bottom"] if i == len(lines) - 1 else []),
                          "single", 0.5, "BFBFBF", 4)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(4)

    def _equation(self, b: Equation):
        # plain-text equation; real Word OMML equations are a later polish item
        p = self._p("Body Text")
        p.paragraph_format.alignment = ALIGN["center"]
        r = p.add_run(b.latex); r.italic = True
        self._eq_n = getattr(self, "_eq_n", 0) + 1
        if b.number:
            p.add_run(f"        ({self._eq_n})")

    def _references(self):
        cfg = self.preset.get("references", {})
        hang = cfg.get("hanging_cm", 1.0)
        for i, ref in enumerate(self.spec.references, 1):
            p = self._p("Body Text")
            p.paragraph_format.left_indent = Cm(hang)
            p.paragraph_format.first_line_indent = Cm(-hang)
            p.paragraph_format.alignment = ALIGN["left"]
            p.paragraph_format.tab_stops.add_tab_stop(Cm(hang))
            if cfg.get("line_spacing"): p.paragraph_format.line_spacing = cfg["line_spacing"]
            if cfg.get("space_after_pt") is not None: p.paragraph_format.space_after = Pt(cfg["space_after_pt"])
            run = p.add_run(f"[{i}]\t{ref}")
            if cfg.get("size_pt"): run.font.size = Pt(cfg["size_pt"])
