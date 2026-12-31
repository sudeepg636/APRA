"""APRA's help and user manual - one source for 'help', 'help <topic>' in chat and docs/APRA_USER_MANUAL.md
(user, 2026-12-07: "add a help / manual page for apra when user asks about commands").

Every entry is (what you type, what it does). Fixed text, never written by the chat model: the 4b model
invented features when it described APRA itself.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

Entry = Tuple[str, str]

TOPICS: Dict[str, dict] = {
    "chat": {
        "title": "Chat, follow-ups and conversations",
        "words": ["chat", "idea", "ideas", "expand", "follow", "follow-up", "context", "conversation",
                  "conversations", "session", "sessions", "previous", "last answer", "md", "txt", "notes",
                  "step by step", "web", "topics"],
        "intro": "Every APRA start is a new conversation (session). Within it APRA remembers what it said: refer back "
                 "with 'it', 'that' or 'idea 4', and it fills in what you mean - the line '(understood as: ...)' "
                 "shows how it read you. Facts you asked it to remember are shared by all sessions. "
                 "A conversation is named from your first message; the pencil beside its title renames it.",
        "entries": [
            ("give project ideas in cyber security for a major project",
             "6-8 ideas, each with Scope, Tools and Level, fitted to what APRA knows about you. Also 'suggest a "
             "topic for ...', 'a list of topics in metallurgy'."),
            ("expand idea 4 / write a proposal for the 2nd idea / explain point 3",
             "Works on item 4 (2, 3) of APRA's last numbered answer."),
            ("how to setup mongosh  (after an answer on MongoDB on Windows)",
             "A follow-up keeps the setting of the conversation: searched as 'how to set up mongosh on Windows'. "
             "Same for 'what are its limitations', 'make it recursive', 'what about compass'."),
            ("give step by step answer / in simple words / shorter",
             "The previous question answered again in that form."),
            ("who is the cm of karnataka / latest LangGraph release / search the web for ...",
             "Facts that change are searched on the web, with the sources listed."),
            ("save this in a md file / save the whole conversation in a txt file",
             "The last answer (or the whole conversation) as a file in outputs\\notes, named after its title."),
            ("/sessions  /open <n>  /new", "List earlier conversations with what each made (reports, documents, "
                                          "plagiarism checks, saved files); continue one; start a new one."),
            ("what does /trace do?", "Explains one command."),
        ]},
    "papers": {
        "title": "Your papers: questions, summaries, comparisons",
        "words": ["paper", "papers", "pdf", "pdfs", "question", "questions", "ingest", "index", "summar", "compare",
                  "comparison", "gap", "gaps", "library", "ocr", "scanned", "file", "files", "read", "analyse",
                  "analyze", "analysis", "contradiction", "contradictions", "experiment", "experiments", "theme",
                  "themes", "trend", "trends"],
        "intro": "APRA answers from the PDFs in research_library\\papers. Every cited sentence is checked against "
                 "its page; sentences the page does not support are removed.",
        "entries": [
            ("how does REALM train its retriever?", "An answer from your papers with [n] sources and page numbers."),
            ("?? what is dense retrieval", "?? at the start: answer this one message from your papers."),
            ("summarise realm.pdf (in short)", "A summary in the chat, from the paper's verified facts: objective, "
                                               "problem, approach, results, limitations, each with its page."),
            ("compare realm.pdf and 1000.pdf", "A cited comparison in the chat (each paper searched on its own). "
                                               "Add 'as a report' / 'save it to a file' for the Markdown document."),
            ("Draft a report on <topic> (or the chip under an answer)",
             "Hands over to the Report agent. It first lists its plan - type (survey, project report, IEEE paper, "
             "...), title, papers, length, diagrams, a pictures folder - and starts only after 'go' or your changes "
             "(e.g. 'b, 6 chapters, no diagrams')."),
            ("what are the research gaps", "Limitations and future work the papers report, each cited, plus "
                                           "APRA's one-line 'Taken together' gap (marked as APRA's inference)."),
            ("analyse my papers / find contradictions / plan experiments",
             "A full research analysis: themes and trends, results compared only on the same metric and dataset, "
             "possible contradictions, gaps the papers report vs gaps APRA infers (labelled), and suggested "
             "experiments (labelled). In the chat as a cited overview; 'analyse my papers as a report' saves the "
             "full analysis as Markdown in the reports folder."),
            ("which papers do I have", "The indexed papers."),
            ("ingest the new pdfs / ingest the papers in C:\\path\\folder",
             "Index new PDFs. Pages without a text layer (scanned) are read with OCR (Tesseract) when it is "
             "installed."),
            ("what is in C:\\path\\notes.docx / summarise C:\\path\\report.pdf",
             "Read a file you name by path: text, code, Word, PDF (scanned too, with OCR), pictures."),
            ("what files are in C:\\path\\images", "List a folder."),
        ]},
    "search": {
        "title": "Finding and downloading new papers",
        "words": ["find", "search", "download", "discover", "discovery", "openalex", "arxiv", "semantic", "new papers",
                  "shortlist"],
        "intro": "APRA searches OpenAlex, arXiv and Semantic Scholar, shows a ranked shortlist with reasons, and "
                 "downloads only the open-access PDFs you pick. Nothing downloads until you reply.",
        "entries": [
            ("find papers on dense retrieval since 2021", "Search; filters: 'since 2021', 'open access only', "
                                                          "'top 10', 'not survey'."),
            ("download 1,3 / download all / cancel", "Reply to a shortlist."),
            ("search papers on \"AI red teaming\", download in a new folder, ask me before the report",
             "One message: search, a new folder under research_library\\collections, then a report (APRA checks "
             "the student and guide names with you first)."),
            ("search the web for ... / latest news on ...", "A web search (not your papers)."),
        ]},
    "reports": {
        "title": "Writing reports",
        "words": ["report", "reports", "chapter", "chapters", "template", "templates", "vtu", "phase", "survey",
                  "brief", "write", "docx", "word", "diagram", "diagrams", "image", "images", "screenshot"],
        "intro": "Two kinds: a project report (your project, VTU layout) and a literature survey report on a topic. "
                 "Output: DOCX + PDF in outputs\\reports\\<Name>_Project_Report_<date>. The Literature Survey "
                 "chapter is written from verified paper facts only.",
        "entries": [
            ("write a project report on APRA", "Uses the project's saved template (APRA: apra_phase1), team and "
                                               "documents from report_profile.json."),
            ("write a project report on APRA with 7 chapters / all chapters",
             "Chapter count (4-10 with apra_phase1). Without it APRA lists the chapters and asks; reply a number, "
             "'all' or 'go ahead' (= 4)."),
            ("i need a vtu report on Smart Irrigation, images are in C:\\path\\images",
             "A new project: if there is no brief or document, APRA drafts a brief itself from the title, your "
             "papers and the web and shows it - reply 'ok' to use it or write your changes."),
            ("... project document C:\\path\\spec.md", "Give your own project document instead of a brief."),
            ("write a literature survey on retrieval-augmented generation", "A survey report on a topic."),
            ("full report / phase 2 report", "The longer outline with implementation, testing and conclusion."),
            ("python main.py rag -> option 12", "The same from the menu (asks title, brief, chapters, template)."),
            ("Report Studio (web UI)", "Its own page: one question per step - kind, title, brief ('Draft it for me'), "
             "layout, chapters, front-page names, papers to use, diagrams and pictures - then a review and Generate. "
             "The 'Open Report Studio' chip under a report setup in chat carries that setup over. All your reports "
             "are listed there; open one to download it, read its checks, and change it with the chat beside it "
             "(captions, sections, names, figures, undo). A new report opens there when it is written."),
            ("change the caption of Figure 3.1 to Packet capture flow", "Renames a figure or table caption, by its "
             "number or words of the old caption ('change the caption from Login page to Login screen')."),
            ("body text 13 pt, headings 15 pt / make the chapter titles bigger",
             "Text sizes of this report (chapter titles, headings, sub-headings, body, captions, tables); "
             "Report Studio also has a Text sizes panel beside the chat."),
            ("remove the page borders / put the borders back / borders only on the front pages",
             "The page border of this report only (the template stays as it is)."),
            ("template: mini project / major project / plain", "The layout: VTU mini project, VTU major project "
             "Phase 1 (default for project reports) or a plain research report. 'a vtu mini project template "
             "report on X' picks it in the first message. Upload your own Word template in Report Studio."),
            ("skip realm.pdf / ok but don't use realm.pdf", "Leaves that paper out of this report (in the setup "
             "reply or when approving the drafted brief)."),
            ("change the student name from Uday M to Devamsh K", "Renames one person on an existing report's front "
             "pages, keeping the USN; 'change the guide name' alone asks for the new one."),
        ]},
    "documents": {
        "title": "Research documents (paper, executive summary, review, proposal, ...)",
        "words": ["document", "documents", "executive", "summary", "paper", "ieee", "systematic", "prisma",
                  "proposal", "synopsis", "project", "gantt", "comparative", "bibliography", "annotated", "draft", "plagiarism", "similarity", "turnitin", "copied", "slides", "slide", "pptx", "ppt", "powerpoint", "presentation"],
        "intro": "Seven documents built from your verified papers and the research analysis. Paper statements are "
                 "verified facts (IEEE [n] citations); APRA's own inferences and suggestions are labelled as such. "
                 "Output: DOCX + PDF + Markdown in outputs\\reports\\<Topic>_<Type>_<date>, with analysis.md, "
                 "evidence_trace.md and qa.md next to it. Give a topic to use only the papers on it, or none for "
                 "the whole library. References are in IEEE style from Crossref / OpenAlex (authors, venue, volume, "
                 "pages, DOI), looked up once per paper and used only when the title matches; papers they do not "
                 "know keep what page 1 of the PDF says - check those.",
        "entries": [
            ("draft a review paper on retrieval-augmented generation",
             "Research paper in IEEE conference style (two columns, Abstract and Index Terms, 'TABLE I' tables): "
             "introduction, background, thematic review, comparison, open challenges, conclusion, references."),
            ("write an ieee paper on my project",
             "A paper about your own project, same IEEE layout: asks for a brief (name, what it does, how, tools). "
             "Related work comes from your papers; the results section reports only the numbers in your brief, "
             "and says none were measured when there are none."),
            ("write an executive summary on RAG", "2-4 pages: overview, key findings, papers at a glance, "
                                                  "implications, recommended next steps."),
            ("write a systematic literature review on RAG", "PRISMA 2020: search and screening counts read from "
                                                            "your saved paper searches, with the flow diagram; "
                                                            "extraction, synthesis, gaps."),
            ("write a research proposal on <topic>", "Problem, objectives, literature, methodology, work plan "
                                                     "with a Gantt chart, expected outcomes; paste a project "
                                                     "brief for your own plan."),
            ("write a comparative analysis report", "Methods, datasets, metrics and conditions side by side; "
                                                    "results compared only on the same metric and dataset."),
            ("make an annotated bibliography", "Each paper: reference, verified summary, relevance note."),
            ("python main.py rag -> option 14", "The same from the menu."),
            ("check my report for plagiarism",
             "Plagiarism check of your latest report or document (or name one): copied wording and paraphrases "
             "against all your indexed papers, then OpenAlex abstracts and the web for sources you never "
             "downloaded (a few minutes; short phrases are sent to them - add 'offline' to skip). Gives a "
             "similarity index with sources in similarity_check.md. New reports get the library part "
             "automatically. Not covered: paywalled full texts and student submissions - use the university's "
             "checker for the final check."),
            ("make slides from my report",
             "A 10-15 slide review deck of your latest report (or name one), next to it as <report>_slides.pptx: "
             "cover with team, guide and logos, agenda, introduction, objectives, literature survey table (title, "
             "authors, year, methodology, drawbacks, improvements), proposed system, architecture and methodology "
             "with their diagrams, technology stack, a result figure, advantages and limitations, conclusion, "
             "references, thank you - at most 5 short points a slide. No model: everything comes from the report. "
             "Templates: apra_review (default) and apra_final ('make slides using apra_final'); Report Studio "
             "has a Make slides button."),
        ]},
    "edits": {
        "title": "Changing a report",
        "words": ["edit", "change", "guide", "hod", "coordinator", "student", "students", "usn", "rewrite", "remove",
                  "undo", "outline", "section", "flowchart", "add", "rename", "title"],
        "intro": "Edits apply to your latest report unless you name one (APRA_Project_Report_2026-12-07 or "
                 "RPT-...). Every edit re-renders the DOCX/PDF; 'undo' goes back one step.",
        "entries": [
            ("change the guide to Dr. X, Associate Professor", "Front matter: guide, hod, coordinator, principal, "
                                                               "title, academic year, college."),
            ("add all the students: Name (USN); Name (USN)", "Replace the student list."),
            ("add a flowchart of login to System Design", "A new diagram (flowchart, architecture, block)."),
            ("add the image C:\\path\\shot.png to Screenshots", "A picture with a caption."),
            ("rewrite the Motivation section shorter", "Rewrite one section with your instruction."),
            ("remove the table from Feasibility Study", "Remove a figure, table or whole section."),
            ("remove tables 2.2 and 2.3 / remove section 1.11 Organization of the Report",
             "Remove figures, tables or sections by their number in the document."),
            ("change table 2.3 to a paragraph / convert table 3.1 into bullet points",
             "Turn a table into text, in the table's own words (no new claims)."),
            ("show the outline of my report", "The chapters and sections."),
            ("undo", "Undo the last edit."),
            ("save these details for future reports", "Keep this report's names for the next reports."),
        ]},
    "memory": {
        "title": "Memory",
        "words": ["memory", "memories", "remember", "forget", "finding", "findings", "save", "saved", "correct",
                  "decide", "decided", "preference", "history"],
        "intro": "APRA keeps facts about you, your preferences, project decisions, saved findings (with paper and "
                 "page) and a log of your reports. Relevant memories are used in chat answers and named at the end "
                 "('Used from memory: #n'); reports do not use them.",
        "entries": [
            ("remember that my final year project is APRA", "A fact about you; a newer fact on the same thing "
                                                            "replaces the old one."),
            ("remember I prefer more bullets in reports", "A preference."),
            ("remember for APRA we use Chroma for the vectors", "A project decision."),
            ("what did we decide for APRA", "The project's decisions and its reports."),
            ("save that finding", "After an answer from your papers: each cited sentence with paper and page, "
                                  "marked verified."),
            ("save research question: how do agents verify citations?", "Your own research question or "
                                                                         "literature note."),
            ("my saved findings about RAG", "Saved findings with their sources."),
            ("which papers did my APRA report cite / my report history", "The report log."),
            ("list my memories / what do you know about me", "Everything, with numbers."),
            ("correct #3 to my guide is Mrs. X / forget #3 / forget my study time", "Correct or delete."),
        ]},
    "agents": {
        "title": "The five agents",
        "words": ["agent", "agents", "orchestrator", "coordinator", "retrieval", "citation", "who does", "pipeline",
                  "architecture", "how do you work", "how does apra work"],
        "intro": "Every request - questions, reports, report edits, downloads, slides, memory commands - goes "
                 "Coordinator -> Orchestrator -> Retrieval / Citation / Report Generation; plain chat is answered "
                 "directly. The steps dropdown in the web app shows it live. In the terminal each line starting "
                 "[Orchestrator] is Agent 3 handing a step to an agent; "
                 "'/trace' shows the whole run agent by agent. Code: apra\\agents\\ (one file per agent).",
        "entries": [
            ("1. Coordinator Agent (coordinator.py)", "Reads your message: what you want, which papers, which "
                                                       "project; asks at most one question; makes the plan."),
            ("2. Retrieval Agent (retrieval_agent.py, discovery.py)", "Searches your indexed PDFs (meaning + "
                                                                      "keywords) and finds new papers online."),
            ("3. Orchestrator Agent (orchestrator.py)", "Runs the plan: hands each step to an agent, checks its "
                                                         "result, retries, blocks steps whose input failed, adds a "
                                                         "wider search when support is weak, saves a checkpoint "
                                                         "after every step (/resume)."),
            ("4. Citation Agent (citation_agent.py)", "Checks every cited sentence against its page; unsupported "
                                                       "sentences are removed; sets the evidence gate."),
            ("5. Report Generation Agent (report_generation.py)", "Writes DOCX/PDF reports from verified evidence, "
                                                                   "your brief and template; runs document checks."),
            ("/plan  /trace  /runs  /resume <id>", "The Coordinator's plan; the Orchestrator's trace; recent "
                                                   "runs; continue an interrupted run."),
        ]},
    "modes": {
        "title": "Modes and chat commands",
        "words": ["mode", "modes", "slash", "resume", "trace", "plan", "runs", "debug", "clear",
                  "exit", "chat", "research"],
        "intro": "Type these in 'python main.py chat'.",
        "entries": [
            ("/mode auto | research | chat", "auto: APRA decides per message; research: every question from your "
                                             "papers; chat: never searches them."),
            ("?? message / !! message", "This one message from your papers (??) or as plain chat (!!)."),
            ("/plan", "The plan of the last request."),
            ("/trace", "What each agent did in the last run."),
            ("/runs  /resume <id>", "Recent runs; continue an interrupted one."),
            ("/debug on|off", "Show the agents' internal messages."),
            ("/sessions", "Every APRA start is a new conversation; this lists earlier ones and what each made "
                          "(reports, documents, plagiarism checks)."),
            ("/open <n>", "Continue session n from /sessions, with its conversation."),
            ("/new", "Start a new conversation now."),
            ("/clear", "Forget this chat's conversation (saved memories stay)."),
            ("/exit", "Leave."),
            ("help / help <topic>", "This help. Topics: start, ui, chat, papers, search, reports, documents, "
                                    "edits, memory, checks, agents, modes, trouble, files, limits."),
        ]},
}

TOPICS.update({
    "start": {
        "title": "Getting started",
        "head": ("Step", "What to do"),
        "words": ["start", "begin", "first", "install", "setup", "set up", "new", "beginner", "how to use"],
        "intro": "Five steps from a fresh start to your first checked answer. A new computer needs INSTALL.md first "
                 "(Python, Ollama and its two models).",
        "entries": [
            ("1. Start Ollama", "Open the Ollama app (or run 'ollama serve'). APRA's models run in it on your own "
                                "computer: qwen3.5:4b writes, all-minilm finds passages by meaning."),
            ("2. Check: python main.py doctor", "Lists what APRA needs and what is missing, with the command that "
                                                "fixes each. Required parts first; the rest only add features."),
            ("3. Open APRA: python main.py ui", "APRA in your browser at http://127.0.0.1:8765. ('python main.py "
                                                 "chat' is the same assistant in the terminal.)"),
            ("4. Add your papers", "Papers page -> Add PDFs -> Index new papers. Or copy PDFs into "
                                   "research_library\\papers and type 'ingest the new pdfs'. Or let APRA find "
                                   "them: 'find papers on dense retrieval since 2021'."),
            ("5. Ask: how does REALM train its retriever?", "An answer from your papers. Each sentence ends with "
                                                            "[n]; the sources under the answer give the paper and "
                                                            "page. Open the page to check it."),
            ("6. When your papers are in: write a literature survey on <topic>",
             "APRA shows its plan first (type, title, papers, chapters) and starts after 'go'. Report Studio does "
             "the same one question at a time."),
            ("Stuck? help / help <topic>", "This manual, in the chat. Topics: start, ui, chat, papers, search, "
                                           "reports, documents, edits, memory, agents, modes, checks, trouble, "
                                           "files, limits."),
        ]},
    "ui": {
        "title": "The web app, page by page",
        "head": ("Page or control", "What it does"),
        "words": ["ui", "web", "browser", "page", "button", "dropdown", "stop", "attach", "theme", "settings",
                  "health", "studio", "switch", "deep", "reasoning", "sidebar"],
        "intro": "Start it with 'python main.py ui'; it opens http://127.0.0.1:8765. The menu on the left has six "
                 "pages. Everything also works by typing in the chat.",
        "entries": [
            ("Chat", "Ask anything. Under the box: 'Answer from' (APRA decides / my papers / general knowledge), "
                     "the paperclip to attach PDFs, and suggestion buttons for a first question."),
            ("Steps dropdown (agent workflow)", "Shows live which agent is working: Coordinator deciding what to "
                                                "do, then 'Orchestrator -> Retrieval / Citation / Report' for each "
                                                "step, and when each step is done."),
            ("Stop", "Appears while APRA works. Stops the current request within about a second."),
            ("Deep research / Reasoning switches", "Deep reads more passages from each paper (slower, more "
                                                   "thorough; off = Fast). Reasoning lets the research agents think "
                                                   "step by step before writing (slower)."),
            ("Earlier conversations (left of the chat)", "Every start is a new conversation. Click one to "
                                                          "continue it; the pencil renames it; New conversation "
                                                          "starts fresh."),
            ("Report Studio", "New report: one question per step, nothing starts until Generate. Your reports: "
                              "open one to download DOCX/PDF, read its checks, change it with the chat beside it "
                              "(Text sizes, Sections, Figures and tables, Undo) and Make slides."),
            ("Papers", "Add PDFs, Index new papers, and Search your papers to see which passages APRA would use."),
            ("Memory", "Everything APRA remembers about you and your work. Add, correct or delete any item."),
            ("Health", "What APRA needs, checked now (the same as 'python main.py doctor'). 'Check again' after a "
                       "fix."),
            ("Settings", "Which Ollama model does each job, the Deep / Reasoning defaults, and the theme."),
        ]},
    "checks": {
        "title": "How APRA checks its answers",
        "head": ("Step", "What happens"),
        "words": ["check", "checks", "verify", "verified", "citation", "citations", "trust", "accurate",
                  "hallucinate", "wrong", "source", "sources", "how does it work", "reranker"],
        "intro": "APRA is built so that what it states about your papers can be traced to a page. Measured on 33 "
                 "test questions (docs/EVALUATION.md): every citation pointed at a passage APRA read, 99% at the "
                 "right paper, 92% at the right page, and all questions the papers cannot answer were declined.",
        "entries": [
            ("1. Understand", "The Coordinator decides what you want (a paper question, a report, a web search, "
                              "a memory command) and makes a plan."),
            ("2. Find", "The Retrieval agent searches your papers two ways - by meaning (all-minilm) and by exact "
                        "words (BM25) - takes the best 50 passages, and a reranker re-reads them against your "
                        "question and keeps the best 8."),
            ("3. Draft", "The writing model answers from those 8 passages only, ending each sentence with the "
                         "passage it used."),
            ("4. Check", "The Citation agent tests every cited sentence against its passage with a separate "
                         "checking model (NLI). A sentence the passage does not support is removed; numbers must "
                         "appear in the passage."),
            ("5. Show", "Only what passed is shown, with paper and page. The steps dropdown and '/trace' show "
                        "what each agent did."),
            ("What it cannot promise", "'Supported by the page' is a model's judgement, not proof: open the page "
                                       "for anything you will submit. A correct answer can also be incomplete."),
        ]},
    "trouble": {
        "title": "When something goes wrong",
        "head": ("Problem", "What to do"),
        "words": ["trouble", "problem", "error", "not working", "slow", "failed", "fail", "broken", "fix",
                  "stuck", "crash", "ollama", "download", "missing"],
        "intro": "First run 'python main.py doctor' (or open Health). Error details are kept in logs\\errors.log.",
        "entries": [
            ("'Cannot connect to the Ollama server'", "Ollama is not running: open the Ollama app or run 'ollama "
                                                      "serve', then send the message again."),
            ("The first answer takes a minute", "The models load into memory on first use (the reranker too, "
                                                "about 30 s). Later answers take 20-40 s on an 8 GB computer. "
                                                "Close other heavy programs if it is much slower."),
            ("'The papers do not cover this' but you think they do", "Use the paper's own terms, name the paper "
                                                                     "('in realm.pdf, how ...'), or switch Deep "
                                                                     "research on. 'which papers do I have' shows "
                                                                     "what is indexed."),
            ("The answer is right but misses your point", "Ask more narrowly ('which model does RAG use as its "
                                                          "generator?'), or ask again - the local model varies."),
            ("APRA understood something else", "Look at '(understood as: ...)' under your message, then rephrase. "
                                               "Start with ?? to force your papers, !! for plain chat."),
            ("A download says 'No free copy found' or HTTP 403", "The publisher blocks downloads. Open the link "
                                                                 "APRA gives in your browser (your college "
                                                                 "library may have access), save the PDF in a "
                                                                 "folder and type 'ingest <folder>'."),
            ("Paper search finds little / Semantic Scholar errors", "Semantic Scholar limits requests without a "
                                                                    "key: set SEMANTIC_SCHOLAR_API_KEY in .env. "
                                                                    "OpenAlex and arXiv still work."),
            ("A scanned PDF gives no answers", "It has no text layer: install Tesseract (doctor shows how) and "
                                               "index it again."),
            ("A report has DOCX but no PDF / no diagrams", "PDF needs LibreOffice, diagrams need node and "
                                                           "mermaid-cli; doctor shows what is missing."),
            ("A report edit went wrong", "Type 'undo' (or the Undo button in Report Studio)."),
            ("APRA closed during a long run", "'/runs' lists runs; '/resume <id>' continues without redoing "
                                              "finished steps."),
            ("You want everything back as it was", "'python main.py restore <zip>' from a backup made with "
                                                   "'python main.py backup'."),
        ]},
    "files": {
        "title": "Where your files are",
        "head": ("Folder or file", "What is there"),
        "words": ["files", "folder", "folders", "where", "saved", "output", "outputs", "location", "path",
                  "backup", "data"],
        "intro": "All inside the APRA folder. Your papers, data and reports are not in git; back them up with "
                 "'python main.py backup'.",
        "entries": [
            ("research_library\\papers", "Your indexed PDFs."),
            ("research_library\\collections", "Folders APRA made when it downloaded papers for a topic."),
            ("outputs\\reports\\<name>_<date>", "Each report or document: DOCX, PDF, Markdown, slides, and "
                                                "evidence_trace.md (which page supports which sentence)."),
            ("outputs\\notes", "Answers and conversations you saved ('save this in a md file')."),
            ("data\\memory.sqlite", "What APRA remembers about you (also on the Memory page)."),
            ("data\\sessions.sqlite", "Your conversations."),
            ("data\\chroma_db", "The search index of your papers (rebuilt by indexing again)."),
            ("data\\runs\\<id>", "What each agent did in one request: its plan, each step's result, the trace."),
            ("report_profile.json", "Your names, guide, college and project details for reports."),
            (".env", "Your settings (copy .env.example): models, Deep mode, API keys."),
            ("backups\\, logs\\errors.log", "Backups you made; error details."),
        ]},
    "limits": {
        "title": "What APRA cannot do",
        "head": ("Limit", "What to do instead"),
        "words": ["limit", "limits", "cannot", "can't", "weakness", "weak", "not able"],
        "intro": "APRA runs a small model on your own computer. That keeps your data private and free, and sets "
                 "these limits.",
        "entries": [
            ("Answers only from papers you have indexed", "Add the papers first (Papers page, 'ingest', or 'find "
                                                          "papers on ...'). The web search is separate and not "
                                                          "used for paper answers."),
            ("Sometimes gives a correct but incomplete answer", "About 6 answers in 10 give exactly the fact "
                                                                "asked for (docs/EVALUATION.md). Check the "
                                                                "sources and ask a narrower question."),
            ("Cannot read paywalled papers", "Get the PDF through your library and ingest it."),
            ("Checks citations with a model, not a person", "Open the cited page for anything you submit."),
            ("Plagiarism check covers your papers and open sources only", "Use the university's checker for "
                                                                         "the final check."),
            ("Slow on an 8 GB computer", "Close other programs; Fast mode; one request at a time."),
        ]},
})

ORDER = ["start", "ui", "chat", "papers", "search", "reports", "documents", "edits", "memory", "checks", "agents",
         "modes", "trouble", "files", "limits"]
HELP_RE = re.compile(r"^\s*/?(?:help|manual|commands?)\b\s*(?P<topic>.*)$", re.I)


def topic_of(text: str) -> Optional[str]:
    """'help memory' / 'how do i use memory' / 'what commands are there for reports' -> 'memory' / 'reports'."""
    low = text.lower()
    m = HELP_RE.match(low)
    rest = m.group("topic") if m else low
    if m and not rest.strip():
        return None
    for name in ORDER:
        if re.search(rf"\b{name}\b", rest):
            return name
    best, score = None, 0
    for name in ORDER:
        s = sum(1 for w in TOPICS[name]["words"] if re.search(rf"\b{re.escape(w)}", rest))
        if s > score:
            best, score = name, s
    return best


def topic_text(name: str) -> str:
    t = TOPICS[name]
    lines = [f"{t['title'].upper()}", t["intro"], ""]
    for cmd, what in t["entries"]:
        lines.append(f"  {cmd}")
        lines.append(f"      {what}")
    lines += ["", "Other topics: " + ", ".join(n for n in ORDER if n != name) + "  (type 'help <topic>')"]
    return "\n".join(lines)


def overview(state: List[str] = ()) -> str:
    lines = ["I am APRA, your research assistant, built from five agents: the Coordinator understands each request "
             "and plans it, the Orchestrator runs the plan step by step (retries, checkpoints, resume), Retrieval "
             "searches your PDFs and finds new papers, Citation checks every cited sentence against its page, "
             "Report Generation writes DOCX/PDF reports. ('help agents' for details.)", "",
             "Help topics (type 'help <topic>'):"]
    for n in ORDER:
        t = TOPICS[n]
        lines.append(f"  help {n:<8} {t['title']}" + ("" if "head" in t else f" - e.g. '{t['entries'][0][0]}'"))
    lines += ["", "The full manual: docs\\APRA_USER_MANUAL.md",
              "Check that everything works: python main.py smoke  (about 4 min; --full also writes a document)",
              "Something missing (Ollama, a model, OCR)? python main.py doctor"]
    if state:
        lines += [""] + list(state)
    return "\n".join(lines)


def manual_markdown() -> str:
    """docs/APRA_USER_MANUAL.md (regenerate with: python -m apra.chat.manual)."""
    out = ["# APRA User Manual", "",
           "APRA (Agentic Personal Research Assistant) answers from your research papers with checked citations, "
           "finds and downloads new papers, writes VTU project and literature survey reports, and remembers your "
           "facts, decisions and findings.", "",
           "**New to APRA?** Read [Getting started](#getting-started) and [The web app, page by page]"
           "(#the-web-app-page-by-page) first. Something wrong? See [When something goes wrong]"
           "(#when-something-goes-wrong).", "",
           "Start: `python main.py chat` (chat), `python main.py ui` (the same chat in the browser, with themes) or `python main.py rag` (menu). In chat, type `help` or "
           "`help <topic>` for the same text as this manual.", "",
           "Check that everything works: `python main.py smoke` runs the main features with the real models "
           "(about 4 minutes; `--full` also writes a document) and prints PASS / WARN / FAIL for each. It uses a "
           "throwaway folder: your memory, conversations and reports are not touched.", "",
           "Something not working? `python main.py doctor` checks Ollama, the models, the paper index, OCR, "
           "LibreOffice, the diagram tools and the internet, and says how to fix what is missing (chat and the menu show the same "
           "problems at start). Error details are kept in `logs/errors.log`.", "",
           "Backup: `python main.py backup` zips your index, memory, conversations, papers, reports and profile "
           "into `backups/` (or `python main.py backup D:\\USB`); `python main.py backup --check <zip>` verifies "
           "one; `python main.py restore <zip>` puts it back (it asks first and keeps a backup of what it "
           "replaces).", "",
           "*This file is generated from `apra/chat/manual.py`; edit that file, then run "
           "`python -m apra.chat.manual`.*", "", "## Contents", ""]
    out += [f"- [{TOPICS[n]['title']}](#{re.sub(r'[^a-z0-9 -]', '', TOPICS[n]['title'].lower()).replace(' ', '-')})"
            for n in ORDER]
    for n in ORDER:
        t = TOPICS[n]
        a, b = t.get("head", ("You type", "What happens"))
        out += ["", f"## {t['title']}", "", t["intro"], "", f"| {a} | {b} |", "|---|---|"]
        out += [f"| `{c.replace('|', '/')}` | {w.replace('|', '/')} |" for c, w in t["entries"]]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    from pathlib import Path
    p = Path(__file__).resolve().parents[2] / "docs" / "APRA_USER_MANUAL.md"
    p.write_text(manual_markdown(), encoding="utf-8")
    print(f"wrote {p}")
