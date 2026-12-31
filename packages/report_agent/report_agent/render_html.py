"""Stage 3 - HTML renderer. One self-contained file (images embedded), print-ready A4 CSS."""
from __future__ import annotations
import base64, html, mimetypes, re
from pathlib import Path
from .spec import (ImageBlock, Gallery, SignatureBlock, ReportSpec, Heading, Paragraph, ListBlock, TableBlock, Figure, Diagram,
                   CodeBlock, Equation, PageBreak, Spacer, Run)
from .analysis import analyze, resolve_refs, DEFAULT_TITLES, norm
from .presets import load_preset

def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")

def _css_font(f: str, fallback="serif") -> str:
    return f"'{f}', {fallback}"

class HtmlRenderer:
    def __init__(self, spec: ReportSpec, base_dir: str | Path = "."):
        self.spec, self.base_dir = spec, Path(base_dir)
        self.preset = load_preset(spec.preset)
        if spec.page_overrides:
            self.preset = {**self.preset, "page": {**self.preset["page"], **spec.page_overrides}}
        p = self.preset
        self.a = analyze(spec, p.get("toc", {}).get("depth", 2), bool(p["styles"]["h1"].get("all_caps")), p.get("captions"))
        self.warnings: list[str] = []
        self.diagram_images: dict[str, str] = {}
        self.st = {k: dict(v) for k, v in p["styles"].items()}
        for k, v in spec.style_overrides.items():
            self.st.setdefault(k, {}).update(v.model_dump(exclude_none=True))

    # ---------- css
    def _rule(self, sel: str, s: dict) -> str:
        c = []
        if s.get("size_pt"): c.append(f"font-size:{s['size_pt']}pt")
        if s.get("bold") is not None: c.append(f"font-weight:{'700' if s['bold'] else '400'}")
        if s.get("italic"): c.append("font-style:italic")
        if s.get("align"): c.append(f"text-align:{s['align']}")
        if s.get("line_spacing"): c.append(f"line-height:{s['line_spacing']}")
        if s.get("space_before_pt") is not None: c.append(f"margin-top:{s['space_before_pt']}pt")
        if s.get("space_after_pt") is not None: c.append(f"margin-bottom:{s['space_after_pt']}pt")
        if s.get("all_caps"): c.append("text-transform:uppercase")
        if s.get("color"): c.append(f"color:#{s['color']}")
        return f"{sel}{{{';'.join(c)}}}"

    def _css(self) -> str:
        p, f = self.preset, self.preset["fonts"]
        m = p["page"]["margins_cm"]
        b = p["page"].get("border", {})
        bw = b.get("width_pt", 3)
        return f"""
:root{{color-scheme:light dark;--bg:#fff;--fg:#000;--rule:#000;--code:#f2f2f2;--head:#d9d9d9}}
@media (prefers-color-scheme:dark){{:root{{--bg:#1c1c1e;--fg:#eaeaea;--rule:#aaa;--code:#2a2a2d;--head:#3a3a3e}}}}
@page{{size:A4;margin:{m['top']}cm {m['right']}cm {m['bottom']}cm {m['left']}cm}}
html{{background:var(--bg)}}
body{{font-family:{_css_font(f['body'])};font-size:{self.st['body'].get('size_pt',12)}pt;line-height:{self.st['body'].get('line_spacing',1.5)};
 color:var(--fg);background:var(--bg);max-width:21cm;margin:0 auto;padding:{m['top']}cm {m['right']}cm {m['bottom']}cm {m['left']}cm;
 border:{bw}pt solid var(--rule);box-sizing:border-box}}
{self._rule('p,li',self.st['body'])}
h1,h2,h3,h4,h5{{font-family:{_css_font(f['heading'])};line-height:1.25;page-break-after:avoid}}
{self._rule('h1.chapter',self.st['chapter'])}
{self._rule('h2.h1',self.st['h1'])}
{self._rule('h3.h2',self.st['h2'])}
{self._rule('h4.h3',self.st['h3'])}
h1.chapter{{page-break-before:always}}
h1.front{{text-align:center;font-size:14pt;text-decoration:underline;margin:0 0 12pt}}
section.sec{{margin-bottom:12pt}}
figure{{margin:12pt 0;text-align:center;page-break-inside:avoid}}
figure img{{max-width:100%;height:auto}}
{self._rule('figcaption,caption',self.st['caption'])}
table{{border-collapse:collapse;margin:8pt auto;width:100%;page-break-inside:auto}}
th,td{{border:0.75pt solid var(--rule);padding:3pt 6pt;vertical-align:middle}}
th{{background:var(--head);text-align:center}}
tr{{page-break-inside:avoid}}
pre{{background:var(--code);border:0.5pt solid #bfbfbf;padding:6pt 8pt;font-family:{_css_font(f['code'],'monospace')};
 font-size:{self.st.get('code',{}).get('size_pt',10)}pt;line-height:1.2;overflow-x:auto;white-space:pre}}
.eq{{text-align:center;font-style:italic}}
.toc a{{color:inherit;text-decoration:none}} .toc li{{list-style:none;margin:0}}
.toc .l2{{margin-left:1.2em}} .toc .l1{{font-weight:700}}
.ref{{padding-left:1cm;text-indent:-1cm;text-align:left}}
.ph{{border:1px dashed #808080;padding:14pt;text-align:center;font-style:italic}}
.signs{{display:flex;justify-content:space-between;gap:2rem;margin-top:3rem}} .sig{{flex:1;text-align:center;font-weight:700;font-size:11pt;border-top:1px solid #000;padding-top:4px}}
.gallery{{display:grid;gap:10pt;margin:6pt 0 14pt}} .gallery figure{{margin:0}} .gallery img{{max-width:100%;width:auto;height:auto}}
.gallery figcaption{{font-style:italic;font-size:10.5pt;text-align:center}} .gtitle{{font-weight:700;margin:12pt 0 4pt;text-align:left}}
.titleblock,.titleblock p{{text-align:center}} .titleblock{{margin-bottom:24pt}}
@media print{{html,body{{background:#fff;color:#000}}body{{border:none;max-width:none;padding:0}}}}
@media (max-width:21cm){{body{{padding:1rem;border-width:1pt}}}}
"""

    # ---------- inline
    def _rich(self, text) -> str:
        runs = [Run(text=text)] if isinstance(text, str) else text
        out = []
        for r in runs:
            t = html.escape(resolve_refs(r.text, self.a))
            s = r.style
            if r.superscript: t = f"<sup>{t}</sup>"
            if r.subscript: t = f"<sub>{t}</sub>"
            if s:
                css = []
                if s.bold: css.append("font-weight:700")
                if s.italic: css.append("font-style:italic")
                if s.underline: css.append("text-decoration:underline")
                if s.color: css.append(f"color:#{s.color}")
                if s.size_pt: css.append(f"font-size:{s.size_pt}pt")
                if s.font: css.append(f"font-family:'{s.font}'")
                if css: t = f'<span style="{";".join(css)}">{t}</span>'
            out.append(t)
        return "".join(out)

    def _data_uri(self, path: str | None) -> str | None:
        if not path: return None
        p = Path(path)
        if not p.is_absolute(): p = self.base_dir / p
        if not p.exists(): return None
        mime = mimetypes.guess_type(p.name)[0] or "image/png"
        return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()

    # ---------- document
    def render(self) -> str:
        m = self.spec.meta
        has_cover = any(x.kind == "cover" for x in self.a.sections)
        body = [] if has_cover else [f'<div class="titleblock"><h1 style="margin:0">{html.escape(m.title)}</h1>'
                f'<p>{html.escape(m.document_type)}{" (" + html.escape(m.course_code) + ")" if m.course_code else ""}</p>']
        if not has_cover:
            if m.students:
                body.append("<p>" + "<br>".join(f"{html.escape(s.name)} &ndash; {html.escape(s.usn)}" for s in m.students) + "</p>")
            if m.guide:
                body.append(f"<p>Guide: {html.escape(m.guide.name)}, {html.escape(m.guide.designation)}</p>")
            meta_line = ", ".join(x for x in (m.institution, m.place, m.academic_year) if x)
            if meta_line: body.append(f"<p>{html.escape(meta_line)}</p>")
            body.append("</div>")
        for s in self.a.sections:
            body.append(self._section(s))
        return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                f"<title>{html.escape(m.title)}</title><style>{self._css()}</style></head>"
                f"<body>\n" + "\n".join(body) + "\n</body></html>\n")

    def _toc_list(self, entries, cls_by_level=True) -> str:
        items = []
        for e in entries:
            cls = f"l{min(e.level, 2)}" if cls_by_level else "lf"
            items.append(f'<li class="{cls}"><a href="#{_slug(e.text)}">{html.escape(e.text)}</a></li>')
        return f'<ul class="toc" style="padding:0">{"".join(items)}</ul>'

    def _section(self, s) -> str:
        title = (s.title or DEFAULT_TITLES.get(s.kind, "")).strip() if s.show_title else ""
        out = [f'<section class="sec" id="sec-{html.escape(s.id)}">']
        if s.kind == "chapter":
            full = f"{self.a.chapter_label[s.id]}  {title.upper()}"
            out.append(f'<h1 class="chapter" id="{_slug(full)}">{self.a.chapter_label[s.id]}<br>{html.escape(title.upper())}</h1>')
        elif s.kind in ("references", "appendix", "gallery"):
            out.append(f'<h1 class="chapter" id="{_slug(title.upper())}">{html.escape(title.upper())}</h1>')
        elif title:
            out.append(f'<h1 class="front">{html.escape(title.upper())}</h1>')
        if s.kind == "toc": out.append(self._toc_list(self.a.toc))
        elif s.kind == "list_of_figures": out.append(self._toc_list(self.a.figures, False))
        elif s.kind == "list_of_tables": out.append(self._toc_list(self.a.tables, False))
        for b in s.blocks:
            out.append(self._block(b))
        if s.kind == "references":
            out += [f'<p class="ref">[{i}]&nbsp;&nbsp;{html.escape(r)}</p>' for i, r in enumerate(self.spec.references, 1)]
        out.append("</section>")
        return "\n".join(out)

    def _block(self, b) -> str:
        if isinstance(b, Heading):
            label = self.a.heading_label.get(id(b), "")
            text = b.text.upper() if (b.level == 1 and self.st["h1"].get("all_caps")) else b.text
            full = f"{label}  {text}".strip()
            tag = {1: "h2", 2: "h3", 3: "h4", 4: "h5"}[b.level]
            cls = {1: "h1", 2: "h2", 3: "h3", 4: "h3"}[b.level]
            return f'<{tag} class="{cls}" id="{_slug(full)}">{html.escape(full)}</{tag}>'
        if isinstance(b, ImageBlock):
            uri = self._data_uri(b.path)
            if not uri:
                self.warnings.append(f"image not found: {b.path}"); return ""
            return (f'<p style="text-align:{b.align if b.align != "justify" else "center"};margin:{b.space_before_pt}pt 0 {b.space_after_pt}pt">'
                    f'<img src="{uri}" alt="" style="max-width:{b.width_cm}cm;height:auto"></p>')
        if isinstance(b, Gallery):
            cells = []
            for it in b.items:
                uri = self._data_uri(it.path)
                if not uri:
                    self.warnings.append(f"gallery photo not found: {it.path}"); continue
                cap = f"<figcaption>{html.escape(it.caption)}</figcaption>" if it.caption else ""
                cells.append(f'<figure><img src="{uri}" alt="{html.escape(it.caption)}" '
                             f'style="max-height:{b.max_height_cm}cm">{cap}</figure>')
            title = f'<p class="gtitle">{html.escape(b.title)}</p>' if b.title else ""
            return f'{title}<div class="gallery" style="grid-template-columns:repeat({b.columns},1fr)">{"".join(cells)}</div>'
        if isinstance(b, SignatureBlock):
            cells ="".join('<div class="sig">' + "<br>".join(html.escape(x) for x in (g.label, g.name, g.designation, g.department) if x)
                            + "</div>" for g in b.signers)
            return f'<div class="signs">{cells}</div>'
        if isinstance(b, Paragraph):
            css = []
            if b.border:
                css.append(f"border:{b.border.width_pt}pt {b.border.style} #{b.border.color};padding:4pt")
            if b.style:
                if b.style.align: css.append(f"text-align:{b.style.align}")
                if b.style.size_pt: css.append(f"font-size:{b.style.size_pt}pt")
                if b.style.space_before_pt: css.append(f"margin-top:{b.style.space_before_pt}pt")
                if b.style.space_after_pt is not None: css.append(f"margin-bottom:{b.style.space_after_pt}pt")
            st = f' style="{";".join(css)}"' if css else ""
            return f"<p{st}>{self._rich(b.text)}</p>"
        if isinstance(b, ListBlock):
            tag = "ol" if b.ordered else "ul"
            return f"<{tag}>" + "".join(f"<li>{self._rich(i)}</li>" for i in b.items) + f"</{tag}>"
        if isinstance(b, TableBlock):
            al = b.col_align or ["left"] * len(b.header)
            widths = b.col_widths_pct
            cap = f"<caption>{html.escape(self.a.caption_label[id(b)] + self.a.sep('Table') + b.caption)}</caption>" if b.caption else ""
            side = "caption-side:top" if b.caption_position == "above" else "caption-side:bottom"
            cols = "".join(f'<col style="width:{w}%">' for w in widths) if widths else ""
            head = "".join(f"<th>{html.escape(h)}</th>" for h in b.header)
            rows = "".join("<tr>" + "".join(f'<td style="text-align:{al[i]}">{html.escape(resolve_refs(c, self.a))}</td>'
                                            for i, c in enumerate(r)) + "</tr>" for r in b.rows)
            tid = f' id="{_slug(self.a.caption_label[id(b)] + self.a.sep("Table") + b.caption)}"' if b.caption else ""
            return f'<table{tid} style="{side}">{cap}<colgroup>{cols}</colgroup><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>'
        if isinstance(b, (Figure, Diagram)):
            path = b.path if isinstance(b, Figure) else self.diagram_images.get(b.id)
            uri = self._data_uri(path)
            lab = f"{self.a.caption_label[id(b)]}{self.a.sep('Figure')}{b.caption}"
            if uri:
                border = ""
                if isinstance(b, Figure) and b.border:
                    border = f' style="border:{b.border.width_pt}pt solid #{b.border.color}"'
                inner = f'<img src="{uri}" alt="{html.escape(b.caption)}" style="max-width:{b.width_cm}cm;max-height:17cm;width:auto;height:auto"{border}>'
            elif isinstance(b, Diagram):
                inner = f'<pre class="mermaid">{html.escape(b.effective_source()[1])}</pre>' if b.effective_source()[0] == "mermaid" else f'<div class="ph">[diagram: {html.escape(b.id)}]</div>'
                self.warnings.append(f"diagram '{b.id}': no image, HTML shows source")
            else:
                inner = f'<div class="ph">[image missing: {html.escape(b.id)}]</div>'
                self.warnings.append(f"figure '{b.id}': image not found")
            return f'<figure id="{_slug(lab)}">{inner}<figcaption>{html.escape(lab)}</figcaption></figure>'
        if isinstance(b, CodeBlock):
            cap = f"<p><b>{html.escape(b.caption)}</b></p>" if b.caption else ""
            return f'{cap}<pre><code class="language-{html.escape(b.language)}">{html.escape(b.code)}</code></pre>'
        if isinstance(b, Equation):
            return f'<p class="eq">{html.escape(b.latex)}</p>'
        if isinstance(b, PageBreak):
            return '<div style="page-break-after:always"></div>'
        if isinstance(b, Spacer):
            return "<br>" * b.lines
        return ""
