"""The Stop button: the web UI sets STOP; long jobs call check() between steps, and a model call in progress is
cut off at its next token (report_agent.llm.CANCEL and the chat model's StopOnToken callback)."""
import threading

from langchain_core.callbacks import BaseCallbackHandler

STOP = threading.Event()


class Stopped(Exception):
    """The user pressed Stop: the run ends at its next step."""


def check() -> None:
    if STOP.is_set():
        raise Stopped("Stopped by the user.")


class StopOnToken(BaseCallbackHandler):
    """For LangChain chat models: Stop ends the reply at its next token (the stream closes, Ollama stops)."""
    raise_error = True

    def on_llm_new_token(self, token, **kwargs) -> None:
        check()


def install() -> None:
    """Make APRA's own model calls (report_agent.llm) stoppable mid-reply."""
    from report_agent import llm
    llm.CANCEL = STOP.is_set
