# Report Agent

Writes VTU-format project reports **offline** on your own PC (Ollama + `qwen3.5:4b`) and exports **DOCX, PDF, Markdown and HTML**
with real Word structure: cover, certificate, declaration, acknowledgement, abstract, INDEX, list of figures/tables, chapters,
captions, flowcharts, tables, references, page borders, roman/arabic page numbers, header and footer.

## Install (once)
```powershell
ollama pull qwen3.5:4b
pip install -e .                      # -e is required: presets/ and logos live next to the code
python -m report_agent.cli doctor     # shows what is installed / missing
python -m pytest tests -q             # expect all passed
```
You need: Python 3.10+, Ollama, LibreOffice (PDF + TOC page numbers), Node + `npm i -g @mermaid-js/mermaid-cli` (flowcharts).

## Write a report
```powershell
python -m report_agent.cli new   jobs\mini --meta-from examples\vtu_full.spec.json
python -m report_agent.cli write jobs\mini          # Ctrl+C is safe; run it again to continue
python -m report_agent.cli refs  jobs\mini --add "A. Author, \"Title,\" Journal, 2024."
python -m report_agent.cli edit  jobs\mini "expand the objectives"
python -m report_agent.cli review jobs\mini         # then read jobs\mini\review.md
python -m report_agent.cli export jobs\mini -f docx,pdf,md,html
```
Output: `jobs\mini\out\`. Fill the Status column of the Test Cases table with your **real** results.

## Use your own format (template from a .docx)
Upload a template or a finished sample report in your college's format once. The agent measures it: page size, margins,
border, fonts, body/heading/caption styles, header and footer, page numbering, front-matter order and title colours, the INDEX
table, chapter names with their numbered sections (and sub-topics), back matter, and the cover logos. It saves the result as
a named template. New reports then use that template's look **and** its chapter outline.
```powershell
python -m report_agent.cli template save "C:\Downloads\OUR_FORMAT.docx"      # prints what was detected / what fell back
python -m report_agent.cli template list
python -m report_agent.cli new jobs\proj --template our_format                  # pick a template by name...
python -m report_agent.cli new jobs\proj --template "C:\Downloads\OUR_FORMAT.docx"   # ...or give the file: saved automatically
```
Saved in `templates\saved\<name>\` (`preset.json`, `source.docx`, `logos\`, `ANALYSIS.md`). Set `$env:REPORT_TEMPLATES` to keep them elsewhere.
Uploading the same file again reuses the saved template. Anything the analyser can't find keeps the built-in VTU value, and
`ANALYSIS.md` lists those fallbacks.

## Custom tables
```powershell
# YOUR data, copied exactly (first CSV row = column names; Excel: File > Save As > CSV UTF-8)
python -m report_agent.cli tables jobs\proj add --section "system requirements" --caption "Hardware requirements" --csv hw.csv
python -m report_agent.cli tables jobs\proj add --section "objectives" --caption "Targets" --columns "Goal,Measure" --row "Fast|< 1 s" --row "Accurate|manual check"
# the MODEL fills a table with the columns you choose (review flags it: check every cell)
python -m report_agent.cli tables jobs\proj generate --section "technologies used" --caption "Tools used" --columns "Tool,Version,Purpose" --rows 6
python -m report_agent.cli edit jobs\proj "add a table of modules with columns Module, Input, Output to module description"
python -m report_agent.cli tables jobs\proj list
python -m report_agent.cli tables jobs\proj remove tab1
```
Tables get numbered captions ("Table 2.1: ...") and appear in the List of Tables. Don't edit `spec.json` by hand: it is rebuilt on every export.

## Screenshots and project gallery
```powershell
# screenshots -> numbered, captioned figures (default: the results/testing section), with a lead-in line referencing them
python -m report_agent.cli images jobs\proj add login.png dashboard.png --caption "Login page" --caption "Live dashboard"
python -m report_agent.cli images jobs\proj add arch.png --section "system architecture"
# gallery photos -> 2-column photo grid in PROJECT GALLERY (after References), optional group titles
python -m report_agent.cli images jobs\proj add r1.jpg r2.jpg --kind gallery --group "REVIEW 1"
python -m report_agent.cli images jobs\proj list
python -m report_agent.cli images jobs\proj caption img3 "Team at the expo"
python -m report_agent.cli images jobs\proj move img1 "results"
python -m report_agent.cli images jobs\proj remove img2
```
No model call is needed: the report is re-exported straight away. Phone photos are turned upright, WEBP/GIF files are converted,
and very large images are scaled down. Captions come from the file name when you don't give one (`login_page.png` → "Login page").
Camera names like `IMG_2031.jpg` get no caption, so add one yourself.

## Use it from your app
**Python** (see `examples/use_from_python.py`):
```python
from report_agent.api import generate_report
r = generate_report("jobs/apra", meta={...}, brief="...", facts={"technologies": ["Python"]},
                    template="our_format",                      # or a path to a .docx (auto-saved)
                    images=[{"path": "login.png", "caption": "Login page"},
                            {"path": "expo.jpg", "kind": "gallery", "group": "PROJECT EXPO"}],
                    on_progress=lambda e: print(e))
