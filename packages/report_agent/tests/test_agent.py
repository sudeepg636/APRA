"""Stage 6 tests. No model, no network: a scriptable fake LLM drives everything."""
import argparse, json, re
from pathlib import Path
import pytest
from report_agent import load_spec
from report_agent.agent import Job, AgentError, write_json_atomic, Task
from report_agent.llm import LLMError
from report_agent.review import review, refine
from report_agent.edit import apply_edit, set_style
from report_agent.agent_cli import add_commands, run_agent, ask_meta, ask_brief
from report_agent import drafting as D

ROOT = Path(__file__).resolve().parent.parent
BRIEF = "A tool that captures network packets and flags abnormal traffic using simple statistics on an IoT network."

class Fake:
    """Scriptable stand-in for the local model. Records every prompt."""
    model = "fake:1b"
    def __init__(self, fail_on=(), interrupt_after=None, down=False, action=None, words_scale=1.0):
        self.calls, self.prompts = [], []
        self.fail_on, self.interrupt_after, self.down, self.action = set(fail_on), interrupt_after, down, action
        self.words_scale = words_scale
    def chat_json(self, system, user, schema, validate=None, retries=2):
        if self.down: raise LLMError("Cannot reach Ollama at http://localhost:11434. Is `ollama serve` running?")
        self.prompts.append(user)
        if self.interrupt_after is not None and len(self.calls) >= self.interrupt_after: raise KeyboardInterrupt
        req = schema.get("required", [])
        head = (re.search(r"Section heading: (.*)", user) or re.search(r"Section: (.*)", user) or [None, ""])[1].strip()
        self.calls.append(head or req[0])
        if any(f in head for f in self.fail_on): raise ValueError("model produced garbage")
        if "action" in req: d = self.action or {"action": "unknown"}
        elif "abstract" in req: d = {"abstract": " ".join(f"abstract{i}" for i in range(120))}
        elif "steps" in req: d = {"steps": ["Start", "Capture packets", "Anomaly? yes->Raise alert, no->Capture packets", "Raise alert", "End"]}
        elif "rows" in req: d = {"rows": [[f"Scenario {i}", f"Expected {i}"] for i in range(1, 7)]}
        else:
            n = int(int((re.search(r"about (\d+) words", user) or [0, 100])[1]) * self.words_scale)
            text = f"The {head.lower()} of the proposed system explains " + " ".join(f"point{i}" for i in range(max(n, 30))) + "."
            d = {"paragraphs": [text], "bullets": []}
        return validate(d) if validate else d

@pytest.fixture
def meta():
    return load_spec(ROOT / "examples/vtu_full.spec.json").meta

@pytest.fixture
def job(tmp_path, meta):
    j = Job.create(tmp_path / "job", meta, BRIEF, {"technologies": ["Python", "Scapy"], "features": ["live capture"]})
    j.ensure_plan()
    return j

# ---------------------------------------------------------------- plan
def test_plan_structure_and_freezing(job):
    tasks = job.tasks()
    assert tasks[0].kind == "abstract"
    assert len({t.id for t in tasks}) == len(tasks)
    assert [t.kind for t in tasks if "FLOWCHART" in t.heading] == ["section", "flowchart"]
    assert [t.kind for t in tasks if "TEST CASES" in t.heading] == ["section", "table"]
    again = Job(job.path).ensure_plan()
    assert [t.id for t in again] == [t.id for t in tasks]          # resuming never reshuffles the plan

def test_create_refuses_to_overwrite(job, meta):
    with pytest.raises(AgentError): Job.create(job.path, meta, BRIEF)

def test_missing_job_is_friendly(tmp_path):
    with pytest.raises(AgentError, match="new"): Job(tmp_path / "nope")

# ---------------------------------------------------------------- run / spec / export
def test_full_run_valid_spec_and_exports(job):
    out = job.run(Fake())
    assert out["done"] == len(job.tasks()) and not out["failed"]
    spec = load_spec(job.path / "spec.json")
    assert len([s for s in spec.sections if s.kind == "chapter"]) == 7 and spec.auto_front_matter
    kinds = {type(b).__name__ for s in spec.sections for b in s.blocks}
    assert {"Diagram", "TableBlock", "Heading", "Paragraph"} <= kinds
    made, _ = job.export(["md", "html", "docx"], diagrams=False)
    assert all(p.exists() for p in made.values())
    assert "TC01" in made["md"].read_text(encoding="utf8") and "—" in made["md"].read_text(encoding="utf8")

