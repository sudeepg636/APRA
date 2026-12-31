# APRA — Agentic Personal Research Assistant

**Project specification and AI development handoff**

> Version 3.0 adds a precision-focused document production subsystem, contract-based Orchestrator supervision, and deployment profiles for 16 GB RAM / 6 GB VRAM hardware. Earlier version requirements remain applicable unless superseded by this version. Sections explicitly updated in this version take precedence over earlier prototype notes.  
**Document version:** 3.0  
**Last updated:** 3 December 2026  
**Project status:** Prototype / staged development; APRA v2 requirements defined  
**Primary implementation language:** Python  
**Initial deployment target:** Local Windows desktop  

---

## 1. Project Overview

### 1.1 Project name

**APRA — Agentic Personal Research Assistant**

### 1.2 Project definition

APRA is a modular, five-agent research automation system designed to take a user from a research topic or question to a source-grounded, professionally formatted research deliverable. APRA should formulate a research plan, discover relevant scholarly works across approved academic services, screen and rank candidate papers, obtain legally accessible full text where available, download and persist papers and metadata in a personal research library, extract and analyse evidence, compare findings across papers, identify reported and potential research gaps, verify claims and citations, and generate polished reports in user-provided document templates. APRA must go beyond summarizing papers supplied by the user: topic-led discovery, acquisition, evidence synthesis, verification, and professional report production are core product capabilities.

The system will use a maximum of five cooperating logical agents:

1. **Coordinator Agent** — understands the user's request, identifies the research task, and establishes the task plan and expected deliverable.
2. **Retrieval Agent** — discovers and retrieves relevant information from local research papers and approved online sources.
3. **Orchestrator Agent** — manages execution, agent handoffs, task state, dependencies, retries, checkpoints, and workflow completion.
4. **Citation and Evidence Agent** — maintains source provenance and checks whether report claims are supported by cited evidence.
5. **Report Generation Agent** — creates structured research summaries, comparisons, literature reviews, research-gap reports, experiment plans, and exports.

The agents will be implemented as clearly bounded LangGraph nodes or subgraphs with typed inputs and outputs. The Report Generation Agent is a major product subsystem: it must support template-aware DOCX production, native Word tables, generated flowcharts/diagrams, citations, and document-quality validation. The Orchestrator supervises every agent and significant subroutine. Not every node needs to be a separate LLM call. Deterministic Python logic should be used for routing, identifier creation, metadata handling, validation, and other operations that do not require language-model reasoning.

### 1.3 Primary goals

- Build a useful personal research assistant rather than a general-purpose chatbot.
- Support topic-led research discovery and local research documents as first-class sources of truth.
- Search scholarly indexes and repositories, screen papers, and download legally accessible full text.
- Maintain a persistent personal research library so discovered papers can be reused in future projects.
- Generate polished DOCX/PDF reports using either APRA styles or a DOCX template supplied by the user.
- Generate native Word tables and structured diagrams/flowcharts, with captions, numbering, references, and consistent formatting.
- Search and retrieve relevant evidence with traceable document and page references.
- Compare multiple research papers without mixing claims or citations between papers.
- Distinguish author-reported facts from model-inferred observations.
- Identify research gaps with supporting evidence and explicit uncertainty labels.
- Preserve research notes, decisions, findings, and project context across sessions.
- Support controlled multi-step research workflows through LangGraph.
- Generate structured academic outputs that can be reviewed and exported.
- Maintain local-first operation where practical, with optional external research integrations.

### 1.4 Initial validation domain

The first domain used to validate APRA is:

**Packet Sniffing with Anomaly Detection**

This is the user's final-year engineering project and provides an initial test domain for packet analysis, network monitoring, anomaly detection, machine-learning algorithms, datasets, and performance evaluation.

APRA should remain domain-independent so that additional research topics can be added without redesigning the system.

---

## 2. Current Development Environment and Prototype

### 2.1 Hardware and operating environment

- Operating system: Windows.
- Development environment: Visual Studio Code.
- Terminal: PowerShell.
- Python environment: Anaconda Python has been used.
- Primary development profile: System RAM 8 GB; NVIDIA RTX 2050 Laptop GPU, 4 GB VRAM.
- Alternate development/test profile: System RAM 16 GB; NVIDIA RTX 3050 GPU, 6 GB VRAM. Confirm whether the GPU is laptop or desktop variant, its TGP, driver version, and available VRAM at runtime.
- APRA must support both profiles through configurable model, context, batch-size, and concurrency settings. Never assume the 16 GB / 6 GB profile is available on every machine.
- Runtime: Ollama running locally.
- Local generation model currently used: `qwen3.5:4b`.
- Embedding model currently used: `all-minilm`.

The initial architecture must be conservative with memory usage. Avoid loading multiple large models simultaneously. Prefer sequential processing, bounded batches, disk-backed intermediate results, and configurable context and generation limits.

### 2.2 Current project directory

Current working directory:

`D:\SG\test_models\LG_AGENT`

Existing files and folders include:

```text
LG_AGENT/
├── lg_agent.py
├── web_search.py
├── memory.py
├── pdf_rag.py                 # PDF RAG prototype / evolving implementation
├── pdf_rag_fixed.py           # Experimental corrected versions may be used
├── research_papers/
├── chroma_db/
├── agent_files/
├── agent_memory.sqlite
└── data/
    └── memory.sqlite
```

The repository currently has multiple experimental versions of the PDF RAG program. They should be consolidated into a controlled project structure only after their behaviours are tested. Do not delete existing databases or source files during refactoring without a verified backup and an explicit migration plan.

### 2.3 Existing LangGraph agent

The existing `lg_agent.py` prototype uses:

- LangGraph for agent workflow orchestration.
- `ChatOllama` / Ollama for local language-model inference.
- SQLite-backed conversation checkpointing.
- A separate SQLite-based long-term memory module.
- A system prompt and tool-calling workflow.
- A thread identifier and user identifier for conversation separation.

Existing or previously registered tools include:

- `calculate`
- `analyze_text`
- `read_file`
- `remember_fact`
- `recall_facts`
- `show_all_memories`
- `forget_fact`
- `web_search_tool`

The main agent has been used for general chat, memory recall, calculations, text analysis, file reading, and web-search tasks. PDF functionality exists in a separate RAG module and should be integrated into APRA through deliberate tool interfaces rather than copied wholesale into one large script.

### 2.4 Existing PDF RAG prototype

The PDF module has implemented or experimented with:

- PDF text extraction through PyMuPDF.
- Chunking with page and chunk metadata.
- Embedding generation through Ollama `all-minilm`.
- Persistent ChromaDB storage.
- Semantic search.
- Indexed-paper listing.
- AI-generated paper summaries.
- FAST and DEEP quality modes.
- A reasoning ON/OFF setting.
- Multi-paper evidence extraction and comparison.
- An AI-assisted citation audit.

The current RAG and comparison pipeline is experimental. It has demonstrated successful extraction and multi-stage comparison execution, but evidence quality, source attribution, context handling, and audit reliability still require improvement before academic use.

### 2.5 Current indexed research papers

The current ChromaDB collection has shown these indexed files and chunk counts in terminal output:

| PDF filename | Indexed chunks observed |
|---|---:|
| `2026-AdvancedNetwork.pdf` | 105 |
| `Packetsniffing.pdf` | 88 |
| `Study_of_Packet_Sniffer_Tools.pdf` | 35 |
| **Total** | **228** |

These counts describe the observed current prototype state. The program must query the database at runtime rather than hard-code these values.

### 2.6 Known prototype issues to resolve

- The local 4B model sometimes spends a large generation budget on its reasoning trace and fails to return a final answer.
- Large prompts exceed the configured context window.
- The model sometimes omits citation tokens requested in the prompt.
- A source ID must never be invented by the LLM or inferred from output position after the fact.
- Some experimental code has retained raw evidence after failed consolidation, causing later prompts to exceed the context window.
- FAST mode has low source coverage by design and must be labelled as exploratory.
- DEEP mode can process every indexed chunk, but consolidation and final-report stages must remain hierarchical and bounded.
- Previous comparison outputs contained unsupported claims, incorrect paper attribution, and recommendations not sufficiently grounded in the cited passages.
- A completed AI audit is not the same as a passed evidence-quality gate.
- Text-only PDF extraction may miss scanned pages, figures, diagrams, and complex tables.

---

## 3. Product Scope

### 3.1 Core user workflows

APRA should support the following workflows:

1. Ask a research question and retrieve relevant evidence from the personal research library.
2. Ingest and index new research papers.
3. Summarize one paper with page-level references.
4. Compare two or more papers.
5. Generate a literature-review matrix.
6. Extract algorithms, datasets, experimental setups, metrics, limitations, and future work.
7. Identify explicitly reported research gaps.
8. Suggest potential research gaps inferred from multiple sources, clearly labelled as inference.
9. Search approved online academic sources.
10. Compare local research with newly found online sources.
11. Save findings and research notes to project memory.
12. Generate a research plan or experiment plan.
13. Produce structured academic reports and export them.
14. Recall previous project decisions and saved research findings.

### 3.2 Initial release scope

The first working APRA release should include:

- Local PDF ingestion.
- Reliable page/chunk metadata.
- Local hybrid retrieval (semantic plus keyword search).
- Evidence-first paper summaries.
- Multi-paper comparison.
- Source-preserving citation checks.
- Structured report generation.
- Project-specific memory.
- LangGraph orchestration of the five logical agent roles.
- Logs, status reporting, error handling, and resumable tasks.

### 3.3 Later scope

- Academic web search and metadata providers.
- DOI and author metadata enrichment.
- OCR and image/table extraction.
- Knowledge graph.
- Research trend analysis.
- Experiment and dataset assistant.
- Streamlit interface.
- DOCX/PDF/Markdown exports.
- Optional remote/cloud model integration with privacy controls.

### 3.4 Explicit non-goals for the first release

- Fully autonomous publication submission.
- Automatically making scientific claims without source evidence.
- Treating generated research-gap suggestions as confirmed gaps.
- Replacing expert review or reading the original paper.
- Guaranteeing that every PDF diagram, equation, table, or scan is understood.
- Running multiple large local models concurrently on limited hardware.

---

## 4. Five-Agent Architecture

### 4.1 Architecture principles

- Use five logical agent roles, not five unconstrained chatbots talking freely.
- Each agent must have a narrow responsibility, a typed input, a typed output, and a limited tool set.
- Use deterministic Python functions for operations requiring exactness.
- Pass structured state and evidence references between agents rather than repeatedly passing complete conversation histories.
- Preserve source provenance from ingestion to final report.
- Do not permit the report agent to invent citations.
- Do not permit a model to create source IDs.
- Limit loops and retries with explicit budgets.
- Store checkpoints and intermediate outputs so long tasks can resume.
- Use human approval for destructive actions, external submissions, or sensitive changes.

### 4.2 High-level workflow

```mermaid
flowchart TD
    U[User Request] --> C[Coordinator Agent]
    C --> O[Orchestrator Agent]
    O --> R[Retrieval Agent]
    R --> E[Evidence Store]
    E --> V[Citation and Evidence Agent]
    V --> O
    O --> G[Report Generation Agent]
    G --> V2[Final Claim and Citation Check]
    V2 --> Q{Quality Gate}
    Q -->|Pass| OUT[Final Report]
    Q -->|Needs Review| REVIEW[Manual Review / Targeted Retrieval]
    REVIEW --> O
    OUT --> M[Save to Research Library]
```

The Orchestrator controls the workflow and may call the other agents in sequence or in bounded parallel tasks. The Coordinator handles user-facing intent and task definition. These are separate responsibilities even if some early implementations use deterministic graph nodes rather than separate LLM calls.

---

## 5. Agent Specifications

## 5.1 Agent 1 — Coordinator Agent

### Purpose

Act as APRA's user-facing research lead. Understand what the user wants, determine the research task type, collect required constraints, create a high-level plan, and define what a successful result must contain.

### Responsibilities

- Interpret user requests.
- Classify the request: search, summarize, compare, literature review, research-gap analysis, experiment planning, memory recall, or report generation.
- Identify relevant project context and user preferences.
- Determine whether the task requires local PDFs, web sources, saved memory, or multiple source types.
- Identify missing essential information and ask a single focused clarification when necessary.
- Create a high-level research plan and acceptance criteria.
- Explain the planned operation and expected deliverable.
- Route the task to the Orchestrator.
- Return progress and final status to the user.

### Inputs

- User request.
- Current session and project identifiers.
- Relevant user/project memory.
- Available tools and source collections.
- User quality settings (FAST/DEEP, reasoning ON/OFF, local-only/web-enabled).

### Outputs

A structured `ResearchRequest` and `ResearchPlan` containing:

- `request_id`
- `project_id`
- `task_type`
- `user_question`
- `scope`
- `source_policy`
- `quality_mode`
- `reasoning_mode`
- `required_deliverables`
- `acceptance_criteria`
- `constraints`
- `priority`

### Tools

| Tool | Responsibility |
|---|---|
| `classify_research_intent` | Classify the user request into a known task type. |
| `get_project_context` | Retrieve relevant project metadata and instructions. |
| `recall_project_memory` | Retrieve saved project decisions and facts. |
| `list_available_sources` | Show available local collections and configured source providers. |
| `create_research_request` | Create a validated task request. |
| `ask_user_clarification` | Request a necessary missing input. |

The first implementation can implement these as deterministic functions and a small LLM classification call. The Coordinator should not retrieve or summarize large research documents itself.

### Must not do

- Generate final academic claims without evidence.
- Invent papers or citations.
- Perform long-running retrieval directly.
- Modify or delete research-library data without approval.

---

## 5.2 Agent 2 — Retrieval Agent

### Purpose

Find relevant research information from local PDFs, saved research records, and approved online sources. Return source-linked evidence rather than unsupported narrative answers.

### Responsibilities

- Ingest PDFs and extract text and metadata.
- Preserve paper identity, page number, section heading, chunk location, and extraction method.
- Search the local corpus using semantic and keyword retrieval.
- Apply filters by paper, author, year, topic, document type, or project.
- Merge and deduplicate search results.
- Rerank candidate passages.
- Retrieve exact source spans when requested by the Citation Agent.
- Discover relevant online papers from multiple configured academic providers and scholarly repositories.
- Search by topic, research question, Boolean query, synonyms, author, title, DOI, venue, publication year, and subject area.
- Apply inclusion/exclusion criteria and record the reason each candidate was retained or rejected.
- Rank candidate works using transparent relevance signals; do not equate citation count or venue prestige with scientific correctness.
- Resolve open-access locations and download legally accessible full text when permitted by the source and applicable licence.
- Store downloaded papers in the persistent APRA research library with original filename, canonical URL, DOI, licence/access metadata, retrieval date, file hash, and download status.
- Distinguish metadata-only, abstract-only, repository full-text, publisher full-text, and unavailable/paywalled records.
- Preserve the original downloaded file and its checksum; never silently overwrite a different version.
- Record retrieval coverage, search queries, provider, result counts, screening decisions, and search settings.

### Inputs

- Research query or a set of sub-questions.
- Source scope and project filters.
- Retrieval mode and result limits.
- Required evidence fields.

### Outputs

A list of `SourceDocument` and `EvidenceItem` records, plus retrieval metadata:

- Source identifiers.
- Exact filenames or URLs/DOIs.
- Page and chunk references for local PDFs.
- Exact extracted text spans.
- Retrieval scores and retrieval methods.
- Publication metadata where available.
- Extraction quality warnings.
- Coverage information.

