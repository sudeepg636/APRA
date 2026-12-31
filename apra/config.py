"""Central APRA configuration: paths, hardware profiles, models and runtime settings.

Every value can be overridden with an environment variable (see .env.example).
Nothing else in the package should hard-code a path or a model name.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re

# ============================================================
# Paths
# ============================================================
ROOT_DIR = Path(os.getenv("APRA_ROOT", Path(__file__).resolve().parent.parent))


def _load_dotenv(path: Path) -> None:
    """Minimal KEY=VALUE loader; real environment variables always win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            key, value = (p.strip() for p in line.split("=", 1))
            if key and key not in os.environ:
                os.environ[key] = value


_load_dotenv(ROOT_DIR / ".env")

DATA_DIR = Path(os.getenv("APRA_DATA_DIR", ROOT_DIR / "data"))
CHROMA_DIR = Path(os.getenv("APRA_CHROMA_DIR", DATA_DIR / "chroma_db"))
ROUTING_EVAL = DATA_DIR / "eval" / "routing_real.json"           # the user's own messages, labelled (private)
INTENT_EXAMPLES_CACHE = DATA_DIR / "intent_examples.json"        # embeddings of apra/chat/intent_match.EXAMPLES
EVIDENCE_DB_PATH = Path(os.getenv("APRA_EVIDENCE_DB", DATA_DIR / "evidence" / "apra_evidence.sqlite3"))
MEMORY_DB_PATH = Path(os.getenv("APRA_MEMORY_DB", DATA_DIR / "memory.sqlite"))
CHECKPOINT_DB_PATH = Path(os.getenv("APRA_CHECKPOINT_DB", DATA_DIR / "checkpoints.sqlite"))

LIBRARY_DIR = Path(os.getenv("APRA_LIBRARY_DIR", ROOT_DIR / "research_library"))
PAPERS_DIR = Path(os.getenv("APRA_PAPER_DIR", LIBRARY_DIR / "papers"))
AUDIT_DIR = LIBRARY_DIR / "audits"
MANIFEST_DIR = LIBRARY_DIR / "manifests"

OUTPUT_DIR = Path(os.getenv("APRA_OUTPUT_DIR", ROOT_DIR / "outputs"))
REPORTS_DIR = OUTPUT_DIR / "reports"
SLIDE_TEMPLATES_DIR = ROOT_DIR / "packages" / "report_agent" / "templates" / "slides"   # X4: ppt-master decks
DEFAULT_SLIDE_TEMPLATE = "apra_review"

WORKSPACE_DIR = ROOT_DIR / "workspace"
AGENT_FILES_DIR = WORKSPACE_DIR / "agent_files"   # read_file tool sandbox
LOG_DIR = ROOT_DIR / "logs"


