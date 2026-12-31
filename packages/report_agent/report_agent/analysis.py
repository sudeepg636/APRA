"""Pre-pass over the spec: decides every number once, so the TOC, captions, headings
and {{ref:id}} cross-references can never disagree with each other."""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from .spec import ReportSpec, Section, Heading, TableBlock, Figure, Diagram, Gallery

DEFAULT_TITLES = {
    "abstract": "ABSTRACT", "certificate": "CERTIFICATE", "declaration": "DECLARATION",
    "acknowledgement": "ACKNOWLEDGEMENT", "toc": "TABLE OF CONTENTS",
    "list_of_figures": "LIST OF FIGURES", "list_of_tables": "LIST OF TABLES",
    "references": "REFERENCES", "appendix": "APPENDIX", "gallery": "PROJECT GALLERY",
}
FRONT_KINDS = {"cover", "abstract", "certificate", "declaration", "acknowledgement", "toc",
               "list_of_figures", "list_of_tables"}
BACK_KINDS = {"references", "appendix", "gallery"}

def roman(n: int) -> str:
    out = ""
    for v, s in [(1000,"M"),(900,"CM"),(500,"D"),(400,"CD"),(100,"C"),(90,"XC"),(50,"L"),
                 (40,"XL"),(10,"X"),(9,"IX"),(5,"V"),(4,"IV"),(1,"I")]:
        while n >= v:
            out += s; n -= v
    return out

def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().upper()


def chapter_title(fmt: str, label: str, title: str) -> str:
    """One-line chapter heading, e.g. fmt "{label}: {TITLE}" -> "CHAPTER 1: INTRODUCTION"."""
    return fmt.format(label=label, TITLE=title.upper(), title=title).strip()

@dataclass
class Entry:
    kind: str            # "toc" | "figure" | "table"
    level: int
    text: str            # text shown in the TOC line
    page: int | None = None

