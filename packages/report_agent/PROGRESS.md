# Report Agent - Progress

## Status
- [x] Stage 0  Decisions: Python; VTU template analysed (see TEMPLATE_ANALYSIS.md)
- [x] Stage 1  Report spec (pydantic models, JSON schema, VTU preset, sample spec, 5 passing tests)
- [x] Stage 1b Local LLM backend: Ollama + qwen3.5:4b (llm.py), small-slot drafting pipeline (drafting.py), 8 passing tests, scripts/check_llm.py
- [x] Stage 2  DOCX engine (render_docx.py, analysis.py, docx_utils.py, build.py, cli.py; 18 passing tests; output passes OOXML validator)
- [x] Stage 3  PDF / MD / HTML renderers (render_md.py, render_html.py, export.py; `build` CLI command; 25 tests)
- [x] Stage 4  Diagrams (diagrams.py, flowchart.py; mermaid via mmdc + graphviz via dot; 41 tests total, scripts/check_diagrams.py)
- [x] Stage 5  VTU front matter (frontmatter.py: cover, certificate, declaration, acknowledgement, INDEX table; 54 tests total)
- [x] Stage 6  Agent layer on local qwen3.5:4b (agent.py, review.py, edit.py, agent_cli.py; resumable jobs, review+refine, plain-English edits; 80 tests total)
- [ ] Stage 7  Integration, error handling, tests

## Layout
report_agent/
  report_agent/spec.py       ReportSpec models (Meta, Section, Heading, Paragraph, List, Table, Figure, Diagram, Code, Equation...)
  report_agent/presets.py    load_preset(name)
  presets/vtu_mini_project.json   page, border, fonts, sizes, colours, captions, header/footer, numbering
  templates/vtu_mini_project_template.docx   your uploaded template (reference)
  examples/packet_sniffing.spec.json   sample spec built from your report
  report_spec.schema.json    JSON Schema (give this to Claude as the tool input schema in Stage 6)
  tests/test_spec.py

## Key decisions
- Spec is the only thing Claude writes; renderers never call Claude.
- Style resolution order: preset -> spec.style_overrides -> per-block style.
- Captions use real Word SEQ fields so Word can renumber and build lists of figures/tables.
- Real Heading styles + TOC field (the original template fakes both).
- Tools available in the build environment: python-docx, LibreOffice, mmdc, graphviz dot.

## Stage 2 - what exists
- analysis.py: decides all numbering once (CHAPTER I.., 1.1, 1.1.1, Figure 2.1, Table 3.1) + {{ref:id}} cross-refs
- render_docx.py: preset styles -> real Word styles (Heading 1-5, Caption, Body Text, Code Block, toc 1-3);
  A4 + page border per section; roman front matter / arabic main matter (separate Word sections);
  header (title ... year, main matter only) + footer (Dept ... page, PAGE field); paragraphs with styled runs,
  bullet + restartable numbered lists, tables (borders, header shading, col widths %, per-column alignment,
  repeat header row, no row split), figures (width, align, border), SEQ-field captions, code blocks,
  equations (plain text), page breaks, spacers, TOC / list of figures / list of tables fields, IEEE reference list
- build.py: two-pass build. Pass 1 renders, LibreOffice -> PDF, pypdf reads real page numbers, pass 2 fills TOC.
  Without LibreOffice the TOC page numbers stay blank (Word: right-click TOC > Update field).
  Assumption: printed page 1 = first chapter's first page.
- cli: python -m report_agent.cli docx examples/showcase.spec.json -o out/showcase.docx --pdf
- Soffice lookup: PATH, REPORT_SOFFICE env var, default Windows/Mac install paths.

## Known gaps (planned)
- Diagrams show a dashed placeholder until Stage 4 (diagram_renderer hook already exists in build_docx)
- Equations are plain text (real Word OMML later)
- PDF/MD/HTML renderers = Stage 3

## Stage 3 - what exists
- export.py export_all(spec, out_dir, formats): docx (master) -> pdf (LibreOffice, identical look) + md + html.
  Missing LibreOffice = warning, not a crash. docx is deleted if only pdf was requested.
