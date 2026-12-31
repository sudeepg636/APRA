"""ChromaDB vector store adapter (opened lazily, one collection per embedder)."""
from __future__ import annotations

from functools import lru_cache
from typing import List

import chromadb

from apra import config


@lru_cache(maxsize=1)
def get_collection():
    client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
    return client.get_or_create_collection(name=config.COLLECTION_NAME,
                                           metadata={"hnsw:space": "cosine"})


def indexed_filenames() -> List[str]:
    metas = get_collection().get(include=["metadatas"]).get("metadatas") or []
    return sorted({m.get("filename") for m in metas if m and m.get("filename")})
