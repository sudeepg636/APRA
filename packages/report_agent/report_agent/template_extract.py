"""Read an uploaded .docx (a template or a finished sample report) and turn its formatting into a preset.

Everything is measured from the document itself: page size, margins, page border, fonts, body / heading / caption
styles, header + footer, page-number formats, front-matter order and title colours, the INDEX table, chapter
names with their numbered sections, back matter (references / appendix / gallery) and the logos on the cover.
Anything that cannot be detected keeps the value of a base preset, and is reported in `notes`, so the result is
always a complete preset the renderers can use.
"""
from __future__ import annotations
import copy, io, re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

CHAPTER_RE = re.compile(r"^\s*chapter\s*[-–:.]?\s*([ivxlcdm]+|\d+)\b\s*[-–:.]?\s*(.*)$", re.I | re.S)
SECTION_RE = re.compile(r"^\s*(\d+)\.(\d+)(?:\.(\d+))?\s*[:.)\-–]?\s+([A-Za-z(].*?)\s*:?\s*$")
CHAPTER_NUM_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)*\s*[:.)\-–]?\s*")
CAPTION_RE = re.compile(r"^\s*(Figure|Fig\.?|Table)\s*(\d+)(?:\.(\d+))?\s*([:.\-–])\s*\S", re.I)
YEAR_RE = re.compile(r"\b(?:19|20)\d\d\s*[-–/]\s*(?:\d{2}|\d{4})\b")
USN_RE = re.compile(r"\b\d[A-Z]{2}\d{2}[A-Z]{2,3}\d{3}\b")
FRONT_TITLES = {"CERTIFICATE": "certificate", "BONAFIDE CERTIFICATE": "certificate", "DECLARATION": "declaration",
                "ACKNOWLEDGEMENT": "acknowledgement", "ACKNOWLEDGMENT": "acknowledgement", "ACKNOWLEDGEMENTS": "acknowledgement",
                "ABSTRACT": "abstract", "INDEX": "toc", "TABLE OF CONTENTS": "toc", "CONTENTS": "toc",
                "LIST OF FIGURES": "list_of_figures", "LIST OF TABLES": "list_of_tables"}
BACK_TITLES = {"REFERENCES": "references", "BIBLIOGRAPHY": "references", "APPENDIX": "appendix",
               "APPENDICES": "appendix", "PROJECT GALLERY": "gallery", "GALLERY": "gallery",
               "PHOTO GALLERY": "gallery", "PROJECT GALERY": "gallery", "SNAPSHOTS": "gallery"}
PAGE_SIZES = {"A4": (21.0, 29.7), "Letter": (21.59, 27.94), "Legal": (21.59, 35.56)}

@dataclass
class Item:
    kind: str                     # "p" | "tbl"
    obj: object
    sec: int                      # Word section index
    text: str = ""
    pics: list[str] = field(default_factory=list)   # r:embed ids of pictures in this paragraph

@dataclass
class Extraction:
    preset: dict
    notes: list[str]              # human-readable: what was detected / what fell back to the base preset
    logos: dict[str, bytes]       # "university" / "college" -> PNG bytes
    detected: list[str]

# ---------------------------------------------------------------- effective formatting (run -> style chain -> defaults)
def _chain(style):
    while style is not None:
        yield style
        style = style.base_style

def _defaults(doc):
    rpr = doc.styles.element.find(qn("w:docDefaults") + "/" + qn("w:rPrDefault") + "/" + qn("w:rPr"))
    size = font = None
    if rpr is not None:
        sz = rpr.find(qn("w:sz"))
        if sz is not None and sz.get(qn("w:val")):
            size = int(sz.get(qn("w:val"))) / 2
        rf = rpr.find(qn("w:rFonts"))
        if rf is not None:
            font = rf.get(qn("w:ascii")) or rf.get(qn("w:hAnsi"))
    return size or 11.0, font

