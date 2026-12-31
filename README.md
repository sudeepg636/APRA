# APRA: Agentic Personal Research Assistant

![Python](https://img.shields.io/badge/python-3.12-blue)
![Runs locally](https://img.shields.io/badge/LLM-local%20(Ollama)-green)
![License: MIT](https://img.shields.io/badge/license-MIT-yellow)

APRA is a local-first research assistant. It answers questions from your own research papers with **citations checked against the page**, finds and downloads new open-access papers, and writes reports and research documents (DOCX/PDF) from verified evidence. Everything runs on your own computer through [Ollama](https://ollama.com): your papers and notes never leave your machine.

## Features

- **Cited answers from your papers.** Hybrid search (embeddings + BM25), a reranker, then every cited sentence is tested against its passage by a separate NLI model. Unsupported sentences are removed before you see the answer.
- **Paper discovery.** Scholarly search and open-access download into a local library, with ingestion, page-level provenance and per-paper manifests.
- **Reports and documents.** Project reports, literature surveys, IEEE-style papers, executive summaries, reviews and proposals as DOCX/PDF, plus slide decks. Edit a finished report by chatting ("change the guide's name", "add a section on ...").
- **Five cooperating agents** built on LangGraph, with checkpoints so an interrupted run can be resumed.
- **Memory.** Remembers your facts, decisions and findings across sessions, and you can view, edit and delete them.
- **Three ways to use it.** Terminal chat, a browser UI (chat, papers, reports, memory, health, themes) and a classic menu.
- **Built-in checks.** `doctor` diagnoses setup problems, `smoke` runs the main features end to end, and backup/restore covers all your local data.

## How it works

Every request goes **Coordinator → Orchestrator → Retrieval / Citation / Report Generation**:

| Agent | Role |
|---|---|
| **Coordinator** | Works out what you want (paper question, report, web search, memory command) and makes a plan |
| **Orchestrator** | Runs the plan step by step, checks each result, retries, widens the search when support is weak, checkpoints after every step |
| **Retrieval** | Searches your indexed PDFs by meaning and keywords, and finds new papers online |
| **Citation** | Checks every cited sentence against its source page with an NLI model and sets the evidence gate |
| **Report Generation** | Writes DOCX/PDF reports from verified evidence, your brief and a template |

Measured on 33 benchmark questions ([docs/EVALUATION.md](docs/EVALUATION.md)): every citation pointed at a passage APRA actually read, 99% at the right paper and 92% at the right page, and every question the papers could not answer was declined.

**Tech stack:** Python 3.12 · LangGraph · LangChain + Ollama (`qwen3.5:4b`, `all-minilm`) · ChromaDB · PyMuPDF · sentence-transformers (DeBERTa NLI, MiniLM reranker) · Pydantic · python-docx / python-pptx · SQLite

## Quick start

**Requirements:** Python 3.12, [Ollama](https://ollama.com), 16 GB RAM and a 6 GB GPU recommended. Set `APRA_PROFILE=A` for 8 GB RAM / 4 GB GPU; it also runs without a GPU, slowly. Full setup, including optional OCR, LibreOffice and diagram tools, is in [INSTALL.md](INSTALL.md).

```powershell
git clone https://github.com/sudeepg636/APRA.git
cd APRA
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e packages\report_agent      # the DOCX/PDF report engine

ollama pull qwen3.5:4b
ollama pull all-minilm

python main.py doctor   # checks Ollama, models, index, OCR, internet, and how to fix what is missing
python main.py ui       # open http://127.0.0.1:8765
```

Settings are optional: copy `.env.example` to `.env` and edit.

## Usage

```powershell
python main.py chat     # assistant in the terminal: cited answers, reports, report edits
python main.py ui       # the same assistant in the browser
python main.py rag      # menu: ingest PDFs, hybrid search, summarize, compare
python main.py smoke    # end-to-end check with the real models (~4 min)
python main.py backup   # zip your index, memory, papers and reports into backups/
```

In chat, type `help` for the full command list, or see the [User manual](docs/APRA_USER_MANUAL.md).

### Report and slide templates

Report generation fills a Word template, and slides fill a PowerPoint template. Templates are **not included** in this repository because they were institution-specific. To use these features:

- **Reports:** give APRA your own `.docx` template. Upload it in the web UI, or save it with the report agent (`save_template(...)`, see [packages/report_agent/README.md](packages/report_agent/README.md)). Cover-page logos go in `packages/report_agent/assets/logos/`.
- **Slides:** put a template preview deck at `packages/report_agent/templates/slides/<name>/exports/<name>_template_preview.pptx`.
- **Front-matter details** (students, guide, college): copy `report_profile.example.json` to `report_profile.json`, or let APRA ask the first time it writes a report.

## Tests

```powershell
python -m pytest        # offline test suite, no Ollama needed
```

Tests that need the non-shipped templates or logos are skipped automatically.

## Project layout

```text
APRA/
├── main.py                  entry point (chat | ui | rag | smoke | doctor | backup | restore)
├── apra/
│   ├── config.py            all paths, hardware profiles, model registry, Fast/Deep settings
│   ├── agents/              the five agents (one file each)
│   ├── graph/               LangGraph state, workflow, checkpoints
│   ├── schemas/             Pydantic contracts (request, evidence, claims, report, tasks)
│   ├── tools/               documents, retrieval, evidence, memory, web, discovery, acquisition
│   ├── verification/        attribution check, NLI verifier
│   ├── reports/             summaries, comparisons, citations, research reports, slides
│   ├── chat/                assistant, intents, report editing, manual
│   ├── web/                 browser UI (server + static files)
│   └── cli/                 terminal menus, backup/restore
├── packages/report_agent/   DOCX/PDF report engine (own tests, presets)
├── tests/                   pytest suite
├── scripts/                 evaluation, contract checks, manual checks
├── eval/                    benchmark questions
└── docs/                    user manual, project guide, specification, evaluation
```

Your local data (`data/`, `research_library/`, `outputs/`, `report_profile.json`) is created at runtime and is never committed.

## Documentation

- [User manual](docs/APRA_USER_MANUAL.md): everything APRA can do, command by command
- [Project guide](docs/APRA_PROJECT_GUIDE.md): how it works, file by file
- [Evaluation](docs/EVALUATION.md): benchmark method and results
- [Specification v3](docs/APRA_Project_Specification_v3.md): the original requirements

## Limitations

APRA runs a small model locally, which keeps it private and free but means it:

- answers only from papers you have indexed
- sometimes gives a correct but incomplete answer
- cannot read paywalled papers
- checks citations with a model, not a person, so open the cited page for anything you submit

## Team

Built as a final-year engineering project by **Akash P, Deepthi K H, J N Manoj and Sudeep G**.

## License

[MIT](LICENSE)
