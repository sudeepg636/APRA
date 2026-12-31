"""Prototype single-agent LangGraph chat assistant (tool calling + SQLite checkpoints).

This is the pre-APRA assistant. In Stage F its user-facing role moves into the
Coordinator agent; until then it stays usable as-is.
"""
from __future__ import annotations

import sqlite3
from typing import Annotated, Optional, TypedDict
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from apra.services.stop import StopOnToken
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

from apra import config
from apra.chat.prompts import SYSTEM_PROMPT, WEB_SEARCH_PHRASES
from apra.chat.tools import ALL_TOOLS

HISTORY_WINDOW = 6
RECURSION_LIMIT = 10
MAX_MESSAGE_CHARS = 1500


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]


def context_note(answer: str) -> str:
    """A verified research answer as conversation context: text without [n] markers, plus which files."""
    import re
    body, _, sources = answer.partition("\nSources:")
    files = sorted(set(re.findall(r"\]\s+([^,\n]+?\.pdf)", sources)))
    body = re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", body).strip()
    body = re.sub(r"\n\s*Note:.*$", "", body, flags=re.S).strip()
    return body + (f"\n(APRA research answer, verified against: {', '.join(files)})" if files else "")


def is_web_search_request(user_text: str) -> bool:
    text = user_text.lower().strip()
    return any(phrase in text for phrase in WEB_SEARCH_PHRASES)