def test_prompts_carry_facts_and_avoid_list(job):
    f = Fake(); job.run(f)
    sec = [p for p in f.prompts if "Section heading: MOTIVATION" in p][0]
    assert "Technologies: Python, Scapy" in sec and "ONLY the facts" in sec
    assert "NEED FOR THE PROJECT" in sec and "do not repeat" in sec       # earlier headings in the chapter

# ---------------------------------------------------------------- resilience
def test_interrupt_then_resume_repeats_nothing(job):
    total = len(job.tasks())
    f1 = Fake(interrupt_after=5)
    out = job.run(f1)
    assert out["interrupted"] and out["done"] == 5
    assert (job.path / "spec.json").exists()
    assert "NOT GENERATED" in json.dumps(json.loads((job.path / "spec.json").read_text(encoding="utf8")))
    load_spec(job.path / "spec.json")                                # partial spec is still valid + renderable
    f2 = Fake(); out2 = Job(job.path).run(f2)
    assert out2["done"] == total - 5 and len(f2.calls) == total - 5   # only the remainder is generated
    assert job.status()["done"] == total

def test_one_failure_does_not_stop_the_run(job):
    out = job.run(Fake(fail_on=["OBJECTIVES"]))
    assert [t.heading for t in out["failed"]] == ["OBJECTIVES"]
    assert job.status()["done"] == len(job.tasks()) - 1
    assert "[NOT GENERATED: OBJECTIVES]" in (job.path / "spec.json").read_text(encoding="utf8")
    assert any(i.level == "error" and "not generated" in i.msg for i in review(job))
    job.run(Fake())                                                   # next run fixes only that slot
    assert job.status()["done"] == len(job.tasks())

def test_server_down_aborts_instead_of_failing_every_slot(job):
    f = Fake(down=True)
    with pytest.raises(LLMError, match="Cannot reach"): job.run(f)
    assert job.status()["done"] == 0

def test_corrupt_draft_is_simply_redone(job):
    job.run(Fake())
    t = job.tasks()[3]
    job._dpath(t).write_text("{ half a file", encoding="utf8")
    assert not job.is_done(t)
    f = Fake(); job.run(f)
    assert len(f.calls) == 1 and job.is_done(t)

def test_atomic_write_never_leaves_partial_file(tmp_path, monkeypatch):
    p = tmp_path / "x.json"; write_json_atomic(p, {"a": 1})
    class Boom:
        def __iter__(self): raise RuntimeError("disk full")
    with pytest.raises(Exception): write_json_atomic(p, {"a": Boom()})
    assert json.loads(p.read_text()) == {"a": 1}
    assert not list(tmp_path.glob("*.tmp"))

def test_failed_redo_keeps_old_text_and_undo_works(job):
    job.run(Fake())
    t, _ = job.find_task("objectives")
    old = job.load_draft(t)["result"]["paragraphs"][0]
    job.redo(t, Fake(fail_on=["OBJECTIVES"]), note="x")
    assert job.load_draft(t)["result"]["paragraphs"][0] == old       # failure rolled back
    job.redo(t, Fake(words_scale=2.0), note="longer")
    assert job.load_draft(t)["result"]["paragraphs"][0] != old
    assert job.undo(t) and job.load_draft(t)["result"]["paragraphs"][0] == old
    assert job.tasks()[[x.id for x in job.tasks()].index(t.id)].note == "longer"   # note is remembered

def test_find_task_fuzzy_and_ambiguous(job):
    assert job.find_task("objectives")[0].heading == "OBJECTIVES"
    assert job.find_task("test case")[0].heading == "TEST CASES"
    t, cands = job.find_task("system")
    assert t is None and len(cands) >= 2                              # asks instead of guessing

