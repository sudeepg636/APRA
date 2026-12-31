# APRA — Agentic Personal Research Assistant

**Project specification and AI development handoff**  
**Document version:** 1.0  
**Last updated:** 3 December 2026  
**Project status:** Prototype / staged development  
**Primary implementation language:** Python  
**Initial deployment target:** Local Windows desktop  

---

## 1. Project Overview

### 1.1 Project name

**APRA — Agentic Personal Research Assistant**

### 1.2 Project definition

APRA is a modular, multi-agent research assistant designed to help a user discover, retrieve, understand, compare, verify, organize, and produce research knowledge from local documents and approved online sources.

The system will use a maximum of five cooperating logical agents:

1. **Coordinator Agent** — understands the user's request, identifies the research task, and establishes the task plan and expected deliverable.
2. **Retrieval Agent** — discovers and retrieves relevant information from local research papers and approved online sources.
3. **Orchestrator Agent** — manages execution, agent handoffs, task state, dependencies, retries, checkpoints, and workflow completion.
4. **Citation and Evidence Agent** — maintains source provenance and checks whether report claims are supported by cited evidence.
5. **Report Generation Agent** — creates structured research summaries, comparisons, literature reviews, research-gap reports, experiment plans, and exports.

The agents will be implemented as clearly bounded LangGraph nodes or subgraphs with typed inputs and outputs. Not every node needs to be a separate LLM call. Deterministic Python logic should be used for routing, identifier creation, metadata handling, validation, and other operations that do not require language-model reasoning.

### 1.3 Primary goals

- Build a useful personal research assistant rather than a general-purpose chatbot.
- Support local research documents as the first-class source of truth.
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
- System RAM: 8 GB.
- GPU: NVIDIA RTX 2050 Laptop GPU, 4 GB VRAM.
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
- Discover relevant online papers from configured academic providers.
- Distinguish abstract-only, metadata-only, and full-text sources.
- Record retrieval coverage and search settings.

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
- Manage task progress and intermediate results.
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

Convert validated research evidence and task requirements into clear, structured, useful research deliverables.

### Responsibilities

- Generate structured single-paper summaries.
- Generate multi-paper comparison matrices.
- Generate literature reviews.
- Generate methodology comparisons.
- Extract and compare algorithms and datasets.
- Compare metrics only when evaluation conditions are sufficiently comparable.
- Generate research-gap reports.
- Create experiment plans and project recommendations.
- Generate abstracts, problem statements, objectives, and methodology drafts.
- Format citations using the source references supplied by the Evidence Agent.
- Produce Markdown, DOCX, PDF, and CSV/Excel outputs as required.
- Include a coverage statement and verification status in each applicable report.

### Inputs

- Validated evidence dossier.
- Verification results.
- Report type and requested structure.
- User's project context and style requirements.

### Outputs

A structured `ResearchReport` containing:

- Report metadata.
- Executive summary.
- Sections and subsections.
- Claims and evidence references.
- Tables.
- Research gaps with explicit labels.
- Limitations and uncertainty notes.
- Coverage and verification summary.
- Export artifact references.

### Tools

| Tool | Responsibility |
|---|---|
| `build_summary_report` | Create a structured single-paper summary. |
| `build_comparison_matrix` | Create a multi-paper comparison table. |
| `build_literature_review` | Organize evidence into a literature review. |
| `build_research_gap_report` | Separate reported gaps from inferred gaps. |
| `build_experiment_plan` | Create an evidence-informed experimental plan. |
| `format_citations` | Render references from validated source records. |
| `render_markdown` | Generate Markdown output. |
| `export_docx` | Export reports to DOCX. |
| `export_pdf` | Export reports to PDF. |
| `export_csv` | Export comparison matrices and extracted data. |
| `save_report` | Save a report and its evidence manifest. |

### Must not do

- Invent authors, titles, years, algorithms, metrics, dataset names, or page numbers.
- Reassign a paper's evidence to another paper.
- Turn an inferred research gap into an author-reported gap.
- Remove verification warnings to make a report appear complete.
- Present AI-assisted checks as independent scientific validation.

---

## 6. Agent Responsibilities and Handoff Summary

