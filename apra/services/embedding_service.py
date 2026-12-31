"""Local embeddings through Ollama (bounded to the embedder's input limit)."""
from __future__ import annotations

import re
import unicodedata

import ollama

from apra import config
from apra.services.llm_service import format_ollama_error


def safe_embed_input(text: str) -> str:
    """Normalise whitespace and cut at a word boundary under MAX_EMBED_CHARS."""
    cleaned = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()
    if len(cleaned) <= config.MAX_EMBED_CHARS:
        return cleaned
    cut = cleaned.rfind(" ", 0, config.MAX_EMBED_CHARS)
    return cleaned[: cut if cut > 100 else config.MAX_EMBED_CHARS].strip()


def generate_embedding(text: str):
    if not text or not text.strip():
        raise ValueError("Cannot generate an embedding for empty text.")
    prompt = safe_embed_input(text)
    while True:
        try:
            response = ollama.embeddings(model=config.EMBEDDING_MODEL, prompt=prompt)
            embedding = response.get("embedding")
            if not embedding:
                raise ValueError("Ollama returned an empty embedding.")
            return embedding
        except Exception as error:
            # maths, symbols and non-English text use many more tokens per character than the cap assumes:
            # embed a shorter prefix of the same passage instead of failing the whole paper
            if "exceeds the context length" in str(error) and len(prompt) > 120:
                cut = prompt.rfind(" ", 0, int(len(prompt) * 0.7))
                prompt = prompt[: cut if cut > 60 else int(len(prompt) * 0.7)].strip()
                continue
            raise RuntimeError(format_ollama_error(error)) from error
