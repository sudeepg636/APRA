"""Low-level OOXML helpers (things python-docx can't do directly)."""
from __future__ import annotations
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

PPR_ORDER = ["pStyle","keepNext","keepLines","pageBreakBefore","framePr","widowControl","numPr",
    "suppressLineNumbers","pBdr","shd","tabs","suppressAutoHyphens","kinsoku","wordWrap","overflowPunct",
    "topLinePunct","autoSpaceDE","autoSpaceDN","bidi","adjustRightInd","snapToGrid","spacing","ind",
    "contextualSpacing","mirrorIndents","suppressOverlap","jc","textDirection","textAlignment",
    "textboxTightWrap","outlineLvl","divId","cnfStyle","rPr","sectPr","pPrChange"]
TBLPR_ORDER = ["tblStyle","tblpPr","tblOverlap","bidiVisual","tblStyleRowBandSize","tblStyleColBandSize",
    "tblW","jc","tblCellSpacing","tblInd","tblBorders","shd","tblLayout","tblCellMar","tblLook"]
TCPR_ORDER = ["cnfStyle","tcW","gridSpan","hMerge","vMerge","tcBorders","shd","noWrap","tcMar",
    "textDirection","tcFitText","vAlign","hideMark"]
SECT_ORDER = ["headerReference","footerReference","footnotePr","endnotePr","type","pgSz","pgMar","paperSrc",
    "pgBorders","lnNumType","pgNumType","cols","formProt","vAlign","noEndnote","titlePg","textDirection",
    "bidi","rtlGutter","docGrid","printerSettings"]

def _local(el) -> str:
    return el.tag.split("}")[1]

def insert_ordered(parent, child, order):
    """Insert child into parent respecting the schema's child order (Word is strict)."""
    name = _local(child)
    for old in parent.findall(child.tag):
        parent.remove(old)
    idx = order.index(name)
    for existing in list(parent):
        try:
            if order.index(_local(existing)) > idx:
                existing.addprevious(child)
                return child
        except ValueError:
            continue
    parent.append(child)
    return child

def el(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(k.replace("_", ":", 1)), str(v))
    return e

# ---------------- fonts ----------------
def force_font(font, name: str):
    """Set a font on a python-docx Font (run or style) for all scripts, dropping theme overrides."""
    font.name = name
    rPr = font._element.get_or_add_rPr()
    rf = rPr.get_or_add_rFonts()
    for a in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        rf.attrib.pop(qn("w:" + a), None)
    for a in ("ascii", "hAnsi", "eastAsia", "cs"):
        rf.set(qn("w:" + a), name)

# ---------------- borders / shading ----------------
_BORDER_VAL = {"single": "single", "double": "double", "dashed": "dashed", "dotted": "dotted", "none": "nil",
               "nil": "nil"}    # set_page_border(style "nil") writes an explicit no-border

def border_el(tag: str, style="single", width_pt=0.75, color="000000", space=0):
    sz = max(2, min(96, int(round(width_pt * 8))))           # eighths of a point
    return el(tag, w_val=_BORDER_VAL.get(style, "single"), w_sz=sz, w_space=space, w_color=color)

def para_border(paragraph, sides, style="single", width_pt=0.75, color="000000", space=1):
    pPr = paragraph._p.get_or_add_pPr()
    bdr = el("w:pBdr")
    for s in ("top", "left", "bottom", "right"):
        if s in sides:
            bdr.append(border_el("w:" + s, style, width_pt, color, space))
    insert_ordered(pPr, bdr, PPR_ORDER)

def para_shade(paragraph, fill: str):
    insert_ordered(paragraph._p.get_or_add_pPr(), el("w:shd", w_val="clear", w_color="auto", w_fill=fill), PPR_ORDER)

def cell_shade(cell, fill: str):
    insert_ordered(cell._tc.get_or_add_tcPr(), el("w:shd", w_val="clear", w_color="auto", w_fill=fill), TCPR_ORDER)

def table_borders(table, style="single", width_pt=0.75, color="000000"):
    tblPr = table._tbl.tblPr
    b = el("w:tblBorders")
    for s in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b.append(border_el("w:" + s, style, width_pt, color))
    insert_ordered(tblPr, b, TBLPR_ORDER)

def table_rules(table, width_pt=0.5, color="000000"):
    """IEEE / booktabs look: a rule above the table, one under the header row, one below the table."""
    rows = table.rows
    if not rows:
        return
    def cell_border(cell, side):
        tcPr = cell._tc.get_or_add_tcPr()
        b = tcPr.find(qn("w:tcBorders"))
        if b is None:
            b = el("w:tcBorders"); insert_ordered(tcPr, b, TCPR_ORDER)
        b.append(border_el("w:" + side, "single", width_pt, color))
    for c in rows[0].cells:
        cell_border(c, "top"); cell_border(c, "bottom")
    if len(rows) > 1:
        for c in rows[-1].cells:
            cell_border(c, "bottom")


