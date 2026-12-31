"""One call -> every requested format. DOCX is the master; PDF is converted from it so the two always match."""
from __future__ import annotations
import re
from pathlib import Path
from .spec import ReportSpec
from .build import build_docx, docx_to_pdf
from .render_md import MarkdownRenderer
from .render_html import HtmlRenderer
from .diagrams import DiagramRenderer, iter_diagrams

def safe_stem(title: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")[:60] or "report"

def export_all(spec: ReportSpec, out_dir: str | Path, formats: list[str] | None = None,
               base_dir: str | Path = ".", stem: str | None = None, diagram_renderer=None,
               diagrams: bool = True):
    """Returns ({format: Path}, [warnings]). Missing tools produce warnings, never crashes.
    diagrams=False skips mermaid/graphviz rendering (placeholders / mermaid source are used instead)."""
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    formats = formats or spec.output_formats
    stem = stem or safe_stem(spec.meta.title)
    made: dict[str, Path] = {}
    warnings: list[str] = []
    if diagram_renderer is None and diagrams:
        diagram_renderer = DiagramRenderer(out_dir / "diagrams")
    if diagram_renderer is not None and hasattr(diagram_renderer, "render_all"):
        diagram_renderer.render_all(spec)                   # once, up front: DOCX, PDF, MD and HTML share the PNGs
    images = dict(getattr(diagram_renderer, "images", {}) or {})
    if "docx" in formats or "pdf" in formats:
        docx_path, w = build_docx(spec, out_dir / f"{stem}.docx", base_dir, diagram_renderer)
        warnings += w
        if "docx" in formats:
            made["docx"] = docx_path
        if "pdf" in formats:
            pdf = docx_to_pdf(docx_path, out_dir)
            if pdf: made["pdf"] = pdf
            else: warnings.append("PDF skipped: LibreOffice not found (install it or set REPORT_SOFFICE)")
        if "docx" not in formats and docx_path.exists():
            docx_path.unlink()                              # was only an intermediate for the PDF
    if "md" in formats:
        r = MarkdownRenderer(spec, base_dir, out_dir)
        r.diagram_images = images
        (out_dir / f"{stem}.md").write_text(r.render(), encoding="utf8")
        made["md"] = out_dir / f"{stem}.md"; warnings += r.warnings
    if "html" in formats:
        r = HtmlRenderer(spec, base_dir)
        r.diagram_images = images
        (out_dir / f"{stem}.html").write_text(r.render(), encoding="utf8")
        made["html"] = out_dir / f"{stem}.html"; warnings += r.warnings
    warnings += getattr(diagram_renderer, "warnings", [])
    if diagram_renderer is None and any(True for _ in iter_diagrams(spec)):
        warnings.append("diagram drawing is switched OFF (--no-diagrams / diagrams=False), so flowcharts show as "
                        "placeholders. Export again without that flag.")
    return made, sorted(set(warnings))