# ---------------------------------------------------------------- review / refine
def _overwrite(job, tid, paras):
    t = next(x for x in job.tasks() if x.id == tid)
    job.save_draft(t, {"paragraphs": paras, "bullets": []}, 1.0, "fake")

def test_review_catches_small_model_problems(job):
    job.run(Fake())
    def filler(tag): return " ".join(f"{tag}{i}" for i in range(150))            # unique per section: no accidental duplicates
    _overwrite(job, "c1-objectives", ["Sure! Here is the section. " + filler("a")])
    _overwrite(job, "c1-motivation", ["The system reached 99.2% accuracy on the test traffic. " + filler("b")])
    _overwrite(job, "c1-need-for-the-project", ["这是中文。 " + filler("c")])
    _overwrite(job, "c2-system-analysis", ["**Bold** text leaked. " + filler("d")])
    _overwrite(job, "c2-system-requirements", ["Short."])
    dup = "The proposed system continuously monitors every packet that crosses the monitored network interface."
    _overwrite(job, "c4-technologies-used", [dup + " " + filler("e")])
    _overwrite(job, "c4-implementation-details", [dup + " " + filler("f")])
    iss = review(job)
    def has(where, level, text): return any(i.where == where and i.level == level and text in i.msg for i in iss)
    assert has("c1-objectives", "error", "chatty")
    assert has("c1-motivation", "warn", "99.2%")
    assert has("c1-need-for-the-project", "error", "non-English")
    assert has("c2-system-analysis", "error", "markdown")
    assert has("c2-system-requirements", "warn", "short")
    assert has("c4-implementation-details", "warn", "also appears")
    assert any("Status column" in i.msg for i in iss) and any("no references" in i.msg for i in iss)
    assert iss[0].level == "error"                                                # errors sort first

def test_numbers_present_in_brief_are_not_flagged(tmp_path, meta):
    j = Job.create(tmp_path / "j", meta, BRIEF, {"results": ["96% detection rate"]}); j.ensure_plan(); j.run(Fake())
    _overwrite(j, "c5-results", ["We measured a 96% detection rate. " + " ".join(f"w{i}" for i in range(150))])
    assert not any(i.where == "c5-results" and "numbers not in" in i.msg for i in review(j))

def test_refine_only_touches_flagged_slots(job):
    job.run(Fake())
    _overwrite(job, "c1-objectives", ["Short."])
    f = Fake(); n = refine(job, f, review(job))
    assert n == 1 and len(f.calls) == 1 and "OBJECTIVES" in f.calls[0]
    assert "too short" in f.prompts[0]
    assert not any(i.where == "c1-objectives" and i.level != "info" for i in review(job))

# ---------------------------------------------------------------- drafting guards
def test_english_only_guard_forces_retry():
    with pytest.raises(ValueError, match="English"): D._validate_section({"paragraphs": ["这是一个很长的中文段落。 " + "word " * 40]})
    with pytest.raises(ValueError, match="English"): D._validate_abstract({"abstract": "Привет " * 50})
    assert D.table_key("TEST CASES") and D.table_key("INTRODUCTION") is None

# ---------------------------------------------------------------- edits
def test_edit_set_style_changes_the_document(job):
    job.run(Fake())
    r = apply_edit(job, Fake(action={"action": "set_style", "style_key": "body", "font": "Arial", "size_pt": 11}), "body text 11pt arial")
    assert r.ok and job.data["style_overrides"]["body"] == {"font": "Arial", "size_pt": 11.0}
    made, _ = job.export(["docx"], diagrams=False)
    from docx import Document
    st = Document(made["docx"]).styles["Body Text"]
    assert st.font.name == "Arial" and st.font.size.pt == 11

def test_style_validation(job):
    assert not set_style(job, "body", size_pt=99).ok and not set_style(job, "nope", size_pt=12).ok
    assert not set_style(job, "body").ok
    assert set_style(job, "body", line_spacing=1.15, align="left").ok

def test_edit_expand_uses_fuzzy_target_and_remembers_it(job):
    job.run(Fake())
    f = Fake(action={"action": "expand_section", "target": "objective"})
    r = apply_edit(job, f, "expand the objectives")
    assert r.ok and f.calls[-1] == "OBJECTIVES"
    t, _ = job.find_task("objectives")
    assert t.words == 165 and "more detail" in t.note

