"""Routing accuracy on the user's real messages (config.ROUTING_EVAL: [{"text", "expect"}], private data).

    python scripts/eval_routing.py            # screen + rules + example matching, no router model (fast)
    python scripts/eval_routing.py --model    # also the router model for what is left (slow)
    python scripts/eval_routing.py tests/routing_paraphrases.json   # new wordings the examples never saw

Each message goes the way the assistant sends it: prompt screen first (save, exit), then Coordinator.classify.
Prints the accuracy, how each message was decided, and every miss.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apra import config  # noqa: E402
from apra.agents.coordinator import Coordinator  # noqa: E402
from apra.chat.prompt_screen import screen  # noqa: E402

SCREEN_ONLY = ("save_answer", "save_document", "exit", "no_pending")


class NoModel:
    model = "none"

    def chat_json(self, *a, **k):
        raise RuntimeError("no router model in this run")


def route(coord: Coordinator, text: str):
    s = screen(text)
    if s.intent in SCREEN_ONLY:
        return s.intent, "screen"
    i = coord.classify(text, screened=s)
    return i.intent, ("model-off" if i.method == "fallback" else i.method)


def main() -> int:
    files = [a for a in sys.argv[1:] if not a.startswith("--")]
    items = json.loads((Path(files[0]) if files else config.ROUTING_EVAL).read_text(encoding="utf-8"))
    coord = Coordinator(None if "--model" in sys.argv else NoModel(), log=lambda *a: None)
    hits, how, misses = 0, Counter(), []
    for it in items:
        got, method = route(coord, it["text"])
        how[method] += 1
        if got == it["expect"]:
            hits += 1
        else:
            misses.append((it["expect"], got, method, it["text"]))
    print(f"{hits}/{len(items)} correct ({100 * hits / len(items):.0f}%); decided by: {dict(how)}")
    for exp, got, method, text in misses:
        print(f"  want {exp:15} got {got:15} [{method}] {text[:90]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
