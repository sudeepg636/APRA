"""Stage 6 command line. Every command works on a *job folder*, so you can stop and continue any time.

  python -m report_agent.cli new   jobs/mini --meta-from examples/vtu_full.spec.json
  python -m report_agent.cli write jobs/mini            # drafts everything, resumes if interrupted
  python -m report_agent.cli status jobs/mini
  python -m report_agent.cli edit  jobs/mini "expand the objectives"
"""
from __future__ import annotations
import json, sys
from pathlib import Path
from .agent import Job, AgentError
from .spec import Meta, Student, Guide, load_spec
from .llm import OllamaLLM, LLMError
from .review import review, render_review, refine

AGENT_CMDS = {"serve", "doctor", "new", "write", "status", "review", "redo", "undo", "edit", "style", "refs", "export",
              "template", "images", "tables"}

# ------------------------------------------------------------------ interview
def default_ask(prompt: str, default: str = "") -> str:
    v = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return v or default

def ask_meta(ask=default_ask, base: Meta | None = None) -> Meta:
    b = base or Meta(title="x")
    title = ask("Project title", b.title if base else "")
    while not title:
        title = ask("Project title (required)")
    students = list(b.students)
    if not students:
        print("Students (leave the name empty to finish):")
        while True:
            n = ask("  Student name")
            if not n: break
            students.append(Student(name=n, usn=ask("  USN").upper()))
    gn = ask("Guide name", b.guide.name if b.guide else "")
    guide = Guide(name=gn, designation=ask("Guide designation", b.guide.designation if b.guide else "Assistant Professor"),
                  department=b.guide.department if b.guide else b.department) if gn else None
    hn = ask("HoD name", b.hod.name if b.hod else "")
    hod = Guide(name=hn, designation=ask("HoD designation", b.hod.designation if b.hod else "Professor & HoD"),
                department=b.hod.department if b.hod else b.department) if hn else None
    return b.model_copy(update=dict(
        title=title, students=students, guide=guide, hod=hod,
        document_type=ask("Report type", b.document_type if base else "Mini Project Report"),
        course_code=ask("Course code", b.course_code or "") or None,
        branch=ask("Branch (short)", b.branch), semester=ask("Semester", b.semester or "") or None,
        academic_year=ask("Academic year", b.academic_year),
        institution=ask("College name", b.institution), place=ask("Place", b.place),
        principal=ask("Principal", b.principal or "") or None))

def ask_brief(ask=default_ask) -> tuple[str, dict]:
    print("\nNow the project itself. The model only writes from what you tell it here, so be specific.")
    brief = ask("Describe the project in 3-6 sentences (problem, what it does, how)")
    while len(brief.split()) < 15:
        brief = ask("Please write a bit more (at least ~15 words)")
    facts = {"technologies": [x.strip() for x in ask("Technologies/tools used (comma separated)").split(",") if x.strip()],
             "features": [x.strip() for x in ask("Key features (comma separated)").split(",") if x.strip()],
             "hardware": ask("Hardware / OS (optional)"),
             "results": [x.strip() for x in ask("REAL results or numbers to mention (optional, comma separated)").split(",") if x.strip()]}
    return brief, {k: v for k, v in facts.items() if v}

# ------------------------------------------------------------------ progress output
def printer(event, t=None, *a):
    if event == "start":
        n, total, eta = a
        eta_s = f"  (~{int(eta // 60)}m {int(eta % 60):02d}s left)" if eta else ""
        print(f"[{n}/{total}] {t.label}{eta_s}", flush=True)
    elif event == "done":
        print(f"         done in {a[0]:.0f}s", flush=True)
    elif event == "fail":
        print(f"         FAILED: {a[0][:150]}", flush=True)
    elif event == "interrupted":
        print("\nStopped. Everything finished so far is saved. Run the same command again to continue.", flush=True)

def _llm(a, llm=None):
    if llm is not None: return llm
    m = OllamaLLM(getattr(a, "model", None))
    m.check()
    return m

