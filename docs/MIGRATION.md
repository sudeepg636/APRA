# Migration from LG_AGENT prototype (2026-12-06)

The old folders were **copied, not moved**. `C:\SG\test_models\LG_AGENT` and
`C:\SG\report_agent` are unchanged and still run on their own data.

## Behaviour check

The old `pdf_rag.py` and the new package were run side by side on separate copies of
the same data. Identical output for: chunking, section-aware + page PDF extraction,
paper listing, BM25 ranking, hybrid search (3 live queries), canonical IDs, DEEP
summary of `Study_of_Packet_Sniffer_Tools.pdf`, and the full 3-paper comparison report.

## Where things went

| Old (LG_AGENT) | New (APRA) |
|---|---|
| `pdf_rag.py` config block | `apra/config.py` |
| `pdf_rag.py` Ollama helpers | `apra/services/llm_service.py` |
| `pdf_rag.py` embeddings | `apra/services/embedding_service.py` |
| `pdf_rag.py` Chroma client | `apra/storage/chroma_store.py` |
| `evidence_store.py` | `apra/storage/evidence_store.py` (+ `get_evidence_store()`) |
| `pdf_rag.py` IDs, `assign_source_ids` | `apra/tools/evidence/provenance.py` |
| `pdf_rag.py` `clean/extract_pdf_text`, `academic_compare.extract_pdf_sectioned` | `apra/tools/documents/pdf_loader.py` |
| `pdf_rag.py` `split_text` | `apra/tools/retrieval/chunking.py` |
| `pdf_rag.py` `index_pdf`, `ingest_pdfs` | `apra/tools/retrieval/indexing.py` |
| `pdf_rag.py` BM25 | `apra/tools/retrieval/keyword_search.py` |
| `pdf_rag.py` `search_research_papers` | `apra/tools/retrieval/hybrid_search.py` |
| `pdf_rag.py` chunk access, `list_indexed_pdfs` | `apra/tools/retrieval/corpus.py` |
| `pdf_rag.py` extraction + validation | `apra/tools/evidence/extraction.py` |
| `pdf_rag.py` dossier build/cache, `facts_for`, `rank_facts` | `apra/tools/evidence/dossier.py` |
| `academic_compare.py` guards (`assert_source_attribution`, `numbers_covered`, `infer_evidence_status_v2`) | `apra/verification/attribution_check.py` |
| `academic_compare.py` `NLIVerifier` | `apra/verification/nli.py` |
| `academic_compare.py` comparison + gate + markdown | `apra/reports/comparison_builder.py` |
| `pdf_rag.py` `compare_all_papers`, appendix | `apra/reports/comparison_report.py` |
| `pdf_rag.py` `summarize_paper` | `apra/reports/summary_builder.py` |
| `pdf_rag.py` menu | `apra/cli/rag.py` → `python main.py rag` |
| `lg_agent.py` | `apra/chat/{prompts,tools,agent}.py`, `apra/cli/chat.py` → `python main.py chat` |
| `memory.py` | `apra/tools/memory/user_memory.py` |
| `web_search.py` | `apra/tools/web/web_search.py` |
| `C:\SG\report_agent` | `packages/report_agent` (unchanged copy) |

## Data

| Old | New |
|---|---|
| `chroma_db/` | `data/chroma_db/` |
| `research_library/evidence/apra_evidence.sqlite3` | `data/evidence/apra_evidence.sqlite3` |
| `data/memory.sqlite` | `data/memory.sqlite` |
| `agent_memory.sqlite` (LangGraph checkpoints) | `data/checkpoints.sqlite` |
| `research_papers/*.pdf` | `research_library/papers/` |
| `research_library/audits/` | `research_library/audits/` |
| `outputs/*.md` | `outputs/reports/` |
| `agent_files/` | `workspace/agent_files/` |

## Changes on purpose

- **Bug fix:** `lg_agent.py` imported `summarize_pdf` from `pdf_rag`, which no longer existed, so the
  chat agent could not start. The `get_research_paper_content` tool now calls `summarize_paper`.
- FAST/DEEP and reasoning are one shared `settings` object (`apra.config.settings`) instead of
  module globals, so a toggle reaches every module.
- `ddgs` is imported only when a web search runs; chat starts without it.
- Chroma, the evidence store and the chat model open on first use, not at import.
- `.env` file support (`.env.example`).
- Removed dead code: `_render_facts`, `_fact_citation`, `infer_evidence_status` wrapper (never called).

## Stage B (2026-12-06): page provenance bug fixed, index rebuilt