class Fmt:
    def __init__(self, doc):
        self.def_size, self.def_font = _defaults(doc)

    def size(self, run, p) -> float:
        if run.font.size: return run.font.size.pt
        for st in _chain(p.style):
            if st.font.size: return st.font.size.pt
        return self.def_size

    def font(self, run, p) -> str | None:
        if run.font.name: return run.font.name
        for st in _chain(p.style):
            if st.font.name: return st.font.name
        return self.def_font

    @staticmethod
    def flag(run, p, name) -> bool:
        v = getattr(run.font, name)
        if v is not None: return bool(v)
        for st in _chain(p.style):
            v = getattr(st.font, name)
            if v is not None: return bool(v)
        return False

    @staticmethod
    def color(run, p) -> str | None:
        for f in [run.font] + [st.font for st in _chain(p.style)]:
            try:
                if f.color is not None and f.color.type is not None and f.color.rgb is not None:
                    c = str(f.color.rgb).upper()
                    return None if c in ("000000", "AUTO") else c
            except (AttributeError, ValueError):
                continue
        return None

    @staticmethod
    def align(p) -> str | None:
        a = p.alignment
        if a is None:
            for st in _chain(p.style):
                if st.paragraph_format.alignment is not None:
                    a = st.paragraph_format.alignment; break
        if a is None: return None
        return {0: "left", 1: "center", 2: "right", 3: "justify"}.get(int(a), None)

    @staticmethod
    def line_spacing(p) -> float | None:
        ls = p.paragraph_format.line_spacing
        if ls is None:
            for st in _chain(p.style):
                if st.paragraph_format.line_spacing is not None:
                    ls = st.paragraph_format.line_spacing; break
        return round(float(ls), 2) if isinstance(ls, float) and 0.8 <= ls <= 3.0 else None

    def describe(self, p) -> dict:
        """Dominant run formatting of a paragraph (by number of characters)."""
        sizes, fonts, colors = Counter(), Counter(), Counter()
        bold = italic = under = caps = total = 0
        for r in p.runs:
            n = len(r.text.strip())
            if not n: continue
            total += n
            sizes[self.size(r, p)] += n
            f = self.font(r, p)
            if f: fonts[f] += n
            c = self.color(r, p)
            colors[c] += n
            bold += n * self.flag(r, p, "bold"); italic += n * self.flag(r, p, "italic")
            under += n * self.flag(r, p, "underline"); caps += n * self.flag(r, p, "all_caps")
        if not total:
            return {}
        d = {"size_pt": sizes.most_common(1)[0][0], "bold": bold * 2 > total, "italic": italic * 2 > total,
             "underline": under * 2 > total, "all_caps": caps * 2 > total,
             "font": fonts.most_common(1)[0][0] if fonts else None, "color": colors.most_common(1)[0][0]}
        al = self.align(p)
        if al: d["align"] = al
        return d

def _mode(values, default=None):
    vals = [v for v in values if v is not None]
    return Counter(vals).most_common(1)[0][0] if vals else default

