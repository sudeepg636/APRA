"""Compare local models on YOUR machine with the real tasks the agent does.

    python scripts/compare_models.py qwen3.5:4b qwen3.5:9b
    python scripts/compare_models.py            # tests every model that `ollama list` shows (skips embedding models)

For each model it runs: one report section, one flowchart, one test-case table, one abstract.
It reports speed, how many tries the model needed (retries = it kept producing invalid output), and a quality check.
Judge the sample text yourself too: speed and validity are measured, writing quality is a human call.
"""
import json, sys, time, urllib.request
sys.path.insert(0, ".")
from report_agent.llm import OllamaLLM, LLMError
from report_agent import drafting as D

BRIEF = ("A packet sniffing tool that captures live network traffic on an IoT network, extracts features such as "
         "protocol, ports and packet size, and flags abnormal behaviour using simple statistical rules.")
FACTS = "Technologies: Python, Scapy, Flask | Key features: live capture, anomaly alerts, dashboard"

class Counting(OllamaLLM):
    tries = 0
    def chat(self, *a, **k):
        self.tries += 1
        return super().chat(*a, **k)

def installed() -> list[str]:
    with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=5) as r:
        return [m["name"] for m in json.loads(r.read()).get("models", []) if "embed" not in m["name"]]

def trial(llm, name, fn):
    llm.tries = 0; t = time.time()
    try:
        out = fn()
        return {"ok": True, "s": time.time() - t, "tries": llm.tries, "out": out}
    except Exception as e:
        return {"ok": False, "s": time.time() - t, "tries": llm.tries, "out": str(e)[:120]}

def main(models):
    models = models or installed()
    print(f"Testing {len(models)} model(s): {', '.join(models)}\n")
    rows = []
    for m in models:
        llm = Counting(model=m, num_ctx=8192)
        try: llm.check()
        except LLMError as e: print(f"{m}: SKIPPED ({e})"); continue
        print(f"== {m}", flush=True)
        res = {
            "section":  trial(llm, m, lambda: D.draft_section(llm, BRIEF, "INTRODUCTION", "OBJECTIVES", 120, FACTS)["paragraphs"][0]),
            "flowchart": trial(llm, m, lambda: " > ".join(D.draft_flowchart(llm, BRIEF, "FLOWCHART", facts=FACTS).steps)),
            "table":    trial(llm, m, lambda: str(D.draft_table(llm, BRIEF, "TEST CASES", ["Test Scenario", "Expected Result"], 5, FACTS)[:2])),
            "abstract": trial(llm, m, lambda: D.draft_abstract(llm, BRIEF, FACTS)),
        }
        for k, r in res.items():
            print(f"   {k:9} {'ok  ' if r['ok'] else 'FAIL'} {r['s']:5.0f}s  tries={r['tries']}  {r['out'][:90].replace(chr(10), ' ')}")
        ok = sum(r["ok"] for r in res.values()); secs = sum(r["s"] for r in res.values()); tries = sum(r["tries"] for r in res.values())
        full = secs / 4 * 25 / 60                                   # a full report is ~25 slots
        rows.append((m, ok, tries, full))
        print()
    print(f"{'model':24} {'passed':8} {'tries':6} {'est. full report'}")
    for m, ok, tries, full in rows:
        print(f"{m:24} {ok}/4      {tries:<6} ~{full:.0f} min")
    print("\nPick the smallest model that passes 4/4 with tries close to 4 and text you are happy with.")
    print("Use it:  set REPORT_MODEL=<name>  (PowerShell: $env:REPORT_MODEL='<name>')  or  --model <name>")

if __name__ == "__main__":
    main(sys.argv[1:])
