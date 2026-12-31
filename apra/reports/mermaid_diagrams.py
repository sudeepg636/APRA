"""Mermaid diagram kinds (user, 2026-12-07: 'every image looks the same - use mermaid also').

Graphviz keeps what it draws best (use case, data flow diagrams, layered architecture); mermaid draws:

  block     the proposed system: inputs -> stages -> outputs, mermaid's newer shapes (lean, hexagon,
            sub-process, cylinder, document), one colour per stage
  mindmap   the system's features around its name (Overview)
  class     UML class diagram: classes with attributes/methods and their relations (UML Diagrams)
  state     UML state diagram: the system's states and the events between them (UML Diagrams)
  er        entity-relationship diagram of the stored data (Data and Storage Design)

Each kind: the JSON the model fills (schema), a validator that cleans and checks it (ValueError = redraft),
a renderer to mermaid code, the question asked ('ask') and a query for the project passages. Same palette
as apra/reports/diagram_style.py. Mermaid ids are generated (n0, s1 ...); labels are cleaned of the
characters mermaid treats as syntax.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence

from apra.reports.diagram_style import ROLES

_NODE = {"type": "string"}


def _arr(minimum: int, maximum: int, item=None) -> dict:
    return {"type": "array", "minItems": minimum, "maxItems": maximum, "items": item or _NODE}


def _t(x, n: int = 40) -> str:
    """A label mermaid prints as text: no brackets, quotes, colons, semicolons, pipes or hashes."""
    return re.sub(r"\s+", " ", re.sub(r"[\"'`<>{}\[\]()|#;:]", " ", str(x or ""))).strip()[:n]


def _ident(x, n: int = 30) -> str:
    """An identifier (class / entity / attribute name): letters, digits, underscores."""
    s = re.sub(r"[^A-Za-z0-9_]+", "_", str(x or "").strip()).strip("_")[:n]
    return ("X_" + s) if s[:1].isdigit() else s


def _names(items, minimum: int, what: str, ident: bool = False) -> List[str]:
    out, seen = [], set()
    for x in items or []:
        raw = x if isinstance(x, str) else (x or {}).get("name", "")
        n = _ident(raw) if ident else _t(raw)
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    if len(out) < minimum:
        raise ValueError(f"give at least {minimum} distinct {what}")
    return out


def _resolver(names: Sequence[str], ident: bool = False):
    low = {n.lower(): n for n in names}

    def get(x) -> Optional[str]:
        k = (_ident(x) if ident else _t(x)).lower()
        if k in low:
            return low[k]
        hits = [n for l, n in low.items() if k and (k in l or l in k)]
        return hits[0] if len(hits) == 1 else None
    return get


def _init(variables: Dict[str, str], css: str = "") -> str:
    body = ", ".join(f"'{k}': '{v}'" for k, v in
                     {"fontFamily": "Arial", "edgeLabelBackground": "#FFFFFF", **variables}.items())
    extra = f", 'themeCSS': '{css}'" if css else ""
    return "%%{init: {'theme': 'base', 'themeVariables': {" + body + "}" + extra + "}}%%"


def _style(role: str, width: int = 2) -> str:
    r = ROLES[role]
    return f"fill:{r['light']},stroke:{r['border']},stroke-width:{width}px,color:#1A202C"


# ------------------------------------------------------------------ block (mermaid shapes)
_STAGE_ROLES = ["process", "module", "agent", "interface", "decision", "store"]


def _stage_shape(name: str) -> str:
    low = name.lower()
    if re.search(r"stor|database|\bdb\b|index|log|memory|cache|repositor", low):
        return "cyl"
    if re.search(r"check|valid|verif|approv|decid|filter|gate|screen", low):
        return "hex"
    if re.search(r"model|llm|ai\b|agent|plan|reason|analy", low):
        return "subproc"
    return "rounded"


def v_block(d: dict) -> dict:
    return {"inputs": _names(d.get("inputs"), 1, "inputs"),
            "stages": _names(d.get("stages"), 3, "processing stages"),
            "outputs": _names(d.get("outputs"), 1, "outputs")}


def mermaid_block(d: dict) -> str:
    out = [_init({"lineColor": "#4A5568", "clusterBkg": "#F7FAFF", "clusterBorder": "#1F4E9C"}), "flowchart TD"]
    out += [f'    i{i}@{{ shape: lean-r, label: "{n}" }}' for i, n in enumerate(d["inputs"])]
    out.append('    subgraph SYS[" "]')
    out.append("    direction TB")
    out += [f'    s{i}@{{ shape: {_stage_shape(n)}, label: "{n}" }}' for i, n in enumerate(d["stages"])]
    out.append("    end")
    out += [f'    o{i}@{{ shape: doc, label: "{n}" }}' for i, n in enumerate(d["outputs"])]
    out += [f"    i{i} --> s0" for i in range(len(d["inputs"]))]
    out += [f"    s{i} --> s{i + 1}" for i in range(len(d["stages"]) - 1)]
    out += [f"    s{len(d['stages']) - 1} --> o{i}" for i in range(len(d["outputs"]))]
    out.append(f"    classDef input {_style('input', 2)}")
    out.append(f"    classDef output {_style('output', 2)}")
    out += [f"    classDef st{i} {_style(_STAGE_ROLES[i % len(_STAGE_ROLES)], 3 if i in (0, len(d['stages']) - 1) else 2)}"
            for i in range(len(d["stages"]))]
    out.append("    class " + ",".join(f"i{i}" for i in range(len(d["inputs"]))) + " input")
    out.append("    class " + ",".join(f"o{i}" for i in range(len(d["outputs"]))) + " output")
    out += [f"    class s{i} st{i}" for i in range(len(d["stages"]))]
    out.append(f"    style SYS fill:#F7FAFF,stroke:{ROLES['system']['border']},stroke-width:3px")
    out.append("    linkStyle default stroke:#4A5568,stroke-width:2px")
    return "\n".join(out)


# ------------------------------------------------------------------ mind map
def v_mindmap(d: dict) -> dict:
    root = _t(d.get("root"), 40) or "System"
    branches = []
    for b in d.get("branches") or []:
        if not isinstance(b, dict):
            continue
        name = _t(b.get("name"), 32)
        leaves = [x for x in dict.fromkeys(_t(l, 36) for l in b.get("items") or []) if x][:4]
        if name and leaves and name.lower() not in (x["name"].lower() for x in branches):
            branches.append({"name": name, "items": leaves})
    if len(branches) < 3:
        raise ValueError("give at least 3 branches, each with 1-4 items")
    return {"root": root, "branches": branches[:6]}


_MINDMAP_SHAPES = ["[{}]", "({})", "{{{{{}}}}}", "[{}]", "({})", "{{{{{}}}}}"]   # square, rounded, hexagon


def mermaid_mindmap(d: dict) -> str:
    # user, 2026-12-07: six colours were too many for a mind map -> one blue family (other diagrams keep theirs)
    colours = ["#2B6CB0", "#2C5282", "#3B7BC0", "#285A94", "#3470AE", "#1F4E8C"]
    variables = {f"cScale{i}": colours[i % len(colours)] for i in range(12)}      # mermaid has 12 slots: fill
    variables.update({f"cScaleLabel{i}": "#FFFFFF" for i in range(12)})            # all, unset ones go dark
    variables.update({"primaryColor": "#1F4E9C", "primaryTextColor": "#FFFFFF"})
    root_css = ".section-root circle, .section-root rect, .section-root path { fill: #1F3A5F; } "                ".section-root text, .section-root span { fill: #FFFFFF; color: #FFFFFF; }"   # was black
    out = [_init(variables, root_css), "mindmap", f"  root(({d['root']}))"]
    for i, b in enumerate(d["branches"]):
        out.append("    " + _MINDMAP_SHAPES[i % len(_MINDMAP_SHAPES)].format(b["name"]))
        out += [f"      {leaf}" for leaf in b["items"]]
    return "\n".join(out)


# ------------------------------------------------------------------ UML class diagram
_REL = {"association": "-->", "inheritance": "<|--", "composition": "*--", "aggregation": "o--",
        "dependency": "..>", "uses": "..>", "has": "o--", "contains": "*--", "extends": "<|--"}


def v_class(d: dict) -> dict:
    classes = []
    for c in d.get("classes") or []:
        if not isinstance(c, dict):
            continue
        name = _ident(c.get("name"))
        if not name or name.lower() in (x["name"].lower() for x in classes):
            continue
        attrs = [a for a in dict.fromkeys(_ident(x, 24) for x in c.get("attributes") or []) if a][:4]
        methods = [m for m in dict.fromkeys(_ident(re.sub(r"\(.*", "", str(x)), 24) for x in c.get("methods") or [])
                   if m][:4]
        classes.append({"name": name, "attributes": attrs, "methods": methods})
    classes = classes[:6]
    if len(classes) < 3:
        raise ValueError("give at least 3 classes with their attributes and methods")
    get = _resolver([c["name"] for c in classes], ident=True)
    rels, seen = [], set()
    for r in d.get("relations") or []:
        a, b = get(r.get("from")), get(r.get("to"))
        kind = str(r.get("kind", "association")).strip().lower()
        if not a or not b or a == b:
            continue
        key = (a, b)
        if key not in seen:
            seen.add(key)
            rels.append({"from": a, "to": b, "kind": kind if kind in _REL else "association",
                         "label": _t(r.get("label"), 24)})
    if len(rels) < 2:
        raise ValueError("give at least 2 relations between the classes, using their exact names")
    return {"classes": classes, "relations": rels}


def mermaid_class(d: dict) -> str:
    out = [_init({"primaryColor": "#E3F0FF", "primaryBorderColor": "#2B6CB0", "lineColor": "#4A5568",
                  "primaryTextColor": "#1A202C"}), "classDiagram",
           "    direction " + ("TB" if len(d["classes"]) > 4 else "LR")]       # 5+ in a row print too small
    for c in d["classes"]:
        out.append(f"    class {c['name']} {{")
        out += [f"      +{a}" for a in c["attributes"]]
        out += [f"      +{m}()" for m in c["methods"]]
        out.append("    }")
    for r in d["relations"]:
        arrow = _REL[r["kind"]]
        a, b = (r["to"], r["from"]) if arrow == "<|--" else (r["from"], r["to"])   # parent <|-- child
        out.append(f"    {a} {arrow} {b}" + (f" : {r['label']}" if r["label"] else ""))
    roles = ["process", "module", "agent", "interface", "store", "input", "output"]
    for i, c in enumerate(d["classes"]):
        out.append(f"    style {c['name']} {_style(roles[i % len(roles)], 2)}")
    return "\n".join(out)


# ------------------------------------------------------------------ UML state diagram
def v_state(d: dict) -> dict:
    states = _names(d.get("states"), 3, "states")
    get = _resolver(states)
    start = get(d.get("start")) or states[0]
    finals = [s for s in (get(x) for x in d.get("final") or []) if s] or [states[-1]]
    trans, seen = [], set()
    for t in d.get("transitions") or []:
        a, b = get(t.get("from")), get(t.get("to"))
        if not a or not b:
            raise ValueError(f"{t} must use the exact state names ({', '.join(states)})")
        key = (a, b, _t(t.get("event"), 28))
        if key not in seen:
            seen.add(key)
            trans.append({"from": a, "to": b, "event": key[2]})
    if len(trans) < 3:
        raise ValueError("give at least 3 transitions")
    return {"states": states, "start": start, "final": list(dict.fromkeys(finals)), "transitions": trans}


def mermaid_state(d: dict) -> str:
    ids = {s: f"s{i}" for i, s in enumerate(d["states"])}
    out = [_init({"primaryColor": "#E3F0FF", "primaryBorderColor": "#2B6CB0", "lineColor": "#4A5568",
                  "primaryTextColor": "#1A202C"}), "stateDiagram-v2", "    direction " + ("TB" if len(d["states"]) > 5 else "LR")]
    out += [f'    state "{s}" as {i}' for s, i in ids.items()]
    out.append(f"    [*] --> {ids[d['start']]}")
    out += [f"    {ids[t['from']]} --> {ids[t['to']]}" + (f" : {t['event']}" if t["event"] else "")
            for t in d["transitions"]]
    out += [f"    {ids[f]} --> [*]" for f in d["final"]]
    out.append(f"    classDef first {_style('input', 3)}")
    out.append(f"    classDef last {_style('output', 3)}")
    out.append(f"    classDef busy {_style('process', 2)}")
    out.append(f"    classDef wait {_style('decision', 2)}")
    for s, i in ids.items():
        cls = "first" if s == d["start"] else "last" if s in d["final"] else \
            "wait" if re.search(r"(?i)wait|pending|approv|review|idle|paus", s) else "busy"
        out.append(f"    class {i} {cls}")
    return "\n".join(out)


# ------------------------------------------------------------------ ER diagram
_CARD = {"one-to-one": "||--||", "one-to-many": "||--o{", "many-to-one": "}o--||", "many-to-many": "}o--o{",
         "1:1": "||--||", "1:n": "||--o{", "n:1": "}o--||", "n:m": "}o--o{", "m:n": "}o--o{"}
_TYPES = {"string", "text", "int", "integer", "float", "number", "date", "datetime", "timestamp", "bool",
          "boolean", "json", "blob", "uuid", "id"}


def v_er(d: dict) -> dict:
    ents = []
    for e in d.get("entities") or []:
        if not isinstance(e, dict):
            continue
        name = _ident(e.get("name")).upper()
        if not name or name in (x["name"] for x in ents):
            continue
        attrs = []
        for a in e.get("attributes") or []:
            a = a if isinstance(a, dict) else {"name": a}
            an = _ident(a.get("name"), 24).lower()
            at = _ident(a.get("type") or "string", 12).lower()
            if an and an not in (x["name"] for x in attrs):
                attrs.append({"name": an, "type": at if at in _TYPES else "string",
                              "key": "PK" if a.get("key") in ("PK", "primary", True) or (not attrs and
                                                                                          an.endswith("id")) else
                              "FK" if a.get("key") in ("FK", "foreign") else ""})
        if attrs:
            ents.append({"name": name, "attributes": attrs[:6]})
    if len(ents) < 2:
        raise ValueError("give at least 2 entities, each with its attributes")
    get = _resolver([e["name"] for e in ents], ident=True)
    rels = []
    for r in d.get("relations") or []:
        a = get(str(r.get("from", "")).upper())
        b = get(str(r.get("to", "")).upper())
        card = str(r.get("cardinality", "one-to-many")).strip().lower().replace(" ", "-")
        if a and b and a != b:
            rels.append({"from": a, "to": b, "cardinality": card if card in _CARD else "one-to-many",
                         "label": _t(r.get("label"), 20) or "has"})
    if not rels:
        raise ValueError("give at least 1 relation between the entities, using their exact names")
    return {"entities": ents, "relations": rels}


def mermaid_er(d: dict) -> str:
    out = [_init({"primaryColor": "#FFF3D6", "primaryBorderColor": "#B7791F", "lineColor": "#4A5568",
                  "primaryTextColor": "#1A202C", "tertiaryColor": "#FFFFFF"}), "erDiagram", "    direction LR"]
    for r in d["relations"]:
        out.append(f'    {r["from"]} {_CARD[r["cardinality"]]} {r["to"]} : "{r["label"]}"')
    for e in d["entities"]:
        out.append(f"    {e['name']} {{")
        out += [f"      {a['type']} {a['name']}" + (f" {a['key']}" if a["key"] else "") for a in e["attributes"]]
        out.append("    }")
    roles = ["store", "process", "module", "agent", "output", "input"]
    for i, e in enumerate(d["entities"]):
        out.append(f"    style {e['name']} {_style(roles[i % len(roles)], 2)}")
    return "\n".join(out)


# ------------------------------------------------------------------ the kinds, for grounded_writer.DIAGRAMS
_EDGE = {"type": "object", "required": ["from", "to"], "properties": {"from": _NODE, "to": _NODE, "label": _NODE}}
MERMAID_KINDS = {
    "block": {"engine": "mermaid", "validate": v_block, "render": mermaid_block,
              "query": "input processing output overview pipeline",
              "schema": {"type": "object", "required": ["inputs", "stages", "outputs"], "properties": {
                  "inputs": _arr(1, 4), "stages": _arr(3, 7), "outputs": _arr(1, 4)}},
              "ask": "Draw the block diagram of the proposed system: its inputs, the main processing stages in "
                     "order, and its outputs."},
    "mindmap": {"engine": "mermaid", "validate": v_mindmap, "render": mermaid_mindmap,
                "query": "features capabilities functions modules overview",
                "schema": {"type": "object", "required": ["root", "branches"], "properties": {
                    "root": _NODE, "branches": _arr(3, 6, {"type": "object", "required": ["name", "items"],
                                                           "properties": {"name": _NODE, "items": _arr(1, 4)}})}},
                "ask": "Draw a mind map of the system: 'root' is the system's short name; 3-6 'branches' are its "
                       "main feature areas (2-4 words), each with 1-4 'items' (2-4 words) the system does there."},
    "class": {"engine": "mermaid", "validate": v_class, "render": mermaid_class,
              "query": "modules components classes data objects functions",
              "schema": {"type": "object", "required": ["classes", "relations"], "properties": {
                  "classes": _arr(3, 6, {"type": "object", "required": ["name", "attributes", "methods"],
                                         "properties": {"name": _NODE, "attributes": _arr(1, 4),
                                                        "methods": _arr(1, 4)}}),
                  "relations": _arr(2, 10, {"type": "object", "required": ["from", "to", "kind"], "properties": {
                      "from": _NODE, "to": _NODE, "kind": _NODE, "label": _NODE}})}},
              "ask": "Draw the UML class diagram: 3-6 classes for the system's main components (CamelCase names), "
                     "each with 1-4 attributes (snake_case) and 1-4 methods (snake_case verbs), and the relations "
                     "between them ('kind': association, composition, aggregation, inheritance or dependency; "
                     "'label': 1-3 words)."},
    "state": {"engine": "mermaid", "validate": v_state, "render": mermaid_state,
              "query": "states workflow session lifecycle status approval steps",
              "schema": {"type": "object", "required": ["states", "start", "final", "transitions"], "properties": {
                  "states": _arr(3, 9), "start": _NODE, "final": _arr(1, 2),
                  "transitions": _arr(3, 16, {"type": "object", "required": ["from", "to", "event"], "properties": {
                      "from": _NODE, "to": _NODE, "event": _NODE}})}},
              "ask": "Draw the UML state diagram of one session or request in the system: its states (2-4 words, "
                     "e.g. 'Awaiting approval'), the first state ('start'), the final state(s) and the transitions "
                     "between states ('event': what causes it, 2-4 words)."},
    "er": {"engine": "mermaid", "validate": v_er, "render": mermaid_er,
           "query": "data stored database tables records fields storage",
           "schema": {"type": "object", "required": ["entities", "relations"], "properties": {
               "entities": _arr(2, 7, {"type": "object", "required": ["name", "attributes"], "properties": {
                   "name": _NODE, "attributes": _arr(1, 6, {"type": "object", "required": ["name", "type"],
                                                            "properties": {"name": _NODE, "type": _NODE,
                                                                           "key": _NODE}})}}),
               "relations": _arr(1, 10, {"type": "object", "required": ["from", "to", "cardinality"],
                                         "properties": {"from": _NODE, "to": _NODE, "cardinality": _NODE,
                                                        "label": _NODE}})}},
           "ask": "Draw the entity-relationship diagram of the data the system stores: 2-7 entities (one word or "
                  "Snake_Case), each with 1-6 attributes ('name' in snake_case, 'type' one of string, int, float, "
                  "date, datetime, bool, json; 'key' PK or FK or empty), and the relations between entities "
                  "('cardinality' one-to-one, one-to-many or many-to-many; 'label' 1-2 words). Types without sizes."},
}
