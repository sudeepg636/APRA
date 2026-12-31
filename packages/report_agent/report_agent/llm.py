"""Local LLM backend (Ollama). No cloud, no API key, stdlib only.

Default model: qwen3.5:4b. Override with env vars:
  OLLAMA_HOST   (default http://localhost:11434)
  REPORT_MODEL  (default qwen3.5:4b)
"""
from __future__ import annotations
import json, os, re, urllib.request, urllib.error
from typing import Callable, Optional

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "qwen3.5:4b"

class LLMError(RuntimeError):
    pass


class Cancelled(LLMError):
    """CANCEL() turned true while the model was answering: the reply was cut off."""


# Set by an app with a Stop button (e.g. APRA: its STOP event's is_set). When set, replies are streamed and
# the connection is dropped at the next chunk once it returns true - Ollama then stops generating.
CANCEL: Optional[Callable[[], bool]] = None

_THINK = re.compile(r"<think>.*?</think>", re.S)

class OllamaLLM:
    def __init__(self, model: str | None = None, host: str | None = None,
                 num_ctx: int = 8192, temperature: float = 0.4, timeout: int = 600):
        self.model = model or os.getenv("REPORT_MODEL", DEFAULT_MODEL)
        self.host = (host or os.getenv("OLLAMA_HOST", DEFAULT_HOST)).rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        self.num_ctx, self.temperature, self.timeout = num_ctx, temperature, timeout

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(self.host + path, json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.URLError as e:
            raise LLMError(f"Cannot reach Ollama at {self.host}. Is `ollama serve` running? ({e})")

    def check(self) -> None:
        """Fail early with a helpful message."""
        try:
            with urllib.request.urlopen(self.host + "/api/tags", timeout=5) as r:
                names = [m["name"] for m in json.loads(r.read()).get("models", [])]
        except Exception as e:
            raise LLMError(f"Ollama not reachable at {self.host}: {e}")
        if not any(n == self.model or n.startswith(self.model + ":") or self.model.startswith(n) for n in names):
            raise LLMError(f"Model '{self.model}' not installed. Run: ollama pull {self.model}")

    def chat(self, system: str, user: str, schema: Optional[dict] = None, images: Optional[list] = None) -> str:
        """images: paths of pictures for a vision model (sent base64-encoded with the user message)."""
        msg = {"role": "user", "content": user}
        if images:
            import base64
            msg["images"] = [base64.b64encode(open(p, "rb").read()).decode() for p in images]
        payload = {
            "model": self.model, "stream": False,
            "think": False,                      # no reasoning tokens: faster, cleaner JSON
            "messages": [{"role": "system", "content": system}, msg],
            "options": {"temperature": self.temperature, "num_ctx": self.num_ctx},
        }
        if schema:
            payload["format"] = schema           # Ollama constrains output to this JSON schema
        out = self._stream(payload) if CANCEL is not None else \
            self._post("/api/chat", payload).get("message", {}).get("content", "")
        return _THINK.sub("", out).strip()

    def _stream(self, payload: dict) -> str:
        """The reply chunk by chunk, so CANCEL can cut it off."""
        if CANCEL():
            raise Cancelled("stopped before the model call")
        req = urllib.request.Request(self.host + "/api/chat", json.dumps({**payload, "stream": True}).encode(),
                                     {"Content-Type": "application/json"})
        parts = []
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                for line in r:                   # one JSON object per line
                    if CANCEL():
                        raise Cancelled("stopped while the model was answering")
                    if line.strip():
                        d = json.loads(line)
                        parts.append(d.get("message", {}).get("content", ""))
                        if d.get("done"):
                            break
        except urllib.error.URLError as e:
            raise LLMError(f"Cannot reach Ollama at {self.host}. Is `ollama serve` running? ({e})")
        return "".join(parts)

    def chat_json(self, system: str, user: str, schema: dict, validate: Callable[[dict], dict] | None = None,
                  retries: int = 2, images: Optional[list] = None) -> dict:
        err = ""
        for attempt in range(retries + 1):
            prompt = user if not err else f"{user}\n\nYour previous answer was invalid: {err}\nFix it and answer again."
            raw = self.chat(system, prompt, schema, images=images) if images else self.chat(system, prompt, schema)
            try:
                data = json.loads(raw)
                return validate(data) if validate else data
            except Exception as e:                      # bad JSON or failed validation -> retry with the error
                err = str(e)[:300]
        raise LLMError(f"Model failed to produce valid output after {retries + 1} tries: {err}")