def test_edit_asks_when_target_is_ambiguous_or_unknown(job):
    job.run(Fake())
    r = apply_edit(job, Fake(action={"action": "rewrite_section", "target": "system"}), "rewrite system")
    assert not r.ok and "Which section" in r.message and "SYSTEM" in r.message
    assert not apply_edit(job, Fake(action={"action": "unknown"}), "make me coffee").ok

def test_edit_survives_model_garbage(job):
    class Bad(Fake):
        def chat_json(self, *a, **k): raise ValueError("not json")
    r = apply_edit(job, Bad(), "asdf")
    assert not r.ok and "could not understand" in r.message

def test_edit_add_flowchart_and_duplicates(job):
    job.run(Fake())
    r = apply_edit(job, Fake(action={"action": "add_flowchart", "target": "system architecture"}), "x")
    assert r.ok and any(t.kind == "flowchart" and t.heading == "SYSTEM ARCHITECTURE" for t in job.tasks())
    assert not apply_edit(job, Fake(action={"action": "add_flowchart", "target": "flowchart"}), "x").ok   # already has one
    load_spec(job.path / "spec.json")

# ---------------------------------------------------------------- wizard + CLI
def scripted(answers):
    it = iter(answers)
    def ask(prompt, default=""):
        try: v = next(it)
        except StopIteration: v = ""
        return v or default
    return ask

def test_wizard_reuses_existing_meta(meta):
    ask = scripted(["My New Project"])                       # everything else keeps the defaults from the old spec
    m = ask_meta(ask, meta)
    assert m.title == "My New Project" and m.institution == meta.institution and len(m.students) == len(meta.students)

def test_wizard_from_scratch_and_brief_validation():
    ask = scripted(["Smart Gate", "Asha", "1AB23CS001", "Ravi", "1AB23CS002", "", "Dr. Rao", "", "Dr. Iyer"])
    m = ask_meta(ask)
    assert m.title == "Smart Gate" and [s.name for s in m.students] == ["Asha", "Ravi"] and m.guide.name == "Dr. Rao"
    brief, facts = ask_brief(scripted(["too short", BRIEF, "Python, Flask", "live alerts", "", ""]))
    assert brief == BRIEF and facts["technologies"] == ["Python", "Flask"] and "hardware" not in facts

def _parse(*argv):
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True); add_commands(sub)
    return ap.parse_args(list(argv))

def test_cli_end_to_end(tmp_path, capsys):
    jd = str(tmp_path / "j")
    ask = scripted(["", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""] + [BRIEF, "Python", "alerts"])
    rc = run_agent(_parse("new", jd, "--meta-from", str(ROOT / "examples/vtu_full.spec.json")), ask=ask)
    assert rc == 0 and (Path(jd) / "job.json").exists()
    rc = run_agent(_parse("write", jd, "--no-diagrams", "-f", "md"), llm=Fake())
    out = capsys.readouterr().out
    assert rc == 0 and "[1/" in out and "Review (" in out and any(Path(jd, "out").glob("*.md"))
    assert (Path(jd) / "review.md").exists()
    assert run_agent(_parse("status", jd)) == 0 and "done" in capsys.readouterr().out
    assert run_agent(_parse("style", jd, "--target", "body", "--size", "11", "--font", "Arial")) == 0
    ref = "S. Axelsson, Intrusion detection systems: a survey and taxonomy, Chalmers Univ., 2000."
    assert run_agent(_parse("refs", jd, "--add", ref)) == 0
    assert load_spec(Path(jd) / "spec.json").references == [ref]
    assert run_agent(_parse("write", jd, "--no-diagrams", "-f", "md"), llm=Fake(down=True)) == 0   # nothing left to do, so no model needed

def test_cli_reports_server_down_cleanly(tmp_path, capsys, meta):
    Job.create(tmp_path / "j", meta, BRIEF)
    assert run_agent(_parse("write", str(tmp_path / "j")), llm=Fake(down=True)) == 1
    assert "Cannot reach Ollama" in capsys.readouterr().out
