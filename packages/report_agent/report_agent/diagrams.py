"""Stage 4 - diagram rendering (mermaid via mmdc, graphviz via dot) -> PNG.

* Cache: file name is <id>-<sha1(engine, source, theme, dpi)[:10]>.png, so unchanged diagrams are never re-rendered.
* Fails soft: any error becomes a warning and `render()` returns None (renderers then show a placeholder).
* Output is trimmed of blank margins and rendered at ~300 dpi for the diagram's width_cm.
Env vars: REPORT_MMDC, REPORT_DOT (tool paths), REPORT_CHROME or PUPPETEER_EXECUTABLE_PATH (browser for mmdc).
"""
from __future__ import annotations
import hashlib, json, os, re, shutil, subprocess, tempfile
from pathlib import Path
from typing import Iterable
from .spec import ReportSpec, Diagram
from .flowchart import FlowchartError

DPI = 300
TIMEOUT_S = 90
STYLE_VERSION = "shadow-1"   # part of the cache key: bump when the CSS / shadow look changes

# depth: soft drop shadows under the boxes (not under text or arrows)
_SHADOW = "drop-shadow(2px 3px 2.5px rgba(26,32,44,0.28))"
_PANEL_SHADOW = "drop-shadow(1px 2px 3px rgba(26,32,44,0.14))"
# graphviz SVG: each box is <g class="node"><title/>SHAPE...</g>; the element after <title> is the outline
GRAPHVIZ_CSS = (f"g.node > title + * {{ filter: {_SHADOW}; }} "
                f"g.cluster > title + * {{ filter: {_PANEL_SHADOW}; }}")
MERMAID_CSS = (f".node > rect, .node > polygon, .node > circle, .node > ellipse, .node > path, "
               f".node > g > path, .node .label-container, rect.actor, .mindmap-node > path, "
               f".mindmap-node > rect, .mindmap-node > circle, .mindmap-node > polygon "
               f"{{ filter: {_SHADOW}; }} .cluster > rect {{ filter: {_PANEL_SHADOW}; }}")
SCALE_REF_PX = 800           # mermaid's natural viewport width the scale factor is computed against

def _find(env_var: str, names: Iterable[str], extra: Iterable[str] = ()) -> str | None:
    if os.environ.get(env_var) and Path(os.environ[env_var]).exists():
        return os.environ[env_var]
    for n in names:
        p = shutil.which(n)
        if p: return p
    for e in extra:
        if Path(e).exists(): return str(e)
    return None

def find_mmdc() -> str | None:
    appdata = os.environ.get("APPDATA", "")
    return _find("REPORT_MMDC", ["mmdc", "mmdc.cmd"],
                 [Path(appdata) / "npm" / "mmdc.cmd"] if appdata else [])

def find_dot() -> str | None:
    return _find("REPORT_DOT", ["dot", "dot.exe"],
                 [r"C:\Program Files\Graphviz\bin\dot.exe", r"C:\Program Files (x86)\Graphviz\bin\dot.exe",
                  "/opt/homebrew/bin/dot", "/usr/local/bin/dot"])

def tool_versions() -> dict[str, str | None]:
    """For scripts/check_diagrams.py: what is installed and does it answer."""
    out: dict[str, str | None] = {}
    for name, exe, arg in (("mmdc", find_mmdc(), "-V"), ("dot", find_dot(), "-V")):
        if not exe: out[name] = None; continue
        try:
            r = subprocess.run([exe, arg], capture_output=True, text=True, timeout=30)
            out[name] = (r.stdout + r.stderr).strip().splitlines()[0] if (r.stdout + r.stderr).strip() else "ok"
        except Exception as e:
            out[name] = f"error: {e}"
    return out

def _trim(png: Path, pad_px: int = 12) -> tuple[int, int]:
    """Crop blank margins, add a small even pad. Returns final (w, h)."""
    from PIL import Image, ImageChops
    im = Image.open(png).convert("RGB")
    bg = Image.new("RGB", im.size, (255, 255, 255))
    box = ImageChops.difference(im, bg).getbbox()
    if box:
        im = im.crop(box)
    canvas = Image.new("RGB", (im.width + 2 * pad_px, im.height + 2 * pad_px), (255, 255, 255))
    canvas.paste(im, (pad_px, pad_px))
    canvas.save(png, dpi=(DPI, DPI), optimize=True)
    return canvas.size

