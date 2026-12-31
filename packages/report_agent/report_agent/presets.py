import json, os, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRESET_DIR = ROOT / "presets"                       # built-in presets (read-only)

def library_dir() -> Path:
    """Where templates saved from uploaded .docx files live (one folder each). Override with REPORT_TEMPLATES."""
    return Path(os.environ.get("REPORT_TEMPLATES") or ROOT / "templates" / "saved")

def builtin_names() -> list[str]:
    return sorted(p.stem for p in PRESET_DIR.glob("*.json"))

def _safe(name: str) -> bool:
    return bool(name) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name) is not None

def load_preset(name: str) -> dict:
    p = PRESET_DIR / f"{name}.json"
    if _safe(name) and p.exists():
        return json.loads(p.read_text(encoding="utf8"))
    d = library_dir() / name
    if _safe(name) and (d / "preset.json").exists():
        preset = json.loads((d / "preset.json").read_text(encoding="utf8"))
        for k, v in list((preset.get("logos") or {}).items()):     # stored relative to the template folder
            if v and not Path(v).is_absolute():
                preset["logos"][k] = str(d / v)
        return preset
    have = builtin_names() + sorted(q.parent.name for q in library_dir().glob("*/preset.json"))
    raise FileNotFoundError(f"template/preset '{name}' not found. Available: {', '.join(have) or '(none)'}")
