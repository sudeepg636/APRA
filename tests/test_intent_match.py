"""Prompt understanding (user, 2026-12-09): intent by example phrasings, asking when two actions are as likely,
and the rule fixes found on the user's own messages (scripts/eval_routing.py)."""
import math
import re

import pytest

from apra.chat import intent_match as im


def bag(texts):
    """A stand-in embedder: word counts over a fixed vocabulary (no Ollama in the offline tests)."""
    vocab = sorted({w for ts in im.EXAMPLES.values() for t in ts for w in re.findall(r"[a-z]+", t.lower())})
    return [[t.lower().split().count(w) + 0.0 for w in vocab] or [1.0] for t in texts]


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setenv("APRA_INTENT_EXAMPLES", "1")
    im._CACHE.clear()


def test_closest_examples_decide():
    assert im.match("show memory", bag)[0] == "memory"
    assert im.match("make slides from my report", bag)[0] == "make_slides"
    assert im.match("zzz qqq", bag) is None                       # close to nothing: the router model decides


def test_two_close_actions_ask(monkeypatch):
    monkeypatch.setattr(im, "scores", lambda text, embed: [("make_slides", 0.7), ("report_edit", 0.68), ("chat", 0.1)])
    assert im.match("anything", bag) == ("ask", ["make_slides", "report_edit"])
    # a question never starts an action by meaning alone
    monkeypatch.setattr(im, "scores", lambda text, embed: [("discover", 0.69), ("paper_question", 0.6), ("chat", 0.4)])
    assert im.match("which tools do the papers mention?", bag, question=True) is None
    assert im.match("get me papers", bag)[0] == "discover"


def test_reply_to_the_choice():
    opts = ["make_slides", "report_edit"]
    assert im.choice("1", opts) == "make_slides" and im.choice("2.", opts) == "report_edit"
    assert im.choice("the second one", opts) == "report_edit"
    assert im.choice("1. Make slides from the report", opts) == "make_slides"
    assert im.choice("write a new report on RAG", opts) is None   # a new message


def test_examples_hold_no_user_data():
    words = " ".join(t for ts in im.EXAMPLES.values() for t in ts).lower()
    assert not re.search(r"\b(apra|sudeep|priya|east point|1ab\d)", words)


@pytest.mark.parametrize("msg,want", [
    ("create a ppt based on my APRA project report", "make_slides"),
    ("in the apra report change the team mate from sudeep g to devamsh k", "report_edit"),
    ("how do I make slides from my report?", "help"),
])
def test_rule_fixes(msg, want):
    from apra.agents.coordinator import Coordinator
    c = Coordinator(llm=None, library=lambda: [], covers=lambda t: False, log=lambda *a: None,
                    matcher=lambda *a, **k: None)
    assert c.classify(msg).intent == want


def test_assistant_asks_then_runs_the_pick(tmp_apra):
    from apra.agents.coordinator import Coordinator
    from apra.chat.assistant import APRAAssistant
    from tests.test_memory_files_modes import Chat
    a = APRAAssistant.__new__(APRAAssistant)
    a.coord = Coordinator(llm=None, library=lambda: [], covers=lambda t: False, log=lambda *x: None,
                          matcher=lambda *a, **k: ("ask", ["make_slides", "report_edit"]))
    a.chat, a.pending, a.log, a.mode, a.last = Chat(), None, lambda *x: None, "auto", None
    made = []
    a.make_slides = lambda text: made.append(text) or "slides made"
    t = a.ask("do the thing with my review deck")
    assert t.route == "choose" and "1. Make slides from the report" in t.answer
    from apra.chat.suggest import suggestions
    assert suggestions(t.route, "", t.answer) == ["1. Make slides from the report", "2. Change the report"]
    t = a.ask("1")
    assert t.route == "make_slides" and made == ["do the thing with my review deck"]
    assert a.pending_choice is None


def test_unit_vectors():
    assert math.isclose(sum(x * x for x in im._unit([3, 4])), 1.0)