def _show_review(issues, limit=14):
    for i in issues[:limit]:
        print(f"  [{i.level.upper():5}] {i.where}: {i.msg}")
    if len(issues) > limit: print(f"  ... {len(issues) - limit} more in review.md")

# ------------------------------------------------------------------ commands
def add_commands(sub) -> None:
    sub.add_parser("doctor", help="check which tools the agent can find")
    sv = sub.add_parser("serve", help="run the local HTTP service for other apps")
    sv.add_argument("--jobs", default="jobs"); sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8765); sv.add_argument("--model"); sv.add_argument("--token")
    n = sub.add_parser("new", help="start a report job (interview)")
    n.add_argument("job"); n.add_argument("--meta-from", help="copy cover/guide/college details from an existing spec .json")
    n.add_argument("--brief-file", help="text file with the project description")
    n.add_argument("--detail", choices=["short", "normal", "long"], default="normal")
    n.add_argument("-f", "--formats", default="docx,pdf")
    n.add_argument("--template", help="saved template name (see `template list`) or a .docx to save and use")
    tp = sub.add_parser("template", help="save an uploaded .docx as a template / list / show / delete templates")
    tp.add_argument("action", choices=["save", "list", "show", "delete"])
    tp.add_argument("target", nargs="?", help="save: the .docx file; show/delete: the template name")
    tp.add_argument("--name", help="name to save under (default: from the file name)")
    tp.add_argument("--overwrite", action="store_true")
    im = sub.add_parser("images", help="add project screenshots or gallery photos to a report")
    im.add_argument("job"); im.add_argument("action", choices=["add", "list", "remove", "caption", "move"])
    im.add_argument("items", nargs="*", help="add: image files; remove: ids; caption: id \"text\"; move: id \"section\"")
    im.add_argument("--kind", choices=["screenshot", "gallery"], default="screenshot")
    im.add_argument("--caption", action="append", help="one per image, in order (default: from the file name)")
    im.add_argument("--section", help="screenshots: heading to place them under (default: the results section)")
    im.add_argument("--group", help='gallery: group title, e.g. "PROJECT EXPO"')
    im.add_argument("--no-export", action="store_true"); im.add_argument("-f", "--formats", default="")
    tb = sub.add_parser("tables", help="add your own tables (CSV / typed) or model-written ones with your columns")
    tb.add_argument("job"); tb.add_argument("action", choices=["add", "generate", "list", "remove"])
    tb.add_argument("ids", nargs="*", help="remove: table ids")
    tb.add_argument("--section", help="heading the table goes under, e.g. \"system requirements\"")
    tb.add_argument("--caption", default="", help='e.g. "Hardware requirements"')
    tb.add_argument("--csv", help="add: a .csv file (first row = column names). Excel: File > Save As > CSV UTF-8")
    tb.add_argument("--columns", help='comma separated column names, e.g. "Component,Specification"')
    tb.add_argument("--row", action="append", default=[], help='add: one row, cells separated by | (repeat --row)')
    tb.add_argument("--rows", type=int, default=5, help="generate: how many rows the model writes (2-12)")
    tb.add_argument("--note", default="", help="generate: extra instruction for the model")
    tb.add_argument("--model"); tb.add_argument("--no-export", action="store_true"); tb.add_argument("-f", "--formats", default="")
    w = sub.add_parser("write", help="draft the whole report (resumes where it stopped)")
    w.add_argument("job"); w.add_argument("--model"); w.add_argument("--outline-llm", action="store_true")
    w.add_argument("--no-refine", action="store_true"); w.add_argument("--no-export", action="store_true")
    w.add_argument("--no-diagrams", action="store_true"); w.add_argument("-f", "--formats", default="")
    s = sub.add_parser("status", help="progress of a job"); s.add_argument("job")
    r = sub.add_parser("review", help="check the draft for problems"); r.add_argument("job")
    d = sub.add_parser("redo", help="regenerate one section"); d.add_argument("job"); d.add_argument("target")
    d.add_argument("--note", default=None); d.add_argument("--words", type=int); d.add_argument("--model")
    u = sub.add_parser("undo", help="restore the previous version of a section"); u.add_argument("job"); u.add_argument("target")
    e = sub.add_parser("edit", help='plain-English edit, e.g. "expand the objectives"'); e.add_argument("job")
    e.add_argument("instruction"); e.add_argument("--model")
    st = sub.add_parser("style", help="change fonts, sizes, spacing, alignment"); st.add_argument("job")
    st.add_argument("--target", default="body", help="body|chapter|h1|h2|h3|caption|table|code")
    st.add_argument("--font"); st.add_argument("--size", type=float); st.add_argument("--spacing", type=float)
    st.add_argument("--align", choices=["left", "center", "right", "justify"])
    st.add_argument("--bold", dest="bold", action="store_true", default=None); st.add_argument("--no-bold", dest="bold", action="store_false")
    rf = sub.add_parser("refs", help="add your REAL references (one per line)"); rf.add_argument("job")
    rf.add_argument("file", nargs="?"); rf.add_argument("--add", action="append", default=[])
    x = sub.add_parser("export", help="render the current draft"); x.add_argument("job")
    x.add_argument("-f", "--formats", default=""); x.add_argument("--no-diagrams", action="store_true")