- render_md.py: GitHub-flavoured Markdown, pipe tables with alignment, captions, fenced code, $$ equations,
  relative image paths, diagram falls back to a ```mermaid fence until Stage 4 supplies images.
- render_html.py: ONE self-contained file (images base64-embedded), A4 print CSS, light/dark, TOC links that
  resolve, escaped user text. Styles come from the same preset as the DOCX.
- CLI: python -m report_agent.cli build examples/showcase.spec.json -o out -f docx,pdf,md,html
- Both renderers expose `diagram_images` (id -> png path) for Stage 4 to fill.

## Known gaps (planned)
- Diagrams are placeholders / mermaid source until Stage 4
- Cover page, certificate, declaration, signature block, table-style Index = Stage 5
- Equations are plain text in DOCX/HTML (MD has $$..$$)

## Stage 4 - what exists
- diagrams.py DiagramRenderer: mermaid (mmdc, theme "neutral" = print-friendly greys) and graphviz (dot) -> PNG ~300 dpi.
  Cache file = <id>-<sha1(engine,theme,dpi,source)[:10]>.png in <out>/diagrams/, so unchanged diagrams are not re-rendered.
  Blank margins trimmed (Pillow). Fails soft: tool missing / syntax error / timeout (90 s) -> warning + placeholder, never a crash.
  Tool lookup: PATH, REPORT_MMDC / REPORT_DOT, default Windows/Mac install paths. Browser for mmdc: REPORT_CHROME or
  PUPPETEER_EXECUTABLE_PATH (mmdc normally downloads its own; only set if mmdc says "Could not find chrome").
- flowchart.py: Diagram can take `steps` instead of `source`. Model writes ["Start","Capture","Anomaly? yes->Alert, no->Capture","End"],
  Python writes valid mermaid (labels escaped/wrapped, decisions, loops, numeric targets, missing branch -> next step, dangling -> End).
- drafting.py: draft_flowchart() (model gives steps, parse-checked with retry); build_report() adds a flowchart under any
  heading containing "FLOWCHART" (diagrams=False to skip; a failure only skips that diagram).
- export_all pre-renders every diagram once; DOCX/PDF/MD/HTML share the same PNGs (MD uses relative paths, HTML base64).
  diagrams=False / CLI --no-diagrams keeps placeholders (MD/HTML show mermaid source).
- Sizing: width_cm is a MAXIMUM; images are also capped at 17 cm height (DOCX + HTML) so tall flowcharts stay on one page.
- CLI: python -m report_agent.cli diagram flow.mmd|flow.dot|steps.txt -o flow.png ; build/docx accept --no-diagrams.
- examples/diagrams_demo.spec.json shows graphviz + step-list + raw mermaid (sequence diagram) together.
- Check your setup: python scripts/check_diagrams.py

## Known gaps (planned)
- Pagination: a tall diagram that does not fit the rest of a page moves whole to the next page, leaving white space
  (use direction "LR", fewer steps, or a smaller width_cm). Not yet smarter than that.
- Graphviz output uses Helvetica/system fonts; a missing font is substituted by Graphviz.
- Equations are plain text in DOCX/HTML (MD has $$..$$)

## Stage 5 - what exists
- Switch on with `"auto_front_matter": true` in the spec (build_report() turns it on by default). Off = old behaviour.
- frontmatter.py generates, from Meta only (no LLM, so names/USNs can't be garbled): cover, certificate, declaration,
  acknowledgement, INDEX; list of figures / tables are added only when the report has figures / captioned tables.
  Order comes from preset front_matter_order. A section you write yourself (same kind) always wins; extra text
  overrides: spec.front_matter_text = {"acknowledgement": "para\n\npara", "certificate": ..., "declaration": ...}.
- I/we agreement: one student -> "I / my / me", a team -> "We / our / us" (the template mixed them).
- Hooked in at analysis.effective_sections(), so DOCX, PDF, MD and HTML all get it.
- New spec pieces: ImageBlock (uncaptioned image), SignatureBlock (rule above each signer), Section.layout="cover"
  (tight cover margins as its own Word section), Section.show_title, Meta.branch_full / institution_approval /
  institution_address, ReportSpec.auto_front_matter / front_matter_text.
- Page numbers: cover + front matter lower-roman (i, ii...), first chapter restarts at 1; front-matter footer is a
  centred numeral only (preset footer_front), main matter keeps "Dept ... page".
- INDEX page = CHAPTER | ACTIVITIES | PAGE NO. table (preset toc.style "table"), page numbers measured from the real PDF
  in pass 2 like before. Set toc.style to anything else in your preset for the old dotted TOC field.
  NOTE: the table is static text (Word cannot update it); re-run the build after edits.
- Logos: assets/logos/ extracted from your template by scripts/extract_logos.py (vtu_emblem.png, college_logo.png =
  banner with its baked-in department text cropped off, college_banner_full.png). Override with meta.logo_university /
  meta.logo_college. Department / approval / address lines under the college logo are real text from Meta.
- examples/vtu_full.spec.json = the sample report with auto front matter.

## Known gaps (planned)
- Placeholder-free signatures for a third signer (principal) not wired; SignatureBlock supports up to 4 signers.
- Acknowledgement is a fixed template (Stage 6 can let the model rewrite it via front_matter_text).
- MD/HTML show the INDEX as a link list, not a table.
- Cover is centred text; the template's left-aligned "Project on" is centred here.
- Pagination note from Stage 4 still applies (tall diagrams move whole to the next page).

## Stage 6 - what exists
Everything works on a JOB FOLDER (job.json, drafts/, spec.json, review.md, out/). Stop any time; re-run to continue.
- agent.py  Job: frozen PLAN (task per section; flowchart + test-case table tasks added automatically) -> one model call per
  task -> drafts/<id>.json written atomically -> spec.json re-assembled after EVERY task (always valid + renderable).
  One failed task never stops the run (visible "[NOT GENERATED: X]" placeholder + error log); Ollama-down aborts at once;
  Ctrl+C is safe; corrupt draft file = just redone; redo keeps the old text if the new attempt fails (undo restores .prev).
  Prompts carry: brief (<=300 words) + "known facts" (technologies/features/results the user typed) + headings already
  written in the chapter (avoid repeats) + optional author note. Rule in every prompt: use only given facts, no invented numbers.
- review.py  Deterministic checks (no 2nd LLM): non-English text (Qwen can drift into Chinese; also rejected at generation
  time -> retry), chatty preambles / markdown / think-tags, numbers or % not present in your brief/facts, citations without
  references, repeated sentences (within and across sections), too-short sections/abstract, blank test Status column,
  missing students/guide/HoD/references. refine() regenerates only flagged slots, once, capped at 12.
- edit.py  "expand the objectives", "set body text to 11pt Arial", "add a flowchart to system architecture": the model fills ONE
  enum-constrained form (EditAction); Python validates (font 6-36pt, spacing 0.8-3), resolves the heading fuzzily, asks
  "Which section?" when ambiguous, never guesses. Style edits go to spec.style_overrides (deterministic, no model needed:
  `style` command).
- Honesty rules: IDs and results are never invented. TEST CASES table = model writes scenario + expected result only;
  Test ID is generated, Status is "—" and review warns until you fill REAL results. References only come from the user (`refs`).
- CLI (all take the job folder): new, write, status, review, redo, undo, edit, style, refs, export, doctor.
  `new --meta-from examples/vtu_full.spec.json` reuses college/guide/HoD so you only type the project description.
- scripts/compare_models.py: run the real tasks on each installed Ollama model, prints speed / retries / pass-fail / est. full-report time.
- NOT yet verified against a real Ollama + qwen3.5:4b (built without one). Run `python scripts/check_llm.py`, then
  `python -m report_agent.cli write <job> --no-export` on a tiny brief and send me what review.md says.

## Known gaps (planned)
- Custom tables beyond TEST CASES are not generated (asks you to add by hand in spec.json).
- Project Gallery / screenshots: no image-insertion command yet.
- Acknowledgement is still the fixed template (frontmatter.py); the model does not rewrite it.
- Equations are plain text in DOCX/HTML.

## Stage 7 - what exists (integration + packaging)
- api.py: `generate_report()` (create-or-resume, draft, review, auto-fix once, export), `edit_report()`, `report_status()`,
  `set_references()`. Plain-dict progress events; `ReportResult` (.files .complete .errors .issues .warnings, .to_dict() JSON-safe).
  Single bad section = reported in the result, never an exception. Raises AgentError/LLMError only for things the caller must fix.
- server.py + `serve` command: stdlib HTTP service, ONE worker thread (local model is serial), 127.0.0.1 by default, refuses a
  public bind without --token, bearer-token auth, 1 MB body cap, id whitelist, files served only if the name exists in out/
  (path traversal tested), progress keeps n/total/label between events.
- pyproject.toml (`pip install -e .` -> `report-agent` command), report.bat launcher, README.md (install, usage, HTTP, troubleshooting),
  examples/use_from_python.py.
- export.py now says explicitly when diagrams are switched OFF (the cause of the user's "no image, placeholder used" warnings).
- 95 tests (offline, fake model): plan/resume/failure/corruption, review, edits, wizard, API, HTTP + security.

## Stage 8 - templates from uploaded .docx + screenshots / project gallery
- template_extract.py: measures an uploaded .docx (template or finished sample report). Page size (A4/Letter/Legal/custom),
  margins, cover margins, page border, body font/size/alignment/line spacing (from paragraphs of 25+ words), chapter/section/
  sub-section heading styles, caption format ("Fig. {n} - {text}" etc., position, per-chapter or running numbers), header/
  footer (old title -> {title|upper}, year -> {academic_year}, "Dept. of X" -> {branch_short}, PAGE field -> {page}),
  page-number formats, front-matter order + title colours, INDEX table columns/widths, back matter (references/bibliography,
  appendix, gallery title), cover colours, cover logos (banner = widest image, with baked-in department text cropped off
  when a blank band separates it; emblem = squarest). Chapter outline = "CHAPTER n" + title, numbered n.m headings
  (>=2 needed, else built-in outline); n.m.k headings become per-section sub-topic hints in the prompt.
  Everything not found keeps the base preset (vtu_mini_project) and is listed in notes / ANALYSIS.md.
- templates.py: library in templates/saved/<name>/ (REPORT_TEMPLATES overrides). save/list/get/delete; use_template()
  = name -> itself, .docx -> saved automatically (same file by sha256 -> reused; changed file with taken name -> -2).
- presets.load_preset() finds built-in presets and saved templates (names validated, logos resolved to absolute paths).
- Renderers now honour preset caption format and page size (they were hard-coded "Figure X.Y: " / A4 before).
- spec.Gallery block (grid, 1-3 columns, optional group title, per-photo caption, unnumbered); DOCX borderless table,
  HTML CSS grid, MD html table.
- Job images (job.json "images", files in <job>/assets/): screenshots -> captioned Figures + a lead-in sentence with
  {{ref:}}s, placed after everything under their heading (default: RESULT heading -> SCREENSHOT/OUTPUT heading -> RESULT
  chapter -> IMPLEMENTATION -> last section); gallery photos -> PROJECT GALLERY section after References, grouped.
  images.py: EXIF upright, WEBP/palette -> PNG/JPEG, > 2400 px scaled down, fake/oversized files rejected.
- API: generate_report(template=, images=), add_images, remove_image, list_images, save_template, list_templates.
  CLI: template save|list|show|delete, new --template, images <job> add|list|remove|caption|move.
  HTTP: GET/POST /templates, POST /reports template|template_docx|images, GET/POST /reports/<id>/images,
  DELETE /reports/<id>/images/<id>. Uploads up to 60 MB (base64 JSON), validated before queueing, staging cleaned up.
- Fixed: 413 test failed on Windows (server answered before reading the body -> connection reset); now drains first.
- Fixed: load_preset accepted "../" names.
- 104 tests (tests/test_templates_images.py + HTTP template/image test).

## Still open
1. REAL-MODEL TUNING: nothing has run against actual qwen3.5:4b output yet. Need the user's jobs\<name>\review.md and 2-3 generated
   sections to tune prompts, word targets and review thresholds.
2. How APRA calls Python (import vs HTTP) - both exist now; user picks.
3. More auto-generated tables, Acknowledgement rewrite, Word-native equations.
4. Templates: cover/certificate WORDING still comes from the built-in VTU builders (only colours/logos/titles are
   measured). A template whose chapters are not labelled "CHAPTER n" keeps the base chapter list.

## Open items for you
1. Do you want the agent to clone styles from the template .docx (exact look) or build from the preset (cleaner)? I recommend the preset for body pages and the template only for the cover.
2. Your logos (image1.png etc.) live inside the template; Stage 5 will pull them out automatically unless you'd rather upload separate files.

## Local-model design (qwen3.5:4b via Ollama) - READ THIS
Target: runs fully offline on the user's PC. Model tag: qwen3.5:4b (~3.4 GB, Q4_K_M).
- A 4B model cannot reliably write a whole ReportSpec or drive complex tool calls. So Python owns structure
  (chapters, numbering, tables, captions, formatting) and the model fills ONE small slot per call.
- Ollama `format` = JSON schema forces valid JSON; `think: false` skips reasoning tokens for speed;
  bad/short output is retried with the error message appended (llm.chat_json).
- Prompts carry only a <=300-word brief + one heading, never the whole report, so num_ctx 8192 is plenty.
- Never let the model invent references/statistics: references and numbers come from the user.
- Stage 6 will save the partial spec to disk after every section so a crash/slow run resumes, not restarts.
- Not yet tested against a real Ollama instance (built without one): run `python scripts/check_llm.py` locally.
- Env vars: OLLAMA_HOST, REPORT_MODEL. If 4B quality is weak, try qwen3.5:9b with REPORT_MODEL=qwen3.5:9b.
