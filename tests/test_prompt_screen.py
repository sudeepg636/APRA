"""Prompt screening: the user's real messages (chat history, 2026-12-07) decide what it must get right."""
import pytest

from apra.chat.prompt_screen import normalise, pasted_title, screen, split_paste

SPEC = "# APRA \ufffd Agentic Personal Research Assistant**Project specification and AI development handoff**> " + \
       "Version 3.0 adds a precision-focused document production subsystem. " * 40


@pytest.mark.parametrize("msg,intent", [
    ("How many hours do I study daily?", "memory"),
    ("What programming language do I prefer?", "memory"),
    ("which is my uni ?", "memory"),
    ("who am i", "memory"),
    ("what do you know about me", "memory"),
    ("Search the latest AI developments", "web_search"),
    ("search the web for latest LangGraph release", "web_search"),
    ("who is the cm of karnataka", "web_search"),
    ("who is the CEO of OpenAI", "web_search"),
    ("who won the IPL 2026", "web_search"),
    ("what are packet sniffers give a basic py code for packet sniffer", "chat"),
    ("continue", "chat"),
    ("Hi, introduce yourself in one sentence.", "chat"),
    ("tell me a joke about computers", "chat"),
    ("ok", "chat"),
    ("cancel", "no_pending"),
    ("download 1, 4, 6", "no_pending"),
    ("exiyt", "exit"),
    ("remember this as my final year project " + SPEC, "save_document"),
    ("this is my project specification of apra save it " + SPEC, "save_document"),
])
def test_clear_messages_decided_by_screening(msg, intent):
    assert screen(msg).intent == intent


@pytest.mark.parametrize("msg", [
    "BRO search for research papers on topic Packet Sniffers",                  # papers: discovery decides
    "find recent papers on hallucination in retrieval augmented generation since 2023",
    "What is my final-year project, and which programming language am I using?",  # project: coordinator
    "change the guide to Mrs. Priya Sharma in the report RPT-20261207-695af7a4",
    "students are : Arjun M (1AB23CS060); Uday M (1AB23CS061) and Guide is Dr. Komala C R professor",
    "i need a vtu project report on topic \"AI-Based Red Teaming\" using C:\\SG\\brief.md",
    "My current study time is 4 hours daily. Remember it.",                     # memory rule decides
    "what is RAG",
    "what is the capital of france",
])
def test_everything_else_left_to_the_coordinator(msg):
    assert screen(msg).intent is None


def test_pending_reply_is_not_screened_away():
    assert screen("cancel", pending=True).intent is None
    assert screen("download 1, 4, 6", pending=True).intent is None


def test_pasted_document_split_from_instruction():
    instr, pasted = split_paste("remember this as my final year project " + SPEC)
    assert instr == "remember this as my final year project" and pasted.startswith("# APRA")
    assert pasted_title(pasted) == "APRA - Agentic Personal Research Assistant"
    assert split_paste("what is RAG") == ("what is RAG", "")


def test_normalise_keeps_paths_and_names():
    assert normalise("bro pls summarise abt ur docs and py code") == "summarise about your documents and python code"
    t = r"use only this file docs\APRA_Project_Specification_v3.md with C:\SG\docs\a.docx for Dr. Komala C R"
    assert normalise(t) == t


def test_coordinator_uses_screening(monkeypatch):
    from test_report_requests import _coord

    def no_model(*a, **k):
        raise AssertionError("the router model must not be called")
    c = _coord(lambda t, ps: {})
    c._llm.chat_json = no_model
    i = c.classify("which is my uni ?")
    assert (i.intent, i.method) == ("memory", "screen")
    assert c.classify("who is the ceo of anthropic").intent == "web_search"
    # the rules read the instruction, not the pasted document (it mentions reports, guides, sections ...)
    c2 = _coord(lambda t, ps: {})
    i = c2.classify("summarize this for me " + SPEC.replace("Version", "change the report guide section"))
    assert i.intent != "report_edit"


def test_idea_requests_are_answered_not_searched():
    for msg in ["give project ideas in cyber security domain for major project",
                "suggest a topic for my final year project in AI", "bro any ideas for a mini project"]:
        assert screen(msg).intent == "chat", msg
    for msg in ["find papers with ideas on prompt injection defence", "give research ideas from my papers"]:
        assert screen(msg).intent != "chat", msg
