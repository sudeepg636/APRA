"""Diagram look (user, 2026-12-07: 'more shapes and colours and different border sizes').

One palette for every diagram APRA draws, by the ROLE of a box, so a reader learns it once:

  role       shape                 colour            border
  system     double circle / box   deep blue         4.0  (the thing the report is about)
  process    rounded box / ellipse blue              2.5
  module     3-D box               teal              2.5
  agent      component             purple            2.5
  interface  tab                   indigo            2.0
  store      cylinder              amber             2.0
  input      parallelogram         green             2.0
  output     document (note)       rose              2.0
  decision   diamond               orange            2.5
  actor      rounded bold box      slate             3.0
  external   box                   grey              1.5  (outside the system: thinnest)

Fills are soft vertical gradients (light -> a little darker), borders are the strong colour, and every arrow
takes the border colour of the box it leaves, so a flow can be followed by colour. Graphviz only.
"""
from __future__ import annotations

import re
from typing import Dict, List

FONT = "Arial"
ROLES: Dict[str, dict] = {
    "system":    {"shape": "doublecircle", "light": "#DCE8FF", "dark": "#A9C4F5", "border": "#1F4E9C", "pen": 4.0},
    "process":   {"shape": "box", "style": "rounded", "light": "#E3F0FF", "dark": "#BBD8FA", "border": "#2B6CB0",
                  "pen": 2.5},
    "module":    {"shape": "box3d", "light": "#DDF5F2", "dark": "#A8E3DA", "border": "#13877A", "pen": 2.5},
    "agent":     {"shape": "component", "light": "#EFE6FB", "dark": "#D3BDF2", "border": "#6B3FA0", "pen": 2.5},
    "interface": {"shape": "tab", "light": "#E6E9FB", "dark": "#C0C7F2", "border": "#3F4AA8", "pen": 2.0},
    "store":     {"shape": "cylinder", "light": "#FFF3D6", "dark": "#FBD98C", "border": "#B7791F", "pen": 2.0},
    "input":     {"shape": "parallelogram", "light": "#E3F6E5", "dark": "#B5E4BC", "border": "#2F855A", "pen": 2.0},
    "output":    {"shape": "note", "light": "#FDE4EC", "dark": "#F6B8CC", "border": "#B83266", "pen": 2.0},
    "decision":  {"shape": "diamond", "light": "#FFEBD9", "dark": "#FCC79A", "border": "#C05621", "pen": 2.5},
    "actor":     {"shape": "box", "style": "rounded,bold", "light": "#EDF1F5", "dark": "#CBD5E0", "border": "#2D3748",
                  "pen": 3.0},
    "external":  {"shape": "box", "light": "#F7F7F7", "dark": "#E2E2E2", "border": "#6B6B6B", "pen": 1.5},
}
# a layer of an architecture diagram -> the role of its boxes (first keyword that matches)
_LAYER_ROLES = [
    (r"interface|ui\b|front|presentation|user|client|dashboard|cli|api", "interface"),
    (r"agent|orchestrat|coordinat|planner|llm|model|ai\b|reason", "agent"),
    (r"stor|data|database|db\b|index|memory|cache|log|repositor|persist", "store"),
    (r"output|report|export|result|render", "output"),
    (r"input|source|capture|ingest|collect|sensor|acquisi", "input"),
    (r"tool|exec|service|integration|external", "module"),
]
# the background of an architecture layer: a very light tint of its boxes' colour
ROLE_TINTS = {"system": "#F2F6FF", "process": "#F3F8FF", "module": "#F0FAF8", "agent": "#F7F2FD",
              "interface": "#F3F4FD", "store": "#FFF9EC", "input": "#F1FAF2", "output": "#FFF3F7",
              "decision": "#FFF6EE", "actor": "#F5F7F9", "external": "#F8F8F8"}


def q(s: str) -> str:
    return str(s).replace('"', "'").replace("\\", "/")