| Agent | Main question answered | Main output | Primary tools |
|---|---|---|---|
| Coordinator | What does the user need? | Validated research request and high-level plan | Intent classification, project context, memory retrieval |
| Retrieval | What evidence is available? | Source-linked evidence records | PDF ingestion, vector search, keyword search, reranking, web search |
| Orchestrator | What runs next and how? | Controlled execution state and task results | Dispatch, checkpoint, retry, budget, merge, human review |
| Citation and Evidence | Does each claim match its source? | Claim-level verification records | Source resolver, span lookup, citation checks, support audit |
| Report Generation | How should validated findings be presented? | Structured final report and exports | Summary, matrix, literature review, citation renderer, exporters |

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

Target modular structure after gradual refactoring:

```text
APRA/
│
├── main.py
├── config.py
├── README.md
├── pyproject.toml
├── .env.example
│
├── apra/
│   ├── __init__.py
│   │
│   ├── agents/
│   │   ├── coordinator.py
│   │   ├── retrieval_agent.py
│   │   ├── orchestrator.py
│   │   ├── citation_agent.py
│   │   └── report_agent.py
│   │
│   ├── graph/
│   │   ├── state.py
│   │   ├── nodes.py
│   │   ├── routing.py
│   │   ├── workflow.py
│   │   └── checkpoints.py
│   │
│   ├── retrieval/
│   │   ├── pdf_loader.py
│   │   ├── metadata.py
│   │   ├── chunking.py
│   │   ├── embeddings.py
│   │   ├── vector_store.py
│   │   ├── keyword_search.py
│   │   ├── hybrid_search.py
│   │   ├── reranker.py
│   │   └── web_retrieval.py
│   │
│   ├── evidence/
│   │   ├── source_registry.py
│   │   ├── evidence_store.py
│   │   ├── claim_extraction.py
│   │   └── provenance.py
│   │
│   ├── verification/
│   │   ├── citation_validator.py
│   │   ├── claim_verifier.py
│   │   ├── attribution_check.py
│   │   └── quality_gate.py
│   │
│   ├── reports/
│   │   ├── summarizer.py
│   │   ├── comparison.py
│   │   ├── literature_review.py
│   │   ├── research_gaps.py
│   │   ├── experiment_planner.py
│   │   ├── markdown_export.py
│   │   ├── docx_export.py
│   │   └── pdf_export.py
│   │
│   ├── memory/
│   │   ├── conversation_memory.py
│   │   ├── project_memory.py
│   │   └── research_memory.py
│   │
│   ├── tools/
│   │   ├── calculator.py
│   │   ├── file_tools.py
│   │   ├── web_tools.py
│   │   └── academic_tools.py
│   │
│   ├── storage/
│   │   ├── sqlite_store.py
│   │   ├── chroma_store.py
│   │   └── artifact_store.py
│   │
│   ├── schemas/
│   │   ├── requests.py
│   │   ├── sources.py
│   │   ├── evidence.py
│   │   ├── claims.py
│   │   └── reports.py
│   │
│   └── ui/
│       └── streamlit_app.py
│
├── research_papers/
├── chroma_db/
├── data/
│   ├── apra.sqlite
│   ├── memory.sqlite
│   └── checkpoints.sqlite
│
├── outputs/
│   ├── summaries/
│   ├── comparisons/
│   ├── literature_reviews/
│   └── experiment_plans/
│
├── logs/
│
└── tests/
    ├── test_ingestion.py
    ├── test_retrieval.py
    ├── test_source_registry.py
    ├── test_citations.py
    ├── test_comparison.py
    ├── test_quality_gate.py
    └── test_graph_workflow.py
```

Refactor incrementally. Keep the current prototype files operational until their functionality has been migrated and regression-tested.

---

## 18. Development Roadmap and Acceptance Criteria

## Phase 0 — Project Setup and Baseline

### Tasks

- Back up current working code and databases.
- Create a Git repository.
- Record Python and package versions.
- Record Ollama model and embedding-model versions.
- Separate configuration from business logic.
- Create a small fixed evaluation set using existing research PDFs.
- Establish logs and predictable error messages.

### Deliverables

- Version-controlled APRA repository.
- Environment file and setup instructions.
- Backup procedure.
- Baseline test set.

### Exit criteria

- The current prototype can be restored.
- Existing indexed PDFs can be queried.
- A clean environment can install dependencies.

