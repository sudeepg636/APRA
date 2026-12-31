"""Step list -> valid mermaid flowchart.

A 4B model writes mermaid syntax badly (unbalanced brackets, reserved words, bad quoting) but writes a plain
list of steps fine. So the model produces steps and Python owns the syntax.

Step grammar (one string per step; ';' or newlines also split a single string):
    Start                                   -> terminator (also: Begin, End, Stop, Finish, Exit)
    Capture packets                         -> process box, auto-linked to the next step
    Anomaly detected?                       -> decision diamond
    Anomaly detected? yes->Raise alert      -> decision with an inline branch
    Anomaly detected? yes->Alert, no->Capture packets
    yes->Raise alert                        -> branch line attached to the previous decision
Branch targets are matched (case-insensitively) to a step label, or to a 1-based step number.
A target that matches nothing becomes a new box. A decision with a missing branch sends it to the next step.
"""
from __future__ import annotations
import re

ARROW = r"(?:->|=>|→|-->)"
TERMINATORS = {"start", "begin", "end", "stop", "finish", "exit", "finish."}
_BRANCH_RE = re.compile(rf"^\s*([A-Za-z][\w ]{{0,20}}?)\s*{ARROW}\s*(.+?)\s*$")
_SPLIT_BRANCHES = re.compile(rf"\s*[|,]\s*(?=[A-Za-z][\w ]{{0,20}}?\s*{ARROW})")

class FlowchartError(ValueError):
    pass

def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()

def _pieces(steps: list[str] | str) -> list[str]:
    if isinstance(steps, str):
        steps = [steps]
    out: list[str] = []
    for s in steps:
        for part in re.split(r"[;\n]+", s):
            part = re.sub(r"^\s*(?:\d+[.)]|[-*•])\s+", "", part).strip()   # drop "1." / "- " list prefixes
            if part:
                out.append(part)
    return out

def _escape(label: str, wrap: int = 24) -> str:
    """Make a label safe inside mermaid ["..."] and wrap it with <br/>."""
    label = re.sub(r"[\"'`<>{}\[\]|\\]", "", label).strip()
    label = label.replace("#", "").replace("&", "and")
    words, lines, cur = label.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > wrap:
            lines.append(cur); cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur: lines.append(cur)
    return "<br/>".join(lines) or " "

def parse_steps(steps: list[str] | str) -> tuple[list[dict], list[tuple[int, str, str]]]:
    """-> (nodes, raw_branches). node = {label, kind}; branch = (decision_index, edge_label, target_text)."""
    nodes: list[dict] = []
    branches: list[tuple[int, str, str]] = []
    last_decision: int | None = None
    for piece in _pieces(steps):
        m = _BRANCH_RE.match(piece)
        if m and "?" not in m.group(1):
            if last_decision is None:
                raise FlowchartError(f"branch '{piece}' has no decision step before it")
            branches.append((last_decision, m.group(1).strip(), m.group(2).strip()))
            continue
        if "?" in piece:
            head, _, rest = piece.partition("?")
            nodes.append({"label": head.strip() + "?", "kind": "decision"})
            last_decision = len(nodes) - 1
            for br in filter(None, (b.strip() for b in _SPLIT_BRANCHES.split(rest))):
                bm = _BRANCH_RE.match(br)
                if bm:
                    branches.append((last_decision, bm.group(1).strip(), bm.group(2).strip()))
            continue
        kind = "terminal" if _norm(piece) in TERMINATORS else "process"
        nodes.append({"label": piece.strip(" ."), "kind": kind})
        last_decision = None
    return nodes, branches

