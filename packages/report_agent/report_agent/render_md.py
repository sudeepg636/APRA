"""Stage 3 - Markdown renderer (GitHub-flavoured). Same spec, same numbering as the DOCX."""
from __future__ import annotations
import html
from pathlib import Path
from .spec import (ImageBlock, Gallery, SignatureBlock, ReportSpec, Heading, Paragraph, ListBlock, TableBlock, Figure, Diagram,
                   CodeBlock, Equation, PageBreak, Spacer, Run)
from .analysis import analyze, resolve_refs, DEFAULT_TITLES
from .presets import load_preset

def _cell(t: str) -> str:
    return t.replace("|", "\\|").replace("\n", " ")

class MarkdownRenderer:
    def __init__(self, spec: ReportSpec, base_dir: str | Path = ".", out_dir: str | Path | None = None):
        self.spec = spec
        self.base_dir = Path(base_dir)
        self.out_dir = Path(out_dir) if out_dir else None
        p = load_preset(spec.preset)
        self.a = analyze(spec, p.get("toc", {}).get("depth", 2), bool(p["styles"]["h1"].get("all_caps")), p.get("captions"))
        self.warnings: list[str] = []
        self.diagram_images: dict[str, str] = {}      # id -> image path (set by Stage 4)

    def _rich(self, text) -> str:
        runs = [Run(text=text)] if isinstance(text, str) else text
        out = []
        for r in runs:
            t = resolve_refs(r.text, self.a)
            st = r.style
            if r.superscript: t = f"<sup>{t}</sup>"
            if r.subscript: t = f"<sub>{t}</sub>"
            if st and st.bold: t = f"**{t}**"
            if st and st.italic: t = f"*{t}*"
            if st and st.underline: t = f"<u>{t}</u>"
            out.append(t)
        return "".join(out)

    def _img(self, path: str | None) -> str | None:
        if not path: return None
        p = Path(path)
        if not p.is_absolute(): p = self.base_dir / p
        if not p.exists(): return None
        if self.out_dir:
            try:
                import os
                return Path(os.path.relpath(p, self.out_dir)).as_posix()
            except ValueError:
                pass
        return p.as_posix()

    def render(self) -> str:
        m = self.spec.meta
        has_cover = any(x.kind == "cover" for x in self.a.sections)
        L: list[str] = [] if has_cover else [f"# {m.title}", ""]
        sub = [m.document_type + (f" ({m.course_code})" if m.course_code else "")]
        if m.students: sub.append("Submitted by: " + "; ".join(f"{s.name} ({s.usn})" for s in m.students))
        if m.guide: sub.append(f"Guide: {m.guide.name}, {m.guide.designation}")
        if m.institution: sub.append(m.institution + (f", {m.place}" if m.place else ""))
        if m.academic_year: sub.append(f"Academic year {m.academic_year}")
        if not has_cover: L += [f"*{s}*  " for s in sub] + [""]
        for s in self.a.sections:
            self._section(s, L)
        return "\n".join(L).rstrip() + "\n"

    def _section(self, s, L):
        title = (s.title or DEFAULT_TITLES.get(s.kind, "")).upper() if s.show_title else ""
        L.append("---"); L.append("")
        if s.kind == "chapter":
            L += [f"## {self.a.chapter_label[s.id]}: {title}", ""]
        elif title:
            L += [f"## {title}", ""]
        if s.kind == "toc":
            for e in self.a.toc:
                L.append(("  " * (e.level - 1)) + f"- {e.text.replace('  ', ' ')}")
            L.append("")
        elif s.kind == "list_of_figures":
            L += [f"- {e.text}" for e in self.a.figures] + [""]
        elif s.kind == "list_of_tables":
            L += [f"- {e.text}" for e in self.a.tables] + [""]
        for b in s.blocks:
            self._block(b, L)
        if s.kind == "references":
            for i, r in enumerate(self.spec.references, 1):
                L.append(f"[{i}] {r}  ")
            L.append("")

    def _block(self, b, L):
        if isinstance(b, Heading):
            label = self.a.heading_label.get(id(b), "")
            text = b.text.upper() if b.level == 1 else b.text
            L += [f"{'#' * (b.level + 2)} {(label + ' ') if label else ''}{text}", ""]
        elif isinstance(b, Paragraph):
            L += [self._rich(b.text), ""]
        elif isinstance(b, ImageBlock):
            img = self._img(b.path)
            if img: L += [f'<p align="center"><img src="{img}" width="{int(b.width_cm * 38)}"></p>', ""]
            else: self.warnings.append(f"image not found: {b.path}")
        elif isinstance(b, Gallery):
            if b.title: L += [f"**{b.title}**", ""]
            cells = []
            for it in b.items:
                img = self._img(it.path)
                if not img:
                    self.warnings.append(f"gallery photo not found: {it.path}"); continue
                cap = f"<br><em>{html.escape(it.caption)}</em>" if it.caption else ""
                cells.append(f'<td align="center"><img src="{img}" width="{int(560 / b.columns)}">{cap}</td>')
            if cells:
                rows = ["<tr>" + "".join(cells[i:i + b.columns]) + "</tr>" for i in range(0, len(cells), b.columns)]
                L += ["<table>" + "".join(rows) + "</table>", ""]
        elif isinstance(b, SignatureBlock):
            L.append("| " + " | ".join(g.label or " " for g in b.signers) + " |")
            L.append("|" + "|".join(" :---: " for _ in b.signers) + "|")
            L.append("| " + " | ".join("<br>".join(x for x in (g.name, g.designation, g.department) if x) for g in b.signers) + " |")
            L.append("")
        elif isinstance(b, ListBlock):
            for i, it in enumerate(b.items, 1):
                L.append(f"{i}. {self._rich(it)}" if b.ordered else f"- {self._rich(it)}")
            L.append("")
        elif isinstance(b, TableBlock):
            if b.caption and b.caption_position == "above":
                L += [f"**{self.a.caption_label[id(b)]}{self.a.sep('Table')}{b.caption}**", ""]
            L.append("| " + " | ".join(_cell(h) for h in b.header) + " |")
            al = b.col_align or ["left"] * len(b.header)
            L.append("|" + "|".join({"left": " :--- ", "center": " :---: ", "right": " ---: ", "justify": " :--- "}[a] for a in al) + "|")
            for r in b.rows:
                L.append("| " + " | ".join(_cell(resolve_refs(c, self.a)) for c in r) + " |")
            L.append("")
            if b.caption and b.caption_position == "below":
                L += [f"**{self.a.caption_label[id(b)]}{self.a.sep('Table')}{b.caption}**", ""]
        elif isinstance(b, (Figure, Diagram)):
            path = b.path if isinstance(b, Figure) else self.diagram_images.get(b.id)
            img = self._img(path)
            lab = f"{self.a.caption_label[id(b)]}{self.a.sep('Figure')}{b.caption}"
            if img:
                L += [f"![{lab}]({img})", ""]
            else:
                if isinstance(b, Diagram) and b.effective_source()[0] == "mermaid":
                    L += ["```mermaid", b.effective_source()[1], "```", ""]       # GitHub / most viewers render this natively
                else:
                    L += [f"> *[image placeholder: {b.id}]*", ""]
                    self.warnings.append(f"figure '{b.id}': no image for Markdown")
            L += [f"*{lab}*", ""]
        elif isinstance(b, CodeBlock):
            if b.caption: L += [f"**{b.caption}**", ""]
            L += [f"```{b.language}", b.code.rstrip("\n"), "```", ""]
        elif isinstance(b, Equation):
            L += [f"$$ {b.latex} $$", ""]
        elif isinstance(b, Spacer):
            L += ["&nbsp;", ""]