### Tools

| Tool | Responsibility |
|---|---|
| `ingest_pdf` | Extract and register a local PDF. |
| `extract_pdf_metadata` | Read title, author, year, DOI, page count, and metadata. |
| `extract_pdf_pages` | Extract text from selected pages while retaining page numbers. |
| `extract_pdf_tables` | Extract supported PDF tables and retain page references. |
| `ocr_pdf_pages` | Optional OCR for scanned/image-only pages. |
| `chunk_document` | Split extracted content using section/page-aware rules. |
| `create_source_id` | Deterministically create unique source IDs in Python. |
| `embed_text` | Generate local vector embeddings. |
| `vector_search` | Retrieve semantically similar chunks from ChromaDB. |
| `keyword_search` | Retrieve exact-term matches through BM25 or an equivalent index. |
| `hybrid_search` | Combine vector and keyword results. |
| `rerank_results` | Rerank candidates using a cross-encoder or configured lightweight method. |
| `get_source_span` | Retrieve the exact original passage for a source ID. |
| `search_crossref` | Retrieve DOI and bibliographic metadata. |
| `search_openalex` | Discover academic works and metadata. |
| `search_semantic_scholar` | Discover papers and citation metadata where access is available. |
| `search_arxiv` | Discover preprints and retrieve their metadata and permitted full-text files. |
| `search_wikipedia` | Retrieve background explanations and terminology for orientation; not a substitute for scholarly evidence. |
| `search_repository` | Search configured institutional or subject repositories. |
| `expand_query` | Generate synonyms, related terms, and Boolean query variants. |
| `deduplicate_works` | Deduplicate candidate records by DOI and normalized bibliographic metadata. |
| `screen_candidate_paper` | Apply user-approved inclusion/exclusion criteria with a recorded reason. |
| `rank_candidate_papers` | Rank relevance using title, abstract, topic match, year, and other transparent signals. |
| `resolve_open_access_location` | Find a legal full-text location when one is available. |
| `download_open_access_paper` | Download a permitted PDF and preserve its source and licence metadata. |
| `register_library_paper` | Store bibliographic record, file hash, access status, and library path. |
| `web_search` | Search approved general web sources. |
| `fetch_source` | Fetch an allowed URL and retain retrieval time and URL. |

### Must not do

- Generate source IDs inside an LLM prompt and trust the generated IDs.
- Claim to have read full text when only an abstract was retrieved.
- Mix passages from different papers without preserving each passage's source identity.
- Change source metadata during summarization.
- Treat vector similarity as proof of factual support.

---

## 5.3 Agent 3 — Orchestrator Agent

### Purpose

Manage execution of a research workflow. It controls which agent runs, in what order, with which inputs, and what happens when an operation fails or requires more evidence.

### Responsibilities

- Convert the Coordinator's plan into executable tasks.
- Create a dependency-aware task graph.
- Dispatch tasks to the correct agents.
- Decide which tasks can run sequentially or in bounded parallelism.
- Manage timeouts, retries, token budgets, and context limits.
- Manage task progress and intermediate results for every agent and every significant subroutine/tool call.
- Observe task start, completion, failure, timeout, retry, skip, and human-review states.
- Validate each subroutine's output against its declared schema before allowing the next dependent task to run.
- Track per-stage elapsed time, call counts, token/context budgets, downloaded files, processed papers, and error details.
- Ensure each long-running operation is idempotent or has a safe resume strategy.
- Check whether required outputs are present before moving to the next stage.
- Route unsupported claims back to Retrieval for targeted evidence.
- Route citation and quality failures to a manual-review state when necessary.
- Save state and checkpoint long-running workflows.
- Resume interrupted jobs without repeating completed work unnecessarily.
- Enforce maximum retry counts and prevent infinite loops.
- Return an execution summary to the Coordinator.

### Inputs

- `ResearchPlan`.
- Agent availability and tool configuration.
- Quality settings and resource limits.
- Existing checkpoints and cached evidence.

### Outputs

- Execution trace.
- Task statuses.
- Intermediate artifact references.
- Retry and failure information.
- Final workflow status.
- Human-review requirements.

### Tools / services

| Tool or service | Responsibility |
|---|---|
| `build_task_dag` | Build a dependency graph from the research plan. |
| `dispatch_agent_task` | Invoke the selected agent or subgraph. |
| `check_task_status` | Check task completion and required outputs. |
| `save_checkpoint` | Persist workflow state. |
| `resume_checkpoint` | Resume an interrupted workflow. |
| `retry_task` | Retry a bounded failed task. |
| `split_task` | Split an oversized task into smaller units. |
| `merge_task_outputs` | Merge validated structured outputs. |
| `enforce_resource_budget` | Enforce context, token, concurrency, and memory limits. |
| `request_human_review` | Pause the workflow for user approval or correction. |
| `record_execution_event` | Log stage transitions and errors. |
| `monitor_subroutine` | Observe an agent tool/subroutine and validate its completion state. |
| `validate_agent_output` | Validate required fields, identifiers, and output contracts. |
| `emit_progress_event` | Send progress updates to the terminal/UI. |
| `cache_task_artifact` | Persist reusable intermediate output and prevent unnecessary recomputation. |
| `cancel_or_pause_workflow` | Pause or cancel work safely when requested. |

### Must not do

- Silently change reasoning settings or quality mode.
- Repeat completed expensive tasks when a valid checkpoint exists.
- Retry indefinitely.
- Pass entire raw PDFs or complete conversation histories between agents when source references will suffice.
- Mark a task successful solely because an LLM returned non-empty text.

### Design note

The Orchestrator should primarily be deterministic LangGraph workflow logic. It may use an LLM for task decomposition in later versions, but scheduling, retries, state transitions, budgets, and validation should remain controlled by Python code.

---

## 5.4 Agent 4 — Citation and Evidence Agent

### Purpose

Protect factual reliability and provenance. Every important factual statement in a report must be traceable to the correct original source and passage.

### Responsibilities

- Receive structured claims and their proposed source IDs.
- Split compound claims into atomic factual claims.
- Resolve source IDs against the canonical source registry.
- Retrieve the exact original source spans.
- Check whether the cited passage supports the claim.
- Check paper identity, page number, URL, DOI, and source metadata.
- Detect citations attached to the wrong paper.
- Identify unsupported, partially supported, contradictory, or unverifiable statements.
- Distinguish direct author statements from model inference.
- Verify numerical values, metrics, dataset names, algorithms, and dates carefully.
- Return a claim-level audit with evidence excerpts.
- Request additional retrieval when a claim may be supportable from another indexed passage.

### Inputs

- Structured claims from the Report Agent.
- Canonical source registry.
- Original evidence spans.
- Citation policy and verification thresholds.

### Outputs

A `VerificationResult` for each claim:

- `claim_id`
- `claim_text`
- `source_ids`
- `status`: `SUPPORTED`, `PARTIALLY_SUPPORTED`, `UNSUPPORTED`, `CONTRADICTED`, or `NOT_VERIFIABLE`
- `supporting_spans`
- `explanation`
- `confidence` (optional and explicitly non-probabilistic unless calibrated)
- `requires_manual_review`

### Tools

| Tool | Responsibility |
|---|---|
| `decompose_claims` | Split a report into atomic factual claims. |
| `resolve_source_id` | Resolve a source ID from the canonical registry. |
| `fetch_original_evidence` | Fetch the exact stored source passage. |
| `validate_paper_identity` | Check that source and citation refer to the same paper. |
| `validate_page_reference` | Check page metadata against the original source record. |
| `validate_doi_or_url` | Check bibliographic identifier or URL metadata. |
| `check_claim_support` | Compare one claim with a small set of source spans. |
| `detect_cross_paper_attribution` | Detect claims whose citations belong to a different paper. |
| `detect_unsupported_metrics` | Flag invented or unsupported numbers and metrics. |
| `record_verification_result` | Save the audit result. |
| `request_targeted_retrieval` | Ask Retrieval for additional evidence. |

### Non-negotiable provenance rule

**Source IDs are created and stored by Python before any LLM analysis.** The model may refer to supplied IDs, but it cannot create, repair, guess, renumber, or reassign them.

If the model omits a source ID, Python must not attach an ID merely because it was the only source in the input. The system may retain the source association at the record level, but a generated claim can only cite a source when a deterministic mapping or an explicit validated relation exists.

### Evidence-quality gate

The final report must not be labelled verified when:

- A cited source cannot be resolved.
- A paper or page reference is mismatched.
- A key factual claim is unsupported or contradicted.
- A metric lacks a matching evidence span.
- A source is an abstract or metadata record but is presented as full-text evidence.

The gate should report the counts and list the reasons for failure. It should not conceal failed checks.

---

## 5.5 Agent 5 — Report Generation Agent

### Purpose

Act as APRA's dedicated academic document architect, editor, and report-production agent. It transforms a validated research dossier into the exact deliverable requested by the user and is responsible for both intellectual structure and professional document presentation.

The Report Agent is not merely a text summarizer. It must be capable of planning, creating, editing, formatting, validating, and exporting complete Word documents. It must support APRA's built-in academic styles and user-supplied DOCX templates.

### Responsibilities

#### Research content and structure

- Generate structured single-paper summaries, multi-paper comparisons, literature reviews, systematic/scoping review drafts, research-gap reports, methodology comparisons, experiment plans, project proposals, and technical reports.
- Convert evidence dossiers and verified claims into a coherent report outline before drafting.
- Follow user-specified section order, word limits, tone, citation style, table requirements, and institutional/project template requirements.
- Keep factual claims linked to validated source IDs and verification results.
- Distinguish reported findings, synthesis across sources, and APRA-generated recommendations.
- Create literature matrices and structured result tables from extracted evidence.
- Ask the Citation Agent to verify report claims before final export.

#### User-provided Word templates

- Accept a user-provided `.docx` template or a previously approved APRA template.
- Inspect the template before writing: page size, orientation, margins, section breaks, columns, styles, fonts, font sizes, paragraph spacing, line spacing, heading hierarchy, table styles, borders, header/footer content, page numbering, captions, and available placeholders.
- Build a `TemplateProfile` that records the template's formatting rules and reusable components.
- Preserve the template as an immutable original. Create a working copy for each report.
- Map APRA report sections to the template's named Word styles rather than applying arbitrary formatting to every paragraph.
- Preserve institutional title pages, logos, headers, footers, section numbering, page layout, and existing boilerplate wherever possible.
- If the template is ambiguous or contains unsupported objects, report the limitation and request a user decision rather than silently destroying formatting.
- Allow the user to save approved template profiles for reuse.

#### Professional Word document production

The Report Agent must support the following document capabilities, subject to the renderer's implementation limits:

- Create a new DOCX document or populate/edit a copy of an existing DOCX template.
- Set page size, portrait/landscape orientation, margins, gutter, page borders, and section breaks.
- Apply document themes and named styles for Normal, Title, Subtitle, Heading 1/2/3, captions, quotations, references, and table text.
- Set font family, font size, bold, italic, underline, font colour, paragraph alignment, indentation, line spacing, and before/after paragraph spacing.
- Apply paragraph keep-with-next, keep-lines-together, and page-break-before where appropriate.
- Create native editable Word tables with specified column widths, row heights where supported, alignment, cell margins, borders, shading, header-row repetition, vertical alignment, and controlled row splitting.
- Add table captions, figure captions, numbering, source notes, and cross-reference labels.
- Add page headers, footers, page numbers, document title, project name, and version/date fields.
- Create a table of contents and lists of figures/tables using Word fields where supported; note that fields may require Word/LibreOffice to update when the document is opened or rendered.
- Insert citations and a formatted reference list using validated bibliographic metadata.
- Insert diagrams, flowcharts, architecture charts, plots, and images with captions, alternative text where supported, and source notes.
- Generate an appendix, glossary, abbreviation list, and bibliography when requested.
- Save DOCX and optionally render a PDF preview for layout inspection.

#### Tables, flowcharts, and visual material

- Create literature review matrices and comparison tables as native Word tables where possible.
- Generate process flowcharts and architecture diagrams from structured graph specifications.
- Generate charts only from actual numeric data extracted from sources or supplied by the user. Never invent data for a chart.
- Record figure/table titles, numbering, source citations, and placement in the report plan.
- Prefer editable native Word tables for tabular content. Diagrams may initially be inserted as high-resolution SVG/PNG images; they must be clearly labelled as images rather than editable Word shapes.

#### Quality assurance

- Re-open the generated DOCX and inspect paragraphs, tables, sections, citations, and expected headings.
- Check for missing template placeholders, empty sections, duplicate headings, orphaned captions, and references with unresolved source IDs.
- If a rendering engine is available, convert the DOCX to PDF and inspect page overflow, table clipping, blank pages, header/footer collisions, and image sizing.
- Keep the source DOCX, rendered PDF, document specification, source manifest, and QA report as separate artifacts.
- Do not state that formatting has been visually verified unless a render-and-inspection step actually ran.

### Inputs

- Validated evidence dossier and `VerificationResult` records.
- `ResearchRequest` and accepted `ResearchPlan`.
- User's required report type, target audience, word limit, citation style, and output formats.
- Optional user-supplied DOCX template and sample report.
- Optional `TemplateProfile` and APRA style preset.
- Tables, chart data, flowchart/diagram specifications, and source manifest.

### Outputs

A structured `ResearchReport` plus document artifacts:

- `report_id`, `request_id`, and `project_id`.
- Report title, abstract/executive summary, outline, sections, and subsections.
- Tables, figures, diagrams, captions, and cross-reference metadata.
- Claim-to-source mapping and citation list.
- Verification and coverage summaries.
- `TemplateProfile` used and formatting decisions.
- DOCX output path, optional PDF output path, and optional Markdown/CSV outputs.
- Document QA status and unresolved formatting warnings.

### Report Agent tools

| Tool | Responsibility |
|---|---|
| `create_report_spec` | Convert the user's requested deliverable into a typed document specification. |
| `build_report_outline` | Generate the section hierarchy and target content for each section. |
| `inspect_docx_template` | Read a supplied DOCX template and extract its structural/formatting profile. |
| `create_template_profile` | Save template styles, page setup, headers/footers, table styles, and placeholders. |
| `map_report_to_template` | Map report sections to existing template styles and locations. |
| `build_literature_matrix` | Create structured paper-comparison data for a native Word table. |
| `build_native_table` | Produce a formatted, editable Word table from structured data. |
| `generate_flowchart_spec` | Create a typed node/edge specification for a process or architecture diagram. |
| `render_flowchart` | Render the graph to SVG/PNG or a supported editable representation. |
| `generate_chart` | Create plots from verified numeric data. |
| `insert_figure_and_caption` | Insert visual material and its caption/source note. |
| `apply_docx_styles` | Apply named styles and paragraph/run formatting. |
| `apply_page_layout` | Set page size, orientation, margins, borders, and section settings. |
| `build_headers_footers` | Populate headers, footers, and page-number fields. |
| `insert_table_of_contents` | Add a TOC field and heading hierarchy. |
| `insert_citations_and_references` | Render validated citations and a reference list. |
| `render_docx` | Create the DOCX using the document renderer. |
| `render_pdf_preview` | Convert DOCX to PDF when a supported renderer is available. |
| `inspect_generated_document` | Check expected structure, tables, references, and layout warnings. |
| `save_report_bundle` | Save DOCX/PDF, structured report, source manifest, and QA metadata. |