**Bug (also present in the original LG_AGENT `pdf_rag.py`):** PyMuPDF 2.2 layout chunks expose
`page_start`/`page_end`/`types`; the code read `meta.page`/`meta.type`, which are always `None`.
Effects: every section-aware chunk was labelled **page 1**; the chunk counter restarted per block,
so chunks collided on the same id and overwrote each other (`Packetsniffing.pdf`: 16 of 51 chunks
indexed); heading-only blocks were not skipped; re-running Ingest would have relabelled everything page 1
and shrunk the index further. The index that existed before the fix had been built when page data
was still available: a check of the last pre-fix report found its quoted pages correct (72/75 by a
strict check). Its real problem was coverage: 93 of 137 chunks indexed.

Verification after the fix: in the DEEP comparison `outputs/reports/comparison_20261206_143120.md`,
all 75 appendix quotations were found on exactly their cited page (hyphen-joined page text).

**Fix:** pages read from `page_start`/`page_end`; multi-page blocks split at page boundaries and every
chunk's page verified against the page text (`locate_page`, `page_verified` flag); chunk index unique
per page; duplicate ids now abort indexing. Index rebuilt: 137 chunks (66/51/20), 0 unverified.
Only 1 cached extraction survived (chunk texts changed), so the next DEEP run re-extracts.
`EvidenceStore.sync_document_sources` now carries cached extractions over when identical text
only moves to a new page/chunk position.

**Added:** `schemas/evidence.py` (`RetrievedPassage`, `SourceRecord`), `schemas/coverage.py`,
`hybrid_search()` (typed, filename filter), `resolve_source_id()` (short or canonical id → exact
passage, hash-checked), per-paper manifests in `research_library/manifests/`, the six coverage
measures (spec 9.6) in summaries and comparisons, 15 failure/resume tests.

## Stage C (2026-12-06): data contracts

All in `apra/schemas/`, exported from `apra.schemas`. Unknown fields are rejected everywhere.

| Module | Contracts | Spec |
|---|---|---|
| `common.py` | enums (`TaskType`, `SupportStatus`, `VerificationMethod`, `TaskStatus`, `CheckStatus`, `FullTextState`, `AgentName`, `QualityMode`), source-id formats (single definition, used by `provenance.py`), `new_id`, `idempotency_key` | 8.1, 38 |
| `request.py` | `ResearchRequest` (+ `from_settings`) | 7.1 |
| `documents.py` | `SourceDocument` (+ `from_manifest`), `CandidatePaper`, `ProviderSearchResult`, `ScreeningDecision`, DOI/title normalisation | 7.2, 33.2, 38.4 |
| `evidence.py` | `SourceRecord`, `RetrievedPassage`, `EvidenceItem`, `ExtractedFact`, `ResearchFinding` | 7.3, 7.4, 9.5 |
| `claims.py` | `Claim` (numeric/comparative flags derived from the text), `VerificationResult` (method recorded; supported needs checked ids + excerpt) | 7.5, 8.4, 38.4 |
| `report.py` | `ResearchReport`, `ReportSection`, `QualityGates` (separate gates; draft until mandatory gates pass) | 7.6, 38.7 |
| `tasks.py` | `TaskContract`, `TaskResult`, `ValidationCheck`, `ArtifactRef`, `ProgressEvent`, `ModelProfile`, `derive_status`, `should_retry` | 38.2–38.6 |

`derive_status(contract, result)` decides the real task status from the checks, thresholds and
artifacts; an agent reporting "completed" is never taken at its word.

**Model registry (spec 39.4):** `config.model_for(role)` with roles extraction, analysis, chat,
router, document, vision (unset), embedding, nli. All code now uses it instead of indexing
`MODEL_REGISTRY` directly; unknown roles raise.

**Checks:** `scripts/check_contracts.py` validates the real library (137 sources, 3 manifests,
295 dossier facts: all valid). `python -m apra.schemas` exports JSON Schemas to `docs/schemas/`.
23 new tests (71 total).

**Not done in Stage C (on purpose):** the pipeline still passes plain dicts internally; the
contracts are adopted at agent boundaries in G-lite, D, E and F. `packages/report_agent` keeps its
own `spec.py`; mapping `ResearchReport` to it is Stage E.

## Stage D (2026-12-06): Citation and Evidence Agent, evidence gate