def ensure_dirs() -> None:
    """Create the runtime folders. Called by entry points, not on import."""
    for d in (CHROMA_DIR, EVIDENCE_DB_PATH.parent, MEMORY_DB_PATH.parent, PAPERS_DIR,
              AUDIT_DIR, MANIFEST_DIR, REPORTS_DIR, AGENT_FILES_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ============================================================
# Hardware profiles (spec section 39)
# ============================================================
PROFILES = {
    "A": dict(label="8 GB RAM / 4 GB VRAM", context=4096, chunk_target=650,
              analysis_chars=1400, cell_facts=3),
    "B": dict(label="16 GB RAM / 6 GB VRAM", context=4096, chunk_target=900,
              analysis_chars=2200, cell_facts=4),
}
HARDWARE_PROFILE = os.getenv("APRA_PROFILE", "B").upper()
if HARDWARE_PROFILE not in PROFILES:
    HARDWARE_PROFILE = "B"
PROFILE = PROFILES[HARDWARE_PROFILE]

# ============================================================
# Models (spec section 39.4 - one registry, role -> model)
# ============================================================
MODEL_NAME = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
EMBEDDING_MODEL = os.getenv("OLLAMA_EMBEDDING_MODEL", "all-minilm")
NLI_MODEL = os.getenv("APRA_NLI_MODEL", "cross-encoder/nli-deberta-v3-base")
# X5: re-reads the top passages against the question (I3: answer passage in the top 8 for 20/28 vs 14/28)
RERANK_MODEL = os.getenv("APRA_RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
RERANK_POOL = int(os.getenv("APRA_RERANK_POOL", "50"))     # answer passages ranked up to 49th before reranking
MODEL_REGISTRY = {
    "extraction": os.getenv("APRA_MODEL_EXTRACTION", MODEL_NAME),   # per-passage fact extraction
    "analysis": os.getenv("APRA_MODEL_ANALYSIS", MODEL_NAME),       # synthesis, gap analysis
    "chat": os.getenv("APRA_MODEL_CHAT", MODEL_NAME),               # interactive agent
    "router": os.getenv("APRA_MODEL_ROUTER", MODEL_NAME),           # intent classification, routing
    "document": os.getenv("APRA_MODEL_DOCUMENT", MODEL_NAME),       # report drafting
    "vision": os.getenv("APRA_MODEL_VISION", MODEL_NAME),           # picture captions (qwen3.5 reads images)
    "embedding": EMBEDDING_MODEL,
    "nli": NLI_MODEL,
    "rerank": RERANK_MODEL,
}


def model_for(role: str) -> str:
    """Role -> model name (spec 39.4). Unknown or unconfigured roles fail loudly."""
    if role not in MODEL_REGISTRY:
        raise KeyError(f"Unknown model role {role!r}; known roles: {sorted(MODEL_REGISTRY)}")
    model = MODEL_REGISTRY[role]
    if not model:
        raise LookupError(f"No model configured for role {role!r} (set APRA_MODEL_{role.upper()})")
    return model

MODEL_CONTEXT = int(os.getenv("APRA_DEFAULT_CONTEXT_TOKENS", str(PROFILE["context"])))
STAGE2_CONTEXT = int(os.getenv("APRA_STAGE2_CONTEXT_TOKENS", "8192"))
MAP_NUM_PREDICT = 1000
FINAL_NUM_PREDICT = 900

# ============================================================
# Chunking / indexing
# ============================================================
EMBEDDER_MAX_CHARS = {"all-minilm": 650, "nomic-embed-text": 1500, "mxbai-embed-large": 1000}
MAX_EMBED_CHARS = EMBEDDER_MAX_CHARS.get(EMBEDDING_MODEL.split(":")[0].lower(), 650)
CHUNK_SIZE = min(PROFILE["chunk_target"], MAX_EMBED_CHARS)
CHUNK_OVERLAP = 90
MIN_CHUNK_CHARS = 100
LOW_TEXT_PAGE_CHARS = 80

_safe_embedder = re.sub(r"[^A-Za-z0-9._-]", "_", EMBEDDING_MODEL).strip("._-")
COLLECTION_NAME = f"research_papers_v3_{_safe_embedder}"[:63]

FAST_MAX_CHUNKS_PER_PAPER = 5

# ============================================================
# Project
# ============================================================
PROJECT_TITLE = os.getenv("APRA_PROJECT_TITLE", "Packet Sniffing with Anomaly Detection")
USER_ID = os.getenv("APRA_USER_ID", "default")   # existing memory rows use this id
THREAD_ID = os.getenv("APRA_THREAD_ID", "clean-test1")
NOT_REPORTED = "Not reported in the retrieved evidence."


# ============================================================
# Runtime settings (mutable, user-controlled; spec 13.3 / 34.4)
# ============================================================
@dataclass
class RuntimeSettings:
    """Quality mode and reasoning mode are independent, user-controlled settings.

    Modules must read `settings.quality_mode` at call time (never copy the value
    at import time) so that toggles from the CLI take effect everywhere.
    """
    quality_mode: str = os.getenv("APRA_QUALITY_MODE", "DEEP").upper()   # FAST or DEEP
    reasoning_enabled: bool = os.getenv("APRA_REASONING", "0") == "1"
    diagrams_enabled: bool = True          # set only while one report is written (its setup said "no diagrams")

    def toggle_quality(self) -> str:
        self.quality_mode = "DEEP" if self.quality_mode == "FAST" else "FAST"
        return self.quality_mode

    def toggle_reasoning(self) -> bool:
        self.reasoning_enabled = not self.reasoning_enabled
        return self.reasoning_enabled


settings = RuntimeSettings()