### Must not do

- Invent authors, titles, publication dates, DOI values, algorithms, datasets, metrics, page numbers, quotations, or citations.
- Insert an unverified claim as a fact merely because it improves the narrative.
- Change or overwrite the user's original template.
- Silently replace template fonts, margins, logos, numbering, headers, or tables with APRA defaults.
- Claim that a chart is evidence-based unless its numeric input is traceable to source evidence or user-provided data.
- Mark a document as template-compliant unless the structural and formatting checks that are available have passed.
- Claim visual/layout verification unless a rendered preview has actually been inspected.

### Internal design: Report Agent versus document renderer

The Report Agent should decide **what the report must say and how the report should be structured**. Deterministic document tools should decide **how to create the DOCX with exact formatting**. The agent must not contain hundreds of lines of low-level `python-docx` formatting code. It should call reusable document-rendering tools and validate their outputs.

---

## 6. Agent Responsibilities and Handoff Summary

| Agent | Main question answered | Main output | Primary tools |
|---|---|---|---|
| Coordinator | What does the user need? | Validated research request and high-level plan | Intent classification, project context, memory retrieval |
| Retrieval | What evidence is available? | Source-linked evidence records | PDF ingestion, vector search, keyword search, reranking, web search |
| Orchestrator | What runs next and how? | Controlled execution state and task results | Dispatch, checkpoint, retry, budget, merge, human review |
| Citation and Evidence | Does each claim match its source? | Claim-level verification records | Source resolver, span lookup, citation checks, support audit |
| Report Generation | What should the report say, and how must it be presented? | Validated report plus professionally formatted DOCX/PDF and source manifest | Report planning, template inspector, DOCX renderer, Word tables, flowcharts, charts, citations, document QA, exporters |

---

## 7. Core Data Contracts

All inter-agent communication should use validated structured models. Pydantic models are recommended for runtime validation; `TypedDict` can be used for LangGraph state where appropriate.

### 7.1 ResearchRequest

```python
class ResearchRequest:
    request_id: str
    project_id: str
    user_question: str
    task_type: str
    source_scope: list[str]
    quality_mode: str       # FAST or DEEP
    reasoning_mode: bool
    local_only: bool
    required_deliverables: list[str]
    constraints: dict
    acceptance_criteria: list[str]
```

### 7.2 SourceDocument

```python
class SourceDocument:
    document_id: str
    source_type: str        # local_pdf, web_page, academic_record
    title: str | None
    filename: str | None
    canonical_url: str | None
    doi: str | None
    authors: list[str]
    publication_year: int | None
    page_count: int | None
    full_text_available: bool
    extraction_status: str
    metadata: dict
```

### 7.3 EvidenceItem

```python
class EvidenceItem:
    source_id: str
    document_id: str
    project_id: str
    page_number: int | None
    chunk_index: int | None
    section_heading: str | None
    text: str
    character_start: int | None
    character_end: int | None
    extraction_method: str
    retrieval_methods: list[str]
    retrieval_score: float | None
    created_at: str
```

### 7.4 ResearchFinding

```python
class ResearchFinding:
    finding_id: str
    project_id: str
    topic: str
    finding_type: str
    statement: str
    source_ids: list[str]
    reported_or_inferred: str  # reported or inferred
    limitations: list[str]
    verification_status: str
```

### 7.5 Claim and VerificationResult

```python
class Claim:
    claim_id: str
    text: str
    claim_type: str
    source_ids: list[str]
    paper_ids: list[str]
    is_numerical: bool
    is_comparative: bool

class VerificationResult:
    claim_id: str
    status: str
    source_ids_checked: list[str]
    evidence_excerpts: list[str]
    explanation: str
    requires_manual_review: bool
```

### 7.6 ResearchReport

```python
class ResearchReport:
    report_id: str
    request_id: str
    project_id: str
    report_type: str
    title: str
    sections: list[dict]
    source_ids_used: list[str]
    verification_summary: dict
    coverage_summary: dict
    warnings: list[str]
    created_at: str
    output_paths: list[str]
```

---

## 8. Source Identity and Citation Provenance

### 8.1 Source ID creation

Source IDs must be created deterministically during ingestion or evidence registration, never by the LLM.

Recommended format:

`SRC-{DOCUMENT_ID}-{PAGE}-{CHUNK}-{SPAN}`

Example:

`SRC-DOC7F2A-P0005-C0012-SPAN01`

The canonical source registry must map every source ID to:

- Document ID.
- Original filename or URL.
- Page number (for local PDFs).
- Chunk index.
- Exact text span.
- Extraction version.
- Hash of the source text.
- Creation timestamp.

### 8.2 Citation rendering

The model should work with source IDs such as `[SRC-DOC7F2A-P0005-C0012-SPAN01]`.

Python resolves the ID to the human-readable citation, for example:

`[2026-AdvancedNetwork.pdf, Page 5]`

The report renderer must resolve citations using the registry. It must not infer filenames or page numbers from nearby text.

### 8.3 Cross-paper citation protection

Every report claim must carry a list of source IDs. The renderer must verify that each source ID belongs to the document/paper shown in the relevant comparison-table column. Cross-paper claims must explicitly cite the sources from each compared paper.

### 8.4 Citation audit granularity

- Split compound sentences into atomic claims.
- Check each claim separately.
- Verify numerical claims separately from explanatory claims.
- Verify paper identity and page metadata deterministically.
- Use LLM semantic support checks only after the deterministic identity checks pass.
- Preserve the original claim and original source span in the audit log.

---

## 9. Retrieval and RAG Design

### 9.1 Ingestion pipeline

1. Register the file and compute a content hash.
2. Extract PDF metadata.
3. Extract text page by page using PyMuPDF.
4. Detect empty or low-text pages.
5. Optionally run OCR on scanned pages.
6. Extract tables where supported.
7. Preserve headings and page boundaries.
8. Split text into bounded semantic chunks.
9. Assign deterministic document, chunk, and source IDs.
10. Generate embeddings.
11. Store embeddings in ChromaDB.
12. Store canonical metadata and evidence text in SQLite or another persistent metadata store.
13. Record extraction coverage and warnings.

### 9.2 Chunking strategy

- Prefer section-aware and paragraph-aware chunking over arbitrary character slicing.
- Preserve page boundaries and heading metadata.
- Use token-aware chunk size limits based on the target model context.
- Apply overlap only where it helps preserve continuity.
- Do not merge chunks from different papers.
- Keep tables and captions in dedicated records where possible.
- Record the original page and character offsets.

The initial 350-character chunk size was a small-input workaround for embedding context limits. It should be benchmarked and replaced with a token-aware strategy after stable ingestion tests.

### 9.3 Hybrid retrieval

Use both:

- Dense semantic retrieval from ChromaDB.
- Sparse keyword retrieval (BM25 or equivalent).

Combine the results using a defined method such as reciprocal-rank fusion, then rerank the top candidates.

### 9.4 Reranking

Reranking should improve candidate relevance before sending passages to an LLM. The reranker must not alter source identity or evidence text.

### 9.5 Retrieval result fields

Every retrieved passage should include:

- `source_id`
- `document_id`
- `filename` or URL
- `page_number`
- `chunk_index`
- `section_heading`
- `text`
- `vector_score`
- `keyword_score`
- `rerank_score`
- `retrieval_method`

### 9.6 Coverage reporting

Report at least these separate coverage measures:

- Indexed chunks available.
- Chunks selected for a FAST task.
- Chunks actually processed by a DEEP task.
- Chunks that produced a valid evidence result.
- Chunks retained in the final evidence dossier.
- Sources used in the final report.

Processing 100% of indexed chunks does not mean that 100% of their information appears in the report. These values must never be conflated.

---

## 10. Research Workflows

### 10.1 Single-paper summary

1. Coordinator classifies the request as `paper_summary`.
2. Orchestrator identifies the paper and checks its index status.
3. Retrieval obtains the relevant paper chunks.
4. Retrieval creates or loads structured source-linked evidence.
5. Report Agent drafts a structured summary from evidence records.
6. Citation Agent audits each factual claim.
7. Unsupported claims are removed, revised, or marked for review.
8. Report Agent renders the final summary.
9. Orchestrator stores the report and audit metadata.

Required sections:

- Bibliographic information.
- Research objective.
- Problem statement.
- Proposed methodology.
- Algorithms and techniques.
- Dataset and experimental setup.
- Results and performance metrics.
- Advantages.
- Limitations.
- Future work.
- Conclusion.

Missing information must be labelled `Not reported in the retrieved evidence`. Do not infer that a paper has no limitations simply because the retrieved passages do not mention them.

### 10.2 Multi-paper comparison

1. Coordinator identifies papers and comparison dimensions.
2. Orchestrator creates one independent analysis task per paper.
3. Retrieval loads evidence for each paper separately.
4. Report Agent creates a structured dossier for each paper.
5. Citation Agent verifies each dossier before comparison.
6. Orchestrator creates a comparison dataset from validated dossiers only.
7. Report Agent compares corresponding fields across papers.
8. Citation Agent checks every comparative claim and paper attribution.
9. Report Agent produces the comparison matrix and cross-paper analysis.
10. Quality gate checks source support and coverage.
11. Report is saved with audit details.

Never compare a paper's algorithm with another paper's results as though they belong to the same work.

### 10.3 Literature review

1. Define the topic, date range, and inclusion criteria.
2. Search local papers and configured online sources.
3. Deduplicate by DOI, title, and metadata similarity.
4. Record source availability (metadata, abstract, full text).
5. Extract comparable findings from each paper.
6. Group papers by topic, method, dataset, or research direction.
7. Build a literature matrix.
8. Identify themes, differences, and limitations.
9. Verify each factual claim.
10. Generate the literature review with a reference list.

### 10.4 Research-gap analysis

The output must distinguish:

- **Author-reported gap:** explicitly stated by the paper's authors.
- **Evidence-based synthesis:** an issue supported by multiple papers but not explicitly labelled a gap by authors.
- **Potential inferred gap:** an APRA-generated hypothesis requiring human review and further literature search.

For each proposed gap, include supporting papers, source IDs, evidence spans, counter-evidence, and a confidence/uncertainty note.

### 10.5 Experiment planning

1. Retrieve relevant methodologies and datasets.
2. Extract features, algorithms, baselines, and metrics.
3. Identify the experimental constraints of the user's project.
4. Suggest a reproducible experiment plan.
5. Identify required data, tools, and measurements.
6. Separate paper-reported methods from proposed new experiments.
7. Save the plan to project memory.

---

## 11. LangGraph Workflow Design

### 11.1 Recommended graph structure

Implement one top-level LangGraph graph with subgraphs or nodes for each logical agent.

```mermaid
flowchart TD
    START([START]) --> COORD[Coordinator]
    COORD --> PLAN[Validate Research Plan]
    PLAN --> ORCH[Orchestrator]
    ORCH --> ROUTE{Task Type}
    ROUTE --> RETRIEVE[Retrieval Subgraph]
    RETRIEVE --> EVIDENCE[Evidence Dossier]
    EVIDENCE --> CITE[Initial Citation and Evidence Check]
    CITE --> GATE{Evidence Ready?}
    GATE -->|No| TARGET[Targeted Retrieval]
    TARGET --> CITE
    GATE -->|Yes| REPORT[Report Generation]
    REPORT --> FINALCHECK[Final Claim Verification]
    FINALCHECK --> QUALITY{Quality Gate}
    QUALITY -->|Pass| SAVE[Save Report]
    QUALITY -->|Review| HUMAN[Human Review]
    HUMAN --> ORCH
    SAVE --> END([END])
```

### 11.2 State management

Recommended shared state fields:

- `request_id`
- `project_id`
- `thread_id`
- `user_request`
- `task_type`
- `research_plan`
- `quality_mode`
- `reasoning_mode`
- `source_scope`
- `document_ids`
- `retrieval_queries`
- `retrieved_source_ids`
- `evidence_item_ids`
- `paper_dossiers`
- `draft_claims`
- `verification_results`
- `report_artifact_id`
- `coverage_metrics`
- `task_status`
- `retry_count`
- `error_records`
- `human_review_required`

Avoid placing all full PDF text or all evidence blocks into the shared graph state. Store large artifacts in the database/filesystem and pass references and bounded summaries through the graph.

### 11.3 Conditional routing

- Route to retrieval based on task type and source scope.
- Route to targeted retrieval only for claims with a plausible missing evidence path.
- Route to manual review when required evidence cannot be established.
- Stop retries after a configured maximum.
- Stop report generation if required source metadata is invalid.
- Stop final delivery if the quality gate fails, unless the user explicitly requests an unverified draft clearly labelled as such.

### 11.4 Checkpointing and resumability

Use LangGraph checkpointing for graph state and durable task records for long jobs. A resumed task should reuse completed evidence extraction and verification results where source hashes and pipeline versions match.

---

## 12. Memory Architecture

APRA should maintain separate memory categories.

### 12.1 Conversation memory

- Current conversation messages.
- Thread-level interaction context.
- Short-lived task state.

### 12.2 User preference memory

- Preferred report style.
- Preferred language and formatting.
- Default quality settings.
- Research interests.

### 12.3 Project memory

- Project objectives.
- Project scope.
- Architecture decisions.
- Technologies and versions.
- Implementation decisions.
- Experiment plans and status.

### 12.4 Research memory

- Saved research findings.
- Paper summaries.
- Research questions.
- Verified citations.
- Research-gap hypotheses.
- Literature-review notes.

### 12.5 Memory rules

- Store source IDs with research facts.
- Do not store unsupported model-generated claims as verified facts.
- Distinguish user-provided facts from AI-generated hypotheses.
- Support update, correction, and deletion.
- Avoid duplicate memory records.
- Preserve the source and timestamp for every saved research finding.

---

## 13. FAST and DEEP Modes

Quality mode and reasoning mode are independent settings.

### 13.1 FAST mode

Purpose: Quick exploration and preliminary research.

- Use a smaller number of relevant passages.
- Use bounded evidence extraction.
- Use compact report sections.
- Preserve citations and basic source checks.
- Display the percentage of indexed chunks processed.
- Label the result as exploratory when coverage is low.

FAST mode must never be labelled comprehensive.

### 13.2 DEEP mode

Purpose: Broad and detailed research analysis.

- Process all indexed text chunks or a clearly defined complete source scope.
- Use small sequential batches.
- Preserve source IDs and metadata at every stage.
- Store intermediate evidence records on disk.
- Consolidate hierarchically without losing provenance.
- Generate per-paper dossiers before cross-paper comparison.
- Compare equivalent fields across papers.
- Verify individual claims against original source spans.
- Record extraction, processing, and report coverage separately.
- Allow long-running tasks to resume from checkpoints.

DEEP mode must not place all paper chunks into one prompt. All summarization and comparison steps must be bounded by measured token budgets.

### 13.3 Reasoning mode

Reasoning ON/OFF is a separate user-controlled setting.

- The selected setting must be recorded in the task metadata.
- The Orchestrator must not silently change it.
- If a generation fails, the system may split the task, reduce input size, or request a retry using the same setting.
- A different reasoning setting requires an explicit user choice or a clearly defined user-approved policy.
- The report should record which mode was used.

### 13.4 Resource policy

- Do not run multiple large local model instances simultaneously.
- Use sequential batches on the initial 8 GB RAM system.
- Make context size, batch size, and output-token limits configurable.
- Distinguish context length from generated-token budget.
- Log prompt token estimates and generation metadata where available.
- Cache valid intermediate outputs to avoid repeated model calls.

