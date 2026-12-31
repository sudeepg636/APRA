# Quick start (Windows PowerShell)

```powershell
ollama pull qwen3.5:4b
python -m report_agent.cli doctor                     # shows what is installed / missing
python scripts/check_llm.py                           # proves the model works with the agent

# 1. interview (reuses college/guide/HoD from your earlier spec, so you only describe the project)
python -m report_agent.cli new jobs\mini --meta-from examples\vtu_full.spec.json

# 2. write everything (about 25 small model calls; safe to stop with Ctrl+C and run again)
python -m report_agent.cli write jobs\mini

# 3. add YOUR real references (the model never invents them)
python -m report_agent.cli refs jobs\mini --add "A. Author, \"Title,\" Journal, vol. 1, 2020."

# 4. polish in plain English
python -m report_agent.cli edit jobs\mini "expand the objectives"
python -m report_agent.cli edit jobs\mini "set body text to 12pt Times New Roman"
python -m report_agent.cli redo jobs\mini "motivation" --note "mention IoT security"
python -m report_agent.cli undo jobs\mini "motivation"        # if you liked the old one better

# 5. check and export
python -m report_agent.cli review jobs\mini           # read jobs\mini\review.md
python -m report_agent.cli export jobs\mini -f docx,pdf,md,html
```

Results are in `jobs\mini\out\`. Fill the **Status** column of the Test Cases table with your real results.

Different model? `python scripts/compare_models.py qwen3.5:4b qwen3.5:9b` then
`$env:REPORT_MODEL = "qwen3.5:9b"`.
