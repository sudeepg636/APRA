from apra.chat.agent import is_web_search_request
from apra.chat.tools import ALL_TOOLS, calculate, read_file
from apra.tools.memory import user_memory


def test_memory_crud(tmp_apra):
    assert user_memory.save_memory("u", "project", "APRA uses qwen3.5 4b") == "Memory saved successfully."
    assert "qwen3.5" in user_memory.search_memory("u", "which qwen model")
    assert "APRA" in user_memory.list_memories("u")
    assert user_memory.list_memories("other") == "No memories saved yet."
    assert user_memory.delete_memory("u", 1) == "Memory deleted successfully."
    assert user_memory.delete_memory("u", 1) == "Memory not found."


def test_read_file_sandbox(tmp_apra):
    (tmp_apra / "agent_files" / "note.txt").write_text("hello", encoding="utf-8")
    assert read_file.invoke({"filename": "note.txt"}) == "hello"
    assert read_file.invoke({"filename": "../secret.txt"}).startswith("Error")
    assert read_file.invoke({"filename": "note.pdf"}).startswith("Error")


def test_calculate():
    assert calculate.invoke({"a": 6, "b": 3, "operation": "divide"}) == "2.0"
    assert "zero" in calculate.invoke({"a": 1, "b": 0, "operation": "divide"})


def test_tool_registry_names_are_unique():
    names = [t.name for t in ALL_TOOLS]
    assert len(names) == len(set(names)) == 23   # 12 general + 11 report tools


def test_web_search_detection():
    assert is_web_search_request("please search the web for snort rules")
    assert not is_web_search_request("summarize Packetsniffing.pdf")