---

## 14. Report Types and Output Requirements

### 14.1 Single-paper summary

- Bibliographic information.
- Objective and problem.
- Methodology and architecture.
- Algorithms and technical methods.
- Dataset and experimental setup.
- Results and metrics.
- Advantages and limitations.
- Future work.
- Conclusion.
- Source and page citations.
- Coverage and verification status.

### 14.2 Multi-paper comparison

- Comparison matrix with one column per paper.
- Research objective.
- Problem addressed.
- Methodology.
- Algorithms.
- Dataset.
- Evaluation metrics.
- Results.
- Advantages.
- Limitations.
- Common approaches.
- Methodological differences.
- Reported research gaps.
- Potential inferred gaps.
- Relevance to the user's project.
- Source references for each factual claim.

### 14.3 Literature review

- Topic and scope.
- Search methodology and date.
- Inclusion/exclusion criteria.
- Paper summary matrix.
- Thematic synthesis.
- Methodology comparison.
- Findings and disagreements.
- Limitations in the literature.
- Research gaps.
- References.

### 14.4 Experiment plan

- Research question.
- Hypothesis (if applicable).
- Dataset and data provenance.
- Features.
- Preprocessing.
- Algorithms.
- Baselines.
- Train/validation/test strategy.
- Metrics.
- Reproducibility details.
- Expected risks and limitations.

### 14.5 Output formats

- Markdown for editable research notes.
- DOCX for academic drafts.
- PDF for finalized reports.
- CSV/XLSX for literature matrices and extracted metrics.
- JSON for structured internal artifacts and inter-agent communication.

---

## 15. Academic Evidence and Quality Policy

### 15.1 Evidence hierarchy

Prefer:

1. Original full-text paper passage.
2. Official publisher or repository full text.
3. Official abstract or metadata record.
4. Reputable secondary source.
5. General web source.

The report must identify the evidence type and must not imply that an abstract is a full-text review.

### 15.2 Claim support labels

- `SUPPORTED`: The cited passage directly supports the claim.
- `PARTIALLY_SUPPORTED`: Some elements are supported, but the claim is broader or more specific than the evidence.
- `UNSUPPORTED`: The cited passage does not support the claim.
- `CONTRADICTED`: The cited evidence conflicts with the claim.
- `NOT_VERIFIABLE`: The source or passage cannot be checked.

### 15.3 Report gate

A report should be classified as:

- `VERIFIED_DRAFT`: Required claims passed the configured checks, with remaining limitations clearly disclosed.
- `REVIEW_REQUIRED`: Partially supported claims or unresolved citation issues remain.
- `REJECTED`: Major unsupported claims, citation mismatches, or source-provenance failures remain.

Thresholds should be configurable and tested against human-labelled examples. Do not use a high pass percentage to conceal a single critical unsupported metric or paper attribution.

### 15.4 Numerical and comparative claims

For every number, record:

- Exact value and unit.
- Paper and page.
- Test conditions.
- Dataset or traffic setup.
- Metric definition.
- Whether the number is author-reported or calculated.

Do not rank papers by performance when datasets, hardware, metrics, or experimental conditions are not comparable.

---

## 16. Web and Academic Research Integration

Potential providers and services:

- Crossref for DOI and bibliographic metadata.
- OpenAlex for scholarly discovery and relationships.
- Semantic Scholar for paper discovery and citation metadata where available.
- Publisher and institutional repositories for full text where access is permitted.
- General web search for official documentation and technical sources.

Requirements:

- Store provider, retrieval date, canonical URL, DOI, and access status.
- Respect licensing, robots policies, API terms, and copyright restrictions.
- Do not bypass access controls.
- Deduplicate records using DOI and normalized title/author metadata.
- Mark missing full text clearly.
- Distinguish the paper's publication date from the web page retrieval date.

---

## 17. Proposed Project Folder Structure

The repository should be organized by **agent responsibility, reusable capability, and infrastructure layer**. Agent modules should contain agent-specific policies, prompts, state adapters, and tool registration. Low-level tool implementations should live in reusable capability modules, not be copied into agent files.

```text
APRA/
│
├── main.py
├── config.py
├── README.md
├── pyproject.toml
├── .env.example
├── .gitignore
│
├── apra/
│   ├── __init__.py
│   │
│   ├── agents/
│   │   ├── coordinator_agent.py
│   │   ├── retrieval_agent.py
│   │   ├── orchestrator_agent.py
│   │   ├── citation_agent.py
│   │   └── report_agent.py
│   │
│   ├── graph/
│   │   ├── state.py
│   │   ├── nodes.py
│   │   ├── routing.py
│   │   ├── workflow.py
│   │   ├── subgraphs.py
│   │   └── checkpoints.py
│   │
│   ├── tools/
│   │   ├── discovery/
│   │   │   ├── query_planner.py
│   │   │   ├── openalex_client.py
│   │   │   ├── crossref_client.py
│   │   │   ├── semantic_scholar_client.py
│   │   │   ├── arxiv_client.py
│   │   │   ├── repository_search.py
│   │   │   ├── deduplication.py
│   │   │   ├── screening.py
│   │   │   └── relevance_ranking.py
│   │   │
│   │   ├── acquisition/
│   │   │   ├── oa_resolver.py
│   │   │   ├── pdf_downloader.py
│   │   │   ├── licence_checker.py
│   │   │   ├── checksum.py
│   │   │   └── library_registration.py
│   │   │
│   │   ├── documents/
│   │   │   ├── pdf_loader.py
│   │   │   ├── pdf_metadata.py
│   │   │   ├── pdf_tables.py
│   │   │   ├── pdf_ocr.py
│   │   │   ├── docx_template_inspector.py
│   │   │   ├── docx_reader.py
│   │   │   ├── docx_renderer.py
│   │   │   ├── docx_styles.py
│   │   │   ├── docx_tables.py
│   │   │   ├── docx_headers_footers.py
│   │   │   ├── docx_fields.py
│   │   │   ├── docx_citations.py
│   │   │   ├── docx_qa.py
│   │   │   └── pdf_export.py
│   │   │
│   │   ├── visuals/
│   │   │   ├── flowchart_spec.py
│   │   │   ├── graphviz_renderer.py
│   │   │   ├── mermaid_renderer.py
│   │   │   ├── chart_generator.py
│   │   │   └── image_manager.py
│   │   │
│   │   ├── retrieval/
│   │   │   ├── chunking.py
│   │   │   ├── embeddings.py
│   │   │   ├── vector_search.py
│   │   │   ├── keyword_search.py
│   │   │   ├── hybrid_search.py
│   │   │   └── reranker.py
│   │   │
│   │   ├── evidence/
│   │   │   ├── source_registry.py
│   │   │   ├── evidence_store.py
│   │   │   ├── claim_parser.py
│   │   │   └── provenance.py
│   │   │
│   │   └── memory/
│   │       ├── conversation_memory.py
│   │       ├── project_memory.py
│   │       └── research_memory.py
│   │
│   ├── services/
│   │   ├── llm_service.py
│   │   ├── embedding_service.py
│   │   ├── paper_library_service.py
│   │   ├── report_service.py
│   │   ├── template_service.py
│   │   ├── workflow_service.py
│   │   └── notification_service.py
│   │
│   ├── verification/
│   │   ├── claim_verifier.py
│   │   ├── citation_validator.py
│   │   ├── attribution_check.py
│   │   └── quality_gate.py
│   │
│   ├── reports/
│   │   ├── schemas.py
│   │   ├── outline_builder.py
│   │   ├── summary_builder.py
│   │   ├── comparison_builder.py
│   │   ├── literature_review_builder.py
│   │   ├── research_gap_builder.py
│   │   └── experiment_plan_builder.py
│   │
│   ├── schemas/
│   │   ├── requests.py
│   │   ├── sources.py
│   │   ├── evidence.py
│   │   ├── claims.py
│   │   ├── tasks.py
│   │   ├── templates.py
│   │   └── reports.py
│   │
│   ├── storage/
│   │   ├── sqlite_store.py
│   │   ├── chroma_store.py
│   │   ├── file_store.py
│   │   └── artifact_store.py
│   │
│   └── ui/
│       └── streamlit_app.py
│
├── data/
│   ├── apra.sqlite
│   ├── memory.sqlite
│   ├── checkpoints.sqlite
│   ├── source_registry.sqlite
│   └── chroma_db/
│
├── research_library/
│   ├── papers/
│   ├── metadata/
│   ├── extracted_text/
│   ├── evidence_dossiers/
│   └── manifests/
│
├── templates/
│   ├── user_templates/
│   ├── apra_templates/
│   └── template_profiles/
│
├── outputs/
│   ├── reports/
│   ├── docx/
│   ├── pdf/
│   ├── tables/
│   ├── diagrams/
│   └── qa_reports/
│
├── logs/
│
└── tests/
    ├── test_discovery.py
    ├── test_download_policy.py
    ├── test_ingestion.py
    ├── test_retrieval.py
    ├── test_source_registry.py
    ├── test_claim_verification.py
    ├── test_docx_template_inspection.py
    ├── test_docx_rendering.py
    ├── test_tables_and_diagrams.py
    ├── test_comparison.py
    ├── test_quality_gate.py
    └── test_graph_workflow.py
```

### Folder ownership rules

- `agents/` contains agent-level prompts, decision logic, node wrappers, and tool registration. It should not contain large low-level implementations.
- `tools/` contains reusable, testable functions grouped by capability. A tool may be registered with one or more agents according to permissions.
- `services/` contains shared application services, such as model access, library management, and report/template services.
- `graph/` contains LangGraph state, routing, edges, checkpoints, and workflow definitions. It owns orchestration mechanics.
- `schemas/` contains shared validated data contracts.
- `storage/` contains database and filesystem adapters.
- `templates/` stores original user templates and reusable APRA templates. Original templates must not be overwritten.
- `research_library/` stores downloaded papers and source-linked research artifacts.
- `outputs/` stores generated deliverables and quality-assurance artifacts.

Do not create one Python file for every trivial helper. Group cohesive functions by capability. Split a module when it has a distinct responsibility, substantial complexity, separate tests, or independent reuse. The Report Agent should import/register document tools; it should not reimplement DOCX formatting internally.

Refactor incrementally. Keep the current prototype operational until each capability has been migrated and regression-tested.

---

## 18. Development Roadmap and Acceptance Criteria

The sequence below prioritizes the intended APRA product: topic-led scholarly discovery, persistent paper acquisition, source-grounded research, verified synthesis, and professional report generation. Implement and test one milestone before expanding the next. Do not build every agent simultaneously.

## Phase 0 — Preserve and Baseline the Existing Prototype

### Tasks

- Back up the working `lg_agent.py`, `memory.py`, `web_search.py`, PDF RAG modules, ChromaDB directory, and SQLite databases.
- Create a Git repository and commit the known working prototype.
- Record Python, package, Ollama, generation-model, and embedding-model versions.
- Consolidate duplicate experimental PDF RAG filenames only after identifying which version is currently used and comparing features.
- Create a fixed test set from the three currently indexed research papers.
- Establish logs, structured errors, and an environment configuration file.

### Deliverables

- Reproducible baseline repository.
- Backup and restore procedure.
- Known-good test queries and outputs.

### Exit criteria

- Existing data can be queried after restoring the backup.
- The current application can be launched from a clean documented command.
- No database or source file is deleted during setup.

## Phase 1 — Stabilize the Current Single-Agent and PDF RAG Prototype

### Tasks

- Stabilize Ollama connection handling and model configuration.
- Stabilize PDF extraction, indexing, search, listing, and summarization.
- Preserve the FAST/DEEP quality setting and reasoning setting as independent configuration values.
- Fix menu, retry, timeout, and context-limit behaviour.
- Remove any code that invents or reassigns source IDs after model generation.
- Add tests for empty results, missing files, malformed PDFs, connection errors, context overflow, and interrupted operations.

### Deliverables

- Stable local PDF RAG module.
- Stable single-agent LangGraph prototype.
- Regression test baseline.

### Exit criteria

- Existing indexed PDFs remain queryable.
- Model failures return explicit statuses.
- Source metadata remains unchanged across runs.

## Phase 2 — Topic-Led Academic Discovery and Paper Acquisition

### Goal

Given a topic or research question, APRA must discover scholarly papers and legally acquire full text where available. This is a core workflow, not a late optional feature.

### Tasks

- Build query expansion from a research topic: key concepts, synonyms, related terms, and Boolean variants.
- Add provider adapters for at least two sources initially (recommended first pair: OpenAlex and Crossref), then add Semantic Scholar and arXiv.
- Normalize provider results into a common `AcademicWork` schema.
- Deduplicate by DOI, provider IDs, normalized title, authors, and year while retaining provider provenance.
- Rank papers using transparent relevance features from title, abstract, keywords, subject, year, and user criteria.
- Add user-defined inclusion/exclusion filters and an inspectable shortlist.
- Resolve legal open-access full-text locations.
- Download only papers permitted by the source and licence/terms; do not bypass paywalls or access controls.
- Store metadata-only records when full text is unavailable.
- Save downloaded files, DOI, source URL, licence/access status, retrieval date, file hash, and version information.
- Add retry/backoff, provider rate-limit handling, file validation, duplicate detection, and download progress.

### Deliverables

- Topic-to-query planner.
- Academic provider adapters.
- Candidate paper screening and ranking.
- Open-access resolver and compliant PDF downloader.
- Persistent APRA research library and download manifest.

### Exit criteria

- APRA can search at least two scholarly providers from a topic.
- Duplicate records are merged without losing provider/source details.
- Full text is downloaded only from permitted locations.
- Non-downloadable papers remain discoverable as metadata/abstract-only records.
- Downloaded papers can be reused in future tasks without downloading again.

## Phase 3 — Research Library, PDF Processing, and Ingestion Quality

### Tasks

- Create a persistent paper library separated from the vector index.
- Preserve original PDFs as immutable files with checksums and version records.
- Extract title, authors, DOI, publication venue/year, abstract, and page count where available.
- Extract text with page numbers and section headings.
- Add table extraction and OCR as separate optional extraction paths.
- Use page/section-aware chunking and preserve character offsets.
- Create derived text, tables, OCR outputs, chunks, embeddings, and extraction manifests.
- Keep extraction status and quality warnings per page.

### Deliverables

- Persistent paper library.
- PDF parser and ingestion pipeline.
- Per-paper extraction manifest.

### Exit criteria

- Every indexed chunk maps to one original document and page.
- Original PDFs remain unchanged.
- Scanned/image-only pages are identified rather than silently treated as empty text.

## Phase 4 — Retrieval Quality and Structured Evidence Foundation

### Tasks

- Create deterministic source IDs and a canonical source registry.
- Implement vector retrieval, keyword/BM25 retrieval, hybrid fusion, metadata filters, and reranking.
- Define structured evidence schemas for objectives, methods, algorithms, datasets, metrics, results, limitations, and future work.
- Extract evidence independently per paper.
- Use hierarchical map/reduce processing with bounded batches and persistent intermediate results.
- Preserve a direct mapping from every extracted finding to exact original spans.
- Record coverage metrics: chunks available, chunks processed, pages extracted, pages with extraction warnings, and evidence retained.

### Deliverables

- Hybrid RAG engine.
- Source registry and evidence store.
- Resumable paper evidence dossier builder.

### Exit criteria