def head(kind: str = "digraph", rankdir: str = "LR", nodesep: float = 0.5, ranksep: float = 0.8) -> List[str]:
    return [f"{kind} G {{",
            f'  rankdir={rankdir}; nodesep={nodesep}; ranksep={ranksep}; pad=0.2; bgcolor="white";',
            f'  fontname="{FONT}"; fontsize=13;',
            f'  node [fontname="{FONT}", fontsize=12, margin="0.18,0.1"];',
            f'  edge [fontname="{FONT}", fontsize=10, penwidth=1.6, arrowsize=0.9];']


def node(nid: str, label: str, role: str, **extra) -> str:
    r = ROLES[role]
    style = ",".join(x for x in (r.get("style", ""), "filled") if x)
    attrs = {"label": label, "shape": r["shape"], "style": style, "fillcolor": f'{r["light"]}:{r["dark"]}',
             "gradientangle": "270", "color": r["border"], "penwidth": str(r["pen"]), "fontcolor": "#1A202C"}
    attrs.update({k: str(v) for k, v in extra.items()})
    return f"  {nid} [" + ", ".join(f'{k}="{v}"' for k, v in attrs.items()) + "];"


def edge(a: str, b: str, role_from: str, label: str = "", **extra) -> str:
    attrs = {"color": ROLES[role_from]["border"]}
    if label:
        attrs.update({"label": f" {q(label)} ", "fontcolor": "#2D3748"})
    attrs.update({k: str(v) for k, v in extra.items()})
    return f"  {a} -> {b} [" + ", ".join(f'{k}="{v}"' for k, v in attrs.items()) + "];"


def layer_role(layer: str) -> str:
    low = (layer or "").lower()
    for pattern, role in _LAYER_ROLES:
        if re.search(pattern, low):
            return role
    return "process"


# ------------------------------------------------------------------ the diagram kinds
def arch_to_dot(d: dict) -> str:
    """Layered left-to-right architecture: one tinted, bordered cluster per layer; box shape and colour
    from what the layer is (interface, agents, storage ...)."""
    ids = {c["name"]: f"n{i}" for i, c in enumerate(d["components"])}
    layers: Dict[str, List[str]] = {}
    for c in d["components"]:
        layers.setdefault(c["layer"] or "System", []).append(c["name"])
    role_of: Dict[str, str] = {}
    wide = len(layers) > 4                       # a long left-to-right chain prints too small: stack it
    out = head(rankdir="TB" if wide else "LR", nodesep=0.55, ranksep=0.7 if wide else 0.9) + ["  compound=true;"]
    for i, (layer, names) in enumerate(layers.items()):
        role = layer_role(layer)
        r = ROLES[role]
        out.append(f'  subgraph cluster_{i} {{ label="{q(layer)}"; labeljust="l"; style="rounded,filled"; '
                   f'fillcolor="{ROLE_TINTS[role]}"; color="{r["border"]}"; penwidth=2; '
                   f'fontcolor="{r["border"]}"; fontsize=13;')
        for n in names:
            role_of[n] = role
            out.append("  " + node(ids[n], q(n), role))
        out.append("  }")
    for l in d["links"]:
        out.append(edge(ids[l["from"]], ids[l["to"]], role_of[l["from"]], l.get("label", "")))
    return "\n".join(out + ["}"])


def dot_dfd0(d: dict) -> str:
    """Context diagram: the system as one thick double circle, entities around it."""
    ids = {n: f"e{i}" for i, n in enumerate(d["entities"])}
    ids[d["system"]] = "sys"
    out = head(rankdir="LR", nodesep=0.6, ranksep=1.2)
    out.append(node("sys", f"0\\n{q(d['system'])}", "system", width="2.2", fontsize="14"))
    out += [node(ids[n], q(n), "actor" if i == 0 else "external") for i, n in enumerate(d["entities"])]
    role = {d["system"]: "system", **{n: "actor" if i == 0 else "external" for i, n in enumerate(d["entities"])}}
    out += [edge(ids[f["from"]], ids[f["to"]], role[f["from"]], f["label"]) for f in d["flows"]]
    return "\n".join(out + ["}"])


