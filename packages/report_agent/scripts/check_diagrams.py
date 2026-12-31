"""Run on YOUR PC:  python scripts/check_diagrams.py
Checks mmdc + dot + a browser for mermaid, renders one test diagram per engine, prints what to fix."""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from report_agent.spec import Diagram
from report_agent.diagrams import DiagramRenderer, tool_versions

v = tool_versions()
print(f"mmdc : {v['mmdc'] or 'NOT FOUND  -> npm install -g @mermaid-js/mermaid-cli'}")
print(f"dot  : {v['dot'] or 'NOT FOUND  -> install Graphviz, add its bin folder to PATH (or set REPORT_DOT)'}")
ok = True
with tempfile.TemporaryDirectory() as tmp:
    r = DiagramRenderer(tmp)
    tests = [Diagram(id="mermaid_steps", caption="t", steps=["Start", "Capture packets", "Anomaly? yes->Raise alert, no->Capture packets", "Raise alert", "End"]),
             Diagram(id="graphviz", caption="t", engine="graphviz", source="digraph{rankdir=LR; node[shape=box]; Sniffer->Parser->Detector->Alerts}")]
    for d in tests:
        png = r.render(d)
        print(f"{d.id:14}: {'OK  ' + Path(png).name if png else 'FAILED'}")
        ok &= bool(png)
for w in r.warnings: print("  -", w)
sys.exit(0 if ok else 1)
