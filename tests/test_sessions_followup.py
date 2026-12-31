"""Sessions and follow-ups (user, 2026-12-08: 'expand idea 4' after a list of ideas wrote a new list)."""
from apra.chat import followup, sessions
from apra.chat.prompt_screen import asks_ideas

LIST = """Here are some ideas:

1. **Phishing Detector**
   Scope: classify phishing emails.
   Tools: Python, scikit-learn.
2. **Cloud Hardening Tool**
   Scope: scan AWS settings.
3. **IoT Scanner**
   Scope: test IoT firmware.
4. **Zero Trust Simulator**
   Scope: simulate access policies against lateral movement.
   Tools: Kubernetes, Istio.

End with one line on how to choose."""


def test_numbered_reference_fills_in_the_item():
    out = followup.numbered_reference("expand idea 4", LIST)
    assert out.startswith('expand "Zero Trust Simulator"') and "lateral movement" in out and "Istio" in out
    assert '"IoT Scanner"' in followup.numbered_reference("explain the third one in detail", LIST)
    assert '"Cloud Hardening Tool"' in followup.numbered_reference("write a proposal for the 2nd idea", LIST)
    assert followup.numbered_reference("expand idea 9", LIST) is None          # no such item
    assert followup.numbered_reference("what is RAG", LIST) is None
    assert followup.list_items(LIST)[1][-1] == "Tools: Python, scikit-learn."


def test_ideas_rule_skips_item_references():
    assert asks_ideas("give project ideas in cyber security")
    assert not asks_ideas("expand idea 4") and not asks_ideas("the 2nd idea please")


class FakeLLM:
    def __init__(self, out):
        self.out, self.seen = out, ""

    def chat_json(self, system, user, schema, retries=1):
        self.seen = user
        return {"request": self.out}


def test_with_context_rewrites_and_rejects_answers():
    hist = [("user", "how to install and setup mongodb in windows ?"), ("assistant", "Download the .msi ...")]
    llm = FakeLLM("how to set up mongosh on Windows")
    assert followup.with_context("how to setup mongosh", hist, llm) == "how to set up mongosh on Windows"
    assert "mongodb in windows" in llm.seen
    assert followup.with_context("how to setup mongosh", [], llm) == "how to setup mongosh"   # nothing to use
    long = FakeLLM("To set up mongosh, first download " + "x " * 400)                     # it answered instead
    assert followup.with_context("how to setup mongosh", hist, long) == "how to setup mongosh"
    assert followup.leans_on_context("how to setup mongosh") and followup.leans_on_context("what about its cost?")
    assert not followup.leans_on_context("write a project report on retrieval augmented generation for my course")


def test_sessions_store_outputs_separately(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions.config, "DATA_DIR", tmp_path)
    a = sessions.start("S-1")
    sessions.name("give project ideas")
    sessions.add_output("Research Paper", "RAG paper", "C:/out/rag")
    sessions.start("S-2")
    sessions.name("how to install mongodb")
    assert sessions.outputs("S-2") == [] and sessions.outputs(a)[0]["title"] == "RAG paper"
    assert [r["id"] for r in sessions.recent()] == ["S-2", "S-1"] or {r["id"] for r in sessions.recent()} == {"S-1", "S-2"}
    assert sessions.find("S-1") == "S-1" and sessions.find("9") is None
    assert "RAG paper" in sessions.describe("S-1") and "Give project ideas" in sessions.listing()