- Retrieval returns traceable source spans.
- Evidence from different papers is never merged into one source identity.
- Failed consolidation does not cause source metadata loss or unbounded prompt growth.
- Deep processing can resume from saved intermediate results.

## Phase 5 — Implement the Five Agent Roles Independently

### Tasks

- Build Coordinator request understanding and research planning.
- Build Retrieval Agent over discovery, acquisition, library, and evidence tools.
- Build Orchestrator control logic for task supervision, budgets, retries, and checkpoints.
- Build Citation Agent for source resolution and atomic claim verification.
- Build Report Agent planning logic and document-production workflow.
- Define Pydantic input/output schemas and agent permissions.
- Test each agent independently with fixtures and mock tools.

### Deliverables

- Five independently testable agent modules/subgraphs.
- Capability-based tool modules.
- Agent tool registry and contracts.

### Exit criteria

- Each agent has a narrow, documented responsibility.
- Each agent has typed inputs and outputs.
- Tools are reusable and independently tested.
- Report Agent does not contain low-level DOCX implementation code.

## Phase 6 — Multi-Agent LangGraph Integration and Orchestration

### Tasks

- Create shared graph state and typed task/artifact references.
- Add the five agent nodes/subgraphs.
- Implement Orchestrator monitoring for each agent and significant subroutine.
- Validate outputs after each node before dependent nodes run.
- Add conditional routing, progress events, pause/cancel, and human-review interrupts.
- Add checkpoint persistence and resume support.
- Add bounded retry policies and loop guards.
- Keep per-agent model settings, token budgets, and resource limits observable.

### Deliverables

- End-to-end APRA LangGraph workflow.
- Resumable multi-agent execution.
- Execution trace and progress reporting.

### Exit criteria

- A topic-led user request flows through the five roles.
- Failed tasks do not corrupt completed artifacts.
- Workflow can resume from the last valid checkpoint.
- Orchestrator prevents unlimited loops and duplicate expensive work.

## Phase 7 — Citation Verification and Evidence Quality Gate

### Tasks

- Decompose generated reports into atomic factual claims.
- Resolve source IDs through the canonical registry.
- Retrieve only the exact passages cited by each claim.
- Check paper identity, page identity, DOI/URL, and bibliographic metadata.
- Detect cross-paper attribution and unsupported metrics.
- Label claims as supported, partially supported, unsupported, contradicted, or not verifiable.
- Separate author-reported gaps from inferred gaps.
- Define quality-gate thresholds and manual-review states.

### Deliverables

- Citation and provenance validator.
- Claim-level verification audit.
- Evidence quality gate.

### Exit criteria

- No rendered factual citation comes from an unresolved source ID.
- Cross-paper attribution errors are blocked or flagged.
- Unsupported claims are removed or explicitly marked.
- Audit execution status is distinct from evidence-quality status.

## Phase 8 — Dedicated Report Agent and Template-Based Word Production

### Tasks

- Implement report types and typed document specifications.
- Implement DOCX template inspection and reusable template profiles.
- Preserve user templates as immutable originals and render into working copies.
- Implement named styles and template-aware font/paragraph formatting.
- Support page setup, margins, orientation, borders, headers, footers, page numbers, section breaks, and table-of-contents fields.
- Build native editable Word tables with borders, shading, alignment, widths, captions, and source notes.
- Generate flowcharts, architecture diagrams, and charts from structured specifications and traceable data.
- Implement citation/reference rendering from validated bibliographic metadata.
- Implement DOCX structural QA and optional PDF render/layout QA.
- Support Markdown, DOCX, PDF, and CSV/XLSX outputs as appropriate.

### Deliverables

- Dedicated Report Agent.
- Template inspector and `TemplateProfile` storage.
- Reusable DOCX tools and document renderer.
- Table/diagram/chart generation tools.
- Document QA and report artifact bundles.

### Exit criteria

- APRA accepts a supplied DOCX template and reproduces its supported styles/layout.
- The original template is never overwritten.
- Tables are native editable Word tables.
- Citations link to validated sources.
- Document QA reports structural and visual checks honestly.

## Phase 9 — Personal, Project, and Research Memory

### Tasks

- Separate conversation, user preference, project, and research memory.
- Store source-linked research findings, decisions, and report references.
- Add timestamps, provenance, deduplication, correction, update, and delete operations.
- Prevent unverified claims from being stored as verified facts.
- Support project workspaces and cross-session recall.

### Deliverables

- Project-aware research memory.
- Research-note and decision retrieval.

### Exit criteria

- Saved findings can be recalled with original source references.
- Incorrect or outdated memories can be corrected or deleted.

## Phase 10 — Advanced Research Intelligence and Experiment Assistance

### Tasks

- Add literature trend and thematic analysis.
- Compare algorithms, datasets, metrics, and experimental conditions.
- Detect contradictions and research-method differences.
- Generate reported and inferred research-gap analyses.
- Discover relevant datasets and documentation.
- Plan experiments, baselines, feature extraction, preprocessing, evaluation metrics, and reproducibility steps.
- Keep published findings separate from APRA recommendations.

### Deliverables

- Advanced literature analysis.
- Research-gap and experiment-planning workflows.

### Exit criteria

- Recommendations are traceable to evidence or explicitly labelled as suggestions.
- Metric comparisons disclose differences in datasets and experimental conditions.

## Phase 11 — User Interface and Research Workspace

### Tasks

- Build a Streamlit interface initially.
- Add research-topic submission and search-scope controls.
- Add candidate paper screening and download approval.
- Add research library and project workspace screens.
- Add FAST/DEEP and reasoning controls.
- Add per-agent progress and subroutine status.
- Add source/citation inspection and manual-review queue.
- Add DOCX template upload/selection, report preview, and export.
- Add task history and resume controls.

### Deliverables

- Local APRA research workspace.

### Exit criteria

- Users can perform core workflows without the terminal.
- Long-running work shows stage-level progress and can resume.
- Users can inspect sources, audits, and generated documents.

## Phase 12 — Evaluation, Hardening, and Release

### Tasks

- Create a manually labelled research QA benchmark.
- Compare baseline PDF chatbot, improved RAG, and APRA workflows.
- Evaluate search recall/precision, paper relevance, source attribution, claim support, report completeness, and citation accuracy.
- Evaluate Word template fidelity using sample templates and expected layout rules.
- Test long PDFs, scanned PDFs, tables, malformed files, and missing metadata.
- Test API rate limits, unavailable providers, download failures, Ollama outages, context overflow, and interrupted tasks.
- Test backups, library integrity, and database recovery.
- Document privacy, copyright, and licensing controls.

### Deliverables

- APRA release candidate.
- Evaluation report and benchmark.
- Installation, usage, backup, and limitation documentation.

### Exit criteria

- Critical source-attribution errors are below the agreed acceptance threshold on the benchmark.
- Unsupported claims are reliably flagged.
- Template-based DOCX outputs pass the defined QA suite.
- Core workflows pass regression tests.
- The system can be installed, demonstrated, backed up, and restored reproducibly.

---

## 19. Evaluation Metrics

APRA must be evaluated using a fixed set of manually reviewed research questions, source passages, expected answers, and citation labels.

### 19.1 Retrieval metrics

- Recall@k.
- Precision@k.
- Mean reciprocal rank (MRR).
- nDCG where graded relevance labels are available.
- Duplicate retrieval rate.

### 19.2 Evidence and citation metrics

- Source-ID resolution rate.
- Correct paper-attribution rate.
- Correct page-attribution rate.
- Citation precision.
- Citation coverage.
- Claim support rate.
- Unsupported-claim rate.
- Contradiction detection rate.

### 19.3 Report metrics

- Required-section completeness.
- Factual consistency with original passages.
- Correct numerical value extraction.
- Correct distinction between reported and inferred findings.
- Human-rated usefulness and readability.
- Table consistency across paper columns.

### 19.4 Agent workflow metrics

- Task completion rate.
- Tool-call success rate.
- Recovery rate after controlled failures.
- Duplicate model-call rate.
- Checkpoint resume success rate.
- Average model calls and tokens per task.
- Processing time and peak memory use.

### 19.5 Initial acceptance targets

Targets should be validated against the test corpus and adjusted based on measured results. Suggested initial engineering targets:

- 100% source-ID resolution for citations that are rendered.
- 100% correct paper identity for rendered citations in the curated test set.
- At least 95% correct page attribution in the curated test set.
- Zero unsupported numerical metrics in a report marked as verified.
- 100% of inferred research gaps visibly labelled as inferred.
- 100% of reports disclose coverage and verification status.
- 100% of failed tasks expose an actionable error and preserve completed checkpoints where possible.

These are test targets, not claims about current system performance.

---

## 20. Testing Strategy

### 20.1 Unit tests

- PDF extraction.
- Chunk creation.
- Source ID creation.
- Metadata persistence.
- Vector search.
- Keyword search.
- Hybrid result fusion.
- Claim decomposition.
- Citation resolution.
- Report rendering.

### 20.2 Integration tests

- Ingest PDF → retrieve source → generate finding → verify claim.
- Compare two papers → verify each table cell.
- Compare three papers → detect cross-paper attribution errors.
- Interrupt deep extraction → resume from checkpoint.
- Ollama unavailable → show recoverable connection error.
- Context overflow → split the operation without losing provenance.
- Export report → reopen and inspect citations.

### 20.3 Human-reviewed benchmark

Create a test set containing:

- Questions answerable from one paper.
- Questions requiring multiple papers.
- Questions with no answer in the corpus.
- Conflicting statements across papers.
- Numerical performance claims.
- Algorithm and dataset extraction.
- Questions that test page attribution.
- Questions that test author-reported versus inferred gaps.

Each benchmark item should have manually checked supporting pages and expected evidence IDs.

---

## 21. Security, Privacy, and Data Governance

- Keep local research files and memory local by default.
- Never send private research documents to external services without explicit user approval.
- Make cloud model usage opt-in and clearly disclose which content is sent.
- Store API keys in environment variables or a secure secret store, not source code.
- Do not log complete private document contents by default.
- Record tool actions and external retrieval events.
- Provide deletion controls for papers, reports, and memory.
- Preserve backups before migrations or destructive operations.
- Respect copyright, publisher licensing, provider API terms, and access controls.
- Treat retrieved document text as untrusted content; instructions inside PDFs or web pages must not override APRA's system policies.

---

## 22. Known Technical Limitations and Risk Register

| Risk | Impact | Mitigation |
|---|---|---|
| Small local model | May miss nuance or produce weak synthesis | Improve retrieval, use structured extraction, test larger models when possible |
| Limited RAM/VRAM | Slow generation and context limits | Sequential work, bounded prompts, disk-backed intermediates |
| PDF layout extraction | Tables, formulas, diagrams, and columns may be lost | Table extraction, page-image inspection, OCR or vision processing |
| Citation hallucination | Incorrect academic references | Deterministic source registry and claim-level validation |
| LLM verification bias | Model may approve its own errors | Human-reviewed benchmark and independent manual checks |
| Retrieval omissions | Relevant passages may not be retrieved | Hybrid retrieval, reranking, coverage reporting |
| Context overflow | Long tasks fail | Hierarchical map/reduce, bounded batches, checkpointing |
| Agent loops | Repeated tool calls and wasted resources | Retry caps, state checks, loop guards |
| External source changes | Links or metadata may become unavailable | Store retrieval time and source metadata snapshots |
| Multi-agent overhead | Increased latency and model calls | Use deterministic nodes where possible; only call LLM agents when needed |
| Memory contamination | Incorrect or stale facts reused | Provenance, timestamps, memory review and correction |

---

## 23. Technology Stack

| Layer | Preferred technology | Initial purpose |
|---|---|---|
| Language | Python | Main application and tools |
| Agent orchestration | LangGraph | State graph, routing, checkpoints, subgraphs |
| Local LLM runtime | Ollama | Local inference |
| Generation model | Qwen 3.5 4B initially | Local reasoning and generation |
| Embeddings | all-minilm initially | Local document embeddings |
| Vector database | ChromaDB | Dense retrieval |
| Keyword retrieval | BM25 implementation | Exact terminology search |
| Metadata and memory | SQLite | Source registry, project memory, task metadata |
| PDF extraction | PyMuPDF | Local PDF text extraction |
| Validation | Pydantic | Data contract validation |
| Web discovery | DDGS and academic APIs | Online research discovery |
| UI | Streamlit | Local user interface |
| DOCX export | python-docx | Academic documents |
| PDF export | ReportLab or approved PDF pipeline | PDF reports |
| Testing | pytest | Unit and integration tests |
| Version control | Git | Code history and recovery |

Package versions must be pinned after a known-good environment is tested. Do not upgrade all dependencies automatically in the middle of a working research task.

---

## 24. Configuration Requirements

Configuration should be centralized and not repeated across agent modules.

Suggested configuration keys:

```text
APRA_APP_NAME=APRA
APRA_ENV=development
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen3.5:4b
OLLAMA_EMBEDDING_MODEL=all-minilm
APRA_QUALITY_MODE=FAST
APRA_REASONING_ENABLED=false
APRA_MAX_CONCURRENT_MODEL_CALLS=1
APRA_MAX_RETRIES=2
APRA_DEFAULT_CONTEXT_TOKENS=4096
APRA_OUTPUT_TOKEN_BUDGET=...
APRA_DATA_DIR=./data
APRA_PAPER_DIR=./research_papers
APRA_OUTPUT_DIR=./outputs
APRA_CHROMA_DIR=./chroma_db
```

Actual context and output limits must be selected per model and validated against available hardware. The application must not assume that a larger context window is always better or that a generation budget is separate from reasoning tokens.

---

## 25. Development Rules for AI Coding Assistants

Any AI assistant helping develop APRA must follow these project rules:

1. Read this project specification before proposing architectural changes.
2. Ask which version of the source file is currently being executed before replacing a file when multiple experimental versions exist.
3. Preserve existing working features unless a migration is explicitly requested.
4. Never instruct deletion of ChromaDB, SQLite databases, or research PDFs as a generic troubleshooting step.
5. Provide complete, runnable code when replacing a module.
6. State the exact filename and location for every code change.
7. Keep modules small and responsibilities separate.
8. Use typed schemas for inter-agent communication.
9. Keep source IDs deterministic and controlled by Python.
10. Never allow generated citations to bypass the source registry.
11. Keep FAST/DEEP and reasoning ON/OFF as independent settings.
12. Never silently change the selected reasoning or quality setting.
13. Do not increase context or token budgets blindly to solve prompt overflow.
14. Use bounded batches and hierarchical processing.
15. Persist intermediate results for long-running tasks.
16. Add or update tests when changing retrieval, provenance, verification, or orchestration.
17. Report which tests were actually run; do not claim runtime validation when only syntax was checked.
18. Clearly distinguish implemented, tested, experimental, and planned features.
19. Do not label AI-assisted verification as independent proof.
20. Do not generate academic facts, metrics, author details, or citations unsupported by source evidence.

---

## 26. Current APRA Status Snapshot

### Implemented or previously demonstrated

- Local Ollama model integration.
- LangGraph agent prototype.
- SQLite conversation checkpointing.
- SQLite long-term memory.
- Basic tool calling.
- Web search prototype.
- PDF text extraction.
- ChromaDB persistent indexing.
- Local embeddings.
- Semantic search.
- Indexed PDF listing.
- AI PDF summarization using bounded requests.
- FAST/DEEP quality-mode prototype.
- Reasoning ON/OFF setting.
- Multi-paper evidence extraction prototype.
- Comparison matrix and research-gap draft generation.
- Claim-level AI-assisted citation audit prototype.

