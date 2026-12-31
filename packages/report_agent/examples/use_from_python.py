"""How APRA (or any Python app) calls the report agent.   python examples/use_from_python.py"""
from report_agent.api import generate_report, edit_report, set_references

def show(e):                                   # progress callback: one dict per event
    if e["event"] == "start":
        print(f"[{e['n']}/{e['total']}] {e['label']}")
    elif e["event"] == "fail":
        print("   FAILED:", e["error"][:100])

meta = {   # the cover / certificate details (same fields as examples/vtu_full.spec.json -> "meta")
    "title": "APRA - Agentic Personal Research Assistant",
    "document_type": "Mini Project Report", "course_code": "BIC586", "branch": "CSE - (IoT & CSBT)",
    "semester": "5th", "academic_year": "2025-2026",
    "institution": "East Point College of Engineering and Technology", "place": "Bengaluru",
    "students": [{"name": "Your Name", "usn": "1XX23XX000"}],
    "guide": {"name": "Guide Name", "designation": "Assistant Professor", "department": "Dept. of CSE - (IoT & CSBT)"},
    "hod": {"name": "HoD Name", "designation": "Professor & HoD", "department": "Dept. of CSE - (IoT & CSBT)"},
}

result = generate_report(
    "jobs/apra",                                # re-running with the same folder RESUMES
    meta=meta,
    brief="APRA is a Python assistant that ... (3-6 sentences about what it really does)",
    facts={"technologies": ["Python", "Ollama"], "features": ["feature one", "feature two"]},
    formats=["docx", "pdf"],
    on_progress=show,
)
print("files:", result.files)
print("complete:", result.complete, "| problems to read:", [i["msg"] for i in result.errors])

set_references("jobs/apra", ['A. Author, "Real paper title," Journal, vol. 1, pp. 1-10, 2024.'])
print(edit_report("jobs/apra", "set body text to 12pt Times New Roman")["message"])
