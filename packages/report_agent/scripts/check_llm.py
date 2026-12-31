"""Run this on your PC to confirm Ollama + qwen3.5:4b work with the agent.
   python scripts/check_llm.py
"""
import sys, time
sys.path.insert(0, ".")
from report_agent.llm import OllamaLLM, LLMError
from report_agent.drafting import draft_section

llm = OllamaLLM()
try:
    llm.check()
    print(f"OK  Ollama reachable, model {llm.model} installed")
    t = time.time()
    d = draft_section(llm, "A packet sniffer that detects network anomalies.", "INTRODUCTION", "OBJECTIVES", words=80)
    print(f"OK  structured JSON works ({time.time()-t:.0f}s)\n")
    print(d["paragraphs"][0][:400])
except LLMError as e:
    print("FAIL", e); sys.exit(1)