def table_layout(table, total_twips: int, col_twips: list[int], cell_margin_twips=(50, 90)):
    tblPr = table._tbl.tblPr
    insert_ordered(tblPr, el("w:tblW", w_w=total_twips, w_type="dxa"), TBLPR_ORDER)
    insert_ordered(tblPr, el("w:jc", w_val="center"), TBLPR_ORDER)
    insert_ordered(tblPr, el("w:tblLayout", w_type="fixed"), TBLPR_ORDER)
    mar = el("w:tblCellMar")
    v, h = cell_margin_twips
    for s, val in (("top", v), ("left", h), ("bottom", v), ("right", h)):
        mar.append(el("w:" + s, w_w=val, w_type="dxa"))
    insert_ordered(tblPr, mar, TBLPR_ORDER)
    grid = table._tbl.tblGrid
    for gc, w in zip(grid.findall(qn("w:gridCol")), col_twips):
        gc.set(qn("w:w"), str(w))
    for row in table.rows:
        for cell, w in zip(row.cells, col_twips):
            insert_ordered(cell._tc.get_or_add_tcPr(), el("w:tcW", w_w=w, w_type="dxa"), TCPR_ORDER)

def row_flags(row, header=False, cant_split=True):
    trPr = row._tr.get_or_add_trPr()
    if cant_split:
        trPr.append(el("w:cantSplit"))
    if header:
        trPr.append(el("w:tblHeader"))

# ---------------- fields ----------------
def _fld(par, kind):
    r = par.add_run()
    r._r.append(el("w:fldChar", w_fldCharType=kind))
    return r

def add_field(par, instr: str, result: str = "") -> list:
    """Complex field (PAGE, SEQ, TOC...). Returns the result run so callers can format it."""
    _fld(par, "begin")
    ir = par.add_run()
    it = el("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = f" {instr} "
    ir._r.append(it)
    _fld(par, "separate")
    rr = par.add_run(result)
    _fld(par, "end")
    return rr

# ---------------- section (page) setup ----------------
def set_page_border(sectPr, cfg: dict):
    if not cfg or cfg.get("style", "single") == "none":
        return
    b = el("w:pgBorders", w_offsetFrom=cfg.get("offset_from", "page"))
    for s in ("top", "left", "bottom", "right"):
        if s in cfg.get("sides", ["top", "left", "bottom", "right"]):
            b.append(border_el("w:" + s, cfg.get("style", "single"), cfg.get("width_pt", 3),
                               cfg.get("color", "000000"), cfg.get("space_pt", 24)))
    insert_ordered(sectPr, b, SECT_ORDER)

def set_columns(sectPr, n: int = 1, gap_cm: float = 0.5) -> None:
    """Text columns of a section (w:cols); n=1 writes a single column explicitly (LibreOffice carries
    the previous section's columns over otherwise)."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    for old in sectPr.findall(qn("w:cols")):
        sectPr.remove(old)
    cols = OxmlElement("w:cols")
    cols.set(qn("w:num"), str(max(1, int(n))))
    cols.set(qn("w:space"), str(int(gap_cm * 567)))
    # schema order: w:cols comes after w:pgNumType and before w:docGrid / w:titlePg
    after = [qn(t) for t in ("w:formProt", "w:vAlign", "w:noEndnote", "w:titlePg", "w:textDirection", "w:bidi",
                             "w:rtlGutter", "w:docGrid", "w:printerSettings")]
    nxt = next((c for c in sectPr if c.tag in after), None)
    if nxt is not None:
        nxt.addprevious(cols)
    else:
        sectPr.append(cols)


def set_page_numbering(sectPr, fmt: str, start: int | None):
    attrs = {"w_fmt": fmt}
    if start is not None:
        attrs["w_start"] = start
    insert_ordered(sectPr, el("w:pgNumType", **attrs), SECT_ORDER)

# ---------------- numbering (restartable ordered lists) ----------------
def new_list_instance(doc, style_name="List Number") -> int | None:
    """Create a fresh w:num so each ordered list starts at 1. Returns numId or None."""
    try:
        numbering = doc.part.numbering_part.element
        style = doc.styles[style_name]
        base = style.element.pPr.numPr.numId.val
        abstract = None
        for n in numbering.findall(qn("w:num")):
            if int(n.get(qn("w:numId"))) == base:
                abstract = n.find(qn("w:abstractNumId")).get(qn("w:val"))
        if abstract is None:
            return None
        ids = [int(n.get(qn("w:numId"))) for n in numbering.findall(qn("w:num"))]
        nid = max(ids) + 1
        num = el("w:num", w_numId=nid)
        num.append(el("w:abstractNumId", w_val=abstract))
        ov = el("w:lvlOverride", w_ilvl=0)
        ov.append(el("w:startOverride", w_val=1))
        num.append(ov)
        numbering.append(num)
        return nid
    except Exception:
        return None