def _formats(s: str):
    return [x.strip() for x in s.split(",") if x.strip()] or None

def _export(job: Job, formats, diagrams=True) -> None:
    made, warnings = job.export(formats, diagrams)
    for k, v in made.items(): print(f"wrote {k:5} {v}")
    for w in warnings: print("  warning:", w)

def _template_cmd(a) -> int:
    from .templates import save_template, list_templates, get_template, delete_template, render_info, TemplateError
    try:
        if a.action == "list":
            for t in list_templates():
                kind = "built-in" if t.get("builtin") else f"from {t.get('source_file')}"
                print(f"  {t['name']:32} {len(t.get('chapters', [])):2} chapters   {kind}")
            return 0
        if not a.target:
            print(f"ERROR: `template {a.action}` needs a {'file' if a.action == 'save' else 'template name'}"); return 1
        if a.action == "save":
            info = save_template(a.target, a.name, overwrite=a.overwrite)
            print(render_info(info))
            print(f"Saved. Use it with:  python -m report_agent.cli new jobs\\<name> --template {info['name']}")
            return 0
        if a.action == "show":
            print(render_info(get_template(a.target))); return 0
        delete_template(a.target); print(f"deleted template '{a.target}'"); return 0
    except TemplateError as e:
        print(f"ERROR: {e}"); return 1

def _images_cmd(a, job: Job) -> int:
    from .api import list_images
    if a.action == "list":
        imgs = list_images(job.path)
        if not imgs: print("no images yet"); return 0
        for i in imgs:
            where = f"in '{i.get('placed_in')}'" if i["kind"] == "screenshot" else f"gallery{(' / ' + i['group']) if i.get('group') else ''}"
            print(f"  {i['id']:6} {i['kind']:10} {where:40} {i['caption'] or '(no caption)'}   [{i['original']}]")
        return 0
    if a.action == "add":
        if not a.items: print("ERROR: give one or more image files"); return 1
        added = job.add_images(a.items, a.kind, a.caption, a.section, a.group)
        for i in added: print(f"added {i['id']} ({i['kind']}): {i['caption'] or '(no caption)'}")
        if a.kind == "screenshot" and any(not i["caption"] for i in added):
            print("  tip: screenshots need a caption, e.g.  images <job> caption img3 \"Login page\"")
    elif a.action == "remove":
        for iid in a.items: print(("removed " if job.remove_image(iid) else "no such image ") + iid)
    elif a.action in ("caption", "move"):
        if len(a.items) != 2: print(f'ERROR: usage: images <job> {a.action} <id> "<text>"'); return 1
        i = job.update_image(a.items[0], caption=a.items[1]) if a.action == "caption" else job.update_image(a.items[0], section=a.items[1])
        print(f"{i['id']}: {i['caption']}")
    if not a.no_export:
        _export(job, _formats(a.formats))
    return 0

