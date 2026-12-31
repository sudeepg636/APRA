"""Template library: upload a .docx once, it is analysed and saved; every report can then pick it by name.

    from report_agent.templates import save_template, list_templates, use_template
    info = save_template("MY_COLLEGE_FORMAT.docx")          # -> {"name": "my-college-format", "detected": [...], ...}
    list_templates()                                          # built-in presets + saved templates
    use_template("path/to/format.docx")                       # save-if-new, reuse if the same file was saved before

Each saved template is a folder  templates/saved/<name>/ :
    preset.json    formatting + chapter outline measured from the document (what the renderers use)
    source.docx    the original upload, untouched
    logos/         cover logos found in the document
    info.json      name, file, date, what was detected, what fell back to the base preset
    ANALYSIS.md    the same, human-readable
"""
from __future__ import annotations
import datetime as _dt, hashlib, json, re, shutil, tempfile, zipfile
from pathlib import Path
from .presets import PRESET_DIR, builtin_names, library_dir, load_preset

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
MAX_DOCX = 50 * 1024 * 1024
BASE_PRESET = "vtu_mini_project"

class TemplateError(ValueError):
    pass

def template_name(text: str) -> str:
    n = re.sub(r"[^a-z0-9_]+", "-",Path(text).stem.lower() if text.lower().endswith((".docx", ".dotx")) else text.lower()).strip("-")
    return (n[:48].strip("-") or "template")

def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def _check_docx(path: Path) -> None:
    if not path.exists():
        raise TemplateError(f"file not found: {path}")
    if path.stat().st_size > MAX_DOCX:
        raise TemplateError(f"{path.name} is larger than {MAX_DOCX // 2**20} MB")
    try:
        with zipfile.ZipFile(path) as z:
            if "word/document.xml" not in z.namelist():
                raise TemplateError(f"{path.name} is not a Word .docx file")
    except zipfile.BadZipFile:
        raise TemplateError(f"{path.name} is not a Word .docx file (old .doc files: open in Word and 'Save As' .docx)")

def _info_path(name: str) -> Path:
    return library_dir() / name / "info.json"

def get_template(name: str) -> dict:
    if name in builtin_names():
        p = json.loads((PRESET_DIR / f"{name}.json").read_text(encoding="utf8"))
        return {"name": name, "builtin": True, "source_file": None, "chapters": p.get("standard_chapters", []),
                "detected": [], "notes": [p.get("_source", "")]}
    f = _info_path(name)
    if not NAME_RE.match(name or "") or not f.exists():
        raise TemplateError(f"no template named '{name}'")
    return {**json.loads(f.read_text(encoding="utf8")), "builtin": False}

def list_templates() -> list[dict]:
    out = [get_template(n) for n in builtin_names()]
    d = library_dir()
    if d.exists():
        for f in sorted(d.glob("*/info.json")):
            try:
                out.append({**json.loads(f.read_text(encoding="utf8")), "builtin": False})
            except (OSError, json.JSONDecodeError):
                continue
    return out

def _find_same_file(sha: str) -> str | None:
    for t in list_templates():
        if t.get("sha256") == sha:
            return t["name"]
    return None

def save_template(docx_path: str | Path, name: str | None = None, *, overwrite: bool = False,
                  base: str = BASE_PRESET, original_filename: str | None = None) -> dict:
    """Analyse an uploaded .docx and store it as a reusable template. Returns its info dict."""
    from .template_extract import extract
    src = Path(docx_path)
    _check_docx(src)
    name = template_name(name or original_filename or src.name)
    if not NAME_RE.match(name):
        raise TemplateError("template name may only use a-z, 0-9, - and _ (max 48)")
    if name in builtin_names():
        raise TemplateError(f"'{name}' is a built-in preset name; choose another name")
    dest = library_dir() / name
    if dest.exists() and not overwrite:
        raise TemplateError(f"a template named '{name}' already exists (pass overwrite=True / --overwrite to replace it)")
    try:
        ex = extract(src, load_preset(base))
    except TemplateError:
        raise
    except Exception as e:                                   # malformed XML etc.: a clear message, not a traceback
        raise TemplateError(f"could not read {src.name}: {type(e).__name__}: {e}")
    preset = ex.preset
    preset["name"] = name
    preset["_source"] = f"Measured from {original_filename or src.name} on {_dt.date.today().isoformat()} (base: {base})"
    library_dir().mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=library_dir(), prefix=f".{name}-"))
    try:
        if ex.logos:
            (tmp / "logos").mkdir()
            preset["logos"] = {}
            for k, data in ex.logos.items():
                (tmp / "logos" / f"{k}.png").write_bytes(data)
                preset["logos"][k] = f"logos/{k}.png"
        else:
            preset["logos"] = {"university": "", "college": ""}   # "" = this format has no logo: draw none
        shutil.copyfile(src, tmp / "source.docx")
        info = {"name": name, "source_file": original_filename or src.name, "sha256": _sha(src),
                "created": _dt.datetime.now().isoformat(timespec="seconds"), "base": base,
                "chapters": preset.get("standard_chapters", []), "outline": preset.get("outline", {}),
                "detected": ex.detected, "notes": ex.notes, "logos": sorted(ex.logos)}
        (tmp / "preset.json").write_text(json.dumps(preset, indent=2, ensure_ascii=False), encoding="utf8")
        (tmp / "info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf8")
        (tmp / "ANALYSIS.md").write_text(render_info(info), encoding="utf8")
        if dest.exists():
            shutil.rmtree(dest)
        tmp.rename(dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {**info, "builtin": False}

def use_template(choice: str | Path | None, original_filename: str | None = None) -> str:
    """Turn the user's choice into a template name:
       None -> the default preset; a saved/built-in name -> itself; a .docx path -> saved automatically
       (the same file uploaded again is reused, a changed file with a taken name gets '-2', '-3'...)."""
    if choice is None or str(choice).strip() == "":
        return BASE_PRESET
    s = str(choice)
    if not s.lower().endswith((".docx", ".dotx")):
        get_template(s)                                      # raises a clear error if unknown
        return s
    p = Path(s)
    _check_docx(p)
    same = _find_same_file(_sha(p))
    if same:
        return same
    base = template_name(original_filename or p.name)
    if base in builtin_names(): base += "-custom"
    name, i = base, 2
    while (library_dir() / name).exists():
        name = f"{base[:44]}-{i}"; i += 1
    return save_template(p, name, original_filename=original_filename or p.name)["name"]

def delete_template(name: str) -> None:
    if name in builtin_names():
        raise TemplateError("built-in presets cannot be deleted")
    get_template(name)
    shutil.rmtree(library_dir() / name)

def render_info(info: dict) -> str:
    L = [f"# Template `{info['name']}`", "", f"From **{info.get('source_file')}** ({info.get('created', '')[:10]})", "",
         "## Detected from the document"] + [f"- {d}" for d in info.get("detected", [])]
    if info.get("notes"):
        L += ["", "## Fell back to the base preset"] + [f"- {n}" for n in info["notes"]]
    if info.get("chapters"):
        L += ["", "## Chapter outline used for new reports"]
        for i, c in enumerate(info["chapters"], 1):
            heads = info.get("outline", {}).get(c)
            L.append(f"{i}. {c}" + (f"  ({', '.join(heads)})" if heads else ""))
    return "\n".join(L) + "\n"