| File | What |
|---|---|
| `apra/agents/citation_agent.py` | `CitationAgent`: `verify`, `verify_all`, `audit`, `audit_text`, `run` (returns `TaskResult`); `save_audit`, `render_audit_markdown` |
| `apra/verification/claim_checks.py` | deterministic tools: resolve ids, paper identity, page, quote-in-span, numbers-in-span |
| `apra/verification/support.py` | `check_claim_support`: DeBERTa entailment against the cited span and its verified quote |
| `apra/verification/decompose.py` | `decompose_claims` (finished text → claims), `claims_from_facts` (dossier → claims) |
| `apra/verification/metric_conflicts.py` | same percentage under two metric names inside one paper |
| `apra/reports/evidence_audit.py` | `verify_dossiers` (only SUPPORTED facts are shown), `finalize_audit` (re-checks the finished text) |
| `apra/schemas/claims.py` | `Claim` (+quote, claimed_page, category), `VerificationResult` (+checks, critical_failures), `CitationAudit`, `EvidenceGate` |
| `EvidenceStore` | new `verifications` table (cached audit results; key = claim + source hashes + verifier version) |

**Order per claim:** deterministic checks first (any failure is critical and decided by code), NLI only
afterwards. Thresholds measured on the 295 real facts: entailment ≥ 0.80 → supported (271),
otherwise ≥ 50% term coverage → partially supported (23), contradiction ≥ 0.90 → contradicted (1:
"live stream of *alerts*" vs the paper's "*visualizations*"). Without the NLI model nothing is
marked supported and the gate is REVIEW_REQUIRED.

**Gate (spec 15.3)** over the claims a report presents as facts: REJECTED on any critical failure
(also failures found by re-checking the finished text), REVIEW_REQUIRED if a presented claim is not
fully supported or the audit did not complete, else VERIFIED_DRAFT. Withheld claims and source
inconsistencies are listed in the report's "Citation audit" section; the full audit is saved as JSON
in `research_library/audits/`. Summaries and comparisons now open with the gate line.

**Extraction quality (no re-extraction needed; `VALIDATION_VERSION` keys the dossier cache only):**
limitations that are protocol weaknesses/attack steps → problem, detection steps → methodology;
meta statements ("results were demonstrated in the paper") → objective; measured values in
results/metrics → evaluated (AdvancedNetwork: 1 → 17 evaluated). Appendix quotes are sampled
round-robin across pages. Shared-topic and pair lines now carry source ids.

Real run (2026-12-06): comparison VERIFIED_DRAFT, 63 facts shown, 24 withheld, 94.1%
accuracy/recall conflict flagged on both cells. 92 tests.

**Not done:** LLM-assisted audit (method `llm_audit` exists, unused); `request_targeted_retrieval`
for partially supported claims (most lack the subject because the passage says "It ..."; the
preceding passage usually names it); DOI/URL validation (no web sources yet, Stage G).

## Stage E (2026-12-06): Report Generation Agent, evidence → DOCX/PDF

New: `apra/reports/research_report.py` (content, no LLM), `apra/reports/docx_export.py`
(ResearchReport → report_agent `ReportSpec` → export), `apra/reports/document_qa.py`
(reopen DOCX and check it), `apra/agents/report_generation.py` (the agent, returns
`ResearchReport` + `TaskResult`). Preset `packages/report_agent/presets/apra_research.json`
(copy of vtu_mini_project with a research footer). Menu option 12 in `python main.py rag`.

- `collect_verified_evidence()` in `evidence_audit.py` now feeds the summary, the comparison and
  the agent (one code path; the old per-builder loops are gone).
- `ReportBlock` (schemas/report.py): a *reported* block must carry claim id, source ids and
  filename; *synthesis* tables cite every fact they use; *apra* text makes no claim.
- Citations are `[n, p. x]` against a reference list that only states what is known about the local
  file (filename, document id, page count, hash). No invented authors/years.
- Audit is run twice: once to draft, once over exactly the presented facts.
- QA checks: docx_reopens, headings_present, facts_present, tables_present, citations_resolve
  (every [n, p. x] must match a cited source page), no_placeholders, evidence_gate. Gates per §38.7;
  `visual_qa_passed` always `not_run`.
- Output folder `outputs/reports/<RPT-id>/`: DOCX, PDF, MD, `research_report.json`,
  `report_spec.json`, `qa.md`; audit JSON in the audit dir.

Real run: comparison 89 facts, 22 pages; AdvancedNetwork summary 64 facts, 16 pages; both
VERIFIED_DRAFT, all checks passed. 99 tests.

**Reworked the same day (user feedback):** comparisons are not a report of their own; they belong
in the Literature Survey chapter, and the LLM writes the rest of the report from the verified
findings. Report kinds are now `TaskType.PROJECT_REPORT` (needs the user's brief, optional results)
and `TaskType.LITERATURE_REVIEW` (survey of the topic). Summary/comparison report builders removed;
menu options 4/5 (Markdown summary/comparison) are unchanged.

- `apra/reports/grounded_writer.py`: `FindingIndex` (verified facts addressable by `[n, p. x]`),
  `check_sentence` (numbers must be in brief/facts; cited sentence must be NLI-entailed ≥ 0.80 by
  the cited paper's verified facts; attribution framing like "the paper notes that" is removed for
  the check; the citation is rewritten to the supporting page(s); combined tags `[1, p. 2; 3, p. 1]`
  understood), `GroundedWriter` (prompt cache in `data/draft_cache`, one redraft on failure).
- Per-paper reviews must cite in every sentence (untagged sentences are checked against that paper
  and tagged); a review that does not pass falls back to the verified facts (logged, not a failure).
- Results chapter of a project report is only written from results the user gives; otherwise an
  explicit note.
- New block provenance `generated`, new section `part` (front/body/appendix), new QA checks
  `generated_text_present` and `writing_checked`.

First real survey run: 36 of 80 sentences dropped. Causes found: combined citations were not
parsed (page numbers read as invented numbers) and NLI scores "The paper discusses X" ~0.01 against
"X" (fixed with the framing removal), plus genuine embellishments (kept dropped). After the fixes:
47 kept, 11 dropped, all checks passed.

**Not done:** verified bibliographic references (needs Stage G metadata); inferred research gaps;
project mode not yet run with a real brief; NLI lets mild padding through.

### Project mode and the VTU Phase-I format (2026-12-06)

- `AttributionGuard` (grounded_writer): a sentence about the user's project may not cite a paper,
  and uncited text may not reuse paper-only names or three-word phrases. `about_project` sections
  get no paper findings at all. Flowchart (mermaid steps) and layered architecture (graphviz)
  figures are drawn from the brief. The user's screenshots are placed by section name.
- Layout of the user's `APRA_PHASE1_REPORT.docx`: Introduction (background, problem, existing
  systems, proposed system, aim, objectives, scope, summary) / Literature Survey (method overview,
  one review per paper under its real title, summary matrix, research gaps table, summary) /
  Requirement Specification (hardware, software, functional FR#, non-functional NFR# tables) /
  System Design (architecture, flowchart, module table). `outline="full"` adds implementation,
  testing and conclusion. `GroundedWriter.table()` fills tables from the brief (rows with paper
  details or invented numbers are dropped; hardware sizes allowed as suggestions).
- `PROJECT_PHASE_1.docx` saved as report_agent template `vtu_phase1`; its preset gained
  `front_text` (the template's own certificate/declaration/acknowledgement wording with
  `{placeholders}` and `((optional parts))`, rendered by `frontmatter._TEXT_BUILDERS`) and
  `numbering.chapter_label` "CHAPTER {n}". `Meta.coordinator`, `TextStyle.left_indent_cm` and
  `tab_stops_cm` added. Front-matter details live in `report_profile.json`.
- `apra/reports/bibliography.py`: IEEE entries (title, authors, venue, year) read from each paper's
  first page; nothing guessed.
- `apra/reports/citation_style.py`: the delivered document uses one IEEE tag per paragraph
  ("... [1, 3].") and no tags in table cells; APRA notes and the audit appendices are left out.
  `evidence_trace.md` keeps every sentence's `[n, p. x]`, the notes and the audit. QA checks the
  document as delivered (`check_ieee_citations`, `no_audit_sections`); `clean=False` gives the old
  fully-tagged document.

### Editing reports from the chat agent (2026-12-06)

`apra/reports/report_editor.py` edits a finished report's `report_spec.json` and re-renders it
(front-matter details, diagrams, images, rewrite/add/remove sections, undo via `history/`, log in
`edits.json`). The LLM only fills small JSON forms; rewritten text may not add numbers or citations
that the section did not already have. `brief.txt` is now saved with each project report as context.
`apra/chat/report_tools.py` exposes 11 tools to the chat agent (`python main.py chat`). Tested with
qwen3.5:4b: change guide, add flowchart, rewrite scope, add architecture, undo - all worked. Edited
text is not re-verified against the papers.

## Stage F (2026-12-06): Coordinator + Orchestrator, the chat plans and controls the agents

`python main.py chat` now runs `apra/chat/assistant.py` (APRAAssistant). Per message:

1. **Coordinator** (`apra/agents/coordinator.py`) classifies the intent: regex rules first (report edits,
   memory, web, ingest, list papers, summary, comparison, survey, project report, research gaps), then one
   JSON call to the router model, which also rewrites follow-ups ("and which tools…") into standalone
   requests using the last turns. A question that shares a subject word with the library is answered from
   the papers first. Missing essentials get ONE question (project brief, which paper, no papers indexed);
   the next message is taken as the answer.
2. Research intents become a **ResearchPlan** (`apra/schemas/plan.py`): steps with agent, subroutine,
   params, dependencies, completion checks, retry limit; acceptance criteria; time estimate. Plans of a
   minute or more are confirmed in the CLI.
3. **Orchestrator** (`apra/agents/orchestrator.py` (moved from apra/graph/ on 2026-12-07), LangGraph `schedule → execute → finish`) dispatches each
   step through `apra/graph/tasks.py`, builds TaskContract/TaskResult, and lets `derive_status` decide.
   Transient errors (Ollama down) retry; a failed step blocks its dependants; an answer whose citations are
   not supported gets one targeted-retrieval round (wider search, redraft, re-verify). Outputs are JSON files
   in `data/runs/<request_id>/` (plan.json, sN.json, sN.result.json, trace.json); state is checkpointed in
   SQLite, so `/resume <id>` continues without repeating finished steps.
4. **Grounded answers** (`apra/reports/grounded_answer.py`): the writer sees numbered passages and tags
   sentences; the Citation step removes sentences that cite a passage that was not retrieved, carry numbers
   not in the passage, or are not entailed (DeBERTa ≥ 0.70, attribution framing removed first, re-cited if
   another passage supports them). The answer shows [1], [2] with "file, p. x" sources and says how many
   sentences were removed. If nothing is supported it says so and adds a clearly labelled general answer.
5. Everything else goes to the existing tool agent (memory, web search, ingest, report editing), which
   shares the conversation thread; orchestrated turns are written into that thread too.

Plan types: question → search, compose_answer, verify_answer; gaps → same with a limitations query;
summary → check_library, summarize; comparison → check_library, compare; survey/project report →
check_library, write_report. Discovery and experiment plans are Stage G.

CLI commands: `/plan`, `/trace`, `/runs`, `/resume <id>`, `/debug on|off`, `/clear`, `/exit`.

## Richer VTU reports (after Stage F)

- **Report requests in chat**: "i need a vtu style report on topic X, the images are in C:\...\images, the new
  coordinator is Mrs. Y Asst prof, Major Project Phase 1" is a new project report (checked before the
  report-edit rule). Paths, Phase 1 / full outline and the title come from rules; people named (guide,
  coordinator, HoD, principal) from one small model call, mapped to the profile format and saved to
  `report_profile.json`.
- **Projects registry** (`report_profile.json` -> `projects`): title, aliases, brief, documents. A report on a
  saved project needs no brief; its documents (`apra/reports/project_docs.py`: md/txt/docx/pdf) are chunked and
  each chapter's prompt gets the most relevant passages (numbers and terms in them count as the author's own).
