"""Stage S2: real messages from the user's chats (checkpoints, 2026-12-06..08) and the route each must take.
Messages that depend on an earlier turn (download 1,4,6 / continue / expand idea 4) or on the router model's
judgement ('what is RAG' -> papers or chat) are not here; the rules and the screen must settle these."""
from pathlib import Path

import pytest

from apra.agents.coordinator import Coordinator
from apra.chat.prompt_screen import screen

CASES = [
    ('help', 'help'),
    ('give me project ideas in cybersecurity domain. 10 best of them', 'chat'),
    ('save all this in a separate file with project title in a md file', 'save_answer'),
    ('can you save this in a file', 'save_answer'),
    ('Hi, introduce yourself in one sentence.', 'chat'),
    ('Search the latest AI developments', 'web_search'),
    ('What is my university?', 'memory'),
    ('What is my final-year project, and which indexed papers are relevant to it?', 'project'),
    ('Summarize this paper 2026-AdvancedNetwork.pdf', 'summarize_paper'),
    ('BRO search for research papers on topic Packet Sniffers', 'discover'),
    ('what are packet sniffers give a basic py code for packet sniffer', 'chat'),
    ('can you edit the document and change the name of the guide to Mrs. Priya Sharma file:///C:/SG/APRA/outputs/reports/RPT-20261206-8c1dcdd2', 'report_edit'),
    ('change the guide name to Mrs. Priya Sharma in my report C:\\SG\\APRA\\outputs\\reports\\RPT-20261206-8c1dcdd2', 'report_edit'),
    ('bro i need a vtu style report on topic APRA - AGENTIC PERSONAL RESEARCH ASSISTANT the images are in C:\\SG\\APRA\\images foldder also add caption to screenshots rather than Screenshot1,2..etc and the new project coordinator is Mrs. Lakshmi Hegde Asst prof same dept. and its Major Project Phase 1', 'project_report'),
    ('bro i need a vtu style report on topic APRA - AGENTIC PERSONAL RESEARCH ASSISTANT', 'project_report'),
    ('this is my research papers on apra ' + str(Path(__file__).parent), 'ingest'),   # a folder that exists on any PC
    ('generate a detailed report on the topic APRA with research papers in C:\\SG\\apra_research_papers and use vtu major project template and use all the images from C:\\SG\\report_agent\\images also add tables,flowcharts and diagrams wherever required.', 'project_report'),
    ('change the guide to Mrs. Priya Sharma and make the east point logo in the starting pages fill properly in the border', 'report_edit'),
    ('change the guide to Mrs. Priya Sharma', 'report_edit'),
    ('change the guide to Mrs. Priya Sharma in the report C:\\SG\\APRA\\outputs\\reports\\RPT-20261207-695af7a4', 'report_edit'),
    ('change the guide to Mrs. Priya Sharma and make the east point logo in the starting pages fill properly in the border in the report C:\\SG\\APRA\\outputs\\reports\\RPT-20261207-695af7a4', 'report_edit'),
    ('change the guide to Dr. Komala C R in the report C:\\SG\\APRA\\outputs\\reports\\RPT-20261207-695af7a4', 'report_edit'),
    ('what are your capabilities and tools you have', 'help'),
    ('this is my project specification of apra save it # APRA — Agentic Personal Research Assistant**Project specification and AI development handoff**> Version 3.0 adds a precision-focused document production subsystem, contract-based Orchestrator supervision, and deployment profiles for 16 GB RAM / 6 GB VRAM hardware. Earlier version requirements remain applicable unless superseded by this version. Sections explicitly updated in this version take precedence over earlier prototype notes.  **Document version:** 3.0  **Last updated:** 3 December 2026  **Project status:** Prototype / staged development; APRA v2 requirements defined  **Primary implementation language:** Python  **Initial deployment t', 'save_document'),
    ('summarize about my project apra in 3-6 sentences', 'project'),
    ('who am i', 'memory'),
    ('what is my uni ?', 'memory'),
    ('remember this as my final year project # APRA — Agentic Personal Research Assistant**Project specification and AI development handoff**> Version 3.0 adds a precision-focused document production subsystem, contract-based Orchestrator supervision, and deployment profiles for 16 GB RAM / 6 GB VRAM hardware. Earlier version requirements remain applicable unless superseded by this version. Sections explicitly updated in this version take precedence over earlier prototype notes.  **Document version:** 3.0  **Last updated:** 3 December 2026  **Project status:** Prototype / staged development; APRA v2 requirements defined  **Primary implementation language:** Python  **Initial deployment target:** L', 'save_document'),
    ('what is my final year project ?', 'project'),
    ('remember that my final year project is APRA', 'memory'),
    ('what is my final year project?', 'project'),
    ('what is in C:\\SG\\APRA\\README.md', 'file'),
    ('read C:\\SG\\APRA\\docs\\MIGRATION.md and tell me what changed in stage F', 'file'),
    ('what do you know about me', 'memory'),
    ('what files are in C:\\SG\\APRA\\images', 'file'),
    ('describe C:\\SG\\APRA\\images\\screenshot4.jpeg', 'file'),
    ('tell me a joke about computers', 'chat'),
    ('|| what is my final year project', 'project'),
    ('what is my final year project', 'project'),
    ('describe C:\\SG\\APRA\\images\\screenshot1.jpeg', 'file'),
    ('what is my final year project and summarize about that topic in 3-6 sentences', 'project'),
    ('change the guide to Mrs. Priya Sharma, Assistant Professor in the report RPT-20261207-695af7a4', 'report_edit'),
    ('who is the pm of india', 'web_search'),
    ('who is the current prime minister of india', 'web_search'),
    ('search the web for latest LangGraph release', 'web_search'),
    ('exiyt', 'exit'),
    ('who is the cm of karnataka', 'web_search'),
    ('who is the CEO of OpenAI', 'web_search'),
    ('who is the ceo of anthropic', 'web_search'),
    ('who won the IPL 2026', 'web_search'),
    ('say about my project in 3-6 sentences', 'project'),
    ('find recent papers on hallucination in retrieval augmented generation since 2023', 'discover'),
    ('cancel', 'no_pending'),
    ('which papers do I have', 'list_papers'),
    ('i need you to conduct a detailed research on the topic "AI-Based Semi Autonomous Red Teaming Framework with Human-in-the-Loop Feedback" search for intended research papers, download them in a new folder and before generating the report ask me because i need to change the names of students and guide in the report', 'discover'),
    ('i need a vtu project report on topic "AI-Based Semi Autonomous Red Teaming Framework with Human-in-the-Loop Feedback" using C:\\SG\\AI_Based_Semi_Autonomous_Red_Teaming_Project_Brief.md', 'project_report'),
    ('remember this APRA is my final year major project', 'memory'),
    ('remember this Packet Sniffing with Anomaly Detection is my third year mini project', 'memory'),
    ("remember this AI-Based Semi-Autonomous Red Teaming Framework with Human-in-the-Loop Feedback is my friend's final year major project", 'memory'),
    ('list my memories', 'memory'),
    ('what are your capabilities', 'help'),
    ('what does /trace do ?', 'help'),
    ("what does '/trace' command in apra  do ?", 'help'),
    ('write a systematic literature review on Network IDS', 'write_document'),
    ('in this executive summary Network IDS Systematic Review 2026-12-08 rewrite the overview section', 'report_edit'),
    ('give a project proposal report for my project', 'write_document'),
    ('give a project proposal report for apra', 'write_document'),
    ('give a ieee conference paper for apra', 'write_document'),
    ("add requirements table to the ieee paper Research Paper (IEEE) 'Apra Research Paper 2026-12-08", 'report_edit'),
    ("add more chapters to the ieee paper Research Paper (IEEE) 'Apra Research Paper 2026-12-08", 'report_edit'),
    ("Research Paper (IEEE) 'Apra Research Paper 2026-12-08 edit this paper using this report C:\\SG\\APRA\\outputs\\reports\\RPT-20261207-695af7a4", 'write_document'),
    ('i need you to edit my apra research paper and add more content based on this report C:\\SG\\APRA\\outputs\\reports\\RPT-20261207-695af7a4', 'write_document'),
    ('give a ieee conference paper for apra based on this report C:\\SG\\APRA\\outputs\\reports\\RPT-20261207-695af7a4', 'write_document'),
    ('I need to do a research on the Domain Geology give me a list of topics i can do in metallurgy', 'chat'),
    ('give project ideas in cyber security domain for major project', 'chat'),
    ('give 10 project ideas in cyber security domain for major project which are different', 'chat'),
    ('download one research paper on Network IDS', 'discover'),
    ('My final-year project is Packet Sniffing with Anomaly Detection. I am developing it using Python. Remember this.', 'memory'),
    ('What is my final-year project, and which programming language am I using?', 'project'),
    ('My current study time is 4 hours daily. Remember it.', 'memory'),
    ('How many hours do I study daily?', 'memory'),
    ('What is my final-year project?', 'project'),
    ('Remember that my preferred programming language is Python.', 'memory'),
    ('What programming language do I prefer?', 'memory'),
    ('my college is under vtu remember it', 'memory'),
    ('which is my uni ?', 'memory'),
    ('change the guide of my report to Dr. Ravi Kumar, Associate Professor', 'report_edit'),
    ('add a flowchart to the System Design chapter showing how a captured packet is classified as normal or attack', 'report_edit'),
    ('undo the last change to the report', 'report_edit'),
    ('what is my uni?', 'memory'),
]

PROJECTS = [{"title": "APRA - Agentic Personal Research Assistant", "aliases": ["APRA"], "brief": "APRA brief",
             "documents": []},
            {"title": "Packet Sniffing with Anomaly Detection", "aliases": [], "brief": ""}]


class Router:
    """The router model: never reached by these messages."""
    def chat_json(self, system, user, schema, validate=None, retries=2):
        return {"intent": "unsupported", "request": "ROUTER"}


def route(text):
    s = screen(text)
    if s.intent in ("exit", "no_pending", "save_document", "save_answer"):     # handled before the Coordinator
        return s.intent
    coord = Coordinator(llm=Router(), library=lambda: ["realm.pdf", "2026-AdvancedNetwork.pdf"],
                        covers=lambda t: False, log=lambda *a: None, relevance=lambda t, ps: {},
                        projects=lambda: PROJECTS, profile=lambda: {},
                        memory_project=lambda: "APRA")       # never the user's real memory
    it = coord.classify(text, [], screened=s)
    return "ROUTER" if it.method == "llm" else it.intent


@pytest.mark.parametrize("text,want", CASES, ids=[c[0][:40] for c in CASES])
def test_real_message_routes(text, want):
    assert route(text) == want