class ChatAgent:
    def __init__(self, thread_id: str = config.THREAD_ID, debug: bool = False):
        self.thread_id = thread_id
        self.debug = debug
        llm = ChatOllama(model=config.model_for("chat"), temperature=0, num_ctx=config.STAGE2_CONTEXT,
                         reasoning=config.settings.reasoning_enabled, callbacks=[StopOnToken()])   # thinking ate the 4k context: empty answers
        self.llm = llm
        self.llm_with_tools = llm.bind_tools(ALL_TOOLS)
        self.model = config.model_for("chat")

        config.CHECKPOINT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(config.CHECKPOINT_DB_PATH), check_same_thread=False)
        self.checkpointer = SqliteSaver(self.connection)

        builder = StateGraph(AgentState)
        builder.add_node("agent", self._agent_node)
        builder.add_node("tools", ToolNode(ALL_TOOLS))
        builder.add_conditional_edges("agent", tools_condition)
        builder.add_edge("tools", "agent")
        builder.add_edge(START, "agent")
        self.graph = builder.compile(checkpointer=self.checkpointer)

    def _log(self, *args):
        if self.debug:
            print(*args)

    def _agent_node(self, state: AgentState):
        messages = state["messages"]
        # Explicit web-search requests go straight to the web tool.
        if messages and isinstance(messages[-1], HumanMessage):
            user_text = str(messages[-1].content)
            if is_web_search_request(user_text):
                self._log("\nWEB SEARCH REQUEST DETECTED")
                return {"messages": [AIMessage(content="", tool_calls=[{
                    "name": "web_search_tool", "args": {"query": user_text},
                    "id": str(uuid4()), "type": "tool_call"}])]}
        # the model has STAGE2_CONTEXT (8,192) tokens for the prompt, the tool schemas, the history and the
        # answer: long tool results and old answers are cut, the newest message is kept whole
        recent = messages[-HISTORY_WINDOW:]
        trimmed = [m if i == len(recent) - 1 or len(str(m.content)) <= MAX_MESSAGE_CHARS else
                   m.model_copy(update={"content": str(m.content)[:MAX_MESSAGE_CHARS] + " ...[shortened]"})
                   for i, m in enumerate(recent)]
        model_messages = [SystemMessage(content=SYSTEM_PROMPT)] + trimmed
        return {"messages": [self.llm_with_tools.invoke(model_messages)]}

    def ask(self, user_input: str, context: str = "") -> Optional[str]:
        """Run one turn; return the final answer (or the last tool output if the model was silent).
        context: saved memory for this message (Stage H), put in front of it."""
        content = f"{context}\n\nMessage: {user_input}" if context else user_input
        result = self.graph.invoke(
            {"messages": [HumanMessage(content=content)]},
            config={"configurable": {"thread_id": self.thread_id}, "recursion_limit": RECURSION_LIMIT},
        )
        messages = result["messages"]
        if self.debug:
            print("\nDEBUG: ALL AGENT MESSAGES")
            for m in messages:
                print("TYPE:", type(m).__name__, "| CONTENT:", repr(m.content),
                      "| TOOL CALLS:", getattr(m, "tool_calls", None))

        start = next((i for i in range(len(messages) - 1, -1, -1)
                      if isinstance(messages[i], HumanMessage) and messages[i].content == content), None)
        latest = messages if start is None else messages[start + 1:]

        for m in reversed(latest):
            if isinstance(m, AIMessage) and not m.tool_calls and m.content:
                return m.content
        for m in reversed(latest):
            if m.type == "tool":
                return m.content
        return None

    def set_model(self, model: str) -> None:
        """Another Ollama model for chat (the Settings page); the graph reads these on every call."""
        self.llm = ChatOllama(model=model, temperature=0, num_ctx=config.STAGE2_CONTEXT, reasoning=False,
                              callbacks=[StopOnToken()])
        self.llm_with_tools = self.llm.bind_tools(ALL_TOOLS)
        self.model = model

    def history(self, n: int = 6) -> list:
        """Recent (role, text) pairs of this thread, oldest first (tool messages left out)."""
        snap = self.graph.get_state({"configurable": {"thread_id": self.thread_id}})
        msgs = (snap.values or {}).get("messages", []) if snap else []
        out = [("user" if isinstance(m, HumanMessage) else "assistant", str(m.content))
               for m in msgs if isinstance(m, (HumanMessage, AIMessage)) and m.content and not getattr(m, "tool_calls", None)]
        return out[-n:]

    def record(self, user_text: str, answer: str) -> None:
        """Add a turn answered elsewhere (Coordinator/Orchestrator) so later chat turns can refer to it.
        Citation markers and source lists are left out: the chat model would imitate them and invent sources."""
        self.graph.update_state({"configurable": {"thread_id": self.thread_id}},
                                {"messages": [HumanMessage(content=user_text),
                                              AIMessage(content=context_note(answer))]},
                                as_node="agent")

    def general_answer(self, question: str, papers_searched: bool = True) -> str:
        """A plain model answer without tools (papers did not cover it, or the tool agent gave nothing)."""
        system = (("The user's own research papers were already searched and did not answer this. "
                   if papers_searched else "") +
                  "Answer briefly and accurately from general knowledge in 2-5 sentences. Your knowledge is "
                  "old: for facts that change (office-holders, prices, versions) say it may be out of date. "
                  "Do not mention files, "
                  "PDFs or your access to them, and do not invent citations or source lists.")
        msg = self.llm.invoke([SystemMessage(content=system), HumanMessage(content=question)])
        return str(msg.content).strip()

    def ideas_answer(self, question: str, context: str = "") -> str:
        """Project / research ideas: a list a student can choose from, not a 2-5 sentence reply."""
        system = ("The user asks for ideas (projects, topics, titles). Give 6-8 distinct, feasible ideas as a "
                  "numbered list. For each: a bold title, then on separate lines 'Scope:' (what is built and "
                  "what it shows, 1-2 sentences), 'Tools:' (concrete languages, libraries, datasets) and "
                  "'Level:' (beginner / intermediate / advanced). Fit them to what the user says about "
                  "themselves (e.g. a final-year major project needs real implementation and evaluation). "
                  "End with one line on how to choose. Do not invent citations or source lists."
                  + (f"\n\nWhat the user has told you before:\n{context}" if context else ""))
        msg = self.llm.invoke([SystemMessage(content=system), HumanMessage(content=question)])
        return str(msg.content).strip()

    def expand_answer(self, request: str, context: str = "") -> str:
        """'expand idea 4': the item is in the request already; one direct call (the tool agent's prompt plus a
        long list overflowed the 4k context)."""
        system = ("The user asks about one item of your previous answer; its text is given in brackets. Do what "
                  "they ask (expand, explain, plan, compare) for that item only, in detail: use short headed "
                  "sections or numbered steps where they help (e.g. for a project: objective, architecture, "
                  "modules, tools, implementation steps, evaluation, deliverables). Do not invent citations."
                  + (f"\n\nWhat the user has told you before:\n{context}" if context else ""))
        msg = self.llm.invoke([SystemMessage(content=system), HumanMessage(content=request)])
        return str(msg.content).strip()

    def clear(self) -> None:
        self.checkpointer.delete_thread(self.thread_id)

    def close(self) -> None:
        self.connection.close()