def test_save_answer_writes_the_last_answer(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from apra.chat.assistant import APRAAssistant
    from apra.chat.prompt_screen import screen
    monkeypatch.setattr(sessions.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr("apra.config.OUTPUT_DIR", tmp_path / "out")
    a = APRAAssistant.__new__(APRAAssistant)
    turns = [("user", "expand idea 8"),
             ("assistant", 'Here is a detailed expansion of the **"Social Engineering Awareness Simulator"** project.\n'
                           "### 1. Objective\nTrain users.")]
    a.chat = SimpleNamespace(history=lambda n: turns)
    s = screen("save all this in a separate file with project title in a md file")
    assert s.intent == "save_answer"
    out = a.save_answer(s)
    path = tmp_path / "out" / "notes" / "Social_Engineering_Awareness_Simulator.md"
    assert str(path) in out and "Train users." in path.read_text(encoding="utf-8")
    assert "Social_Engineering_Awareness_Simulator_2.md" in a.save_answer(s)          # never overwrites
    assert screen("save that finding").intent == "memory"


def test_saved_list_is_named_after_the_request(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from apra.chat.assistant import APRAAssistant
    from apra.chat.prompt_screen import screen
    monkeypatch.setattr(sessions.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr("apra.config.OUTPUT_DIR", tmp_path / "out")
    a = APRAAssistant.__new__(APRAAssistant)
    a.chat = SimpleNamespace(history=lambda n: [("user", "give me a list of topics in metallurgy"), ("assistant", LIST)])
    assert "give_me_a_list_of_topics_in_metallurgy.md" in a.save_answer(screen("save this in a md file"))


def test_rule_settled_messages_are_not_rewritten():
    from types import SimpleNamespace
    from apra.chat.assistant import APRAAssistant

    class Boom:
        def chat_json(self, *a, **k):
            raise AssertionError("rewritten")
    a = APRAAssistant.__new__(APRAAssistant)
    a.chat = SimpleNamespace(history=lambda n: [("user", "help"), ("assistant", "I am APRA, your research assistant.")])
    a.coord, a.log, a.last_question = SimpleNamespace(llm=Boom()), lambda *x: None, None
    assert a._in_context("which papers do I have", False) == "which papers do I have"


IDEAS = ("1. **IoT Device Vulnerability Scanner**\n   Scope: scan home devices.\n   Level: Intermediate\n"
         "2. **Blockchain Smart Contract Auditor**\n   Scope: Create a parser that reads Solidity code.\n"
         "   Tools: Python, EVM simulation libraries\n   Level: Advanced\n")


def test_an_idea_named_instead_of_numbered():
    from apra.chat.followup import named_reference
    r = named_reference("expand this idea Blockchain Smart Contract Auditor", IDEAS)
    assert r.startswith('expand "Blockchain Smart Contract Auditor" (item 2 of your previous answer: Scope: Create')
    assert named_reference("tell me more about the smart contract auditor", IDEAS)      # most title words
    assert named_reference("Blockchain Smart Contract Auditor is cool", IDEAS) is None  # not asking for more
    assert named_reference("expand the IoT idea", IDEAS) is None                        # too few title words


def test_follow_up_suggestions_are_wordings_apra_understands():
    from apra.chat.followup import named_reference, style_followup
    from apra.chat.suggest import suggestions
    ideas = suggestions("chat", "chat", IDEAS)
    assert ideas == ["Expand IoT Device Vulnerability Scanner", "Expand Blockchain Smart Contract Auditor",
                     "Save this answer to a file"]
    assert all(named_reference(s, IDEAS) for s in ideas[:2])
    research = suggestions("orchestrator", "summarize_paper", "REALM trains its retriever ... [1]", topic="realm.pdf")
    assert research == ["Explain it step by step", "Save this answer to a file", "Draft a report on realm.pdf"]
    assert style_followup(research[0], "how does REALM train its retriever")
    from apra.chat.report_setup import DRAFT
    assert DRAFT.match(research[2])
    papers = suggestions("list_papers", "list_papers", "Known papers: 2\n\n- 1000.pdf: chroma=91\n- realm.pdf: x")
    assert papers[:2] == ["Summarize 1000.pdf", "Compare 1000.pdf and realm.pdf"]
    assert suggestions("help", "help", "APRA can ...") == []
    from apra.chat.prompt_screen import screen
    assert screen("Save this answer to a file").intent == "save_answer"


def test_session_names_short_and_renamable(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(sessions.config, "DATA_DIR", tmp_path)
    assert sessions.short_title("hey bro can you write a report on packet sniffing with anomaly detection using ML") \
        == "Write a report on packet sniffing with anomaly…"
    assert sessions.short_title("what is RAG?") == "What is RAG"
    sessions.start("S-1")
    sessions.name("please summarise my papers")
    assert sessions.recent()[0]["title"] == "Summarise my papers"
    assert sessions.rename("  Packet   sniffing report ") == "Packet sniffing report"
    assert sessions.recent()[0]["title"] == "Packet sniffing report"
    sessions.name("another message")                       # a later message does not undo the name
    assert sessions.recent()[0]["title"] == "Packet sniffing report"
    with pytest.raises(ValueError):
        sessions.rename(" ")
    with pytest.raises(ValueError):
        sessions.rename("x", "S-missing")


def test_short_message_on_a_new_subject_skips_the_rewrite(monkeypatch):
    """User, 2026-12-09: every short message waited ~20 s for the model rewrite, also 'what are the limitations
    of REALM' after a tea question. Closeness to the last exchange (embeddings, ~0.1 s) decides now."""
    near, far = (lambda t: 0.51), (lambda t: -0.10)
    assert followup.leans_on_context("how to setup mongosh", near)          # MongoDB on Windows before it
    assert not followup.leans_on_context("what are the limitations of REALM", far)
    assert followup.leans_on_context("what port does it use", far)          # 'it': always the conversation
    assert followup.leans_on_context("give an example", far)                # three words or fewer
    assert followup.leans_on_context("how to setup mongosh", lambda t: None)   # no embedder: as before
    from apra.chat.intent_match import closeness
    monkeypatch.setenv("APRA_INTENT_EXAMPLES", "1")
    fake = lambda texts: [[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]]
    assert abs(closeness("x", ["a", "b"], embed=fake) - 0.6) < 1e-9
