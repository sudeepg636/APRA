"""Orchestrates rendering. Pass 1 builds the DOCX, LibreOffice converts it to PDF, we read the real
page numbers from the PDF, then pass 2 rebuilds the DOCX with the TOC / list of figures filled in."""
from __future__ import annotations
import os, re, shutil, subprocess, tempfile
from pathlib import Path
from .spec import ReportSpec
from .render_docx import DocxRenderer
from .analysis import norm

def find_soffice() -> str | None:
    env = os.getenv("REPORT_SOFFICE")
    if env and Path(env).exists():
        return env
    for name in ("soffice", "libreoffice"):
        if shutil.which(name):
            return shutil.which(name)
    for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
              "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if Path(p).exists():
            return p
    return None

def docx_to_pdf(docx_path: str | Path, out_dir: str | Path, timeout: int = 180) -> Path | None:
    exe = find_soffice()
    if not exe:
        return None
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as profile:      # private profile: avoids lock-ups if LibreOffice is already open
        uri = Path(profile).resolve().as_uri()
        subprocess.run([exe, f"-env:UserInstallation={uri}", "--headless", "--convert-to", "pdf",
                        "--outdir", str(out_dir), str(docx_path)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False)
    pdf = out_dir / (Path(docx_path).stem + ".pdf")
    return pdf if pdf.exists() else None

def _flatten(outline, out):
    for it in outline:
        if isinstance(it, list): _flatten(it, out)
        else: out.append(it)

def measure_pages(pdf_path: Path, renderer: DocxRenderer) -> dict[tuple[str, int], int]:
    """Map every TOC / figure / table entry to its printed page number (main matter restarts at 1)."""
    from pypdf import PdfReader
    r = PdfReader(str(pdf_path))
    heads = []
    _flatten(r.outline, heads)
    found = [(norm(h.title), r.get_destination_page_number(h)) for h in heads]
    texts = [norm(p.extract_text() or "") for p in r.pages]
    result: dict[tuple[str, int], int] = {}
    # base = PDF index of first chapter heading -> printed page 1
    # ("CHAPTER I" or "CHAPTER 1"; without it captions are found in the List of Figures itself)
    base = next((pg for t, pg in found if re.match(r"CHAPTER\s+(I|1)\b", t, re.I)), 0)
    cursor = 0
    for i, e in enumerate(renderer.a.toc):
        key = norm(e.text)
        for j in range(cursor, len(found)):
            t, pg = found[j]
            if t == key or key.startswith(t) or t.startswith(key):
                result[("toc", i)] = pg - base + 1
                cursor = j + 1
                break
    for kind, entries in (("figure", renderer.a.figures), ("table", renderer.a.tables)):
        start = base
        for i, e in enumerate(entries):
            probe = norm(e.text)[:40]
            for pg in range(start, len(texts)):
                if probe in texts[pg]:
                    result[(kind, i)] = pg - base + 1
                    start = pg
                    break
    return result

def build_docx(spec: ReportSpec, out_path: str | Path, base_dir: str | Path = ".",
               diagram_renderer=None, fill_pages: bool = True) -> tuple[Path, list[str]]:
    out_path = Path(out_path)
    r = DocxRenderer(spec, diagram_renderer, base_dir)
    warnings = r.render(out_path)
    needs_pages = bool(r.a.toc or r.a.figures or r.a.tables) and any(
        s.kind in ("toc", "list_of_figures", "list_of_tables") for s in r.a.sections)
    if fill_pages and needs_pages:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = docx_to_pdf(out_path, tmp)
            if pdf is None:
                warnings.append("LibreOffice not found: TOC page numbers left blank "
                                "(in Word: right-click the TOC > Update field)")
            else:
                r2 = DocxRenderer(spec, diagram_renderer, base_dir)
                r2.page_numbers = measure_pages(pdf, r)
                warnings = r2.render(out_path)
    return out_path, sorted(set(warnings))