- **Paper relevance**: each indexed paper is compared with the topic (embedding cosine; kept when >= 0.15
  and >= 0.45 x the best paper; measured: related 0.17-0.73, unrelated 0.00-0.124). Unrelated papers are left out; if none is relevant
  APRA asks once (add papers, or reply "continue").
- **Pictures** (`apra/reports/images.py`): every picture in the folder is described by the vision model
  (role `vision`, default qwen3.5:4b) and gets a formal caption (never "Screenshot N"); screenshots go to a
  Screenshots section, photos to a Project Gallery after the references; off-topic pictures are warned about.
- **Content**: Phase 1 outline with 28 subsections (Motivation, Existing/Proposed System, Aim, Objectives,
  Scope, Applications, Organization of the Report, FR/NFR tables, Use Case table, Feasibility, Design
  Methodology, Data and Storage Design, one subsection per module ...); diagrams: block, architecture, use case,
  DFD level 0 and 1, flowchart, sequence; bullets as bold "Term: explanation"; numbered steps; per-paper survey
  sections with contributions/limitations; gap table with "How the Proposed System Addresses It"; List of
  Abbreviations. All generated text passes the same checks as before.

- **Ingest from chat**: "this is my research papers on apra C:\...\folder" (papers/pdfs + a path) is an
  ingest; the assistant copies the PDFs into research_library/papers (originals untouched), indexes them and
  lists pages/passages per paper. Embedding retries a shorter prefix when maths-heavy text exceeds the
  embedder's context.