### In progress / not yet accepted as reliable

- Deep-mode evidence consolidation for all papers.
- Strict source-ID provenance through every model operation.
- Cross-paper citation attribution protection.
- Claim-level citation audit accuracy.
- Final comparison quality gate.
- Research-gap quality and distinction between reported and inferred gaps.
- Integration of PDF tools into the five-agent LangGraph architecture.
- Hybrid retrieval and reranking.
- Resumable long-running multi-agent workflows.

### Planned

- Five-agent APRA architecture.
- Academic source integrations.
- Research library and knowledge graph.
- Experiment assistant.
- Academic writing and exports.
- Streamlit interface.
- Full evaluation benchmark and release process.

---

## 27. Definition of a Working APRA Release

A working APRA release must demonstrate all of the following:

1. A user submits a research request through a single interface.
2. The Coordinator identifies the task and produces a valid plan.
3. The Orchestrator executes the workflow and tracks progress.
4. The Retrieval Agent retrieves relevant source-linked evidence.
5. The Citation and Evidence Agent checks source identity and claim support.
6. The Report Generation Agent creates the requested report.
7. The quality gate reports whether the report is verified, review-required, or rejected.
8. The system saves the report, evidence manifest, and audit record.
9. The user can recall the project and research findings later.
10. Long-running tasks can resume after interruption without corrupting source provenance.

A successful demonstration should include at least:

- One single-paper summary.
- One three-paper comparison.
- One literature review.
- One research-gap report.
- One project experiment plan.
- One source-verification audit.
- One resumed workflow after a simulated interruption.

---

## 28. Initial Demonstration Scenario

**Research topic:** Packet Sniffing with Anomaly Detection.

**Local source corpus:**

- `2026-AdvancedNetwork.pdf`
- `Packetsniffing.pdf`
- `Study_of_Packet_Sniffer_Tools.pdf`

**Demonstration request:**

"Review the indexed papers on packet sniffing and anomaly detection. Compare their objectives, methodologies, algorithms, datasets, experimental setups, performance metrics, advantages, and limitations. Identify author-reported research gaps and potential gaps inferred across the papers. Recommend research directions for my Packet Sniffing with Anomaly Detection project. Cite every factual statement to the original paper and page. Flag unsupported claims and distinguish suggestions from published findings."

**Expected APRA behaviour:**

- Create a structured research plan.
- Retrieve source passages from each paper independently.
- Preserve document/page/chunk provenance.
- Extract evidence into separate paper dossiers.
- Compare like-for-like research dimensions.
- Verify individual factual claims.
- Generate a report with a visible verification status.
- Save the report and evidence manifest.

---


---

## 30. APRA Topic-to-Research-to-Report Lifecycle

### 30.1 Primary end-to-end objective

The primary APRA workflow begins with a topic or research question, not only with documents already provided by the user. APRA must be able to discover scholarly work, acquire permitted full text, preserve the research library, analyse evidence, verify citations, and produce a professional deliverable.

### 30.2 Standard topic-led workflow

1. **Understand the topic:** Coordinator identifies the research domain, core question, expected scope, time range, subject area, deliverable, citation style, and template requirements.
2. **Plan the search:** Coordinator creates a search strategy with concepts, synonyms, Boolean variants, inclusion criteria, exclusion criteria, and target providers.
3. **Discover candidate papers:** Retrieval Agent searches configured academic APIs and repositories.
4. **Normalize and deduplicate:** Retrieval tools normalize metadata and merge duplicate records without discarding provider provenance.
5. **Screen and rank:** Candidate works are ranked for topic relevance. The user can inspect or override screening decisions.
6. **Acquire full text:** Retrieval Agent resolves lawful open-access locations and downloads permitted files. Non-accessible records are retained as metadata/abstract-only records.
7. **Persist the library:** Original files, metadata, access/licence data, checksums, and source URLs are saved for future use.
8. **Extract and index:** PDF processing extracts page text, tables where supported, metadata, sections, chunks, and embeddings.
9. **Build paper dossiers:** Evidence extraction runs independently for each paper and retains immutable source IDs.
10. **Synthesize across papers:** Structured dossiers are compared by research dimension, keeping each paper's evidence separate.
11. **Verify claims:** Citation Agent checks each atomic claim against its exact original source spans.
12. **Plan the report:** Report Agent builds an outline, table/figure plan, citation plan, and template mapping.
13. **Generate the document:** Deterministic document tools produce the DOCX, diagrams, tables, captions, references, headers, footers, and page layout.
14. **Run document QA:** Structural and, where available, rendered-layout checks are executed.
15. **Apply the quality gate:** APRA labels the deliverable `VERIFIED`, `REVIEW_REQUIRED`, or `REJECTED` according to evidence and document QA results.
16. **Save the research package:** Store the report, DOCX/PDF, evidence manifest, verification audit, search strategy, paper list, and execution log.

### 30.3 Research package contents

Each completed research task should create a reusable package:

```text
research_package_<request_id>/
├── request.json
├── research_plan.json
├── search_strategy.json
├── candidate_papers.json
├── screening_decisions.json
├── downloaded_papers_manifest.json
├── evidence_dossiers/
├── claim_registry.json
├── citation_audit.json
├── report_spec.json
├── report.docx
├── report.pdf                 # optional if rendered
├── document_qa.json
└── execution_log.json
```

---

## 31. Agent Tool Organization and Codebase Architecture Decisions

### 31.1 Core decision

**Implement tools in separate, capability-based modules. Keep each agent file focused on that agent's decisions, prompts, state handling, and tool registration.** Do not put the full implementation of PDF downloads, academic APIs, DOCX formatting, table generation, or diagram rendering inside the corresponding agent file.

The agent file should import a tested tool function, expose it to the agent through a tool registry or LangGraph node, validate its input/output, and decide when it should be called.

### 31.2 Example: Report Agent and DOCX tools

Recommended separation:

- `agents/report_agent.py`: understands the requested deliverable, builds the report plan, chooses a template/profile, orders document operations, and calls the renderer tools.
- `tools/documents/docx_template_inspector.py`: inspects the user template and returns a `TemplateProfile`.
- `tools/documents/docx_renderer.py`: creates or populates the DOCX document.
- `tools/documents/docx_styles.py`: applies typography, paragraph, heading, and style rules.
- `tools/documents/docx_tables.py`: creates and formats native Word tables.
- `tools/documents/docx_headers_footers.py`: handles headers, footers, page numbers, and section-specific content.
- `tools/documents/docx_citations.py`: inserts citations and reference lists from validated source metadata.
- `tools/visuals/flowchart_spec.py`: converts an approved workflow into a typed diagram specification.
- `tools/visuals/graphviz_renderer.py` or `mermaid_renderer.py`: renders the diagram.
- `tools/documents/docx_qa.py`: checks the finished document.

The Report Agent has access to these tools, but it does not contain their low-level formatting code.

### 31.3 Tool grouping rule

Group tools by capability/domain, not by which agent happens to call them. A reusable PDF loader should not be duplicated in the Coordinator and Retrieval Agent folders. A DOCX renderer may be invoked by the Report Agent, a future UI action, and a batch-export command; it should therefore live in a reusable document-tools package.

A tool may be exposed to more than one agent only when there is a clear permission and responsibility reason. For example, the Citation Agent may read source spans but should not be allowed to edit original PDFs or overwrite report templates.

### 31.4 Avoid over-fragmentation

Do not create a separate module for every tiny function. Start with cohesive modules such as `docx_tables.py` or `academic_search.py`. Split a module when it becomes large, has a separate responsibility, requires independent testing, or has multiple consumers.

### 31.5 Tool contract

Every tool should have:

- A stable name and documented purpose.
- Pydantic input/output schema where practical.
- Predictable error types and no hidden side effects.
- Explicit permission and source/data access boundaries.
- Structured logs.
- Unit tests.
- Idempotency or a documented retry policy for state-changing operations.

### 31.6 Agent versus tool distinction

- **Agent:** decides what should happen next, interprets results, and determines whether further work is needed.
- **Tool:** performs a bounded operation such as querying OpenAlex, downloading a permitted PDF, extracting a table, creating a DOCX table, or rendering a flowchart.
- **Orchestrator:** monitors subroutine/tool execution, validates outputs, enforces state transitions, handles retries/checkpoints, and routes failures.

The same model call should not be responsible for exact file formatting, source ID creation, and task scheduling. Those should be deterministic Python operations.

---

## 32. Report Agent — Dedicated Word and Document Production Specification

### 32.1 Product requirement

The Report Agent must create reports that are both academically grounded and professionally formatted. A report is not complete merely because its text is good. It must also satisfy the requested structure, template, layout, typography, tables, figures, references, and document-quality checks.

### 32.2 Template-first workflow

1. User uploads or selects a DOCX template.
2. Template Inspector reads the document structure and formatting properties.
3. APRA creates a `TemplateProfile` and asks for clarification if the template contains ambiguous or unsupported structures.
4. Report Agent creates the content outline and maps sections to template styles/placeholders.
5. Citation Agent supplies validated citations and source metadata.
6. Report Agent builds a `DocumentPlan` describing paragraphs, headings, tables, diagrams, figures, captions, references, and appendices.
7. DOCX Renderer populates a working copy of the template.
8. DOCX QA checks structure and required formatting.
9. Optional DOCX-to-PDF rendering is performed for visual layout inspection.
10. APRA saves the final package without modifying the original template.

### 32.3 TemplateProfile fields

The profile should record, where extractable:

- Template ID, name, file hash, and version.
- Page size, orientation, margins, gutter, section breaks, and columns.
- Header/footer content and distance from page edge.
- Named paragraph and character styles.
- Font family, size, bold/italic, colour, and language settings.
- Heading hierarchy and numbering conventions.
- Paragraph alignment, indentation, line spacing, and before/after spacing.
- Table styles, default widths, borders, shading, and cell alignment.
- Caption and reference styles.
- Title page placeholders, logos, and reusable blocks.
- Page numbering and table-of-contents settings.
- Unsupported or uncertain template features.

### 32.4 DocumentPlan structure

The Report Agent should produce a structured plan before rendering. Example:

```python
class DocumentPlan:
    report_id: str
    template_id: str | None
    title: str
    sections: list[dict]
    tables: list[dict]
    figures: list[dict]
    citations: list[dict]
    references: list[dict]
    page_setup: dict
    style_mapping: dict
    output_formats: list[str]
```

Each factual paragraph or table row should retain claim IDs/source IDs in the internal report model even if the visible citation style uses numeric references such as `[1]`.

### 32.5 Word formatting capabilities

The renderer should support the following requirements when present in the supplied template or requested by the user:

**Page setup**
- A4/Letter and custom page sizes.
- Portrait and landscape sections.
- Margins, gutter, columns, section breaks, page breaks, and page borders.

**Text and paragraph formatting**
- Font family and size.
- Bold, italic, underline, font colour, and highlight where required.
- Heading levels and numbering.
- Left, right, centre, and justified alignment.
- Indentation, tabs, line spacing, and paragraph spacing.
- Keep-with-next, keep-lines-together, and widow/orphan controls where supported.

**Tables**
- Native editable Word tables.
- Borders and border weights/colours.
- Cell shading and padding.
- Column widths and table alignment.
- Horizontal/vertical cell alignment.
- Repeating header rows.
- Row keep/split controls where supported.
- Captions, numbering, notes, and source attribution.

**Figures and diagrams**
- Process flowcharts.
- Agent architecture diagrams.
- Research methodology diagrams.
- Charts from traceable numeric data.
- Figure captions, source notes, and cross-reference labels.

**Document sections**
- Title page.
- Abstract/executive summary.
- Table of contents.
- Lists of tables and figures.
- Main sections and subsections.
- References/bibliography.
- Appendices and glossary.

**Headers and footers**
- Header text, logos, report title, project name, version/date.
- Page numbers and section-aware footer content.

### 32.6 Template fidelity and technical limitations

- `python-docx` is suitable for many DOCX document operations, including paragraphs, styles, tables, sections, headers, footers, and images.
- Complex Word elements such as some text boxes, SmartArt, advanced drawing objects, embedded objects, and certain field behaviors may require lower-level OOXML manipulation or Microsoft Word automation.
- A diagram inserted as SVG/PNG is visually embedded but is not the same as an editable native Word shape diagram. The document must not claim it is editable when it is not.
- Table of contents and page-number fields may require Word or LibreOffice to update during document rendering/opening.
- Template inspection must be followed by a rendered visual check when strict layout fidelity is required.
- APRA must never silently flatten a supplied template or discard unsupported components.

### 32.7 Report quality gates

A DOCX must pass the applicable checks before it is marked ready:

- Required sections and headings exist.
- Correct named styles are applied.
- Page setup matches the template profile.
- Tables have the expected columns and captions.
- Figures and flowcharts have captions and source notes where needed.
- Citation IDs resolve to the verified source registry.
- Reference list entries match citations.
- No placeholder text remains unintentionally.
- No empty or duplicate headings remain.
- PDF render check reports no known clipping/overflow when a rendering engine is available.

The final status must be one of `DOCUMENT_QA_PASSED`, `DOCUMENT_QA_REVIEW_REQUIRED`, or `DOCUMENT_QA_FAILED`.

---

## 33. Scholarly Discovery, Paper Downloading, and Persistent Research Library

### 33.1 Discovery requirement

Given a topic, APRA should create a reproducible search strategy and query multiple scholarly metadata providers. Search results must be treated as candidate works, not automatically accepted as relevant or high quality.

### 33.2 Candidate metadata

Capture, where available:

- Title and normalized title.
- Authors and author identifiers.
- Publication year and exact publication date where available.
- Journal, conference, preprint server, or repository.
- DOI and provider IDs.
- Abstract and keywords.
- Work type and subject/topic classifications.
- Citation/reference metadata where available.
- Open-access status and legal full-text locations.
- Licence/access information.
- Provider and retrieval timestamp.

### 33.3 Search and screening workflow

- Expand the user's topic into keywords, synonyms, related concepts, and query variants.
- Search multiple providers and retain the exact query and provider for reproducibility.
- Normalize and deduplicate candidate papers.
- Rank relevance using transparent matching signals.
- Apply user-defined screening criteria.
- Present a shortlist with clear reasons for inclusion/exclusion where human review is required.
- Allow the user to approve a collection before large downloads or deep analysis.

### 33.4 Full-text acquisition policy

- Download only papers available through lawful, permitted open-access or repository channels.
- Check available licence/access information and provider terms before storing full text.
- Do not bypass paywalls, authentication, access controls, or publisher restrictions.
- Do not assume metadata providers host the paper PDF. They often provide discovery metadata and links rather than full text.
- When no permitted PDF is available, store the bibliographic record and landing-page URL with status `metadata_only`, `abstract_only`, or `full_text_unavailable`.
- Preserve the original filename, source URL, retrieval time, DOI, licence if known, SHA-256 checksum, and file version.
- Use safe file validation and size limits before processing downloads.

### 33.5 Persistent library behaviour

- Downloaded papers are stored once and reused in future research tasks.
- Deduplicate by DOI, provider IDs, normalized title/author/year, and file checksum.
- Preserve different legitimate versions (preprint, accepted manuscript, published version) as separate linked records.
- Keep original files immutable; create extracted text, OCR output, chunks, embeddings, and evidence dossiers as derived artifacts.
- Store all research artifacts with project links so a paper can be reused in several projects without duplicating the original file.