class DiagramRenderer:
    """Callable: renderer(diagram) -> PNG path or None. Also usable as the Stage-3 `diagram_renderer` hook."""

    def __init__(self, cache_dir: str | Path = "out/diagrams", theme: str = "neutral",
                 mmdc: str | None = None, dot: str | None = None, chrome: str | None = None):
        # Absolute: the PNG paths handed back must not depend on the current folder. A relative path
        # ("jobs\x\out\diagrams\...") was re-resolved against the job folder by the DOCX renderer -> placeholder.
        self.cache_dir = Path(cache_dir).resolve()
        self.theme = theme
        self.mmdc = mmdc or find_mmdc()
        self.dot = dot or find_dot()
        self.chrome = chrome or os.environ.get("REPORT_CHROME") or os.environ.get("PUPPETEER_EXECUTABLE_PATH")
        self.warnings: list[str] = []
        self.shadow_note = ""                     # set when graphviz fell back to flat PNG (no node/chrome)
        self.images: dict[str, str] = {}          # diagram id -> png path (for the MD / HTML renderers)
        self._failed: set[str] = set()

    # ---- public ----
    def __call__(self, d: Diagram) -> str | None:
        return self.render(d)

    def render(self, d: Diagram) -> str | None:
        if d.id in self.images: return self.images[d.id]
        try:
            engine, source = d.effective_source()
        except FlowchartError as e:
            return self._fail(d, f"bad step list: {e}")
        out = self.cache_dir / f"{re.sub(r'[^A-Za-z0-9_-]+', '_', d.id)}-{self._key(engine, source)}.png"
        if out.exists() and out.stat().st_size > 0:
            self.images[d.id] = str(out); return str(out)
        exe = self.mmdc if engine == "mermaid" else self.dot
        if not exe:
            hint = ("install with: npm install -g @mermaid-js/mermaid-cli" if engine == "mermaid"
                    else "install Graphviz and add its bin folder to PATH")
            return self._fail(d, f"{'mmdc' if engine == 'mermaid' else 'dot'} not found ({hint})")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            (self._mermaid if engine == "mermaid" else self._graphviz)(exe, source, out, d.width_cm)
            _trim(out)
        except Exception as e:
            out.unlink(missing_ok=True)
            return self._fail(d, str(e))
        self.images[d.id] = str(out)
        return str(out)

    def render_all(self, spec: ReportSpec) -> dict[str, str]:
        for d in iter_diagrams(spec): self.render(d)
        return dict(self.images)

    # ---- internals ----
    def _key(self, engine: str, source: str) -> str:
        return hashlib.sha1(f"{engine}|{self.theme}|{DPI}|{STYLE_VERSION}|{source}".encode("utf8")).hexdigest()[:10]

    def _fail(self, d: Diagram, why: str) -> None:
        why = " ".join(why.split())[:300]
        self.warnings.append(f"diagram '{d.id}' not rendered: {why}")
        self._failed.add(d.id)
        return None

    def _run(self, cmd: list[str]) -> subprocess.CompletedProcess:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"timed out after {TIMEOUT_S}s")
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).strip()
            if re.search(r"could not find (chrome|chromium)|failed to launch the browser", msg, re.I):
                raise RuntimeError("mermaid needs a Chromium browser: run 'npx puppeteer browsers install "
                                   "chrome-headless-shell' or set REPORT_CHROME to a chrome/chromium executable")
            # keep the useful line: mermaid parse errors / graphviz 'Error:' lines / browser launch failures
            keep = [l for l in msg.splitlines() if re.search(r"error|parse|expecting|syntax|could not find", l, re.I)]
            raise RuntimeError("; ".join(keep[:3]) or msg[-200:] or f"exit code {r.returncode}")
        return r

    def _mermaid(self, exe: str, source: str, out: Path, width_cm: float) -> None:
        # scale so the final PNG is about DPI dots per inch at the requested width
        want_px = width_cm / 2.54 * DPI
        scale = max(1.0, min(6.0, want_px / SCALE_REF_PX))
        with tempfile.TemporaryDirectory() as tmp:
            src, cfg, pup = Path(tmp) / "d.mmd", Path(tmp) / "cfg.json", Path(tmp) / "pup.json"
            css = Path(tmp) / "shadow.css"
            src.write_text(source, encoding="utf8")
            css.write_text(MERMAID_CSS, encoding="utf8")
            cfg.write_text(json.dumps({"theme": self.theme, "flowchart": {"curve": "basis", "htmlLabels": True}}))
            pup_cfg: dict = {"args": ["--no-sandbox", "--disable-setuid-sandbox"]}
            if self.chrome: pup_cfg["executablePath"] = self.chrome
            pup.write_text(json.dumps(pup_cfg))
            required = [exe, "-i", str(src), "-o", str(out)]
            # optional flags differ between mmdc versions (12.x rejected -w): drop any flag it reports as unknown
            optional = {"-c": str(cfg), "-p": str(pup), "-b": "white", "-s": f"{scale:.2f}", "-w": str(SCALE_REF_PX),
                        "-C": str(css)}
            for _ in range(len(optional) + 1):
                cmd = required + [x for k, v in optional.items() for x in (k, v)]
                try:
                    self._run(cmd)
                    break
                except RuntimeError as e:
                    m = re.search(r"unknown option '(-{1,2}\w[\w-]*)'", str(e), re.I)
                    long2short = {"--width": "-w", "--scale": "-s", "--backgroundColor": "-b",
                                  "--configFile": "-c", "--puppeteerConfigFile": "-p",
                                  "--cssFile": "-C"}
                    flag = m and long2short.get(m.group(1), m.group(1))
                    if not flag or flag not in optional:
                        raise
                    del optional[flag]
        if not out.exists():
            raise RuntimeError("mmdc produced no output")

    def _graphviz(self, exe: str, source: str, out: Path, width_cm: float) -> None:
        """SVG + drop shadows through headless Chrome when node/puppeteer are there; plain dot PNG otherwise."""
        try:
            self._graphviz_shadowed(exe, source, out, width_cm)
            return
        except Exception as e:                       # no node / chrome: flat but correct
            self.shadow_note = f"graphviz drawn without shadows: {' '.join(str(e).split())[:160]}"
            out.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "d.dot"
            src.write_text(source, encoding="utf8")
            # -G/-N/-E set defaults only; attributes written in the source still win
            self._run([exe, "-Tpng", f"-Gdpi={DPI}", "-Gbgcolor=white", "-Gfontname=Helvetica",
                       "-Nfontname=Helvetica", "-Efontname=Helvetica", "-Nfontsize=12", "-Efontsize=11",
                       str(src), "-o", str(out)])
        if not out.exists():
            raise RuntimeError("dot produced no output")

    def _graphviz_shadowed(self, exe: str, source: str, out: Path, width_cm: float) -> None:
        node, modules = find_node(), puppeteer_modules(self.mmdc)
        if not node or not modules:
            raise RuntimeError("node or mermaid-cli's puppeteer not found")
        with tempfile.TemporaryDirectory() as tmp:
            src, svg = Path(tmp) / "d.dot", Path(tmp) / "d.svg"
            src.write_text(source, encoding="utf8")
            self._run([exe, "-Tsvg", "-Gbgcolor=white", "-Gfontname=Helvetica", "-Nfontname=Helvetica",
                       "-Efontname=Helvetica", "-Nfontsize=12", "-Efontsize=11", str(src), "-o", str(svg)])
            text = svg.read_text(encoding="utf8")
            m = re.search(r'<svg[^>]*\bwidth="([\d.]+)pt"', text)
            width_px = float(m.group(1)) * 96 / 72 if m else 800.0
            scale = max(1.0, min(6.0, (width_cm / 2.54 * DPI) / width_px))
            text = re.sub(r"(<svg\b[^>]*>)", lambda k: k.group(1) + f"<style>{GRAPHVIZ_CSS}</style>", text, count=1)
            svg.write_text(text, encoding="utf8")
            env = dict(os.environ, NODE_PATH=str(modules))
            cmd = [node, str(Path(__file__).with_name("svg2png.js")), str(svg), str(out), f"{scale:.2f}"]
            if self.chrome:
                cmd.append(self.chrome)
            try:
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S, env=env)
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"svg2png timed out after {TIMEOUT_S}s")
            if p.returncode != 0 or not out.exists():
                raise RuntimeError((p.stderr or p.stdout).strip()[-200:] or "svg2png failed")


def find_node() -> str | None:
    return _find("REPORT_NODE", ["node", "node.exe"], [r"C:\Program Files\nodejs\node.exe"])


def puppeteer_modules(mmdc: str | None) -> Path | None:
    """The node_modules folder holding the puppeteer mermaid-cli installed (global npm layout)."""
    roots = []
    if mmdc:
        roots.append(Path(mmdc).resolve().parent / "node_modules")
    if os.environ.get("APPDATA"):
        roots.append(Path(os.environ["APPDATA"]) / "npm" / "node_modules")
    for r in roots:
        for cand in (r / "@mermaid-js" / "mermaid-cli" / "node_modules", r):
            if (cand / "puppeteer").exists():
                return cand
    return None


def iter_diagrams(spec: ReportSpec):
    for s in spec.sections:
        for b in s.blocks:
            if isinstance(b, Diagram): yield b