def steps_to_mermaid(steps: list[str] | str, direction: str = "TD") -> str:
    nodes, raw = parse_steps(steps)
    if len(nodes) < 2:
        raise FlowchartError("a flowchart needs at least 2 steps")
    by_label = {_norm(n["label"].rstrip("?")): i for i, n in enumerate(nodes)}

    def resolve(target: str) -> int:
        t = target.strip().strip(".")
        if re.fullmatch(r"(?:step\s*)?\d+", t, re.I):
            idx = int(re.sub(r"\D", "", t)) - 1
            if 0 <= idx < len(nodes): return idx
        key = _norm(t.rstrip("?"))
        if key in by_label: return by_label[key]
        for k, i in by_label.items():                       # loose match: one contains the other
            if key and (key in k or k in key) and min(len(k), len(key)) >= 4:
                return i
        kind = "terminal" if key in TERMINATORS else "process"
        nodes.append({"label": t, "kind": kind})
        by_label[key] = len(nodes) - 1
        return len(nodes) - 1

    edges: list[tuple[int, int, str]] = []
    n_listed = len(nodes)
    decision_edges: dict[int, list[tuple[str, int]]] = {}
    for d, lab, tgt in raw:
        decision_edges.setdefault(d, []).append((lab, resolve(tgt)))
    for i in range(n_listed):
        nxt = i + 1 if i + 1 < n_listed else None
        node = nodes[i]
        if node["kind"] == "decision":
            given = decision_edges.get(i, [])
            for lab, t in given:
                edges.append((i, t, lab.title()))
            labels = {_norm(l) for l, _ in given}
            if nxt is not None and len(given) < 2:           # missing branch -> next step
                missing = "No" if labels & {"yes", "y", "true"} else "Yes"
                if not (labels & {"no", "n", "false"}) or missing == "Yes":
                    edges.append((i, nxt, missing))
        elif node["kind"] == "terminal" and _norm(node["label"]) in {"end", "stop", "finish", "exit"}:
            continue                                         # nothing leaves an End node
        elif nxt is not None:
            edges.append((i, nxt, ""))
    # boxes created from branch targets that lead nowhere -> End (if there is one)
    end_idx = next((i for i, n in enumerate(nodes) if n["kind"] == "terminal"
                    and _norm(n["label"]) in {"end", "stop", "finish", "exit"}), None)
    has_out = {a for a, _, _ in edges}
    if end_idx is not None:
        for i in range(n_listed, len(nodes)):
            if i not in has_out and i != end_idx:
                edges.append((i, end_idx, ""))

    lines = [f"flowchart {'LR' if direction == 'LR' else 'TD'}"]
    for i, n in enumerate(nodes):
        lab = _escape(n["label"])
        shape = {"terminal": f'n{i}(["{lab}"])', "decision": f'n{i}{{"{lab}"}}'}.get(n["kind"], f'n{i}["{lab}"]')
        lines.append(f"    {shape}")
    seen = set()
    for a, b, lab in edges:
        if (a, b, lab) in seen: continue
        seen.add((a, b, lab))
        lines.append(f"    n{a} -->|{lab}| n{b}" if lab else f"    n{a} --> n{b}")
    return "\n".join(lines + flow_styles(nodes))


# colours and border widths by step kind (same palette as APRA's graphviz diagrams, apra/reports/diagram_style.py)
FLOW_STYLE = {
    "start":    "fill:#E3F6E5,stroke:#2F855A,stroke-width:3px,color:#1A202C",
    "finish":   "fill:#FDE4EC,stroke:#B83266,stroke-width:3px,color:#1A202C",
    "process":  "fill:#E3F0FF,stroke:#2B6CB0,stroke-width:2px,color:#1A202C",
    "decision": "fill:#FFEBD9,stroke:#C05621,stroke-width:3px,color:#1A202C",
}


def flow_styles(nodes: list[dict]) -> list[str]:
    groups: dict[str, list[str]] = {}
    for i, n in enumerate(nodes):
        if n["kind"] == "terminal":
            k = "finish" if _norm(n["label"]) in {"end", "stop", "finish", "exit"} else "start"
        else:
            k = "decision" if n["kind"] == "decision" else "process"
        groups.setdefault(k, []).append(f"n{i}")
    out = [f"    classDef {k} {v}" for k, v in FLOW_STYLE.items() if k in groups]
    out += [f"    class {','.join(ns)} {k}" for k, ns in groups.items()]
    out.append("    linkStyle default stroke:#4A5568,stroke-width:1.8px")
    return out
