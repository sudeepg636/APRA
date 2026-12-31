"""HTTP for the scholarly providers: retries with backoff, Retry-After, a clear 'rate limited' signal.

Requests carry a generic User-Agent only; no user name or e-mail is sent to any provider.
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

USER_AGENT = "APRA-research-assistant/0.1 (local research tool)"


class RateLimited(Exception):
    """The provider answered 429 (or asked us to slow down) on every attempt."""


class _Spacing:
    """Minimum seconds between calls to one provider (arXiv asks for 3 s)."""
    def __init__(self, seconds: float):
        self.seconds, self.last, self.lock = seconds, 0.0, threading.Lock()

    def wait(self):
        with self.lock:
            gap = self.seconds - (time.monotonic() - self.last)
            if gap > 0:
                time.sleep(gap)
            self.last = time.monotonic()


def fetch(url: str, params: Optional[dict] = None, timeout: float = 25, retries: int = 2,
          headers: Optional[dict] = None, spacing: Optional[_Spacing] = None) -> bytes:
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    h = {"User-Agent": USER_AGENT, **(headers or {})}
    last: Exception = RuntimeError("no attempt made")
    for attempt in range(retries + 1):
        if spacing:
            spacing.wait()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429 or e.code >= 500:
                if attempt < retries:
                    wait = e.headers.get("Retry-After") if e.headers else None
                    time.sleep(min(float(wait) if wait and wait.isdigit() else 2.0 * (attempt + 1), 8.0))
                    continue
                if e.code == 429:
                    raise RateLimited(f"HTTP 429 from {urllib.parse.urlparse(url).netloc}") from e
            raise
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            last = e
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    raise last


def fetch_json(url: str, params: Optional[dict] = None, **kw) -> dict:
    return json.loads(fetch(url, params, **kw).decode("utf-8"))


def env(name: str) -> Optional[str]:
    v = os.getenv(name, "").strip()
    return v or None