- **Report edits from chat** (`apra/chat/report_edits.py`): "change the guide to X and make the logo fill
  the border" is parsed into operations (rules: front-matter details incl. designations, logo, undo, outline,
  save for future reports; one JSON form: add diagram, rewrite/add section, remove, add image) and run through
  `ReportEditor`; each result is listed. The chat model is no longer asked to pick report tools.

- **Chat vs papers**: when the router says chat, the message goes to the papers only if an indexed passage is
  within cosine distance 0.50 (`RetrievalAgent.closeness`; measured: paper questions 0.11-0.47, general chat
  0.54-0.87). Shared words are no longer enough. Questions about APRA itself ("what can you do", "your tools",
  "who are you", "help") are the `help` intent (rules only) and get a fixed capability list with the live
  paper list and latest report.

- **Modes**: `/mode auto` (Coordinator decides), `/mode research` (chat questions go to the papers),
  `/mode chat` (paper questions answered as chat); `??` / `!!` at the start of one message. Reports, edits,
  ingest, files, memory and help work in every mode.
- **Memory** (`apra/chat/memory_handler.py`, `user_memory.remember/relevant/forget`): facts have a subject
  ("my final year project"); a newer fact replaces older ones about the same subject; "what is my X?" is
  answered from the saved fact (also in research mode); "forget ...", "what do you know about me".