## Phase 1 — Stabilize the Existing Single-Agent Prototype

### Tasks

- Stabilize Ollama connection handling.
- Stabilize PDF ingestion and semantic retrieval.
- Fix menu and error-handling issues.
- Make summarization bounded and resumable.
- Make source references deterministic.
- Separate reasoning and quality settings.
- Add tests for empty results, missing files, large documents, and connection failures.

### Deliverables

- Stable local PDF RAG.
- Working single-paper summary.
- Stable local memory and web-search tools.

### Exit criteria

- Repeated test runs produce consistent source metadata.
- No source IDs are invented by the LLM.
- Token/context errors are handled with bounded splitting.
- Existing memory data remains intact.

## Phase 2 — Retrieval Quality Foundation

### Tasks

- Improve metadata extraction.
- Add page/section-aware token-based chunking.
- Preserve character offsets and source hashes.
- Add BM25 or equivalent keyword retrieval.
- Implement hybrid retrieval.
- Add a reranking step.
- Add deduplication and metadata filters.
- Track selected and processed chunk coverage.
- Evaluate retrieval against manually prepared research questions.

### Deliverables

- Hybrid retrieval engine.
- Source registry.
- Retrieval evaluation report.

### Exit criteria

- Relevant passages appear consistently in top-k results.
- Paper and page metadata are correct.
- Duplicate chunks and duplicate papers are handled.

## Phase 3 — Structured Evidence Pipeline

### Tasks

- Define Pydantic data contracts.
- Create deterministic source IDs.
- Store evidence spans independently of model outputs.
- Add evidence extraction for objective, method, algorithm, dataset, metric, result, limitation, and future work.
- Preserve evidence per paper.
- Implement hierarchical map/reduce processing with bounded batches.
- Store intermediate evidence dossiers on disk.
- Add versioning for extraction prompts and models.

### Deliverables

- Structured paper dossiers.
- Evidence and provenance store.
- Resumable extraction pipeline.

### Exit criteria

- All extracted findings link to original source spans.
- A failed model call does not destroy or reassign source metadata.
- DEEP processing can resume without repeating completed batches.

## Phase 4 — Implement the Five Agent Roles Independently

### Tasks

- Implement Coordinator input classification and planning.
- Implement Retrieval Agent as a bounded retrieval subgraph.
- Implement Orchestrator with deterministic task state and retry policies.
- Implement Citation and Evidence Agent with claim-level checks.
- Implement Report Generation Agent with structured outputs.
- Test each agent independently with mock inputs and known outputs.

### Deliverables

- Five independently testable agent modules.
- Agent tool registry.
- Typed input/output contracts.

### Exit criteria

- Each agent has a single clear responsibility.
- Tool permissions are restricted to the relevant role.
- Agents exchange structured state rather than unbounded free-form chat.

## Phase 5 — Multi-Agent LangGraph Integration

### Tasks

- Build top-level graph state.
- Add agent nodes/subgraphs.
- Add conditional routing.
- Add bounded retries and error states.
- Add checkpoints and resume support.
- Add human-review interrupts.
- Add progress events and task logs.
- Test each workflow with controlled failure injection.

### Deliverables

- Working APRA multi-agent LangGraph workflow.
- Resumable research tasks.
- Execution trace.

### Exit criteria

- A single user request can flow through Coordinator, Orchestrator, Retrieval, Citation, and Report roles.
- Failed sub-tasks do not corrupt other agent outputs.
- The graph terminates correctly and does not loop indefinitely.

## Phase 6 — Citation Verification and Evidence Quality Gate

### Tasks

- Decompose reports into atomic factual claims.
- Resolve every source ID deterministically.
- Check document and page identity.
- Check each claim against the exact original passage.
- Verify numerical values separately.
- Detect cross-paper attribution errors.
- Separate reported and inferred research gaps.
- Add quality-gate thresholds and manual-review outcomes.
- Keep an audit trail for each claim.

### Deliverables

- Claim-level audit.
- Citation and provenance validator.
- Evidence quality gate.

### Exit criteria

- No citation is rendered from an unresolved source ID.
- Cross-paper citation mixing is blocked.
- Unsupported claims are removed or visibly flagged.
- The audit result is not confused with a successful report-quality result.

