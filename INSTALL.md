# Installing APRA (Windows)

About 30 minutes, most of it downloads (the Python packages are about 3 GB with PyTorch, the models about 4 GB).
Commands are for PowerShell. Check at the end with `python main.py doctor` and `python main.py smoke`.

## 1. Required

| What | Why | Install |
|---|---|---|
| Python 3.12 | runs APRA | `winget install Python.Python.3.12` (tick "Add to PATH") |
| Git | gets the code | `winget install Git.Git` |
| Ollama | runs the language and embedding models locally | `winget install Ollama.Ollama`, then open the Ollama app once |

Then the models (about 4 GB):

```powershell
ollama pull qwen3.5:4b      # chat, routing, writing
ollama pull all-minilm      # embeddings for paper search
```

Hardware: 16 GB RAM and a 6 GB GPU (profile B, the default). With 8 GB RAM / 4 GB GPU set `APRA_PROFILE=A`
in `.env`. Without a GPU it works, slowly.

## 2. APRA itself

```powershell
git clone https://github.com/sudeepg636/APRA.git C:\SG\APRA
cd C:\SG\APRA
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt              # exact tested versions
pip install -e packages\report_agent         # the DOCX/PDF engine (editable: it needs its presets)
```

The first answer that checks citations downloads the NLI model (`cross-encoder/nli-deberta-v3-base`,
about 700 MB) from Hugging Face once.

The first search downloads the reranker (`cross-encoder/ms-marco-MiniLM-L-6-v2`, about 90 MB) once. It
re-reads the top 50 passages against the question; without it (offline, or `APRA_RERANK=0`) search still works.

## 3. Optional tools (APRA works without them, and says what is missing)

| What | Without it | Install |
|---|---|---|
| LibreOffice | reports come out as DOCX only, no PDF | `winget install TheDocumentFoundation.LibreOffice` |
| Graphviz | no architecture / block diagrams in reports | `winget install Graphviz.Graphviz` |
| Node.js + Mermaid CLI | no flowcharts in reports | `winget install OpenJS.NodeJS`, then `npm install -g @mermaid-js/mermaid-cli` |
| Tesseract OCR | scanned PDF pages are skipped | `winget install UB-Mannheim.TesseractOCR` |

Open a new PowerShell window after installing, so the new programs are on the PATH.

## 4. Check

```powershell
python main.py doctor        # every part: OK / PROBLEM (with the fix) / note
python -m pytest -q          # offline tests, no Ollama needed
python main.py smoke         # the main features with the real models, about 4 minutes
```

## 5. First use

1. Put your PDFs in `research_library\papers`.
2. `python main.py chat` (or `python main.py ui` for the browser version), then type `ingest the new pdfs`.
3. Type `help` for what APRA can do (the same text as `docs\APRA_USER_MANUAL.md`).
4. Your details for reports (students, guide, college) go in `report_profile.json`; APRA asks for them the first
   time it writes a report.

Settings (models, paths, profile) are optional: copy `.env.example` to `.env` and edit.

## Moving to another computer

`python main.py backup D:\USB` on the old one; install as above on the new one; then
`python main.py restore D:\USB\APRA_backup_<date>.zip` there. That brings your papers, index, memory,
conversations, reports and profile.