def read_csv(path: str) -> tuple[list[str], list[list[str]]]:
    import csv
    p = Path(path)
    if not p.is_file(): raise AgentError(f"file not found: {path}")
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):           # Excel on Windows may save either; latin-1 never fails
        try: text = raw.decode(enc); break
        except UnicodeDecodeError: continue
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(text.splitlines(), dialect) if any(c.strip() for c in r)]
    if len(rows) < 2: raise AgentError(f"{p.name}: need a header row and at least one data row")
    return rows[0], rows[1:]

def _tables_cmd(a, job: Job, llm=None) -> int:
    if a.action == "list":
        tabs = job.tables()
        if not tabs: print("no custom tables yet"); return 0
        for t in tabs:
            print(f"  {t['id']:42} {t['source']:18} in '{t['section']}'  {t['caption']}  "
                  f"[{', '.join(t['columns'])}]  rows: {t['rows']}")
        return 0
    if a.action == "remove":
        for tid in a.ids: print(("removed " if job.remove_table(tid) else "no such table ") + tid)
    elif a.action == "add":
        if not a.section: print("ERROR: --section is required"); return 1
        if a.csv:
            header, rows = read_csv(a.csv)
        elif a.columns and a.row:
            header, rows = [c.strip() for c in a.columns.split(",")], [r.split("|") for r in a.row]
        else:
            print('ERROR: give --csv file.csv, or --columns "A,B" with one or more --row "a|b"'); return 1
        t = job.add_table_data(a.section, a.caption, header, rows)
        print(f"added {t['id']} under '{t['section']}': {t['caption']} ({len(t['rows'])} rows)")
    elif a.action == "generate":
        if not (a.section and a.columns and a.caption):
            print('ERROR: generate needs --section, --caption and --columns "A,B,C"'); return 1
        t = job.add_generated_table(a.section, a.caption, a.columns.split(","), a.rows, a.note)
        model = _llm(a, llm)
        job.run(model, printer, only={t.id})
        if not job.is_done(t): print("the model could not write the table; try again or use --csv"); return 1
        print(f"added {t.id} under '{t.heading}' (written by the model: check every cell)")
    if not a.no_export:
        _export(job, _formats(a.formats))
    return 0

def run_agent(a, llm=None, ask=default_ask) -> int:
    """Returns a process exit code. `llm` / `ask` are injectable so everything is testable offline."""
    try:
        return _run(a, llm, ask)
    except (AgentError, LLMError) as e:
        print(f"ERROR: {e}"); return 1