- **Files** (`apra/chat/file_reader.py`): a path in the message makes it a file question (unless it is a report
  edit, a memory statement or papers to ingest). Read-only, only paths the user typed; text/code/md/csv/json,
  .docx, .pdf (text), folders (listing), pictures (vision model). Long files: sections whose heading matches
  the question first, then the best-matching passages (6,000 characters).

- **Project questions** (`apra/chat/project_qa.py`): a message naming a saved project (title/alias, e.g. APRA)
  or "my project" is answered from that project's brief and documents, before the paper rules run.

- **Web answers** (`apra/chat/web_answer.py`, `web_search.search_results/compact/best_excerpt`): web_search
  intents, chat messages with web phrases and current-events questions are searched directly; off-topic
  results are dropped; the model sees about 1,000 tokens and cites URLs. The chat agent's web tool returns the
  same compact form, and the agent trims history messages over 1,500 characters.

## Stage G (2026-12-07): discovery and acquisition

New (no old code replaced; the old prototype had no paper discovery):

| File | What it does |
|---|---|
| `apra/tools/discovery/http.py` | Provider HTTP: retries, backoff, Retry-After, `RateLimited`; generic User-Agent, no personal data |
| `apra/tools/discovery/providers.py` | OpenAlex, arXiv (3 s spacing), Semantic Scholar (optional key), Crossref adapters → `ProviderSearchResult` |
| `apra/tools/discovery/query_planner.py` | Topic → `SearchStrategy` (queries, key terms) |
| `apra/tools/discovery/screening.py` | `merge`, `rank`, `screen`, `Criteria` |
| `apra/tools/acquisition/library.py` | Catalogue, manifest, `held_file` (already in the library?) |
| `apra/tools/acquisition/pdf_downloader.py` | Permitted locations only, PDF validation, checksums, no overwrite |
| `apra/agents/discovery.py` | Retrieval Agent workflow: `discover`, `acquire`, `DiscoveryRun` |
| `apra/chat/discovery_chat.py` | Request parsing, shortlist text, approval replies |
| `apra/schemas/documents.py` | + `DiscoveredWork`, `PdfLocation` |

Chat: intent `discover` (rule before the web-search rule); `APRAAssistant.discover_papers` / `acquire_papers`;
the shortlist waits in `pending_discovery` for the next message. Tests: `tests/test_discovery.py`,
`tests/test_download_policy.py`. User data in `research_library/discovery/`, `catalog.json` and
`downloaded_papers_manifest.json` is git-ignored.

## Legacy files (`legacy/lg_agent_prototype/`)

Kept for reference only, not imported anywhere:
`pdf_rag.py` (the version that was migrated), `pdf_rag_previous.py` (was `test_test.py`),
`pdf_rag_v3_draft.py` (was `test.py`), `pdf_rag_fixed.py`, `code.txt`, `apra_quality_upgrade.py`,
`academic_compare.py`, `evidence_store.py`, `lg_agent.py`(+`.bak`), `memory.py`, `web_search.py`, `bakup/`.