def _norm_title(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[:.\s]+$", "", t)).strip().upper()

# ---------------------------------------------------------------- walk the body in order
def _items(doc) -> list[Item]:
    out, sec = [], 0
    for el in doc.element.body.iterchildren():
        tag = el.tag.split("}")[1]
        if tag == "p":
            p = Paragraph(el, doc)
            pics = [b.get(qn("r:embed")) for b in el.iter(qn("a:blip")) if b.get(qn("r:embed"))]
            out.append(Item("p", p, sec, p.text, pics))
            ppr = el.find(qn("w:pPr"))
            if ppr is not None and ppr.find(qn("w:sectPr")) is not None:
                sec += 1                                  # this paragraph closes a Word section
        elif tag == "tbl":
            out.append(Item("tbl", Table(el, doc), sec))
    return out

def _hf_text(part_paragraphs) -> tuple[str, bool]:
    """Header/footer text and whether it contains a PAGE field."""
    text, page = [], False
    for p in part_paragraphs:
        xml = p._p.xml
        if re.search(r"instrText[^>]*>\s*PAGE\b", xml) or re.search(r'w:instr="\s*PAGE\b', xml):
            page = True
        text.append(p.text)
    return "\n".join(text).strip(), page

def _split_lr(text: str) -> tuple[str, str]:
    parts = [x.strip() for x in re.split(r"\t+| {3,}", text) if x.strip()]
    if not parts: return "", ""
    if len(parts) == 1: return parts[0], ""
    return parts[0], " ".join(parts[1:])

def _tokenize(part: str, title_variants: set[str]) -> str:
    if not part: return part
    if YEAR_RE.fullmatch(part.strip()): return "{academic_year}"
    s = YEAR_RE.sub("{academic_year}", part)
    key = re.sub(r"[^A-Z0-9]+", "", s.upper())
    if key and key in title_variants: return "{title|upper}" if s.isupper() else "{title}"
    m = re.match(r"^(Dept\.?|Department)\s+of\s+(.+)$", s, re.I)
    if m: return f"{m.group(1)} of {{branch_short}}"
    return s

def _border(sectPr) -> dict | None:
    pb = sectPr.find(qn("w:pgBorders"))
    if pb is None: return None
    sides = [c for c in pb if c.tag.split("}")[1] in ("top", "left", "bottom", "right")]
    if not sides: return None
    s0 = sides[0]
    val = s0.get(qn("w:val"), "single")
    style = {"single": "single", "double": "double", "dashed": "dashed", "dotted": "dotted", "thick": "single",
             "nil": "none", "none": "none"}.get(val, "single")
    return {"style": style, "width_pt": round(int(s0.get(qn("w:sz"), "24")) / 8, 2),
            "color": (s0.get(qn("w:color")) or "000000").upper().replace("AUTO", "000000"),
            "offset_from": pb.get(qn("w:offsetFrom"), "text"), "space_pt": int(s0.get(qn("w:space"), "24")),
            "sides": [c.tag.split("}")[1] for c in sides]}

def _page_fmt(sectPr) -> str | None:
    pn = sectPr.find(qn("w:pgNumType"))
    return pn.get(qn("w:fmt")) if pn is not None else None

def _logo_row(png: bytes) -> bytes:
    """College banners often carry 'Department of ... / Approved by ...' as baked-in text under the logos. The cover
    writes those lines as real text, so keep only the top logo row when a blank band clearly separates it from the
    rest (and the row is still a sizeable part of the image, so a logo with an inner gap is never cut)."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(png)).convert("RGB")
    ink = ImageOps.invert(im.convert("L")).point(lambda v: 255 if v > 20 else 0)
    rows = [ink.crop((0, y, im.width, y + 1)).getbbox() is not None for y in range(im.height)]
    seen, cut = False, None
    for y, v in enumerate(rows):
        if v: seen = True
        elif seen and not any(rows[y:y + max(3, im.height // 60)]):
            cut = y; break
    if cut is None or cut < im.height * 0.35 or not any(rows[cut:]):
        return png
    top = im.crop((0, 0, im.width, cut))
    bbox = ImageOps.invert(top.convert("L")).point(lambda v: 255 if v > 20 else 0).getbbox()
    if bbox: top = top.crop(bbox)
    buf = io.BytesIO(); top.save(buf, "PNG")
    return buf.getvalue()

def _to_png(blob: bytes) -> tuple[bytes, float] | None:
    """-> (png bytes, aspect w/h) or None for formats Pillow can't read (EMF/WMF/SVG)."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(blob)); im.load()
        if im.mode not in ("RGB", "RGBA", "L", "LA"): im = im.convert("RGBA")
        buf = io.BytesIO(); im.save(buf, "PNG")
        return buf.getvalue(), im.width / max(1, im.height)
    except Exception:
        return None

# ---------------------------------------------------------------- the extractor
def extract(path: str | Path, base: dict) -> Extraction:
    doc = Document(str(path))
    F = Fmt(doc)
    preset = copy.deepcopy(base)
    preset.pop("logos", None); preset.pop("outline", None); preset.pop("subtopics", None)
    notes: list[str] = []
    detected: list[str] = []
    logos: dict[str, bytes] = {}
    items = _items(doc)
    secs = doc.sections
    paras = [i for i in items if i.kind == "p"]

    # ---- landmarks
    ch_idx = [k for k, it in enumerate(items) if it.kind == "p" and CHAPTER_RE.match(it.text or "") and len(it.text.split()) <= 12]
    first_ch = ch_idx[0] if ch_idx else None
    front: list[tuple[int, str]] = []
    for k, it in enumerate(items[: first_ch if first_ch is not None else len(items)]):
        if it.kind == "p" and it.text.strip() and len(it.text.split()) <= 5:
            kind = FRONT_TITLES.get(_norm_title(it.text))
            if kind and kind not in [f for _, f in front]:
                front.append((k, kind))
    back: list[tuple[int, str, str]] = []
    if first_ch is not None:
        for k in range(first_ch, len(items)):
            it = items[k]
            if it.kind == "p" and it.text.strip() and len(it.text.split()) <= 4:
                t = _norm_title(it.text)
                kind = BACK_TITLES.get(t)
                if kind and kind not in [b for _, b, _ in back]:
                    back.append((k, kind, t))
    main_end = back[0][0] if back else len(items)

    # ---- page setup (main matter section = the one holding chapter I)
    main_sec = items[first_ch].sec if first_ch is not None else (len(secs) - 1)
    main_sec = min(main_sec, len(secs) - 1)
    ms = secs[main_sec]
    w, h = round(ms.page_width.cm, 2), round(ms.page_height.cm, 2)
    size = next((n for n, (pw, ph) in PAGE_SIZES.items() if abs(pw - min(w, h)) < 0.3 and abs(ph - max(w, h)) < 0.3), None)
    pg = preset.setdefault("page", {})
    if size:
        pg["size"] = size
    else:
        pg["size"] = "custom"; pg["size_cm"] = {"width": w, "height": h}
    pg["margins_cm"] = {"top": round(ms.top_margin.cm, 2), "bottom": round(ms.bottom_margin.cm, 2),
                        "left": round(ms.left_margin.cm, 2), "right": round(ms.right_margin.cm, 2),
                        "header": round(ms.header_distance.cm, 2), "footer": round(ms.footer_distance.cm, 2)}
    detected.append("page size and margins")
    first_front_sec = items[front[0][0]].sec if front else None
    cover_items = [it for it in items if it.sec == 0] if (len(secs) > 1 and first_front_sec not in (None, 0)) \
        else (items[: front[0][0]] if front and front[0][0] > 0 else [])
    has_cover = any(it.text.strip() or it.pics for it in cover_items)
    if has_cover and len(secs) > 1 and cover_items and cover_items[0].sec == 0 and main_sec != 0:
        c = secs[0]
        cm = {"top": round(c.top_margin.cm, 2), "bottom": round(c.bottom_margin.cm, 2),
              "left": round(c.left_margin.cm, 2), "right": round(c.right_margin.cm, 2)}
        if cm != {k: pg["margins_cm"][k] for k in cm}:
            pg["cover_margins_cm"] = cm; detected.append("cover margins")
        else:
            pg.pop("cover_margins_cm", None)
    border = None
    for s in [secs[main_sec]] + list(secs):
        border = _border(s._sectPr)
        if border: break
    if border:
        pg["border"] = border; detected.append("page border")
    else:
        pg["border"] = {"style": "none"}; notes.append("no page border found: none will be drawn")

    # ---- body text
    chapter_range = items[first_ch:main_end] if first_ch is not None else items
    body = [F.describe(it.obj) | {"ls": F.line_spacing(it.obj)} for it in chapter_range
            if it.kind == "p" and len(it.text.split()) >= 25]
    if not body:
        body = [F.describe(it.obj) | {"ls": F.line_spacing(it.obj)} for it in paras if len(it.text.split()) >= 25]
    st = preset.setdefault("styles", {})
    if body:
        st["body"] = {**st.get("body", {}), "size_pt": _mode(b.get("size_pt") for b in body),
                      "align": _mode((b.get("align") for b in body), "justify")}
        ls = _mode(b.get("ls") for b in body)
        if ls: st["body"]["line_spacing"] = ls
        font = _mode(b.get("font") for b in body)
        if font: preset.setdefault("fonts", {})["body"] = font
        detected.append("body text style")
    else:
        notes.append("no long paragraphs found: body text style kept from the base preset")
    body_size = st.get("body", {}).get("size_pt", 12)

    def style_from(descs: list[dict], key: str, label: str):
        descs = [d for d in descs if d]
        if not descs: return False
        s = {**st.get(key, {})}
        s["size_pt"] = _mode(d.get("size_pt") for d in descs)
        s["bold"] = _mode(d.get("bold") for d in descs)
        al = _mode(d.get("align") for d in descs)
        if al: s["align"] = "left" if al == "justify" else al     # a one-line justified heading is a left heading
        return s

    # ---- chapters + sections (outline)
    title_variants: set[str] = set()
    chapters: list[str] = []
    outline: dict[str, list[str]] = {}
    subtopics: dict[str, list[str]] = {}
    h1d, h2d, chd = [], [], []
    for n, k in enumerate(ch_idx):
        it = items[k]
        m = CHAPTER_RE.match(it.text)
        rest = (m.group(2) or "").strip()
        chd.append(F.describe(it.obj))
        title, j = rest.split("\n")[0].strip() if rest else "", k + 1
        if not title:
            while j < len(items) and items[j].kind == "p" and not items[j].text.strip(): j += 1
            if j < len(items) and items[j].kind == "p" and len(items[j].text.split()) <= 12:
                title = items[j].text.strip()
        title = _norm_title(CHAPTER_NUM_PREFIX.sub("", title)) or f"CHAPTER {n + 1}"
        chapters.append(title)
        end = ch_idx[n + 1] if n + 1 < len(ch_idx) else main_end
        heads: list[str] = []
        cur = None
        for it2 in items[k + 1:end]:
            if it2.kind != "p" or not it2.text.strip() or len(it2.text.split()) > 12: continue
            sm = SECTION_RE.match(it2.text)
            if not sm or int(sm.group(1)) != n + 1: continue
            d = F.describe(it2.obj)
            if not d or not (d.get("bold") or d.get("size_pt", 0) > body_size): continue
            text = re.sub(r"\s+", " ", sm.group(4)).strip(" :")
            if sm.group(3):
                h2d.append(d)
                if cur: subtopics.setdefault(f"{title}|{cur}", []).append(text)
            else:
                h1d.append({**d, "upper": text.isupper()})
                cur = text.upper()
                if cur not in heads: heads.append(cur)
        if len(heads) >= 2: outline[title] = heads          # one stray numbered line is not an outline
    if chapters:
        preset["standard_chapters"] = chapters
        preset["outline"] = outline
        if subtopics: preset["subtopics"] = subtopics
        detected.append(f"{len(chapters)} chapters ({sum(len(v) for v in outline.values())} numbered sections)")
        missing = [c for c in chapters if c not in outline]
        if missing:
            notes.append("no numbered sections found in: " + ", ".join(missing) + " (built-in outline or the chapter title is used)")
    else:
        notes.append("no 'CHAPTER ...' headings found: chapter list kept from the base preset")
    for key, descs, label in (("chapter", chd, "chapter heading"), ("h1", h1d, "section heading"), ("h2", h2d, "sub-section heading")):
        s = style_from(descs, key, label)
        if s:
            if key == "h1": s["all_caps"] = sum(1 for d in descs if d.get("all_caps") or d.get("upper")) * 2 >= len(descs)
            st[key] = s; detected.append(f"{label} style")
    if "h2" in st and "h3" in st and h2d:
        st["h3"] = {**st["h3"], "size_pt": min(st["h3"].get("size_pt", 12), st["h2"]["size_pt"])}
    hfont = _mode(d.get("font") for d in chd + h1d)
    if hfont: preset.setdefault("fonts", {})["heading"] = hfont

    # ---- captions
    caps = []
    for k, it in enumerate(items):
        if it.kind != "p": continue
        m = CAPTION_RE.match(it.text or "")
        if not m: continue
        is_tab = m.group(1).lower().startswith("tab")
        prev = items[k - 1] if k else None
        nxt = items[k + 1] if k + 1 < len(items) else None
        if is_tab:
            pos = "above" if nxt is not None and nxt.kind == "tbl" else "below" if prev is not None and prev.kind == "tbl" else None
        else:
            pos = "below" if (prev is not None and prev.pics) or it.pics else "above" if nxt is not None and nxt.pics else None
        caps.append((is_tab, m.group(1), bool(m.group(3)), m.group(4), pos, F.describe(it.obj)))
    if caps:
        figs = [c for c in caps if not c[0]] or caps
        word = _mode(c[1] for c in figs)
        word = "Fig." if word and word.lower().startswith("fig") and word.lower() != "figure" else "Figure"
        sep = _mode(c[3] for c in caps)
        sep_s = {":": ": ", ".": ". ", "-": " - ", "–": " – "}.get(sep, ": ")
        num = "{chapter}.{n}" if _mode(c[2] for c in caps) else "{n}"
        cp = preset.setdefault("captions", {})
        cp["figure_format"] = f"{word} {num}{sep_s}{{text}}"
        cp["table_format"] = f"Table {num}{sep_s}{{text}}"
        fp = _mode(c[4] for c in caps if not c[0]); tp = _mode(c[4] for c in caps if c[0])
        if fp: cp["figure_position"] = fp
        if tp: cp["table_position"] = tp
        s = style_from([c[5] for c in caps], "caption", "caption")
        if s:
            s["italic"] = _mode(c[5].get("italic") for c in caps if c[5])
            st["caption"] = s
        detected.append(f"caption style ({len(caps)} captions)")

    # ---- cover: title variants (for the header), colours, logos
    for it in cover_items:
        t = it.text.strip().strip("“”\"'")
        if 2 <= len(t.split()) <= 20:
            title_variants.add(re.sub(r"[^A-Z0-9]+", "", t.upper()))
    if has_cover:
        cv = preset.setdefault("cover", {})
        texts = [it for it in cover_items if it.kind == "p" and it.text.strip()]
        if texts:
            d = F.describe(texts[0].obj)
            cv["university_line"] = {**cv.get("university_line", {}), "size_pt": d.get("size_pt"), "bold": d.get("bold")}
            if d.get("color"): cv["university_line"]["color"] = d["color"]
        def colour_after(pred, key, skip_self=False):
            for i, it in enumerate(texts):
                if pred(it.text):
                    tgt = texts[i + 1] if skip_self and i + 1 < len(texts) else it
                    c = F.describe(tgt.obj).get("color")
                    if c: cv[key] = {**cv.get(key, {}), "color": c}
                    return
        colour_after(lambda t: re.search(r"\b(BACHELOR|MASTER)\b", t, re.I), "degree_block")
        colour_after(lambda t: USN_RE.search(t.upper()), "student_lines")
        colour_after(lambda t: re.search(r"guidance", t, re.I), "guide_lines", skip_self=True)
        imgs = []
        for it in cover_items:
            for rid in it.pics:
                part = doc.part.related_parts.get(rid)
                conv = _to_png(part.blob) if part is not None else None
                if conv: imgs.append(conv)
        if imgs:
            banner = max(imgs, key=lambda x: x[1])
            emblem = min(imgs, key=lambda x: x[1])
            if banner[1] >= 1.8:
                logos["college_full"] = banner[0]
                logos["college"] = _logo_row(banner[0])
            if emblem is not banner or banner[1] < 1.8: logos["university"] = emblem[0]
            detected.append("cover logos: " + ", ".join(k for k in ("university", "college") if k in logos))
        detected.append("cover colours")
    else:
        notes.append("no cover page found: the built-in cover layout is used")

    # ---- front matter order + title formatting
    if front:
        order = (["cover"] if has_cover else []) + [k for _, k in front]
        if "abstract" not in order:
            order.insert(1 if has_cover else 0, "abstract"); notes.append("no ABSTRACT page found: one is added after the cover")
        for opt in ("list_of_figures", "list_of_tables"):
            if opt not in order: order.append(opt)      # only rendered when the report has figures / tables
        preset["front_matter_order"] = order
        fts = preset.setdefault("front_matter_titles", {})
        for k, kind in front:
            d = F.describe(items[k].obj)
            fts[kind] = {"bold": d.get("bold", True), "underline": d.get("underline", False),
                         "align": d.get("align") or "center", **({"color": d["color"]} if d.get("color") else {}),
                         **({"size_pt": d["size_pt"]} if d.get("size_pt") else {})}
            if kind == "toc":
                preset.setdefault("toc", {})["title"] = _norm_title(items[k].text)
        detected.append("front matter: " + ", ".join(order))
        toc_k = next((k for k, kind in front if kind == "toc"), None)
        if toc_k is not None:
            nxt = next((it for it in items[toc_k + 1: toc_k + 4] if it.kind == "tbl" or it.text.strip()), None)
            toc = preset.setdefault("toc", {})
            if nxt is not None and nxt.kind == "tbl" and len(nxt.obj.rows) and len(nxt.obj.columns) <= 5:
                hdr = [re.sub(r"\s+", " ", c.text).strip().upper() for c in nxt.obj.rows[0].cells]
                toc["style"] = "table"; toc["columns"] = hdr
                ws = [int(g.get(qn("w:w")) or 0) for g in nxt.obj._tbl.tblGrid.findall(qn("w:gridCol"))]
                if len(ws) == len(hdr) and sum(ws):
                    toc["col_widths_pct"] = [round(x * 100 / sum(ws)) for x in ws]
                detected.append("index table (" + " | ".join(hdr) + ")")
            else:
                toc["style"] = "field"
    else:
        notes.append("no front-matter titles (CERTIFICATE, DECLARATION, ...) found: base preset order kept")

    # ---- back matter
    if back:
        preset["back_matter"] = [b for _, b, _ in back]
        preset.setdefault("toc", {})["extra_rows"] = [t for _, _, t in back]
        g = next((t for _, b, t in back if b == "gallery"), None)
        if g: preset["gallery_title"] = g
        r = next((t for _, b, t in back if b == "references"), None)
        if r: preset.setdefault("references", {})["heading"] = r
        detected.append("back matter: " + ", ".join(t for _, _, t in back))

    # ---- header / footer / page numbers
    hd_text, _ = _hf_text(ms.header.paragraphs)          # a linked header resolves to the previous section's
    ft_text, ft_page = _hf_text(ms.footer.paragraphs)
    if hd_text:
        l, r = _split_lr(hd_text)
        preset["header"] = {"enabled_from": "main_matter", "left": _tokenize(l, title_variants),
                            "right": _tokenize(r, title_variants), "bottom_rule": True}
        detected.append("header")
    else:
        preset["header"] = {}
    if ft_text or ft_page:
        l, r = _split_lr(ft_text)
        f = {"left": _tokenize(l, title_variants), "right": _tokenize(r, title_variants), "top_rule": True}
        if ft_page and "{page}" not in (f["left"] + f["right"]):
            if f["right"]: f["right"] += " {page}"
            else: f["right"] = "{page}"
        preset["footer"] = f
        detected.append("footer")
    front_fmt = next((_page_fmt(s._sectPr) for s in list(secs)[:max(1, main_sec)] if _page_fmt(s._sectPr)), None)
    main_fmt = _page_fmt(ms._sectPr)
    nb = preset.setdefault("numbering", {})
    if front_fmt: nb["front_matter_pages"] = front_fmt
    if main_fmt: nb["main_matter_pages"] = main_fmt
    if main_sec > 0:
        fs = secs[min(main_sec - 1, len(secs) - 1)]
        t, page = _hf_text(fs.footer.paragraphs)
        if page and not t.strip():
            preset["footer_front"] = "centered_page"
    return Extraction(preset, notes, logos, detected)
