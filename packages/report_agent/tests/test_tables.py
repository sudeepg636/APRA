"""Custom tables: your own data (CSV / typed) and model-written tables with your columns. Offline."""
import argparse
from pathlib import Path
import pytest
from docx import Document
from report_agent import load_spec
from report_agent.agent import Job, AgentError
from report_agent.agent_cli import add_commands, run_agent
from report_agent.edit import apply_edit
from report_agent.review import review
from test_agent import Fake, BRIEF

ROOT = Path(__file__).resolve().parent.parent

class TableFake(Fake):
    """Fake that answers custom-table prompts with the right number of columns."""
    def chat_json(self, system, user, schema, validate=None, retries=2):
        items = schema.get("properties", {}).get("rows", {}).get("items", {})
        if "rows" in schema.get("required", []) and "The table is:" in user:
            n = items["minItems"]
            self.calls.append("custom-table")
            d = {"rows": [[f"r{i}c{j}" for j in range(n)] for i in range(1, 5)]}
            return validate(d) if validate else d
        return super().chat_json(system, user, schema, validate, retries)

@pytest.fixture
def job(tmp_path):
    meta = load_spec(ROOT / "examples/vtu_full.spec.json").meta
    j = Job.create(tmp_path / "j", meta, BRIEF); j.ensure_plan(); j.run(Fake())
    return j

def cli(*args):
    ap = argparse.ArgumentParser(); add_commands(ap.add_subparsers(dest="cmd"))
    return ap.parse_args(list(args))

def section(job, title):
    return next(s for s in load_spec(job.path / "spec.json").sections if s.title == title)

def test_your_own_table_is_copied_exactly(job):
    t = job.add_table_data("system requirements", "Hardware requirements", ["Component", "Specification"],
                           [["CPU", "Intel i5, 8th gen"], ["RAM", "8 GB"], ["", ""], ["Disk"]])
    assert t["rows"] == [["CPU", "Intel i5, 8th gen"], ["RAM", "8 GB"], ["Disk", ""]]     # blank dropped, short padded
    ch = section(job, "ANALYSIS AND SYSTEM REQUIREMENT")
    tb = next(b for b in ch.blocks if b.type == "table")
    heads = [b.text for b in ch.blocks if b.type == "heading"]
    idx = [b.type for b in ch.blocks].index("table")
    assert tb.caption == "Hardware requirements" and tb.rows[0] == ["CPU", "Intel i5, 8th gen"]
    assert heads.index("SYSTEM REQUIREMENTS") == len(heads) - 1 and idx > 0      # under its heading, after the text
    made, _ = job.export(["docx"], diagrams=False)
    d = Document(made["docx"])
    assert any("Table 2.1: Hardware requirements" in p.text for p in d.paragraphs)
    assert any(c.text == "Intel i5, 8th gen" for tbl in d.tables for row in tbl.rows for c in row.cells)

def test_bad_tables_are_refused_with_a_reason(job):
    with pytest.raises(AgentError, match="Which section"): job.add_table_data("zzz qqq", "x", ["a", "b"], [["1", "2"]])
    with pytest.raises(AgentError, match="2 named columns"): job.add_table_data("objectives", "x", ["a"], [["1"]])
    with pytest.raises(AgentError, match="row 1 has 3"): job.add_table_data("objectives", "x", ["a", "b"], [["1", "2", "3"]])
    with pytest.raises(AgentError, match="caption"): job.add_table_data("objectives", " ", ["a", "b"], [["1", "2"]])
    with pytest.raises(AgentError, match="no rows"): job.add_table_data("objectives", "x", ["a", "b"], [["", ""]])

def test_model_table_with_your_columns_via_edit(job):
    llm = TableFake(action={"action": "add_table", "target": "technologies used", "caption": "Tools used",
                            "columns": ["Tool", "Version", "Purpose"], "rows": 4})
    r = apply_edit(job, llm, "add a table of tools with columns Tool, Version, Purpose to technologies used")
    assert r.ok and "check every cell" in r.message
    tb = next(b for b in section(job, "IMPLEMENTATION").blocks if b.type == "table")
    assert tb.header == ["Tool", "Version", "Purpose"] and len(tb.rows[0]) == 3 and tb.caption == "Tools used"
    assert any("Tools used" in i.msg and "model" in i.msg for i in review(job))
    ask = apply_edit(job, TableFake(action={"action": "add_table", "target": "objectives"}), "add a table to objectives")
    assert not ask.ok and "Which columns" in ask.message

def test_cli_csv_generate_list_remove(job, tmp_path, capsys):
    csv = tmp_path / "hw.csv"
    csv.write_text("Component;Specification\nCPU;i5\nRAM;8 GB\n", encoding="utf-8-sig")   # Excel-style ; and BOM
    assert run_agent(cli("tables", str(job.path), "add", "--section", "system requirements", "--caption", "Hardware",
                         "--csv", str(csv), "--no-export")) == 0
    assert run_agent(cli("tables", str(job.path), "add", "--section", "objectives", "--caption", "Goals",
                         "--columns", "Goal,Measure", "--row", "Fast|< 1 s", "--row", "Accurate|manual check",
                         "--no-export")) == 0
    assert run_agent(cli("tables", str(job.path), "generate", "--section", "module description", "--caption", "Modules",
                         "--columns", "Module,Input,Output", "--no-export"), llm=TableFake()) == 0
    capsys.readouterr()
    assert run_agent(cli("tables", str(job.path), "list")) == 0
    out = capsys.readouterr().out
    assert "Hardware" in out and "Goals" in out and "Modules" in out and "your data" in out
    gen = next(t for t in Job(job.path).tables() if t["caption"] == "Modules")   # CLI wrote job.json: reload
    assert run_agent(cli("tables", str(job.path), "remove", "tab1", gen["id"], "--no-export")) == 0
    assert [t["caption"] for t in Job(job.path).tables() if t["source"] != "model (test cases)"] == ["Goals"]
    assert not any(t.id == gen["id"] for t in Job(job.path).tasks())
    assert run_agent(cli("tables", str(job.path), "generate", "--section", "objectives", "--no-export")) == 1