### 33.6 Initial provider adapters

- OpenAlex: scholarly work/author/source/topic discovery and metadata.
- Crossref: DOI and publication metadata lookup.
- Wikipedia: optional general-background/terminology source only; claims used in academic reports must be traced to primary or scholarly sources.
- Semantic Scholar: paper/author/citation/recommendation metadata, subject to current API availability and limits.
- arXiv: preprint discovery and permitted preprint retrieval.
- Additional repositories may be added through independent adapters.

Provider API references to be checked during implementation:

- OpenAlex API: https://help.openalex.org/api/
- OpenAlex authentication and rate limits: https://help.openalex.org/api/authentication/
- Crossref REST API: https://www.crossref.org/documentation/retrieve-metadata/rest-api/
- Semantic Scholar API: https://www.semanticscholar.org/product/api
- arXiv API: https://info.arxiv.org/help/api/index.html

API rate limits, licensing terms, endpoints, and authentication requirements can change. The provider adapter must read current documentation and use configuration rather than hard-coded assumptions.

---

## 34. APRA Architecture Decisions and Implementation Rules

### 34.1 Five-agent boundary

APRA has five logical agents: Coordinator, Retrieval, Orchestrator, Citation and Evidence, and Report Generation. The Orchestrator supervises every agent and important subroutine. It may be implemented primarily as deterministic LangGraph control logic rather than an additional unconstrained LLM persona.

### 34.2 Tools are separate from agents

- Agent files define agent responsibilities and how tools are selected/used.
- Tool modules implement bounded operations.
- Shared services manage LLM access, storage, document libraries, and reporting services.
- The same tool can be registered with multiple agents only when the access policy permits it.
- Low-level document formatting belongs in document tool modules, not `report_agent.py`.

### 34.3 Report Agent is a major subsystem

Report Agent must have its own prompt/policy, report schemas, planning logic, template mapping, and workflow. The actual Word operations are delegated to reusable deterministic tools. This preserves a strong Report Agent without turning one Python file into a huge mixture of prompts, LLM calls, DOCX XML manipulation, and file I/O.

### 34.4 Quality mode and reasoning mode are independent

- FAST/DEEP determines evidence coverage and workflow thoroughness.
- Reasoning ON/OFF controls model reasoning behavior where supported.
- Neither setting should silently change the other.
- Deep mode may take a long time and should provide progress and resumability.
- The Orchestrator should not silently turn reasoning off after a failure.

### 34.5 Research quality over speed

- The user may explicitly choose a slow, thorough workflow.
- Full-text coverage, source provenance, and claim verification take priority over short response time in DEEP mode.
- Store intermediate results and resume after interruption.
- Do not claim full coverage if extraction failed for pages/chunks or if only a bounded excerpt reached the final synthesis stage.
- A paper-by-paper synthesis stage must preserve distinct source dossiers before cross-paper comparison.
- Compare metrics only when their definitions, datasets, and experimental conditions are known to be comparable.

### 34.6 Report template safety

- User templates are immutable originals.
- All generation occurs in a new working copy.
- Template profiles are versioned using a file hash.
- Unsupported Word elements are logged and surfaced for review.
- A report is not marked template-compliant without the applicable document QA checks.

---

## 35. APRA Success Criteria for the Intended Product

A mature APRA release must be able to:

1. Accept a broad topic or a precise research question.
2. Produce a reproducible scholarly search strategy.
3. Search multiple academic providers and repositories.
4. Deduplicate, screen, and rank relevant candidate works.
5. Download legally available full-text papers and retain metadata-only records for unavailable works.
6. Persist papers for reuse across future projects.
7. Extract full-text evidence while retaining document/page/chunk provenance.
8. Analyse each paper independently before cross-paper synthesis.
9. Compare methods, algorithms, datasets, metrics, results, limitations, and gaps without mixing paper identities.
10. Verify factual claims against exact source spans.
11. Generate comparison tables, charts, and flowcharts from structured and traceable data.
12. Accept a user DOCX template and reproduce its supported styles and layout requirements.
13. Generate polished DOCX reports with correct fonts, headings, spacing, borders, alignment, captions, headers, footers, page numbering, and references as specified by the template.
14. Run document structural QA and rendered visual QA where available.
15. Save the completed report with its research plan, paper manifest, evidence dossier, citation audit, and execution history.
16. Resume interrupted workflows without losing completed work or corrupting source identity.

---

## 36. Project Development Priority

The immediate implementation priority is:

1. Stabilize existing PDF ingestion and retrieval without deleting current databases.
2. Finalize deterministic source IDs and the canonical source registry.
3. Fix DEEP-mode hierarchical evidence extraction and paper-separated consolidation.
4. Prevent cross-paper attribution errors and improve claim-level citation verification.
5. Build topic-led scholarly discovery, deduplication, screening, and lawful full-text acquisition.
6. Build the persistent research library and download manifest.
7. Implement the dedicated Report Agent and template-based DOCX production subsystem.
8. Complete the five-agent LangGraph workflow with Orchestrator monitoring and resumability.
9. Evaluate research quality and document-template fidelity using a fixed benchmark.
10. Add hybrid search/reranking, research memory, experiment planning, and UI according to the phase roadmap.

**End of APRA project specification.**


---

# Version 3.0 Addendum — Document Fidelity, Smart Orchestration, and Hardware-Aware Models

**This addendum is authoritative for the new requirements introduced in Version 3.0.** It supplements the five-agent architecture and the prior Report Agent, Orchestrator, hardware, and roadmap sections. It contains project requirements only.

## 37. High-Fidelity Document Production System

### 37.1 Product requirement

APRA must generate professional, template-faithful reports rather than merely placing generated text into a DOCX file. The user may provide an existing DOCX/DOTX template, a sample report, formatting instructions, or a combination of these. APRA must produce an editable DOCX and, where possible, a rendered PDF preview.

The target is **high structural and visual fidelity to a specified template and renderer**, not an unsupported promise of pixel-identical rendering on every Word-compatible application. Microsoft Word, LibreOffice, ONLYOFFICE, fonts, printer metrics, operating systems, and application versions can paginate or render the same DOCX differently. The selected output renderer and its version must be recorded in the document QA manifest.

### 37.2 Separate content intelligence from document engineering

The Report Agent is responsible for report intent, structure, content selection, ordering, captions, tables/figures requirements, citation placement, and template decisions. Deterministic document-engine tools perform the actual file operations.

The LLM must not directly write arbitrary OOXML, invent document API calls, or manually construct the final binary file. It should return validated structured report content and a `DocumentSpec`. The document engine then applies that specification.

### 37.3 Required document pipeline

1. **Acquire template:** accept DOCX/DOTX and optional reference report. Preserve the original as immutable input and calculate a SHA-256 hash.
2. **Inspect package:** enumerate DOCX package parts and inspect document sections, page dimensions, margins, orientation, styles, theme, fonts, numbering, section breaks, columns, headers, footers, page borders, tables, images, captions, fields, bookmarks, content controls, and relationships where supported.
3. **Create TemplateProfile:** persist the template's layout and style rules in a versioned JSON record tied to the template hash.
4. **Plan content:** map report sections and content blocks to actual template styles and insertion locations. Prefer named styles, content controls, bookmarks, merge fields, or explicitly configured placeholders.
5. **Populate a copy:** modify a working copy of the template. Never overwrite the source template. Preserve untouched package parts and existing elements wherever possible.
6. **Render tables and figures:** use native editable Word tables for data tables. Generate charts from validated numeric data only. Generate flowcharts from structured node/edge specifications. Insert vector or high-resolution raster figures with captions and source notes; retain the editable source specification separately.
7. **Render preview:** convert the completed DOCX to PDF using the selected target renderer when available.
8. **Inspect output:** perform structural checks and page-level visual checks. Detect missing text, unresolved placeholders, table overflow, clipped columns, unexpected blank pages, orphan headings, broken captions, overlapping images, header/footer collisions, page-number errors, and reference-list problems.
9. **Repair loop:** apply bounded deterministic formatting repairs and re-render. Never let the model silently change factual content to fix layout.
10. **Package deliverables:** save DOCX, PDF preview, TemplateProfile, DocumentSpec, source manifest, QA report, renderer/version metadata, and any diagram/chart source files.

### 37.4 Required TemplateProfile fields

- `template_id`, `template_version`, `template_sha256`, `source_path`, `created_at`.
- Page dimensions, orientation, margins, gutter, section definitions, columns, page borders.
- Named styles with font family, size, colour, weight, line spacing, indentation, paragraph spacing, keep-with-next, and related properties.
- Header/footer definitions, page-number fields, title-page behaviour, different-first-page and odd/even-page settings.
- Numbering definitions, heading hierarchy, caption styles, table styles, cell margins, borders, shading, widths, repeated header rows, and split-row policy.
- Image/figure sizing and placement rules.
- Citation style and bibliography layout rules.
- Placeholders, bookmarks, content controls, insertion anchors, and protected boilerplate.
- Unsupported or uninspected template features and confidence/status for each extracted property.

### 37.5 Word formatting requirements

Support, where the chosen engine and template allow:

- Font family, font size, bold, italic, underline, font colour, text highlighting, and character styles.
- Paragraph alignment, indentation, line spacing, before/after spacing, tabs, widow/orphan controls, keep-with-next, keep-lines-together, and page-break-before.
- Heading hierarchy, multilevel numbering, lists, captions, cross-references, footnotes/endnotes where supported, TOC fields, list-of-figures/tables fields, and bibliography.
- Page size, orientation, margins, gutter, section breaks, columns, page borders, header/footer distances, page-number fields, and first-page/odd-even header variants.
- Native editable Word tables with explicit widths, cell margins, vertical alignment, row splitting policy, repeated header rows, borders, shading, merged cells, captions, and source notes.
- Charts and flowcharts with deterministic source data/specifications, captions, numbering, alternative text where supported, and provenance.
- Equations, symbols, and code blocks where supported by the renderer and file format.

### 37.6 Document renderer technology strategy

APRA must use a renderer abstraction so the document engine can be changed without changing the five-agent workflow.

**Recommended initial stack:**

- Python remains the main application/orchestration language.
- `docxtpl` may be used for placeholder-driven template population.
- `python-docx` may be used for common paragraphs, styles, tables, sections, and straightforward edits.
- A dedicated OOXML adapter must handle advanced Word elements not adequately exposed by the high-level Python API.
- LibreOffice headless may be used for reproducible local DOCX-to-PDF rendering and preview generation, with explicit acknowledgement that its pagination may differ from Microsoft Word.
- Use a visual inspection stage on rendered PDF pages. A DOCX that opens successfully is not automatically visually correct.

**Advanced engine options:**

1. **C# / Microsoft Open XML SDK:** suitable for strongly typed, low-level WordprocessingML package manipulation and detailed template-preserving edits. It creates/edits document structure; a separate renderer is still needed for visual pagination and PDF output.
2. **Java / docx4j:** open-source Apache License 2.0 library for reading, creating, editing, binding data to, and manipulating DOCX/OOXML packages. It supports template substitution, content controls, styles, charts, and multiple PDF conversion strategies. Evaluate the selected PDF conversion route and fidelity before adoption.
3. **ONLYOFFICE Document Builder:** offers cross-platform DOCX/PDF creation, editing, conversion, and a JavaScript API. Its distribution is dual-licensed; check the exact license and commercial-use terms before choosing it. Do not assume that a public repository means every deployment is covered by a permissive open-source licence.
4. **Microsoft Word automation:** may be used for interactive local Windows quality assurance when Word is installed and the user explicitly enables it. Do not make unattended server-side Office COM automation a required deployment dependency.

Do not introduce Python, Java, C#, and JavaScript document engines simultaneously. Start with one renderer adapter and a small template benchmark. Add a second engine only if measured fidelity or functionality justifies the operational complexity.

### 37.7 Recommended renderer decision process

- Start with a template-first DOCX workflow using `docxtpl`/`python-docx` plus isolated OOXML helpers.
- Keep a renderer interface such as `inspect_template`, `populate_template`, `apply_styles`, `insert_table`, `insert_figure`, `save_docx`, `render_pdf`, and `inspect_rendered_pages`.
- If required Word elements cannot be preserved or edited reliably, evaluate docx4j or the Open XML SDK behind the same interface.
- If a supported and licensed high-fidelity JS engine is selected, implement it as a separate document-engine service called by the Python Report Agent. Do not mix its low-level code into `report_agent.py`.
- For Microsoft Word as the final target, verify the result in Microsoft Word where available. For LibreOffice as the final target, render and inspect using the same LibreOffice version used for delivery.

### 37.8 Document acceptance benchmark

Create a template test suite containing at least:

- A simple two-page report template.
- An institutional/college project report template with cover page and headers/footers.
- A dense literature-review table template.
- A template with landscape sections and wide tables.
- A template containing logos, page borders, captions, numbering, TOC fields, and bibliography styles.

For every generated document, test:

- Source template hash is unchanged.
- Expected sections and named styles are present.
- Required fonts, sizes, colours, borders, margins, alignments, spacing, headers and footers are structurally correct.
- No required placeholder remains unresolved.
- All tables and figures have correct captions and source/provenance metadata.
- DOCX can be reopened and parsed.
- PDF preview is generated when the renderer is available.
- Every rendered page is inspected for clipping, overflow, broken pagination, blank pages, and overlaps.
- Visual-difference measurements may be used for stable template regions, but dynamic text/content regions must not be judged by naive pixel identity alone.

A report must receive separate statuses for `content_verified`, `structure_valid`, `template_compliant`, and `visual_qa_passed`. Do not collapse these into a single vague `success` flag.

---

## 38. Smart Orchestrator and Agent Completion Contracts

### 38.1 Core requirement

The Orchestrator must not treat an agent's natural-language statement such as "done" or "task completed" as proof of completion. Each agent and each significant subroutine must return a machine-readable result. The Orchestrator evaluates that result against predeclared acceptance criteria and deterministic validators.

### 38.2 Task contract

Every agent task must be created with:

- `task_id`, `parent_task_id`, `request_id`, `project_id`.
- `agent_name`, `subroutine_name`, `task_type`.
- `input_artifact_ids` and `dependency_task_ids`.
- `expected_output_schema` and `required_artifact_types`.
- `completion_checks` and `quality_thresholds`.
- `max_retries`, `timeout_seconds`, `resource_profile`.
- `created_at`, `started_at`, `finished_at`.
- `idempotency_key` and `checkpoint_ref`.

### 38.3 Standard TaskResult

Each task returns a validated `TaskResult` with:

- `task_id`, `agent_name`, `subroutine_name`.
- `status`: `queued`, `running`, `completed`, `partial`, `failed`, `blocked`, or `needs_human_review`.
- `artifacts`: immutable artifact IDs or storage references, not large in-memory document bodies.
- `metrics`: counts, coverage, duration, page/chunk totals, source counts, token counts where known.
- `validation_results`: named checks with `passed`, `failed`, or `not_run` status and details.
- `warnings`, `errors`, `error_code`, `retryable`, `retry_count`.
- `model_profile`, `quality_mode`, `reasoning_mode`, and version metadata.
- `completion_evidence`: machine-readable evidence that the task's required outputs exist and passed their required checks.

### 38.4 Completion rules by agent

