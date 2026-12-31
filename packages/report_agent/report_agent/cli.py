"""python -m report_agent.cli docx examples/showcase.spec.json -o out/report.docx"""
import argparse, sys
from pathlib import Path
from .spec import load_spec
from .build import build_docx, docx_to_pdf
from .diagrams import DiagramRenderer

def main(argv=None):
    ap = argparse.ArgumentParser(prog="report_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("docx", help="render a spec to .docx")
    d.add_argument("spec"); d.add_argument("-o", "--out", default="out/report.docx")
    d.add_argument("--pdf", action="store_true", help="also convert to PDF with LibreOffice")
    d.add_argument("--no-diagrams", action="store_true", help="skip mermaid/graphviz rendering")
    b = sub.add_parser("build", help="render a spec to several formats at once")
    b.add_argument("spec"); b.add_argument("-o", "--out-dir", default="out")
    b.add_argument("-f", "--formats", default="", help="comma list: docx,pdf,md,html (default: the spec's output_formats)")
    b.add_argument("--no-diagrams", action="store_true", help="skip mermaid/graphviz rendering")
    g = sub.add_parser("diagram", help="render one diagram file (.mmd mermaid, .dot graphviz, or a .txt step list) to PNG")
    g.add_argument("input"); g.add_argument("-o", "--out", default=None)
    g.add_argument("--width-cm", type=float, default=14.0)
    from .agent_cli import add_commands, AGENT_CMDS, run_agent
    add_commands(sub)
    a = ap.parse_args(argv)
    if a.cmd in AGENT_CMDS:
        sys.exit(run_agent(a))
    if a.cmd == "diagram":
        from .spec import Diagram
        src = Path(a.input); text = src.read_text(encoding="utf8")
        ext = src.suffix.lower()
        kw = ({"steps": [l for l in text.splitlines() if l.strip()]} if ext == ".txt"
              else {"source": text, "engine": "graphviz" if ext in (".dot", ".gv") else "mermaid"})
        r = DiagramRenderer(Path(a.out).parent if a.out else "out/diagrams")
        png = r.render(Diagram(id=src.stem, caption=src.stem, width_cm=a.width_cm, **kw))
        if png and a.out:
            import shutil; shutil.copyfile(png, a.out); png = a.out
        print(f"wrote {png}" if png else "failed")
        for w in r.warnings: print("  warning:", w)
        sys.exit(0 if png else 1)
    if a.cmd == "build":
        from .export import export_all
        spec = load_spec(a.spec)
        fmts = [x.strip() for x in a.formats.split(",") if x.strip()] or None
        made, warnings = export_all(spec, a.out_dir, fmts, base_dir=Path(a.spec).parent.parent,
                                    diagrams=not a.no_diagrams)
        for k, v in made.items(): print(f"wrote {k:5} {v}")
        for w in warnings: print("  warning:", w)
        return
    spec = load_spec(a.spec)
    dr = None if a.no_diagrams else DiagramRenderer(Path(a.out).parent / "diagrams")
    out, warnings = build_docx(spec, a.out, base_dir=Path(a.spec).parent.parent, diagram_renderer=dr)
    if dr: warnings += dr.warnings
    print(f"wrote {out}")
    for w in warnings: print("  warning:", w)
    if a.pdf:
        pdf = docx_to_pdf(out, Path(out).parent)
        print(f"wrote {pdf}" if pdf else "  warning: PDF not created (LibreOffice not found)")

if __name__ == "__main__":
    main()
