"""LangChain tool wrappers exposed to the chat assistant."""
from __future__ import annotations

from pathlib import Path

from langchain_core.tools import tool

from apra import config
from apra.tools.memory import user_memory
from apra.tools.web.web_search import search_web


@tool
def calculate(a: float, b: float, operation: str) -> str:
    """Perform addition, subtraction, multiplication or division."""
    op = operation.lower().strip()
    if op in ["add", "addition", "plus"]:
        return str(a + b)
    if op in ["subtract", "subtraction", "minus"]:
        return str(a - b)
    if op in ["multiply", "multiplication", "times"]:
        return str(a * b)
    if op in ["divide", "division"]:
        return "Error: Cannot divide by zero." if b == 0 else str(a / b)
    return "Error: Unsupported operation."


@tool
def analyze_text(text: str) -> str:
    """Count words, characters and sentences in the given text."""
    sentences = [s for s in text.replace("!", ".").replace("?", ".").split(".") if s.strip()]
    return f"Word count: {len(text.split())}\nCharacter count: {len(text)}\nSentence count: {len(sentences)}"


@tool
def read_file(filename: str) -> str:
    """Read a file the user named: a full path (text, code, Markdown, .docx, .pdf) or a .txt name in the
    agent_files folder."""
    full = Path(filename.strip().strip('"'))
    if full.is_absolute():
        from apra.chat.file_reader import folder_listing, read_any
        if full.is_dir():
            return folder_listing(full)
        if not full.is_file():
            return f"Error: {full} was not found."
        try:
            text = read_any(full)
        except Exception as error:            # noqa: BLE001
            return f"Error reading {full.name}: {error}"
        return text[:6000] + (f"\n... ({len(text) - 6000} more characters)" if len(text) > 6000 else "")
    safe_folder = config.AGENT_FILES_DIR.resolve()
    requested = Path(filename)
    if requested.name != filename or requested.is_absolute():
        return "Error: Enter only a filename, such as sample.txt."
    if requested.suffix.lower() != ".txt":
        return "Error: Only .txt files are allowed."
    file_path = (safe_folder / requested.name).resolve()
    if not file_path.is_relative_to(safe_folder):
        return "Error: Access denied."
    if not file_path.is_file():
        return f"Error: File '{filename}' was not found."
    try:
        return file_path.read_text(encoding="utf-8")
    except OSError as error:
        return f"Error reading file: {error}"


@tool
def remember_fact(category: str, fact: str) -> str:
    """Save an important user fact for future conversations (replaces older facts about the same thing)."""
    r = user_memory.remember(config.USER_ID, fact, category)
    return f"Saved: {r['saved']}" + (f" Replaced: {r['replaced']}" if r["replaced"] else "")


@tool
def recall_facts(query: str) -> str:
    """Search long-term memory for facts related to the user's question."""
    return user_memory.search_memory(config.USER_ID, query)


@tool
def show_all_memories() -> str:
    """List all facts saved in the user's long-term memory."""
    return user_memory.list_memories(config.USER_ID)


@tool
def forget_fact(memory_id: int) -> str:
    """Delete a saved memory using its memory ID."""
    return user_memory.delete_memory(config.USER_ID, memory_id)


@tool
def web_search_tool(query: str) -> str:
    """
    Search the internet for information.

    For latest news, recent developments and current events,
    prioritise recent sources and use publication dates.

    Never describe old or undated information as breaking news.
    """
    return search_web(query, max_results=3)


@tool
def ingest_research_papers() -> str:
    """
    Extract, chunk, embed and index all PDF research
    papers from the research_papers folder.
    Use when the user asks to add or ingest PDFs.
    """
    from apra.tools.retrieval.indexing import ingest_pdfs
    return ingest_pdfs()


@tool
def search_research_papers(query: str) -> str:
    """
    Search across indexed research papers using
    semantic similarity. Returns relevant passages
    with PDF filenames and page numbers.
    Use for questions about research papers.
    """
    from apra.tools.retrieval.hybrid_search import search_research_papers as _search
    return _search(query, top_k=5)


@tool
def list_research_papers() -> str:
    """
    List all research papers currently indexed
    in the PDF vector database.
    """
    from apra.tools.retrieval.corpus import list_indexed_pdfs
    return list_indexed_pdfs()


@tool
def get_research_paper_content(filename: str) -> str:
    """
    Retrieve indexed passages from a particular
    research paper using its exact PDF filename.
    """
    from apra.reports.summary_builder import summarize_paper
    return summarize_paper(filename)


from apra.chat.report_tools import REPORT_TOOLS  # noqa: E402 - report writing + editing from chat

ALL_TOOLS = [
    calculate, analyze_text, read_file,
    remember_fact, recall_facts, show_all_memories, forget_fact,
    web_search_tool,
    ingest_research_papers, search_research_papers, list_research_papers, get_research_paper_content,
    *REPORT_TOOLS,
]