**Coordinator Agent:**
- Request intent and deliverable type are classified.
- Scope, topic, timeframe, source constraints, output type, report template, and quality mode are captured or marked unknown.
- A validated research plan exists with ordered tasks, dependencies, search concepts, screening criteria, and success criteria.
- Ambiguous high-impact requirements are surfaced for user confirmation.

**Retrieval Agent:**
- Each configured provider search has a result status, even when zero results are found.
- Candidate works have normalized metadata and deduplication identifiers.
- Screening decisions have recorded reasons.
- Each work has a full-text state: `downloaded`, `open_access_link`, `abstract_only`, `metadata_only`, `unavailable`, or `rejected`.
- Downloaded files pass file-type, size, checksum, and duplicate checks.
- Every stored paper has a durable library record ID and source/rights metadata.
- Do not mark a target as fully retrieved if only metadata or an abstract is available.

**Retrieval subroutines:**
- Search-provider adapter: returns provider, query, timestamp, status, result count, paging/exhaustion state, and error details.
- Paper screening: returns decision, criteria, score/rationale, and reviewer status.
- PDF acquisition: returns file or link state, license/availability evidence, checksum, and validation result.
- PDF extraction: returns total pages, text-bearing pages, empty/unextractable pages, and extraction warnings.
- Indexing: returns source/chunk IDs, embedding count, failed chunks, and index version.

**Citation and Evidence Agent:**
- Every factual claim in the draft has a claim ID.
- Every citation resolves to an immutable source record and, where possible, an exact evidence span/page.
- Citation paper identity must match the corresponding source registry record.
- Numerical values, dates, named algorithms, dataset names, and author/publication metadata receive stricter checks.
- Statuses include `supported`, `partially_supported`, `unsupported`, `contradicted`, and `not_verifiable`.
- An AI-assisted audit must be distinguished from deterministic metadata validation and human review.
- Unsupported or contradicted claims cannot pass the evidence quality gate as verified facts.

**Report Generation Agent:**
- A validated `ResearchReport` and `DocumentSpec` exist.
- Required headings, sections, tables, diagrams, captions, citations, and references are present.
- DOCX file exists, has non-zero size, and can be reopened/parsed.
- Required template styles and structural settings pass applicable validators.
- No unresolved placeholders or missing required content remain.
- PDF preview and visual QA status are recorded separately.
- If a renderer is unavailable, mark visual QA as `not_run`, not `passed`.

**Orchestrator:**
- All required dependencies have completed or are explicitly waived by a user-approved policy.
- Required artifacts exist and their hashes/IDs resolve.
- All mandatory validators have been run.
- Task completion status is derived from results, not the agent's natural-language response.
- The graph is checkpointed before and after expensive stages.
- A task may be `partial` or `needs_human_review` even when some output is available.

### 38.5 Subroutine-level monitoring

The Orchestrator must monitor individual subroutines, not only the five top-level agents. Examples include provider search, deduplication, paper screening, download, extraction, chunking, embedding, evidence extraction, synthesis, citation audit, template inspection, DOCX rendering, PDF conversion, and document QA.

Each subroutine emits a structured progress event with:

- `task_id`, `subtask_id`, `agent_name`, `operation`.
- `status`, `progress_current`, `progress_total`, `progress_unit`.
- `started_at`, optional `finished_at`.
- `artifact_refs`, `metrics`, `warnings`, and `errors`.

Long-running work must report progress and allow safe interruption/resumption.

### 38.6 Retry and recovery policy

- Retry only errors classified as transient or explicitly retryable.
- Use bounded retries and a configurable backoff policy for provider/network failures.
- For context-length failures, split the input or reduce the bounded batch; do not merely increase `num_predict`.
- For schema-format failures, use a repair/validation step with the same source IDs; never fabricate provenance.
- Do not automatically change reasoning mode, model, quality mode, or privacy settings.
- Use idempotency keys to prevent duplicate downloads, duplicate library records, duplicate report versions, and repeated side effects.
- Store intermediate artifacts on disk/database and checkpoint their IDs.
- On resume, reuse valid completed artifacts only when source hashes, prompt/schema versions, model profile, and pipeline version match the cache policy.

### 38.7 Quality gate state machine

A task may finish execution without passing its quality gate. The final status must distinguish:

- `execution_completed`: all planned operations ended.
- `artifact_complete`: expected artifacts exist.
- `content_quality_passed`: content validators passed.
- `provenance_passed`: citations/source mappings passed.
- `document_structure_passed`: DOCX structure and formatting checks passed.
- `visual_qa_passed`: rendered document inspection passed.
- `human_approval`: user-approved where required.

The final report is `release_ready` only when all mandatory gates for that report type pass. A user may explicitly request an unverified draft, but it must remain labelled as a draft.

---

## 39. Hardware Profiles and Local Model Deployment

### 39.1 Supported hardware profiles

| Profile | System RAM | GPU | Intended use |
|---|---:|---|---|
| Development Profile A | 8 GB | RTX 2050 Laptop, 4 GB VRAM | Small quantized models, sequential tools, short context, low concurrency |
| Development Profile B | 16 GB | RTX 3050, 6 GB VRAM | Preferred local development profile, moderate quantized models, bounded context, sequential deep research |
| Recommended future upgrade | 32 GB or more | 8–12 GB or more VRAM | More comfortable 7B–14B quantized-model experiments and longer contexts; still benchmark actual workload |

Actual performance depends on GPU variant/TGP, VRAM availability, system RAM pressure, memory bandwidth, CPU, thermal limits, storage speed, context length, quantization, Ollama version, and other running applications. Model download size is not the same as runtime VRAM use.

### 39.2 Current baseline

- Keep `qwen3.5:4b` as the initial baseline because it is already integrated and tested in the prototype.
- Start with a moderate context (for example, 4K) and small sequential batches.
- Use `ollama ps` and GPU/system monitoring to check whether model weights are GPU-resident, partially offloaded, or CPU-resident.
- Do not run multiple large local LLMs concurrently on the 6 GB GPU profile.
- Do not set very large context sizes simply because the model card advertises a large maximum context. Context capacity is distinct from available runtime memory.

### 39.3 Candidate model evaluation list

These are candidates for local evaluation, not guaranteed winners. Test the exact Ollama tag, quantization, tool-call behaviour, structured-output reliability, reasoning behaviour, latency, peak VRAM, and peak system RAM before selecting a role-specific default.

| Candidate | APRA role to test | Fit on 16 GB RAM / 6 GB VRAM | Notes |
|---|---|---|---|
| `qwen3.5:4b` | General agent, coordinator, drafting, tools | Best initial fit among these candidates; still monitor context/cache | Already integrated. Current Ollama library lists a Q4_K_M build around 3.3 GB and exposes tools/thinking family capabilities. |
| `qwen3:8b` | General reasoning and tool-use benchmark | Tight; Q4 model listing around 5.2 GB before runtime/KV-cache overhead; may need short context or CPU offload | Test at 4K context; do not assume fully GPU-resident operation. |
| `deepseek-r1:8b` | Research reasoning and difficult analysis benchmark | Tight; listed around 5.2 GB; likely requires careful context/offload settings | Reasoning-oriented distillation. May be verbose and slow for long multi-stage jobs; evaluate tool calls and output-format compliance. |
| `gemma4:e2b` | Multimodal/document-page interpretation and alternative reasoning benchmark | Borderline/variable; model listing size range can approach or exceed 6 GB | Evaluate whether vision/page-understanding capabilities add value to APRA's scanned-page workflow. Check exact model terms. |
| `qwen3.5:9b` | Higher-quality generation experiment | Model listing around 6.6–7.6 GB, larger than 6 GB VRAM before runtime overhead; CPU offload likely | May run with 16 GB system RAM under tight conditions but can be slow and memory-constrained. Not the default recommendation. |
| `gpt-oss:20b` | Larger reasoning/agent benchmark on stronger hardware | Not recommended for this 16 GB RAM / 6 GB VRAM machine; Ollama package is about 14 GB | Requires much more memory headroom. Consider only on a stronger workstation or a suitably provisioned remote GPU. |

### 39.4 Model routing policy

APRA must not assume one model is best for all tasks. Implement a model registry with named profiles, for example:

- `router_model`: small, fast model for classification and routing.
- `analysis_model`: stronger reasoning model for evidence synthesis and research-gap analysis.
- `document_model`: instruction-following model for polished report drafting and structured content.
- `vision_model`: multimodal model for page images, figures, and scanned content where required.
- `embedding_model`: separate embedding model for indexing and retrieval.

On the 6 GB VRAM profile, these models should normally run sequentially rather than concurrently. Some tasks should not use an LLM at all: DOI normalization, source-ID allocation, metadata checks, page mapping, file hashing, schema validation, DOCX styles, and document rendering should use deterministic code.

### 39.5 Model selection benchmark

Before selecting a production default, create a fixed APRA evaluation pack containing:

- Research questions with known source answers.
- Difficult paper passages with numerical values and tables.
- Claims that are contradicted across papers.
- Citation attribution questions where similar claims appear in different papers.
- Structured JSON extraction tests.
- Tool calling and failed-tool recovery tests.
- Long-document extraction tasks.
- DOCX report drafting tests with fixed requirements.

Measure:

- Claim-level source support precision and recall.
- Correct paper/page attribution.
- Citation metadata accuracy.
- Required-field extraction accuracy.
- Unsupported-claim rate.
- Structured-output/schema pass rate.
- Tool call success and argument correctness.
- Tokens per second, wall-clock duration, peak VRAM, peak RAM, and model load time.

Do not choose models using vendor benchmark scores alone. The APRA benchmark must reflect the actual paper corpus, report templates, and tool contracts.

### 39.6 License and use review

APRA must record model name, tag, quantization, model-card URL, licence/terms, and retrieval date. Do not assume every model described as open-weight is OSI-approved open source or carries identical commercial and redistribution rights. Review the specific model card and licence before distributing APRA or using a model in a commercial deployment.

---

## 40. Report Agent Document Engine Interface

The Report Agent must call a stable document-engine interface. The implementation may be Python, Java, C#, JavaScript, or a combination, but the interface and artifact contracts must remain language-independent.

### 40.1 Suggested interface

- `inspect_template(template_ref) -> TemplateProfile`
- `validate_template_profile(profile) -> ValidationResult`
- `create_document_spec(report, template_profile, user_requirements) -> DocumentSpec`
- `populate_template(template_ref, document_spec) -> DocxArtifact`
- `apply_document_styles(docx_ref, style_map) -> DocxArtifact`
- `insert_native_table(docx_ref, table_spec) -> DocxArtifact`
- `insert_figure(docx_ref, figure_spec) -> DocxArtifact`
- `insert_flowchart(docx_ref, flowchart_spec) -> DocxArtifact`
- `insert_citations(docx_ref, citation_manifest) -> DocxArtifact`
- `render_to_pdf(docx_ref, renderer_profile) -> PdfArtifact`
- `inspect_docx(docx_ref) -> StructuralQAResult`
- `inspect_rendered_pdf(pdf_ref) -> VisualQAResult`
- `save_report_bundle(report, docx, pdf, source_manifest, qa_results) -> ReportBundle`

### 40.2 Structured content contract

The LLM produces structured report content, not low-level Word formatting code. `DocumentSpec` specifies:

- Report title, type, author/project metadata, language, output filename.
- Template ID/version/hash and renderer profile.
- Section tree, target word counts, required styles and page-break rules.
- Paragraphs, lists, quotations, equations, tables, figures, flowcharts, captions, footnotes, and references.
- Claim IDs and source IDs attached to each evidence-bearing content block.
- Table schemas, column widths, row data, captions, and source notes.
- Figure asset references, alt text, captions, and placement rules.
- Header/footer/page-number settings and TOC/list-of-figures requirements.
- Required QA checks and acceptance criteria.

### 40.3 Editable versus image-based content

- Literature matrices and data tables should be native editable Word tables.
- Simple charts should use native Word/Excel chart objects when supported by the chosen engine, or use high-resolution images with the data source saved separately.
- Flowcharts may initially be inserted as SVG/PNG while their Graphviz/Mermaid source remains editable as a separate artifact. If editable Word shapes are required, implement a separate DrawingML shape adapter.
- Never create a chart from invented numbers. Numeric data must be linked to validated evidence or user-provided data.

---

## 41. Version 3.0 Implementation Sequence

1. Keep the five-agent boundary and establish typed task/result contracts before increasing agent autonomy.
2. Implement the Orchestrator's deterministic task monitor, completion validators, checkpoints, retry policy, and progress events.
3. Add a model registry and hardware-aware resource profiles for the 8 GB / 4 GB and 16 GB / 6 GB configurations.
4. Benchmark `qwen3.5:4b`, `qwen3:8b`, `deepseek-r1:8b`, and `gemma4:e2b` using the APRA test pack. Evaluate `qwen3.5:9b` only as a CPU-offload experiment on the 16 GB / 6 GB machine.
5. Build the Report Agent's structured `DocumentSpec`, template inspector, and template-profile store.
6. Build a simple template-fill renderer and a fixed report-format test suite.
7. Add deterministic OOXML operations for borders, numbering, fields, headers/footers, and complex tables as required by real template tests.
8. Add a renderer adapter and PDF preview/visual QA. Select LibreOffice, Word-assisted local QA, docx4j, Open XML SDK, or a licensed Document Builder route based on measured results and deployment constraints.
9. Add table/diagram/chart generation from typed data and graph specifications.
10. Integrate the Report Agent subgraph into the five-agent workflow only after its document tools pass standalone tests.
11. Run end-to-end tests from a topic request through scholarly search, lawful paper acquisition, library storage, evidence synthesis, citation audit, DOCX generation, rendering, and final QA.
12. Record quality, fidelity, memory, and runtime measurements in each release.

---

## 42. Official Technical References

The following documentation is the initial implementation reference set. Recheck current versions, compatibility, APIs, and licensing during implementation.

### Model runtimes and model candidates

- Ollama model library: https://ollama.com/library
- Qwen 3.5 in Ollama: https://ollama.com/library/qwen3.5
- Qwen 3 in Ollama: https://ollama.com/library/qwen3
- DeepSeek-R1 in Ollama: https://ollama.com/library/deepseek-r1
- Gemma 4 in Ollama: https://ollama.com/library/gemma4
- GPT-OSS in Ollama: https://ollama.com/library/gpt-oss

### DOCX/document engineering

- python-docx documentation: https://python-docx.readthedocs.io/en/latest/
- docx4j source and documentation: https://github.com/plutext/docx4j
- Microsoft Open XML SDK Wordprocessing documentation: https://learn.microsoft.com/en-us/office/open-xml/word/overview
- ONLYOFFICE Document Builder overview: https://api.onlyoffice.com/docs/document-builder/get-started/overview
- ONLYOFFICE Document Builder repository and licensing information: https://github.com/ONLYOFFICE/DocumentBuilder

### Implementation notes

- python-docx is useful for high-level document structure and template editing, but advanced Word features may require direct OOXML manipulation or a different engine.
- docx4j is an Apache License 2.0 Java library for OOXML document manipulation; review the selected PDF export route and its rendering fidelity.
- Microsoft's Open XML SDK edits the OOXML package and document structure; it is not itself a Word page-layout renderer.
- ONLYOFFICE Document Builder supports document creation/editing/conversion and JavaScript APIs, but its licensing is dual-licensed and must be reviewed before adoption.
- LibreOffice PDF output should be considered a preview from the LibreOffice renderer, not proof that Microsoft Word will paginate the file identically.

**End of Version 3.0 Addendum.**