@dataclass
class Analysis:
    sections: list[Section]
    heading_label: dict[int, str] = field(default_factory=dict)    # id(block) -> "1.2"
    caption_label: dict[int, str] = field(default_factory=dict)    # id(block) -> "Figure 3.1"
    caption_seq: dict[int, tuple[str, int, str]] = field(default_factory=dict)  # id -> (kind, n, prefix)
    chapter_label: dict[str, str] = field(default_factory=dict)    # section id -> "CHAPTER I"
    refs: dict[str, str] = field(default_factory=dict)             # block id -> "Figure 3.1"
    toc: list[Entry] = field(default_factory=list)
    figures: list[Entry] = field(default_factory=list)
    tables: list[Entry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cap_fmt: dict[str, tuple[str, str, bool]] = field(default_factory=dict)  # "Figure" -> (word, separator, per_chapter)

    def sep(self, kind: str) -> str:
        return self.cap_fmt.get(kind, ("", ": ", True))[1]

def caption_format(fmt: str | None, default_word: str) -> tuple[str, str, bool]:
    """'Fig. {chapter}.{n} - {text}' -> ('Fig.', ' - ', True)."""
    fmt = fmt or f"{default_word} {{chapter}}.{{n}}: {{text}}"
    word = fmt.split("{")[0].strip() or default_word
    m = re.search(r"\{n\}(.*?)\{text\}", fmt, re.S)
    sep = m.group(1) if m and m.group(1) else ": "
    return word, sep, "{chapter}" in fmt

def effective_sections(spec: ReportSpec) -> list[Section]:
    return _effective(spec)[0]

def _effective(spec: ReportSpec) -> tuple[list[Section], list[str]]:
    warns: list[str] = []
    if spec.auto_front_matter:
        from .frontmatter import expand_front_matter       # Stage 5: cover, certificate, declaration, ... generated from meta
        secs, warns = expand_front_matter(spec)
    else:
        secs = list(spec.sections)
    if spec.references and not any(s.kind == "references" for s in secs):
        secs.append(Section(id="references", kind="references", title="REFERENCES", page_numbering="arabic"))
    return secs, warns

def analyze(spec: ReportSpec, depth: int = 2, caps_h1: bool = True, captions: dict | None = None) -> Analysis:
    secs, fm_warnings = _effective(spec)
    a = Analysis(sections=secs, warnings=list(fm_warnings))
    captions = captions or {}
    a.cap_fmt = {"Figure": caption_format(captions.get("figure_format"), "Figure"),
                 "Table": caption_format(captions.get("table_format"), "Table")}
    try:                                            # "CHAPTER {roman}" (default) or e.g. "CHAPTER {n}"
        from .presets import load_preset
        numbering = load_preset(spec.preset).get("numbering", {})
        label_fmt = numbering.get("chapter_label") or "CHAPTER {roman}"
        title_fmt = numbering.get("chapter_title_format")          # one-line headings: same text in the TOC
    except Exception:
        label_fmt, title_fmt = "CHAPTER {roman}", None
    gf = gt = 0                                     # running numbers when the format has no {chapter}
    ch = 0
    for s in a.sections:
        prefix = ""
        if s.kind == "chapter":
            ch += 1
            prefix = str(ch)
            a.chapter_label[s.id] = label_fmt.format(roman=roman(ch), n=ch)
            a.toc.append(Entry("toc", 1, chapter_title(title_fmt, a.chapter_label[s.id], s.title or "") if title_fmt
                               else f"{a.chapter_label[s.id]}  {(s.title or '').upper()}".strip()))
        elif s.kind in BACK_KINDS or (s.kind == "custom" and s.title):
            a.toc.append(Entry("toc", 1, (s.title or DEFAULT_TITLES.get(s.kind, "")).upper()))
            prefix = "A" if s.kind == "appendix" else "G" if s.kind == "gallery" else ""
        n1 = n2 = n3 = nf = nt = 0
        for b in s.blocks:
            if isinstance(b, Heading):
                label = ""
                if b.numbered and s.kind == "chapter":
                    if b.level == 1:
                        n1 += 1; n2 = n3 = 0; label = f"{ch}.{n1}"
                    elif b.level == 2:          # no level above in this chapter: 2.1, not 2.0.1
                        n2 += 1; n3 = 0; label = f"{ch}.{n1}.{n2}" if n1 else f"{ch}.{n2}"
                    elif b.level == 3:
                        n3 += 1; label = ".".join(str(x) for x in (ch, n1, n2, n3) if x)
                    if numbering.get("heading_style") == "ieee":      # IEEE: A. / 1) / a), by depth used
                        depth_used = b.level - (1 if n1 == 0 and b.level > 1 else 0)
                        k = {1: n1, 2: n2, 3: n3}.get(b.level, 0)
                        label = {1: f"{chr(64 + k)}.", 2: f"{k})", 3: f"{chr(96 + k)})"}.get(depth_used, label)
                a.heading_label[id(b)] = label
                if b.in_toc and b.level + 1 <= depth:
                    t = b.text.upper() if (b.level == 1 and caps_h1) else b.text
                    a.toc.append(Entry("toc", b.level + 1, f"{label}  {t}".strip()))
            elif isinstance(b, (Figure, Diagram)):
                word, sep, per_ch = a.cap_fmt["Figure"]
                nf += 1; gf += 1
                n, pre = (nf, prefix) if per_ch else (gf, "")
                lab = f"{word} {pre + '.' if pre else ''}{n}"
                a.caption_label[id(b)] = lab
                a.caption_seq[id(b)] = ("Figure", n, pre)
                a.refs[b.id] = lab
                a.figures.append(Entry("figure", 1, f"{lab}{sep}{b.caption}"))
            elif isinstance(b, Gallery):                # every photo is a figure: Figure G.1, G.2 ...
                word, sep, per_ch = a.cap_fmt["Figure"]
                for it in b.items:
                    nf += 1; gf += 1
                    n, pre = (nf, prefix) if per_ch else (gf, "")
                    lab = f"{word} {pre + '.' if pre else ''}{n}"
                    a.caption_label[id(it)] = lab
                    a.caption_seq[id(it)] = ("Figure", n, pre)
                    a.figures.append(Entry("figure", 1, f"{lab}{sep}{it.caption}"))
            elif isinstance(b, TableBlock) and b.caption:
                word, sep, per_ch = a.cap_fmt["Table"]
                nt += 1; gt += 1
                n, pre = (nt, prefix) if per_ch else (gt, "")
                shown = roman(n) if captions.get("table_numbering") == "roman" else n
                lab = f"{word} {pre + '.' if pre else ''}{shown}"
                a.caption_label[id(b)] = lab
                a.caption_seq[id(b)] = ("Table", n, pre)
                a.refs[b.id] = lab
                a.tables.append(Entry("table", 1, f"{lab}{sep}{b.caption}"))
            elif isinstance(b, TableBlock):
                a.refs[b.id] = b.id
    return a

_REF = re.compile(r"\{\{ref:([A-Za-z0-9_\-]+)\}\}")

def resolve_refs(text: str, a: Analysis) -> str:
    def sub(m):
        k = m.group(1)
        if k not in a.refs:
            msg = f"unknown reference {{{{ref:{k}}}}}"
            if msg not in a.warnings:
                a.warnings.append(msg)
            return "[?]"
        return a.refs[k]
    return _REF.sub(sub, text)
