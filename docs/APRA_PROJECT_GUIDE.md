# APRA — Project Guide

**Agentic Personal Research Assistant.** A complete explanation of what APRA is, why it was built this way, how
it works, and what every part of the code does. Written so the project can be explained to a guide, an examiner
or a new developer without opening the code first.

Companion documents: [User manual](APRA_USER_MANUAL.md) (how to use it) · [Evaluation](EVALUATION.md) (how well
it works) · [Specification v3](APRA_Project_Specification_v3.md) (the original requirements).

## Contents

1. [APRA in one page](#1-apra-in-one-page)
2. [The problem it solves](#2-the-problem-it-solves)
3. [Design principles (the "why" behind everything)](#3-design-principles-the-why-behind-everything)
4. [Technology stack and why each part was chosen](#4-technology-stack-and-why-each-part-was-chosen)
5. [Architecture](#5-architecture)
6. [How a request flows through APRA](#6-how-a-request-flows-through-apra)
7. [Project structure](#7-project-structure)
8. [Every module explained](#8-every-module-explained)
9. [Data: contracts, IDs and storage](#9-data-contracts-ids-and-storage)
10. [Quality: tests, checks and evaluation](#10-quality-tests-checks-and-evaluation)
11. [How the project was built (stages)](#11-how-the-project-was-built-stages)
12. [Limitations and future work](#12-limitations-and-future-work)
13. [Questions a guide or examiner may ask](#13-questions-a-guide-or-examiner-may-ask)
14. [Glossary](#14-glossary)

---

## 1. APRA in one page

APRA is a research assistant that runs **entirely on the student's own computer**. You give it research papers
(PDFs) — or ask it to find and download open-access ones — and then you can:

- **ask questions** and get answers in which every sentence is cited to a paper and page, and every citation
  has been checked by a second model;
- **summarise and compare** papers, find research gaps, analyse trends and contradictions;
- **write documents**: a VTU project report or literature survey (DOCX + PDF), an IEEE-style paper, an
  executive summary, a PRISMA systematic review, a research proposal, a comparative analysis, an annotated
  bibliography, and slides from a report;
- **edit those reports by asking** ("remove table 2.3", "change the guide's name", "add a flowchart");
- **check a report for plagiarism** against the papers and the web;
- have it **remember** facts about you, your project decisions and verified findings.

It is built as **five cooperating agents** — Coordinator, Retrieval, Orchestrator, Citation, Report Generation —
plus a chat layer and a browser UI. The language model (qwen3.5:4b through Ollama) writes; Python code decides,
checks and records. Nothing is sent to a cloud model.

**In numbers (2026-12-09):** about 28,800 lines of Python in ~150 modules, a 2,000-line web front end,
558 automated offline tests, a 33-question benchmark, 109 commits.

**The one-sentence pitch:** *APRA is a local, multi-agent research assistant that never lets the language model
have the last word: every claim it shows about a paper is traced to a page and checked before you see it.*

---

## 2. The problem it solves

Students writing a literature survey or project report usually ask ChatGPT-like tools for help. Those tools:

1. **Invent citations and facts** ("hallucination"): a plausible paper, page or number that does not exist.
2. **Cannot show where an answer came from**, so the student cannot check it before submitting.
3. **Send private material to a cloud service** (unpublished project details, the student's own documents).
4. **Do not know the university format** (VTU front pages, chapter layout, certificate, declaration).
5. **Forget everything** between conversations.

APRA's answer to each:

| Problem | APRA's approach |
|---|---|
| Invented facts | Answers only from retrieved passages; a separate checking model (NLI) removes any sentence its cited passage does not support; numbers must appear in the passage |
| No traceability | Every statement carries a source ID made by Python (paper, page, chunk); reports keep an `evidence_trace.md` |
| Privacy | Everything runs locally through Ollama; the only network use is paper search/download and (optional) web search |
| University format | A report engine (`packages/report_agent`) with VTU templates; front matter filled from a profile, never by the model |
| No memory | A SQLite memory with kinds (personal, preference, project, research, report) and provenance |

---

## 3. Design principles (the "why" behind everything)

These rules explain most design decisions in the code. They are worth stating in a viva.

1. **Local-first.** Models run in Ollama on the user's PC. Reason: privacy, no cost, works offline. Cost: a small
   model (4 billion parameters) that is slower and less capable than cloud models — so the rest of the design
   has to compensate.

2. **Verify, don't trust.** The model drafts; code and a second model check. A sentence that fails a check is
   removed, not shown with a warning. Reason: a small model makes mistakes, and a student cannot submit
   unverifiable claims.

3. **Python makes the IDs, never the model.** Source IDs like `SRC-DOC5C72-P0020-C0001-SPAN01` are computed from
   the file, page and chunk. The model only refers to passages by a short tag (`[P3]`) that code maps back.
   Reason: a model asked to write an ID will sometimes invent one.

4. **Deterministic rules where the model is unreliable.** The 4b model is poor at choosing tools. So report
   edits ("remove table 2.3"), memory commands, ingesting, and routing backstops are recognised by rules
   (regular expressions and word lists) first; the model is only a fallback. Reason: measured failures on the
   user's real messages (see stage S2).

5. **Typed contracts between agents.** Agents never pass raw strings; they pass Pydantic objects
   (`ResearchPlan`, `RetrievedPassage`, `Claim`, `TaskResult` ...). Reason: each hand-over can be validated, saved
   and inspected, and a broken hand-over fails loudly.

6. **Persistent side effects need an explicit command.** Writing a file, downloading a paper or saving a memory
   is its own tool or command — never an optional flag the model may set. Reason: the model must not be able to
   change the user's data by accident. Downloads wait for "download 1,3".

7. **Everything is resumable and recorded.** Each plan step is checkpointed in SQLite and written to
   `data/runs/<id>/`. Reason: long report runs on a slow PC can be interrupted; the user and examiner can see
   exactly what each agent did (`/trace`).

8. **Configuration in one place.** All paths and model names live in `apra/config.py`, all relative to the
   repository. Reason: the project moved between PCs and drives without code changes.

9. **Measure before and after.** Changes to search and answering are judged on a fixed benchmark
   (`scripts/evaluate.py`), not by impression. Example: the reranker was chosen after measuring it against BM25.

---

## 4. Technology stack and why each part was chosen

| Part | Technology | Why this one |
|---|---|---|
| Language | Python 3.12 (Anaconda) | The AI/NLP ecosystem; one language for everything |
| Language model | **qwen3.5:4b** in **Ollama** | Runs on an 8 GB PC; good multilingual and JSON output; Ollama gives a local HTTP API and model management |
| Embeddings | **all-minilm** (Ollama) | Small and fast sentence embeddings for search by meaning |
| Vector database | **ChromaDB** (persistent, local) | Embedded, no server to run, metadata filters (search within chosen papers) |
| Keyword search | **BM25** (own implementation, `keyword_search.py`) | Exact technical terms (BART, FAISS, MIPS) that embeddings blur |
| Reranker | **cross-encoder/ms-marco-MiniLM-L-6-v2** (sentence-transformers) | Reads question and passage together; measured +6 questions in the top 8 vs no reranker |
| Citation checking | **cross-encoder/nli-deberta-v3-base** (NLI) | A separate model judges "does this passage entail this sentence?" — independent of the writer |
| Agent workflow | **LangGraph** + SQLite checkpoints | A state graph with checkpoints gives retries, resume after a crash and a trace |
| Model access | **langchain-ollama**, **ollama** | Streaming chat, structured JSON output (`format=` with a JSON schema) |
| Data contracts | **Pydantic v2** | Validation and JSON Schemas for every hand-over |
| PDF reading | **PyMuPDF** (+ pymupdf-layout) | Fast text with page numbers, layout blocks for tables; **Tesseract** OCR for scanned pages |
| Reports | **python-docx** + own OOXML helpers; **LibreOffice** for PDF | Full control over VTU formatting; PDF converted from the DOCX so both match |
| Diagrams | **mermaid-cli** (node) and **Graphviz**; matplotlib for PRISMA/Gantt | Diagrams from text the model can write reliably |
| Slides | **python-pptx** filling templates designed once | Offline, no model: slide text comes from the finished report |
| Web search | **ddgs** (DuckDuckGo) with a Wikipedia fallback | No API key needed |
| Paper discovery | **OpenAlex, arXiv, Semantic Scholar** (and Crossref for metadata) | Free scholarly APIs with open-access PDF locations |
| Web UI | Python standard-library `http.server` + plain HTML/CSS/JavaScript | No framework to install; one process; works on any browser |
| Tests | **pytest** | 558 offline tests with fake models, so they run without Ollama |

---

## 5. Architecture

### 5.1 The big picture

```mermaid
flowchart TB
    U[User] --> UI[Web UI<br/>apra/web] & CLI[Terminal chat<br/>apra/cli/chat.py]
    UI --> A[Assistant<br/>apra/chat/assistant.py]
    CLI --> A
    A --> S[Prompt screen + follow-up rewrite<br/>prompt_screen.py, followup.py]
    S --> C[1 Coordinator Agent<br/>understands, plans]
    C -->|ResearchPlan| O[3 Orchestrator Agent<br/>LangGraph: runs, checks, retries]
    A -->|plain chat| CH[Chat model<br/>apra/chat/agent.py]
    O --> R[2 Retrieval Agent<br/>search, discovery, download]
    O --> CI[4 Citation Agent<br/>NLI checks, evidence gate]
    O --> RG[5 Report Generation Agent<br/>reports, documents, slides]
    R --> IDX[(ChromaDB + BM25<br/>paper index)]
    R --> WEB[(OpenAlex / arXiv /<br/>Semantic Scholar)]
    CI --> NLI[NLI model]
    RG --> RA[packages/report_agent<br/>DOCX / PDF engine]
    A --> M[(Memory<br/>SQLite)]
    O --> RUNS[(data/runs<br/>checkpoints, traces)]
```

### 5.2 The five agents

| # | Agent | File | Job | Uses the language model for |
|---|---|---|---|---|
| 1 | **Coordinator** | `apra/agents/coordinator.py` | Reads the message, decides the intent (paper question, report, edit, download ...), asks at most one clarifying question, builds a `ResearchPlan` of steps | Classifying unclear messages (after rules and example matching) |
| 2 | **Retrieval** | `apra/agents/retrieval_agent.py`, `discovery.py` | Searches the indexed papers (meaning + keywords + reranker); finds and downloads new open-access papers | Search-query synonyms during discovery |
| 3 | **Orchestrator** | `apra/agents/orchestrator.py` | Runs the plan step by step in LangGraph: hands each step to an agent, checks its result against the step's contract, retries transient failures, blocks steps whose inputs failed, adds a wider search when support is weak, checkpoints every step | Nothing — it is deterministic on purpose |
| 4 | **Citation** | `apra/agents/citation_agent.py` (+ `apra/verification/`) | Checks every cited sentence against its passage (numbers, IDs, NLI entailment); removes unsupported ones; sets the report's evidence gate | Nothing for decisions — the NLI model, not the writer, judges |
| 5 | **Report Generation** | `apra/agents/report_generation.py` | Drafts answers and report chapters from verified evidence, audits them, renders DOCX/PDF, makes slides | Writing prose from the evidence |

**Why five and not one?** A single "do everything" agent with tools was tried first (`apra/chat/agent.py`, still
used for plain chat). With a 4b model it chose wrong tools and invented sources. Splitting the work means each
step has a narrow job, a typed input and output, and a check — and the model is never the one deciding whether
its own output is correct.

### 5.3 Why the Orchestrator has no language model

The Orchestrator decides *what runs next, whether a step succeeded, and what to do on failure*. Those decisions
must be repeatable and explainable, so they are code: each step has a `TaskContract` (expected outputs, checks,
retry limit); the step's `TaskResult` is turned into a status (`completed`, `partial`, `failed`, `blocked`,
`needs_human_review`) by `derive_status`. A partial answer (weak support) triggers one recovery round: a wider
search and a fresh draft.

### 5.4 Layers

| Layer | Folder | Rule |
|---|---|---|
| Interfaces | `apra/web`, `apra/cli`, `main.py` | Only call the assistant or the agents; no research logic |
| Conversation | `apra/chat` | Understands messages, rules for edits/memory/help, sessions, follow-ups |
| Agents | `apra/agents`, `apra/graph/tasks.py` | Plans and runs work; each task is a function the Orchestrator dispatches |
| Capabilities | `apra/tools`, `apra/reports`, `apra/analysis`, `apra/documents`, `apra/verification`, `apra/memory` | Do one thing each; testable alone |
| Contracts | `apra/schemas` | The typed objects passed between everything |
| Services and storage | `apra/services`, `apra/storage` | Model access, embeddings, the Stop button, databases |
| Report engine | `packages/report_agent` | A separate, installable package: spec JSON in, DOCX/PDF/HTML/MD out |

---

## 6. How a request flows through APRA

### 6.1 Understanding the message (before any agent runs)

Every message goes through the same funnel, cheapest and most reliable first. The method used is recorded on
the `Intent` (`screen`, `rules`, `examples`, `llm`, `fallback`), so `/plan` shows *how* APRA decided.

| Order | Step | File | What it does | Why it is here |
|---|---|---|---|---|
| 1 | Prompt screen | `apra/chat/prompt_screen.py` | Reads the message for definite signals: a path, `??` / `!!`, a memory command, a report reference, a question vs an instruction | Some messages need no guessing at all |
| 2 | Follow-up rewrite | `apra/chat/followup.py`, `intent_match.closeness()` | "how to set up mongosh" after a MongoDB answer becomes "how to set up mongosh on Windows". Skipped when the message is about a new subject (embedding similarity below 0.12) | A short follow-up is meaningless alone; a new subject must not inherit the old one |
| 3 | Rules | `coordinator.classify()` | Regular expressions for discovery, slides, document types, report edits, project questions, report requests | Fast, exact, and correct where the 4b model was measured to fail |
| 4 | Example matching | `apra/chat/intent_match.py` | Compares the message by meaning with example phrasings of each task; if two tasks are close it offers a choice | Catches new wordings of known tasks without the model (~40 ms) |
| 5 | Router model | `coordinator._classify_llm()` | The language model classifies what is left, with a JSON schema | Flexible, but only as the last resort |
| 6 | Fallback | | Plain chat | Never crash on an unclear message |

Then `coordinator.review()` may ask **one** clarifying question (e.g. "Which project is this report for?"), and
`coordinator.plan()` turns the intent into a `ResearchPlan`.

### 6.2 A question about your papers

"How does REALM train its retriever?"

```mermaid
sequenceDiagram
    participant U as User
    participant C as Coordinator
    participant O as Orchestrator
    participant R as Retrieval
    participant G as Report Generation
    participant V as Citation
    U->>C: question
    C->>O: plan: s1 search, s2 compose_answer, s3 verify_answer
    O->>R: s1 search(question, papers)
    R-->>O: 8 passages (BM25 + dense, fused, reranked)
    O->>G: s2 compose_answer(passages)
    G-->>O: paragraphs with [P1]..[P8] tags
    O->>V: s3 verify_answer(draft, passages)
    V-->>O: kept sentences, removed sentences + reasons
    alt support too weak (partial)
        O->>R: wider search (top_k >= 12)
        O->>G: compose again
        O->>V: verify again
    end
    O-->>U: verified answer with paper + page sources
```

What happens inside each step:

- **s1 search** (`graph/tasks.py:t_search` → `retrieval_agent.search` → `tools/retrieval/hybrid_search.py`):
  the question is embedded and matched against ChromaDB (meaning) and scored with BM25 (exact words); the two
  rankings are fused with reciprocal-rank fusion; the top 50 are re-read against the question by the reranker;
  the best 8 are kept. Near-duplicate chunks are dropped.
- **s2 compose_answer** (`reports/grounded_answer.py:compose_answer`): the model sees the question and the
  numbered passages and must end each sentence with the tag of the passage it used. It writes JSON
  (`{"paragraphs": [...], "answered": true}`), validated against a schema.
- **s3 verify_answer** (`grounded_answer.verify_answer`), sentence by sentence:
  1. a sentence that refers back to a removed one, or talks about the instructions, is removed;
  2. an untagged sentence with numbers is removed; one that a passage entails is re-cited to it;
  3. a tag that names a passage that was not retrieved is removed;
  4. every number must appear in the cited passage;
  5. the NLI model must find the sentence entailed by its passage (≥ 0.70), or by another retrieved passage
     (then it is re-cited), or be a near miss worded like the passage (≥ 0.50 with 80% of its words, or a
     number read from a table with all its words present);
  6. otherwise it is removed with the reason recorded.
- The final answer lists each kept sentence's source: file, page, and the canonical source ID.

### 6.3 A report

"Write a literature survey on retrieval-augmented generation."

1. **Setup** (`apra/chat/report_setup.py`): APRA lists its plan — type, title, papers, chapters, diagrams,
   pictures folder — and waits for "go" or changes. Front-page names are shown and confirmed
   (`report_details.py`). Nothing runs before that.
2. **Plan** (Coordinator): six steps, each a separate agent task, all sharing one job description:

| Step | Agent | Task | Output |
|---|---|---|---|
| s1 check_library | Retrieval | Are the papers indexed, how many facts each | scope of papers |
| s2 caption_images | Report | Caption the user's pictures with the vision model, decide where each goes (only with a pictures folder) | `images.json` |
| s3 verify_evidence | Citation | Extract and verify per-paper facts; build the evidence bundle | verified facts per paper |
| s4 draft_report | Report | Write each chapter from the brief and verified facts (`reports/grounded_writer.py`) | `draft_body.json` |
| s5 audit_report | Citation | Check every cited sentence and number; set the evidence gate | `report_audited.json`, `citation_audit.json` |
| s6 render_report | Report | Front matter, numbering, diagrams, DOCX → PDF, document checks | the report folder |

3. **Output** (`outputs/reports/<Name>_<date>/`): DOCX, PDF, Markdown, `evidence_trace.md` (which page supports
   which sentence), the writing log, and the checks. The report itself carries one IEEE `[n]` per paragraph and
   no evidence appendix — the audit lives beside it.

Why split the report into six steps? Before stage A1 it was one long function; if it failed after 6 minutes,
everything was lost and nobody could see where. Now each step is checkpointed, visible in the steps dropdown,
and retried or resumed on its own.

### 6.4 Everything else: chat actions

Report edits, slides, plagiarism checks, ingesting, paper discovery, listing papers, web search and memory
commands also run through the Orchestrator, as a **one-step plan** (`TaskType.ASSISTANT_ACTION`,
`coordinator.ACTION_STEPS`). The step's work is a deterministic handler registered in `tasks.PENDING_ACTIONS`.
Why: one place for progress events, traces and the Stop button, and the user sees the same agent workflow for
every action. Plain conversation ("hi", "explain recursion") goes to the chat model directly.

### 6.5 Finding and downloading papers

"Find papers on dense retrieval since 2021" → `agents/discovery.py`:

1. `tools/discovery/query_planner.py` turns the topic into queries (the core phrase, spelled-out acronyms, a
   key-word variant, two model synonyms).
2. `tools/discovery/providers.py` asks OpenAlex, arXiv and Semantic Scholar in parallel; every search is logged,
   also when it fails.
3. `tools/discovery/screening.py` merges duplicates (DOI, arXiv ID, title), marks papers already held, ranks by
   transparent signals (title/abstract words, meaning match, recency, citations) and applies the user's filters.
4. The shortlist is shown with reasons. **Nothing downloads** until the user replies "download 1,3".
5. `tools/acquisition/pdf_downloader.py` downloads only open-access copies over https, checks that the bytes
   are a real PDF (`%PDF`, opens, ≤ 60 MB), follows article pages to their PDF link, and when the listed links
   fail, looks for another free copy (OpenAlex locations, an arXiv preprint with the same title). Each file gets
   a SHA-256 checksum; the same bytes are never stored twice; different bytes never overwrite.
6. New PDFs are indexed straight away; papers that could not be fetched get their DOI link and an "ingest
   <folder>" hint.

### 6.6 Indexing a paper

`tools/retrieval/indexing.py`: PDF → text per page with section headings (`tools/documents/pdf_loader.py`,
OCR for pages without text, tables kept as their own pieces) → sentence-aware chunks of ~650 characters with 90
characters of overlap (`chunking.py`; the size is bounded by what all-minilm can embed) → each chunk registered
with a canonical source ID (`tools/evidence/provenance.py`, `storage/evidence_store.py`) → only changed chunks
are embedded into ChromaDB → a manifest per paper records the result (`research_library/manifests/`).

---

## 7. Project structure

```text
APRA/
├── main.py                  entry point: rag | chat | ui | smoke | doctor | backup | restore
├── apra/                    the application
│   ├── config.py            every path, model name and setting (the only place)
│   ├── agents/              the five agents
│   ├── graph/tasks.py       what each plan step does (agent, subroutine) -> function
│   ├── chat/                conversation: assistant, rules, sessions, follow-ups, help/manual
│   ├── schemas/             typed data contracts (Pydantic)
│   ├── tools/               capabilities: retrieval, discovery, acquisition, documents, evidence, web, memory
│   ├── reports/             answers, report building, editing, export, diagrams, slides
│   ├── analysis/            cross-paper analysis: themes, comparisons, contradictions, gaps
│   ├── documents/           the seven research document types (IEEE paper, PRISMA review, ...)
│   ├── verification/        NLI, deterministic checks, plagiarism/similarity check
│   ├── memory/              long-term memory store
│   ├── services/            model access, embeddings, Stop
│   ├── storage/             ChromaDB and the SQLite source registry
│   ├── web/                 browser UI: server.py + static/ (HTML, CSS, JS)
│   └── cli/                 terminal commands: chat, rag menu, doctor, smoke, backup
├── packages/report_agent/   the report engine (own package, installed with pip -e)
│   ├── report_agent/        spec -> DOCX / PDF / HTML / Markdown, VTU front matter, templates
│   ├── presets/             report styles (apra_research, VTU phase 1, ...)
│   └── templates/           Word templates and the two slide decks
├── tests/                   558 offline tests (pytest, fake models)
├── scripts/                 evaluation, routing accuracy, contract checks, model comparison
├── eval/benchmark.json      the 33-question benchmark
├── docs/                    manual, this guide, evaluation, specification, JSON schemas
├── research_library/        papers/, collections/, manifests/, catalogue      (user data, not in git)
├── data/                    chroma_db, memory, sessions, checkpoints, runs     (user data, not in git)
├── outputs/                 reports/, notes/                                   (user data, not in git)
├── INSTALL.md, README.md    installation and quick start
└── requirements.txt         pinned dependencies
```

---

## 8. Every module explained

Each table gives the file, what it does, and why it exists or why it is built that way. Line counts show the
weight of each part. The most important files are marked ★.

### 8.1 Entry points and configuration

| File | Lines | What it does | Why / notes |
|---|---|---|---|
| `main.py` | 35 | Dispatches `rag`, `chat`, `ui`, `smoke`, `doctor`, `backup`, `restore` | One command for everything |
| ★ `apra/config.py` | 160 | All paths (relative to the repo), hardware profiles (A: 8 GB, B: 16 GB), model registry (`model_for(role)`), context size, chunk size, reranker settings; reads `.env` | Design principle 8: moving the project needs no code change; one model context everywhere because a different `num_ctx` makes Ollama reload the model |

### 8.2 The agents (`apra/agents/`)

| File | Lines | What it does | Why / notes |
|---|---|---|---|
| ★ `coordinator.py` | 883 | Agent 1. `classify()` (the funnel in 6.1), `review()` (one clarifying question), `plan()` (intent → `ResearchPlan`), `ACTION_STEPS`, `action_plan()`, project and paper matching | The only place that decides *what* to do; everything after is execution |
| ★ `orchestrator.py` | 309 | Agent 3. LangGraph graph `schedule → execute → finish`; contracts, `derive_status`, retries for transient errors, blocking dependants, one recovery round, SQLite checkpoints, `resume()`, `trace.json`, progress events | Deterministic, so runs are repeatable and explainable; resumable after a crash or Ctrl+C |
| `retrieval_agent.py` | 82 | Agent 2, local side: `search()` (hybrid search + de-duplication), `covers()` (does the library use the question's terms), `closeness()`, `relevance()` of papers to a topic | A thin agent over the retrieval tools |
| `discovery.py` | 110 | Agent 2, online side: topic → queries → providers → merge → screen → shortlist; `acquire()` downloads chosen papers | Nothing downloads without the user's choice |
| ★ `citation_agent.py` | 219 | Agent 4. Per-claim audit: deterministic checks, then NLI; caches and saves the audit; evidence gate VERIFIED_DRAFT / REVIEW_REQUIRED / REJECTED; flags metric conflicts | The checker is a different component from the writer |
| ★ `report_generation.py` | 591 | Agent 5. `write()` = check request → caption images → evidence → draft → audit → render; each part is a separate Orchestrator step | Split into steps (stage A1) so a failure is local and visible |

### 8.3 Plan steps (`apra/graph/`)

| File | Lines | What it does | Why / notes |
|---|---|---|---|
| ★ `tasks.py` | 454 | `REGISTRY`: (agent, subroutine) → task function. `t_search`, `t_compose_answer`, `t_verify_answer`, `t_summarize`, `t_compare`, `t_analyse`, the six report steps, `t_write_document`, `t_action` (chat actions); `Services` (shared models) | The Orchestrator only knows names; this file maps them to code, so new steps need no Orchestrator change |
| `orchestrator.py` | 4 | Old import path kept after the Orchestrator moved to `agents/` | Backward compatibility |

### 8.4 Conversation (`apra/chat/`)

| File | Lines | What it does | Why / notes |
|---|---|---|---|
| ★ `assistant.py` | 886 | The one chat entry point: screens, rewrites follow-ups, asks the Coordinator, runs plans through the Orchestrator (`_act` for actions), composes the final reply, emits phase events for the UI, uses memory in answers | Shared by the terminal and the web UI |
| `agent.py` | 182 | The original single-agent LangGraph chat with tool calling | Kept for plain conversation; it was the prototype the five agents replaced |
| `prompt_screen.py` | 269 | Step 1 of the funnel: definite signals in the message | Deterministic routing for known patterns |
| `followup.py` | 170 | Follow-up detection and rewriting ("in simple words", "expand idea 4", "what about compass") | A 3-word message needs the conversation to make sense |
| `intent_match.py` | 181 | Example phrasings per task, compared by embedding; `closeness()` | Understands new wordings without the model |
| `report_edits.py` | 318 | Rules that turn "remove tables 2.2 and 2.3", "change table 2.3 to a paragraph", "change the caption of Figure 3.1" into edit operations | The 4b model failed these as tool calls |
| `report_tools.py` | 158 | Write a report, then change it, from chat | |
| `report_setup.py` | 235 | The plan shown before a report starts; reads the user's changes ("b, 6 chapters, no diagrams") | Nothing long-running starts without consent |
| `report_details.py` | 123 | Front-page names: show, confirm, change | Names must never be garbled by a model |
| `memory_handler.py` | 249 | "remember ...", "forget #3", "what did we decide" | Memory changes are explicit commands |
| `discovery_chat.py` | 182 | The chat side of discovery: shortlist text, "download 1,3", results with links | |
| `file_reader.py` | 153 | Questions about a file or folder by path (text, code, Word, PDF, pictures) | |
| `project_qa.py` | 67 | Questions about the user's own project from its brief | |
| `web_answer.py` | 101 | Web questions answered with sources | Facts that change are not answered from the model's memory |
| `sessions.py` | 130 | Conversations: each start is a new one; outputs per session | |
| `suggest.py` | 58 | Follow-up suggestion chips under an answer | |
| `manual.py` | 518 | The help text and the user manual, one source | Fixed text, because the model invented features when describing APRA |
| `prompts.py`, `tools.py` | 332 | System prompt and LangChain tool wrappers for the chat agent | |

### 8.5 Data contracts (`apra/schemas/`)

| File | Lines | Contains |
|---|---|---|
| `common.py` | 135 | Base `Contract`, enums: `QualityMode` (FAST/DEEP), `TaskType`, `SupportStatus` (supported, partially_supported, unsupported, contradicted, not_verifiable), `VerificationMethod` (deterministic, nli_model, llm_audit, human), `TaskStatus`, `AgentName` |
| `plan.py` | 99 | `Intent` (21 intents) and `ResearchPlan` / `PlanStep` |
| `request.py` | 45 | `ResearchRequest` — what the Coordinator hands to the Orchestrator |
| `tasks.py` | 199 | `TaskContract`, `TaskResult`, `ProgressEvent`, `derive_status` |
| `evidence.py` | 176 | `SourceRecord`, `RetrievedPassage`, `ExtractedFact`, `EvidenceItem` |
| `claims.py` | 134 | `Claim`, `VerificationResult`, `EvidenceGate` with its rule: VERIFIED_DRAFT is impossible with critical failures |
| `report.py` | 168 | `ResearchReport` and the report `QualityGates` state machine |
| `documents.py` | 203 | Discovery: `CandidatePaper`, `ScreeningDecision`, `ProviderSearchResult`, `SourceDocument` |
| `coverage.py` | 42 | Coverage measures, kept separate so they are never mixed up |

`python -m apra.schemas` writes every contract as JSON Schema into `docs/schemas/` (also used as Ollama's
`format=` so the model must answer in that shape).

### 8.6 Capabilities (`apra/tools/`)

| File | Lines | What it does | Why / notes |
|---|---|---|---|
| `documents/pdf_loader.py` | 307 | PDF → text with page numbers, section paths; tables as their own pieces (caption + header on every piece) | Page numbers are the basis of every citation |
| `documents/ocr.py` | 80 | Tesseract OCR for pages without a text layer | Scanned papers |
| `retrieval/chunking.py` | 38 | Sentence-aware chunks bounded by the embedder's input size | A chunk longer than the embedder's limit would be silently cut |
| `retrieval/indexing.py` | 267 | Ingest: extract → chunk → register → embed only changed chunks; failures recorded as retryable | Re-indexing a library is fast |
| ★ `retrieval/hybrid_search.py` | 148 | Dense (Chroma) + BM25, reciprocal-rank fusion, cross-encoder reranker over the top 50, typed results | See 6.2; the reranker falls back to the fused order if it cannot load |
| `retrieval/keyword_search.py` | 61 | In-memory BM25, rebuilt when the chunk count changes | |
| `retrieval/corpus.py` | 71 | Paper-level access to chunks | |
| `evidence/provenance.py` | 109 | `canonical_source_id()`, `document_id_for()`, `resolve_source_id()` | Design principle 3 |
| `evidence/extraction.py` | 251 | Per-passage fact extraction; each fact must quote its passage; cached | Deep mode: facts for summaries, comparisons, reports |
| `evidence/dossier.py` | 99 | Per-paper fact dossiers by category, de-duplicated | |
| `discovery/query_planner.py`, `providers.py`, `screening.py`, `http.py` | 554 | See 6.5; `http.py` adds retries with back-off and a clear "rate limited" signal | Every provider returns a result object even when it fails |
| `acquisition/pdf_downloader.py` | 225 | Open-access download with all checks (6.5) | Lawful sources only |
| `acquisition/library.py` | 155 | The library catalogue: downloaded, abstract only, metadata only, candidate | |
| `web/web_search.py` | 283 | DuckDuckGo search, opens pages to check them, Wikipedia fallback | |
| `memory/user_memory.py` | 120 | Older memory API, now backed by `apra/memory/store.py` | |

### 8.7 Answers, reports and slides (`apra/reports/`)

| File | Lines | What it does | Why / notes |
|---|---|---|---|
| ★ `grounded_answer.py` | 299 | `compose_answer()` and `verify_answer()` (6.2) | The core of trustworthy answers |
| ★ `grounded_writer.py` | 1106 | Writes report sections from verified facts and the brief; each cited sentence NLI-checked against the cited paper's facts and re-cited to the supporting page; numbers must be in the brief or facts; failures dropped and logged | The largest module: reports are where hallucination would do most harm |
| ★ `research_report.py` | 977 | Builds a typed `ResearchReport` (project report or literature survey): outline, chapters, Literature Survey with per-paper reviews and a comparison table | Comparisons only in the Literature Survey chapter (user's rule) |
| `report_editor.py` | 687 | Edits a finished report: captions, sections, items by number, table → text, names, sizes, borders, undo | Every edit re-renders DOCX/PDF |
| `docx_export.py` | 281 | `ResearchReport` → report_agent spec → DOCX / PDF / MD / HTML | The bridge to the report engine |
| `slides.py` | 544 | A 10-15 slide PPTX from a finished report, filled into templates designed once; no model | Slide text cannot invent anything |
| `mermaid_diagrams.py`, `diagram_style.py` | 551 | Diagram kinds (flowchart, architecture, block, sequence ...) and their look | |
| `images.py` | 94 | Captions the user's pictures with the vision model and places them; flags off-topic ones | |
| `bibliography.py`, `ref_metadata.py`, `citations.py`, `citation_style.py` | 355 | IEEE references from page 1 of each paper, checked against Crossref/OpenAlex when the title matches; citations rendered only from the source registry | References are never invented |
| `summary_builder.py`, `comparison_builder.py`, `comparison_report.py`, `coverage.py` | 480 | Single-paper summaries and multi-paper comparisons from verified facts, with coverage measures | |
| `evidence_audit.py` | 138 | Glue between report builders and the Citation agent | |
| `document_qa.py` | 177 | Checks the generated document (headings, numbering, figures, references) | |
| `project_docs.py`, `brief_draft.py` | 267 | The user's project brief and documents; drafting a brief when none is given | |

### 8.8 Analysis and documents

| File | Lines | What it does |
|---|---|---|
| `analysis/engine.py` | 718 | Cross-paper analysis on verified facts: themes and trends, method/dataset/metric comparison (only on the same metric and dataset), contradictions (NLI), gaps reported vs inferred, experiment ideas — APRA's own inferences labelled |
| `analysis/render.py` | 143 | Markdown for an analysis: paper statements cited, APRA's reasoning marked |
| `documents/types.py` | 330 | The seven document types: research paper (IEEE), executive summary, systematic review (PRISMA), proposal, comparative analysis, annotated bibliography, project paper |
| `documents/builder.py`, `blocks.py` | 390 | Fixed parts from the analysis (no model), the rest by the grounded writer |
| `documents/prisma.py`, `figures.py` | 202 | PRISMA 2020 counts from APRA's own discovery logs, the flow diagram, Gantt chart |

### 8.9 Verification (`apra/verification/`)

| File | Lines | What it does |
|---|---|---|
| ★ `nli.py` | 154 | The NLI verifier (DeBERTa-v3 cross-encoder), loaded once, with a deterministic fallback |
| `support.py`, `claim_checks.py`, `attribution_check.py` | 242 | Deterministic checks: IDs resolve, pages exist, numbers appear, status labels are right |
| `decompose.py` | 73 | Splits finished text into atomic, citable claims |
| `metric_conflicts.py` | 91 | Within-paper metric inconsistencies |
| `similarity.py` | 400 | Plagiarism check: copied wording and paraphrases against the indexed papers, then OpenAlex abstracts and the web; similarity index with sources |

### 8.10 Memory, services, storage

| File | Lines | What it does | Why / notes |
|---|---|---|---|
| `memory/store.py` | 256 | One SQLite table `memory_items`: kinds, status (user_fact, verified, note, ai_hypothesis, record), source, history; newer facts replace older ones; soft delete | "verified" only with a paper and page |
| `memory/research.py` | 139 | Saved findings, research notes, the report log | |
| `services/llm_service.py` | 122 | Creates Ollama chat models with the one context size; plain-language Ollama errors | |
| `services/embedding_service.py` | 40 | Embeddings, bounded to the embedder's input limit | |
| `services/stop.py` | 30 | The Stop button: a flag checked between steps and on every streamed token | Stops a model reply within about a second |
| `storage/chroma_store.py` | 21 | Opens ChromaDB lazily, one collection per embedder | Changing the embedder never mixes vectors |
| `storage/evidence_store.py` | 347 | SQLite source registry and fact-extraction cache | Source IDs survive re-indexing |

### 8.11 Interfaces (`apra/web/`, `apra/cli/`)

| File | Lines | What it does |
|---|---|---|
| `web/server.py` | 559 | Standard-library HTTP server: chat with streamed progress events, papers, reports, memory, health, settings, uploads, Stop |
| `web/library.py` | 143 | What the Papers and Reports pages list |
| `web/static/index.html`, `app.js`, `report_mode.js`, `style.css` | 2,030 | The single-page UI: six pages, the agent-steps dropdown, Report Studio, themes |
| `cli/chat.py` | 173 | The terminal chat with `/plan`, `/trace`, `/runs`, `/resume`, `/sessions` |
| `cli/rag.py` | 263 | The numbered research menu (the original pdf_rag program) |
| `cli/doctor.py` | 126 | Checks Ollama, models, index, OCR, LibreOffice, node, internet; one-line fixes |
| `cli/smoke.py` | 213 | End-to-end check of the main flows with the real models |
| `cli/backup.py` | 159 | Backup and restore with checksums; SQLite copied with its own backup API |

### 8.12 The report engine (`packages/report_agent/`)

A separate package (installed with `pip install -e packages\report_agent`) so it can be used by other programs
too. Input: a **report spec** (JSON: metadata, chapters, blocks). Output: DOCX, PDF, HTML, Markdown.

| File | Lines | What it does |
|---|---|---|
| `spec.py` | 268 | The report spec: meta, chapters, sections, blocks (heading, paragraph, list, table, figure, diagram, image, gallery, signatures, code) |
| `analysis.py` | 168 | Decides every number once (chapters, figures, tables) so TOC, captions and cross-references agree |
| `render_docx.py`, `docx_utils.py` | 910 | The Word engine: styles, numbering, TOC, captions, page borders, headers/footers, OOXML the library lacks |
| `frontmatter.py` | 388 | VTU front pages (cover, certificate, declaration, acknowledgement) from metadata — no model, so names and USNs cannot be garbled |
| `build.py`, `export.py` | 145 | DOCX first, LibreOffice converts to PDF, the real page numbers are read back |
| `render_html.py`, `render_md.py` | 392 | The same spec as HTML or Markdown, same numbering |
| `diagrams.py`, `flowchart.py` | 414 | Mermaid / Graphviz to PNG; a step list to a valid flowchart |
| `template_extract.py`, `templates.py`, `presets.py` | 736 | Upload a Word template or sample report once; its formatting becomes a preset |
| `agent.py`, `agent_cli.py`, `drafting.py`, `edit.py`, `review.py` | 1,421 | The package's own resumable drafting agent (plan → draft one slot at a time → deterministic review → export) |
| `llm.py` | 106 | A small Ollama client (standard library only) with streaming and the Stop hook |
| `api.py`, `server.py`, `cli.py` | 686 | A one-import API, a local HTTP service and a command line |

### 8.13 Scripts and tests

| File | What it does |
|---|---|
| `scripts/evaluate.py` | The I3 benchmark: runs each question through the real pipeline and scores retrieval, citations, support, facts, refusals |
| `scripts/eval_routing.py` | Routing accuracy on the user's real messages (private data) |
| `scripts/check_contracts.py` | Validates the real library against the contracts |
| `scripts/compare_models.py` | The same report sections from two models, side by side |
| `tests/` (38 files) | 558 offline tests: fake language model, fake NLI and fake retrieval, so they run in ~90 s without Ollama |

---

## 9. Data: contracts, IDs and storage

### 9.1 Identifiers

| ID | Example | Made from | Used for |
|---|---|---|---|
| Document ID | `DOC5C72` | a short hash (MD5) of the file name | groups chunks of one paper |
| Canonical source ID | `SRC-DOC5C72-P0020-C0001-SPAN01` | document, page 20, chunk 1, span 1 | the permanent address of a passage; resolves back to file, page and text |
| Short source ID | `S26084` | the source registry row | compact references inside one run |
| Passage tag | `[P3]` | the order of passages shown to the model | the only thing the model writes; mapped back by code |
| Request / run ID | `REQ-20261209-02405ad7` | date + random | the folder `data/runs/<id>/` and the checkpoint thread |
| Report ID | `RPT-...` | the report log | naming and editing a report |

### 9.2 Where data lives

| Store | Technology | Contents | Rebuilt how |
|---|---|---|---|
| `data/chroma_db` | ChromaDB | chunk embeddings + metadata, one collection per embedder | re-index the papers |
| BM25 index | in memory | word statistics of all chunks | automatically when the chunk count changes |
| `data/evidence/apra_evidence.sqlite3` | SQLite | source registry (every chunk's ID and text) and the fact-extraction cache | re-index; facts re-extracted when needed |
| `data/memory.sqlite` | SQLite | `memory_items` with kind, status, source, history | backup only — this is the user's |
| `data/sessions.sqlite` | SQLite | conversations and what each made | backup only |
| `data/checkpoints.sqlite` | SQLite (LangGraph) | the state after every plan step | needed only to resume |
| `data/runs/<id>/` | JSON files | `plan.json`, `s<n>.json` (each step's output), `s<n>.result.json` (its checks), `trace.json` | a record, never read back for answers |
| `research_library/` | files | PDFs, catalogue, per-paper manifests, discovery logs | — |
| `outputs/reports/<name>/` | files | DOCX, PDF, MD, `evidence_trace.md`, `citation_audit.json`, slides | regenerate the report |

### 9.3 Statuses that must not be mixed up

- **Support of a claim:** supported, partially supported, unsupported, contradicted, not verifiable.
- **Who decided:** deterministic code, the NLI model, an LLM audit, a human. A report never presents an NLI
  judgement as proof.
- **Report evidence gate:** VERIFIED_DRAFT, REVIEW_REQUIRED, REJECTED. The contract itself refuses
  VERIFIED_DRAFT if there are critical failures or the audit is incomplete.
- **Step status:** queued, running, completed, partial, failed, blocked, needs human review.
- **Memory status:** user fact, verified (only with paper + page), note, AI hypothesis (APRA's own inference),
  record.

---

## 10. Quality: tests, checks and evaluation

| Check | Command | What it proves |
|---|---|---|
| Offline tests | `python -m pytest -q tests` | 558 tests in ~90 s with fake models: routing, plans, orchestration (retries, blocking, resume, Ollama down), verification rules, report editing, export, discovery, downloads, memory, web UI events |
| Smoke test | `python main.py smoke` | The main flows end to end with the real models, in a throwaway folder (~4 min) |
| Doctor | `python main.py doctor` | Everything APRA needs is present, with fixes |
| Routing accuracy | `python scripts/eval_routing.py` | The user's real messages go to the right task (stage S2) |
| Contract check | `python scripts/check_contracts.py` | The real library validates against the data contracts |
| **Benchmark** | `python scripts/evaluate.py` | 33 questions on four papers, scored automatically — see below and [EVALUATION.md](EVALUATION.md) |

### Benchmark results (qwen3.5:4b on an 8 GB PC, 2026-12-09)

| Measure | Result |
|---|---|
| Citations that point to a retrieved passage | **100%** |
| Citations to the right paper | **99%** |
| A citation to the page holding the answer | **92%** (target 95%) |
| Questions the papers cannot answer, declined | **5 / 5** |
| Right page found by the search | 96% |
| Answer contains the expected fact | 46% automatic; ~17/28 by hand + 4 partly |
| Time per question | ~40 s |

**How to read it:** APRA rarely says anything false and its sources are real and checkable; its weakness is
completeness — a correct answer that misses the exact point. The benchmark located the cause in stages:
first the answer passage often did not reach the model (fixed by the reranker: 46% → 71% of questions), then
the small model's choice of what to say (the subject of stage J).

**Why the benchmark matters:** every claim about quality in this guide is measured, and the same command can
compare any future change (a bigger model, a different embedder) on equal terms.

---

## 11. How the project was built (stages)

In order:

| When | Stage | What was added |
|---|---|---|
| before 7 Dec | **A** | Refactor of a single-file prototype (`pdf_rag.py`) into the `apra` package; git |
| | **B** | PDF RAG finished: page-number fix, typed hybrid search, source resolver, manifests, NLI gate |
| | **C** | Every data contract, task contracts and results, quality gates, model registry |
| | **D** | Citation agent and the evidence gate |
| | **E** | Report Generation agent on top of the report engine; project report and literature survey |
| | **F** | Coordinator and LangGraph Orchestrator end to end; the chat assistant |
| 7 Dec | **G** | Paper discovery (OpenAlex, arXiv, Semantic Scholar) and lawful download with approval |
| 7 Dec | **H** | Memory with kinds, verified findings, report log; OCR |
| 8 Dec | **I1** | Research analysis and the seven document types (IEEE paper, PRISMA review, ...) |
| 8 Dec | **X1** | Plagiarism / similarity check |
| 8 Dec | **S1–S8** | Hardening: sessions and follow-ups, routing regression set from real chats, smoke test, doctor, backup/restore, checked reference metadata, pinned install, stable build `v1.0-cli` |
| 8 Dec | **I2** | The web UI in four slices: chat and themes, Papers and Reports, Memory and Health, workflow dropdown and switches |
| 9 Dec | **X2, X4** | Tables from PDFs; slides from a report |
| 9 Dec | **A1** | Reports split into six Orchestrator steps; every chat action through the Orchestrator; Stop button; build `v1.1-pre-orchestrator` |
| 9 Dec | **I3** | Benchmark and scorer, failure tests, evaluation report |
| 9 Dec | **X5** | Cross-encoder reranker — stable build `v1.2-stable` |
| next | **J** | A larger model on a cloud GPU (Modal), measured with the same benchmark |

A pattern worth mentioning: most stages ended with a **live check** on the real models and a fix list from
what the user actually typed (e.g. S2 turned real failed chats into regression tests).

---

## 12. Limitations and future work

| Limitation | Cause | Next step |
|---|---|---|
| Answers are sometimes incomplete (~6 in 10 give exactly the fact asked) | 4b model capacity | Stage J: a larger model on a GPU, compared on the benchmark |
| ~40 s per answer on 8 GB RAM | models share CPU and memory | GPU (J); Fast mode; smaller rerank pool |
| The answer passage still misses the model for ~3 in 10 questions | small embedder; questions worded unlike the paper | a stronger embedder; query rewriting; measured on the benchmark |
| NLI "supported" is a model judgement | no human in the loop | the user checks cited pages; `evidence_trace.md` makes it quick |
| Paywalled papers cannot be downloaded | lawful open-access sources only | the user adds them by hand ("ingest <folder>") |
| The benchmark covers 4 papers | built in one day | more papers and question types; the user's own topic |
| A chat action interrupted by a crash cannot be resumed | its handler lives in memory | ask again (research and report runs do resume) |

---

## 13. Questions a guide or examiner may ask

**What is new in APRA compared with ChatGPT?**
It answers only from your papers, shows paper and page for every sentence, and removes any sentence a second
model finds unsupported — before you see it. It runs on your PC, writes VTU-format reports, and remembers.

**Why multiple agents instead of one?**
A 4b model given many tools picked the wrong ones and invented sources. Five agents with narrow jobs, typed
inputs and outputs, and checks between them make each step small enough for the model and verifiable by code.
The Orchestrator and the checking have no generative model at all.

**What is RAG and how does APRA do it?**
Retrieval-Augmented Generation: retrieve relevant passages, then generate from them. APRA retrieves with two
methods (dense embeddings for meaning, BM25 for exact words), fuses them, reranks the top 50 with a
cross-encoder, gives the best 8 to the model, and — unlike plain RAG — verifies the output against the passages.

**How do you prevent hallucination?**
(1) The model sees only retrieved passages. (2) It must tag every sentence with a passage. (3) Code checks the
tag exists and every number appears in the passage. (4) An NLI model checks the passage entails the sentence.
(5) Failing sentences are removed with the reason logged. (6) IDs and references are made by code, never by
the model.

**What is NLI?**
Natural Language Inference: given a premise (the passage) and a hypothesis (the sentence), a model predicts
entailment, contradiction or neutral. APRA uses DeBERTa-v3 fine-tuned for NLI and keeps a sentence at ≥ 0.70
entailment.

**Why a reranker, and why not BM25 as the reranker?**
Measured on the benchmark: the answer passage was in the top 8 for 14/28 questions without reranking, 15 with
BM25, 20 with the cross-encoder. BM25 already ranks the candidates; the cross-encoder reads question and passage
together, so it judges whether the passage *answers* the question.

**Why LangGraph?**
It gives a state graph with checkpoints: each step's state is saved in SQLite, so a run interrupted after five
minutes resumes without repeating finished steps, and the trace shows exactly what happened.

**Why is the Orchestrator deterministic?**
Decisions about success, retry and failure must be repeatable and explainable. Each step has a contract; its
result is checked by code (`derive_status`).

**Why rules for report edits instead of the model?**
The 4b model failed to call edit tools reliably on real requests ("remove tables 2.2 and 2.3"). Rules handle
the known forms exactly; the model is the fallback.

**How do you know it works?**
558 offline tests, an end-to-end smoke test, a routing test on real messages, and a 33-question benchmark with
labelled answers. Every change to search or answering was measured before and after.

**What are the limitations?**
Completeness of answers with a small model, speed on 8 GB RAM, open-access papers only, NLI is a model judgement
(see section 12).

**Is the data private?**
Yes. Models run in Ollama locally; papers, memory and reports stay on the PC. Only paper searches/downloads and
optional web searches use the internet.

**Can it write my report for me? Is that plagiarism?**
It drafts from verified sources with citations and runs a similarity check; the student reviews, edits and
remains the author, and should disclose AI assistance as the university requires.

**What would you do with more time?**
Stage J (a larger model on a GPU), a larger benchmark, a stronger embedder, and resumable chat actions.

**Which part was hardest?**
Making a small model reliable: routing real student messages, and keeping report prose grounded
(`grounded_writer.py`, the largest module, 1,100 lines).

---

## 14. Glossary

| Term | Meaning |
|---|---|
| Agent | A component with one job that receives a typed task and returns a typed result |
| BM25 | A classic keyword-ranking formula (term frequency, rarity, document length) |
| Chunk | A ~650-character piece of a paper, the unit that is searched and cited |
| Cross-encoder | A model that reads two texts together and scores them (used for reranking and NLI) |
| Dense retrieval / embedding | Text turned into a vector; similar meaning → nearby vectors |
| Evidence gate | The report-level verdict: VERIFIED_DRAFT, REVIEW_REQUIRED, REJECTED |
| Grounded | Written only from given evidence |
| Hallucination | A model stating something not supported by any source |
| Intent | What a message asks for (one of 21), decided by the Coordinator |
| LangGraph | A library for stateful, checkpointed workflows of steps |
| MRR | Mean reciprocal rank: 1 / (rank of the first correct result), averaged |
| NLI | Natural Language Inference: does a premise entail a hypothesis? |
| Ollama | A local server that runs open language models |
| Plan / step | The Coordinator's list of tasks; each step names an agent and a subroutine |
| RAG | Retrieval-Augmented Generation |
| Recall@k | Share of questions where a correct passage is among the top k |
| Reciprocal-rank fusion | Merging rankings by summing 1/(60 + rank) per item |
| Reranker | A second, more careful ranking of the top candidates |
| Source ID | Python-made address of a passage: document, page, chunk, span |
| VTU | Visvesvaraya Technological University, whose report format APRA follows |
