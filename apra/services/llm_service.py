"""Ollama chat-model access: one place for model creation, invocation and stats."""
from __future__ import annotations

import json
import re
from typing import Optional, Tuple

from langchain_ollama import ChatOllama

from apra.services.stop import StopOnToken
import ollama

from apra import config
from apra.config import settings

MODEL_STATS = {"calls": 0, "failed": 0, "eval_tokens": 0, "by_done_reason": {}}


def active_model_signature(role: str = "extraction") -> str:
    """Cache key part: model + reasoning + context (cached results depend on all three)."""
    return (f"{config.model_for(role)}|reasoning={int(settings.reasoning_enabled)}"
            f"|ctx={config.MODEL_CONTEXT}")


def format_ollama_error(error: Exception) -> str:
    message = str(error)
    lowered = message.lower()
    if ("10061" in lowered or "connection refused" in lowered
            or "failed to connect" in lowered or "localhost:11434" in lowered):
        return ("Cannot connect to the Ollama server. Start Ollama, then check:\n"
                "curl.exe http://localhost:11434/api/tags")
    return f"Ollama error: {message}"


def create_llm(num_predict: int, format_schema=None, role: str = "analysis",
               ctx_override: Optional[int] = None) -> ChatOllama:
    return ChatOllama(
        model=config.model_for(role),
        temperature=0,
        num_ctx=ctx_override or config.MODEL_CONTEXT,
        num_predict=num_predict,
        reasoning=settings.reasoning_enabled,
        repeat_penalty=1.0 if format_schema else 1.1,
        repeat_last_n=128,
        format=format_schema,
        keep_alive="10m",
        callbacks=[StopOnToken()],               # Stop in the web UI ends the reply at its next token
    )


def extract_final_answer(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts).strip()
    return ""


def invoke_model(prompt: str, num_predict: int, format_schema=None, role: str = "analysis",
                 ctx_override: Optional[int] = None) -> Tuple[Optional[str], str, str]:
    """Returns (answer or None, done_reason, eval_count). None = empty or truncated output."""
    try:
        response = create_llm(num_predict, format_schema, role, ctx_override).invoke(prompt)
        answer = extract_final_answer(response.content)
        metadata = response.response_metadata or {}
        done_reason = str(metadata.get("done_reason", "unknown"))
        token_count = str(metadata.get("eval_count", "unknown"))

        MODEL_STATS["calls"] += 1
        if token_count.isdigit():
            MODEL_STATS["eval_tokens"] += int(token_count)
        MODEL_STATS["by_done_reason"][done_reason] = MODEL_STATS["by_done_reason"].get(done_reason, 0) + 1

        if not answer or done_reason == "length":
            MODEL_STATS["failed"] += 1
            return None, done_reason, token_count
        return answer, done_reason, token_count
    except Exception as error:
        raise RuntimeError(format_ollama_error(error)) from error


def parse_json(answer: Optional[str]):
    if not answer:
        return None
    try:
        return json.loads(answer)
    except Exception:
        match = re.search(r"\{.*\}", answer, re.S)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                return None
    return None


def show_model_residency() -> None:
    """Print which loaded models sit in VRAM vs CPU (ollama ps)."""
    def _get(obj, key):
        return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)

    try:
        models = _get(ollama.ps(), "models") or []
        if not models:
            print("\nNo model is currently loaded. Run a task, then check again.")
            return
        print("\nLOADED MODELS (6 GB VRAM target: keep main model 100% GPU-resident)")
        for m in models:
            size = _get(m, "size") or 0
            vram = _get(m, "size_vram") or 0
            pct = (100.0 * vram / size) if size else 0.0
            where = "GPU" if pct >= 99 else ("CPU" if pct == 0 else "GPU/CPU split")
            print(f"- {_get(m, 'model')}: {size / 1e9:.2f} GB total, "
                  f"{vram / 1e9:.2f} GB in VRAM ({pct:.0f}% GPU) -> {where}")
    except Exception as error:
        print("\nCould not query Ollama:", format_ollama_error(error))