def _run(a, llm, ask) -> int:
    c = a.cmd
    if c == "serve":
        from .server import serve
        serve(a.jobs, a.host, a.port, a.model, a.token); return 0
    if c == "doctor":
        from .build import find_soffice
        from .diagrams import find_mmdc, find_dot
        rows = [("LibreOffice (PDF + TOC page numbers)", find_soffice(), "install from libreoffice.org"),
                ("Mermaid mmdc (flowcharts)", find_mmdc(), "npm install -g @mermaid-js/mermaid-cli"),
                ("Graphviz dot (optional)", find_dot(), "winget install Graphviz.Graphviz")]
        for name, path, hint in rows: print(f"{'OK  ' if path else 'MISS'} {name:40} {path or hint}")
        m = llm or OllamaLLM()
        try: m.check(); print(f"OK   Ollama model {m.model}")
        except LLMError as e: print(f"MISS Ollama: {e}")
        return 0
    if c == "template":
        return _template_cmd(a)
    if c == "new":
        from .templates import use_template, get_template, TemplateError
        choice = getattr(a, "template", None)
        try:
            preset = use_template(choice)
        except TemplateError as e:
            print(f"ERROR: {e}"); return 1
        if choice and str(choice).lower().endswith(".docx"):
            print(f"Template saved as '{preset}' (reuse it next time with --template {preset})")
        info = get_template(preset)
        print(f"Using template '{preset}': {len(info.get('chapters', []))} chapters\n")
        base = load_spec(a.meta_from).meta if a.meta_from else None
        meta = ask_meta(ask, base)
        if a.brief_file:
            brief, facts = Path(a.brief_file).read_text(encoding="utf8"), {}
        else:
            brief, facts = ask_brief(ask)
        job = Job.create(a.job, meta, brief, facts, preset=preset, detail=a.detail, formats=_formats(a.formats))
        print(f"\nCreated {job.path}. Next: python -m report_agent.cli write {job.path}")
        print(f"Add pictures any time:  python -m report_agent.cli images {job.path} add shot1.png shot2.png "
              f"[--kind gallery --group \"PROJECT EXPO\"]")
        return 0
    job = Job(a.job)
    if c == "images":
        return _images_cmd(a, job)
    if c == "tables":
        return _tables_cmd(a, job, llm)
    if c == "status":
        s = job.status()
        print(f"{s['done']}/{s['total']} sections done, {len(s['failed'])} failed, {len(s['pending'])} pending "
              f"({s['seconds'] / 60:.1f} min of model time)")
        for t in s["failed"]: print(f"  FAILED  {t.id}: {job.last_error(t)}")
        for t in s["pending"][:10]: print(f"  pending {t.id}")
        return 0
    if c == "review":
        iss = review(job); (job.path / "review.md").write_text(render_review(iss), encoding="utf8")
        _show_review(iss, 40); return 0
    if c == "refs":
        refs = list(job.data.get("references", []))
        new = list(a.add)
        if a.file: new += [l.strip() for l in Path(a.file).read_text(encoding="utf8").splitlines() if l.strip()]
        for r in new:
            if r not in refs: refs.append(r)
        job.data["references"] = refs; job.save(); job.assemble_and_save()
        print(f"{len(refs)} reference(s) saved."); return 0
    if c == "style":
        from .edit import set_style
        r = set_style(job, a.target, a.font or "", a.size or 0, a.spacing or 0, a.align or "", a.bold)
        print(r.message); return 0 if r.ok else 1
    if c == "export":
        _export(job, _formats(a.formats), not a.no_diagrams); return 0
    if c == "undo":
        t, cands = job.find_task(a.target)
        if not t: print("Which section? " + ", ".join(x.heading for x in cands)); return 1
        print("restored previous version" if job.undo(t) else "no previous version"); return 0
    if c == "write":
        model = _llm(a, llm)
        job.ensure_plan(model, a.outline_llm)
        out = job.run(model, printer)
        if out["interrupted"]: return 130
        issues = review(job)
        if not a.no_refine and any(i.task_id for i in issues if i.level != "info"):
            print("\nAuto-fixing flagged sections once...")
            if refine(job, model, issues, printer): issues = review(job)
        (job.path / "review.md").write_text(render_review(issues), encoding="utf8")
        print(f"\nReview ({sum(i.level == 'error' for i in issues)} errors, {sum(i.level == 'warn' for i in issues)} warnings):")
        _show_review(issues)
        if not a.no_export:
            print(); _export(job, _formats(a.formats), not a.no_diagrams)
        print(f"\nEdit anything with:  python -m report_agent.cli edit {job.path} \"expand the objectives\"")
        return 0 if not out["failed"] else 2
    if c in ("redo", "edit"):
        model = _llm(a, llm)
        job.ensure_plan()
        if c == "redo":
            t, cands = job.find_task(a.target)
            if not t: print("Which section? " + ", ".join(x.heading for x in cands)); return 1
            job.redo(t, model, note=a.note, words=a.words, on_event=printer)
            print("done" if job.is_done(t) else "failed; previous text kept"); return 0
        from .edit import apply_edit
        r = apply_edit(job, model, a.instruction, printer)
        print(r.message); return 0 if r.ok else 1
    return 1