r.files, r.complete, r.errors          # same folder again = resume
# later: add_images("jobs/apra", ["new.png"]), remove_image(...), list_images(...), save_template(...), list_templates()
```
**HTTP** (any language): `python -m report_agent.cli serve --port 8765`
```powershell
$b = @{ meta = @{ title = "APRA" }; brief = "APRA is a ... (15+ words)"; formats = @("docx","pdf") } | ConvertTo-Json -Depth 5
$id = (Invoke-RestMethod http://127.0.0.1:8765/reports -Method Post -Body $b -ContentType application/json).id
Invoke-RestMethod http://127.0.0.1:8765/reports/$id          # status + progress
Invoke-WebRequest http://127.0.0.1:8765/reports/$id/files/<name>.docx -OutFile report.docx
```
Endpoints: `POST /reports`, `GET /reports[/<id>]`, `POST /reports/<id>/resume`, `POST /reports/<id>/edit`,
`GET /reports/<id>/files[/<name>]`, `GET|POST /templates`, `GET|POST /reports/<id>/images`,
`DELETE /reports/<id>/images/<img id>`, `GET /health`. Files travel as base64 JSON (`{"filename", "data_base64"}`).
`POST /reports` accepts `"template": "<name>"` or `"template_docx": {...}` (saved automatically) plus `"images": [...]`.
See the top of `report_agent/server.py` for the exact shapes. Local-only by default; for anything else use `--token`.

## What the agent will NOT do (on purpose)
- Invent references, statistics or test results. References come from you (`refs`); numbers must appear in your brief/facts
  (otherwise `review` flags them); the Test Cases Status column is left as "—".
- Silently ship a broken section: failures leave a visible `[NOT GENERATED: ...]` marker and are listed in review.md.

## Troubleshooting
| Symptom | Fix |
|---|---|
| `Cannot reach Ollama` | start Ollama; `ollama list` should show your model |
| `Model ... not installed` | `ollama pull qwen3.5:4b` (or set `$env:REPORT_MODEL`) |
| Diagram placeholder + `not rendered: mmdc not found` | `npm install -g @mermaid-js/mermaid-cli`, reopen PowerShell |
| `not rendered: Browser was not found` | `npx puppeteer browsers install chrome-headless-shell` or `$env:REPORT_CHROME="C:\...\chrome.exe"` |
| Placeholder + `diagram drawing is switched OFF` | export again without `--no-diagrams` |
| PDF skipped / TOC page numbers blank | install LibreOffice or set `$env:REPORT_SOFFICE` |
| Slow | use `--detail short`, a smaller/faster model, or run on GPU; compare with `scripts/compare_models.py` |
| Model writes odd or generic text | give a more specific brief + facts, then `redo <job> "<section>" --note "..."` |