def dot_dfd1(d: dict) -> str:
    """Level-1 DFD: entities, numbered processes, data stores (D1, D2 ...)."""
    out = head(rankdir="TB", nodesep=0.5, ranksep=0.7)           # a long LR chain prints unreadably small
    ids, role = {}, {}
    for i, n in enumerate(d["entities"]):
        ids[n], role[n] = f"e{i}", "actor" if i == 0 else "external"
        out.append(node(f"e{i}", q(n), role[n]))
    for i, n in enumerate(d["processes"], 1):
        ids[n], role[n] = f"p{i}", "process"
        out.append(node(f"p{i}", f"{i}.0\\n{q(n)}", "process", shape="ellipse", style="filled"))
    for i, n in enumerate(d["stores"], 1):
        ids[n], role[n] = f"d{i}", "store"
        out.append(node(f"d{i}", f"D{i}  {q(n)}", "store"))
    out += [edge(ids[f["from"]], ids[f["to"]], role[f["from"]], f["label"]) for f in d["flows"]]
    return "\n".join(out + ["}"])


def dot_usecase(d: dict) -> str:
    """Actors outside a solid system boundary; each actor's use cases share its colour family."""
    out = head(rankdir="LR", nodesep=0.35, ranksep=1.4)
    ai = {a: f"a{i}" for i, a in enumerate(d["actors"])}
    ui = {u: f"u{i}" for i, u in enumerate(d["use_cases"])}
    for a, i in ai.items():
        out.append(node(i, f"«actor»\\n{q(a)}", "actor"))
    first_actor = {}
    for l in d["links"]:
        first_actor.setdefault(l["use_case"], d["actors"].index(l["actor"]))
    tones = ["process", "module", "agent", "interface"]
    s = ROLES["system"]
    out.append(f'  subgraph cluster_sys {{ label="System boundary"; labeljust="l"; style="rounded,filled"; '
               f'fillcolor="#F8FAFF"; color="{s["border"]}"; penwidth=3; fontcolor="{s["border"]}"; fontsize=13;')
    for u, i in ui.items():
        tone = tones[first_actor.get(u, 0) % len(tones)]
        out.append("  " + node(i, q(u), tone, shape="ellipse", style="filled"))
    out.append("  }")
    out += [edge(ai[l["actor"]], ui[l["use_case"]], "actor", arrowhead="none") for l in d["links"]]
    return "\n".join(out + ["}"])


def dot_block(d: dict) -> str:
    """Inputs (parallelograms) -> processing stages (3-D boxes) -> outputs (documents)."""
    out = head(rankdir="TB", nodesep=0.45, ranksep=0.6)
    out += [node(f"i{i}", q(n), "input") for i, n in enumerate(d["inputs"])]
    out += [node(f"s{i}", q(n), "module") for i, n in enumerate(d["stages"])]
    out += [node(f"o{i}", q(n), "output") for i, n in enumerate(d["outputs"])]
    out += [edge(f"i{i}", "s0", "input") for i in range(len(d["inputs"]))]
    out += [edge(f"s{i}", f"s{i + 1}", "module") for i in range(len(d["stages"]) - 1)]
    out += [edge(f"s{len(d['stages']) - 1}", f"o{i}", "module") for i in range(len(d["outputs"]))]
    return "\n".join(out + ["}"])


# ------------------------------------------------------------------ mermaid (sequence, flowchart)
MERMAID_SEQUENCE_INIT = ("%%{init: {'theme': 'base', 'themeVariables': {'actorBkg': '#E3F0FF', 'actorBorder': "
                         "'#2B6CB0', 'actorTextColor': '#1A202C', 'actorLineColor': '#7F9CC4', 'signalColor': "
                         "'#2D3748', 'signalTextColor': '#1A202C', 'labelBoxBkgColor': '#FFEBD9', "
                         "'labelBoxBorderColor': '#C05621', 'noteBkgColor': '#FFF3D6', 'noteBorderColor': "
                         "'#B7791F', 'activationBkgColor': '#DDF5F2', 'activationBorderColor': '#13877A', "
                         "'fontFamily': 'Arial'}}}%%")