## Phase 7 — Advanced Research Reports

### Tasks

- Implement paper summaries.
- Implement comparison matrix generation.
- Implement literature-review generation.
- Implement reported/inferred research-gap analysis.
- Implement algorithm and dataset comparisons.
- Implement experiment-plan generation.
- Add Markdown, DOCX, and PDF export.
- Include source manifests and verification status in saved reports.

### Deliverables

- Academic report generator.
- Comparison and literature-review formats.
- Export tools.

### Exit criteria

- Reports use only validated source records for factual claims.
- Each output includes its coverage and verification status.
- Exported documents preserve citations and tables.

## Phase 8 — Personal and Research Memory

### Tasks

- Separate user, project, conversation, and research memory.
- Store source-linked findings.
- Add memory deduplication.
- Add update and delete operations.
- Add provenance and timestamps.
- Add project workspaces.
- Add memory retrieval tests.

### Deliverables

- APRA research memory system.
- Project-specific memory interface.

### Exit criteria

- Saved research facts can be recalled with their source references.
- Unverified model suggestions are not stored as verified findings.
- Memory can be corrected and deleted safely.

## Phase 9 — Online Academic Research

### Tasks

- Add Crossref integration.
- Add OpenAlex integration.
- Add Semantic Scholar integration where available.
- Add academic web search.
- Add metadata deduplication.
- Add publication-date and retrieval-date tracking.
- Add full-text availability labels.
- Add local-versus-online evidence comparison.

### Deliverables

- Academic discovery service.
- Source metadata records.
- Online research workflows.

### Exit criteria

- All online claims retain canonical URLs and retrieval timestamps.
- Abstract-only sources are never presented as full text.
- Duplicate records are identified.

## Phase 10 — Agentic Research Planning

### Tasks

- Add research task decomposition.
- Add multi-question research plans.
- Add source discovery and retrieval loops.
- Add evidence sufficiency checks.
- Add bounded follow-up search.
- Add user approval before sensitive or external actions.
- Add research progress and resumability.

### Deliverables

- End-to-end autonomous research workflow with human oversight.

### Exit criteria

- APRA can plan and execute a multi-step research request.
- Each sub-task has a clear completion criterion.
- Unresolved questions and failures are reported honestly.

## Phase 11 — User Interface

### Tasks

- Build a Streamlit dashboard.
- Add project and paper library screens.
- Add chat interface.
- Add FAST/DEEP and reasoning settings.
- Add task progress and stage logs.
- Add citation inspection panel.
- Add report preview and export.
- Add settings and source-management screens.

### Deliverables

- Local APRA desktop/web interface.

### Exit criteria

- Users can perform all core workflows without the terminal.
- Long-running tasks show progress and can resume.
- Reports and citations are inspectable.

## Phase 12 — Evaluation, Hardening, and Release

### Tasks

- Create a labelled research QA benchmark.
- Evaluate retrieval quality.
- Evaluate source attribution and citation accuracy.
- Evaluate factual claim support.
- Evaluate research-gap quality with human review.
- Test long PDFs, malformed PDFs, scanned PDFs, and missing metadata.
- Test Ollama unavailable, model timeout, context overflow, and interrupted execution.
- Test backups and database recovery.
- Document limitations and user guidance.

### Deliverables

- APRA release candidate.
- Evaluation report.
- Installation and usage guide.
- Known-limitations register.

### Exit criteria

- Critical source-attribution errors are eliminated in the evaluation set.
- All core workflows pass regression tests.
- Failures are recoverable and visible.
- The system can be installed and demonstrated reproducibly.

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

## 29. Project Development Priority

The immediate implementation priority is:

1. Stabilize the existing PDF ingestion and retrieval code.
2. Finalize deterministic source IDs and the canonical source registry.
3. Fix DEEP-mode hierarchical evidence extraction and consolidation.
4. Fix paper-separated dossiers and cross-paper attribution.
5. Improve claim-level citation verification and quality gating.
6. Establish a labelled evaluation benchmark.
7. Implement the five logical agents as independent modules.
8. Integrate the five roles into a resumable LangGraph workflow.
9. Add hybrid search and reranking.
10. Add advanced reports, project memory, online research, experiment planning, and UI in later phases.

**End of APRA project specification.**
