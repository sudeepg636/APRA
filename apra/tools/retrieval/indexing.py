"""PDF ingestion: extract -> chunk -> register sources -> embed changed chunks only."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Optional

from apra import config
from apra.services.embedding_service import generate_embedding
from apra.services.llm_service import format_ollama_error
from apra.storage.chroma_store import get_collection
from apra.storage.evidence_store import get_evidence_store
from apra.tools.documents.pdf_loader import (SKIP_SECTION_RE, extract_pdf_sectioned, extract_pdf_text,
                                            locate_page, split_block_by_page)
from apra.tools.evidence.provenance import chunk_vector_id
from apra.tools.retrieval.chunking import split_text

EMBED_BATCH = 8
EXTRACTION_VERSION = "pymupdf-sectioned-v2"     # v2: tables kept as row-split Markdown pieces (X2)


def _file_sha256(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest_path(filename: str) -> Path:
    return config.MANIFEST_DIR / f"{filename}.manifest.json"


def load_manifest(filename: str) -> Optional[dict]:
    path = manifest_path(filename)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_manifest(manifest: dict) -> None:
    path = manifest_path(manifest["filename"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    tmp.replace(path)


def _manifest(pdf_path: Path, status: str, info: dict, **extra) -> dict:
    return {
        "filename": pdf_path.name,
        "source_path": str(pdf_path),
        "file_exists": pdf_path.is_file(),
        "file_sha256": _file_sha256(pdf_path),
        "file_size": pdf_path.stat().st_size if pdf_path.is_file() else None,
        "status": status,
        "page_count": info.get("page_count") or None,
        "section_aware": bool(info.get("section_aware")),
        "low_text_pages": sorted(set(info.get("low_text_pages") or [])),
        "ocr_pages": sorted(set(info.get("ocr_pages") or [])),      # read with Tesseract (scanned)
        "references_start_page": info.get("references_start_page"),
        "extraction_version": EXTRACTION_VERSION,
        "embedding_model": config.EMBEDDING_MODEL,
        "collection": config.COLLECTION_NAME,
        "chunk_size": config.CHUNK_SIZE,
        "chunk_overlap": config.CHUNK_OVERLAP,
        "indexed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **extra,
    }


def index_pdf(pdf_path: Path) -> str:
    print(f"\nProcessing: {pdf_path.name}")
    store, collection = get_evidence_store(), get_collection()

    # 1. Section-aware extraction first, minus reference/appendix sections.
    chunks, info = extract_pdf_sectioned(pdf_path)
    info.setdefault("page_count", 0)
    info.setdefault("low_text_pages", [])
    info.setdefault("references_start_page", None)
    if chunks:
        chunks = [c for c in chunks
                  if not SKIP_SECTION_RE.search(" ".join(c.get("section_path", []) or []))]

    # 2. Page-level fallback.
    if not chunks:
        fallback_chunks, fallback_info = extract_pdf_text(pdf_path)
        if fallback_chunks:
            chunks = fallback_chunks
            for k, v in fallback_info.items():
                if v is not None and v != []:
                    info[k] = v

    # 3. Build chunk records (or reuse stored sources if the PDF is gone).
    status = "indexed"
    unverified_pages = 0
    if chunks:
        documents, clean_metadatas, chroma_metadatas, ids = [], [], [], []
        next_index: dict = {}          # page -> next chunk index (unique per page, across blocks)
        page_index = info.get("page_index") or []
        for chunk_data in chunks:
            section_path = chunk_data.get("section_path", []) or []
            box_type = chunk_data.get("box_type", "text")
            if box_type == "table":            # already cut between rows by split_tables; keep its lines
                pieces = [(chunk_data["page"], chunk_data["text"])]
            else:
                pieces = [(seg_page, sub) for seg_page, seg_text in split_block_by_page(chunk_data, page_index)
                          for sub in split_text(seg_text)]
            for seg_page, chunk in pieces:
                page_num, verified = locate_page(chunk, {"page": seg_page, "page_end": seg_page}, page_index)
                if not verified:
                    unverified_pages += 1
                chunk_index = next_index.get(page_num, 0)
                next_index[page_num] = chunk_index + 1
                clean = {
                    "filename": pdf_path.name,
                    "page": page_num,
                    "chunk": chunk_index,
                    "content_hash": hashlib.sha256(chunk.encode("utf-8")).hexdigest(),
                }
                documents.append(chunk)
                clean_metadatas.append(clean)
                chroma_metadatas.append({**clean, "section_path": " > ".join(section_path),
                                         "box_type": box_type, "page_verified": verified})
                ids.append(chunk_vector_id(pdf_path.name, page_num, chunk_index))
    else:
        old_sources = store.get_sources_by_filename(pdf_path.name)
        if not old_sources:
            _write_manifest(_manifest(pdf_path, "file_missing" if not pdf_path.is_file()
                                      else "no_extractable_text", info, chunks=0))
            return f"No extractable text found in {pdf_path.name}."
        status = "reused_stored_sources"   # PDF missing/unreadable: index rebuilt from the registry
        documents = [r["text"] for r in old_sources]
        clean_metadatas = [{"filename": pdf_path.name, "page": int(r["page"]),
                            "chunk": int(r["chunk"]), "content_hash": r["content_hash"]}
                           for r in old_sources]
        chroma_metadatas = [{**m, "section_path": "", "box_type": "text"} for m in clean_metadatas]
        ids = [chunk_vector_id(pdf_path.name, int(r["page"]), int(r["chunk"])) for r in old_sources]

    if len(set(ids)) != len(ids):
        raise RuntimeError(f"{pdf_path.name}: duplicate chunk ids generated; refusing to index "
                           f"(chunks would overwrite each other).")

    if not documents:
        _write_manifest(_manifest(pdf_path, "no_chunks", info, extracted_blocks=len(chunks), chunks=0))
        return f"No text chunks were created for {pdf_path.name}."

    # 4. Source registry sync (unchanged chunks keep their IDs and cached extractions).
    store.sync_document_sources(pdf_path.name, zip(documents, clean_metadatas))
    carried = store.last_sync_carried_extractions

    # 5. Vector index: drop stale ids, embed only new/changed chunks.
    old = collection.get(where={"filename": pdf_path.name}, include=["metadatas"],
                         limit=max(collection.count(), 1))
    old_ids = old.get("ids") or []
    old_hashes = {cid: (meta or {}).get("content_hash")
                  for cid, meta in zip(old_ids, old.get("metadatas") or [])}
    expected = set(ids)
    stale = [cid for cid in old_ids if cid not in expected]
    if stale:
        collection.delete(ids=stale)

    changed = [i for i, cid in enumerate(ids)
               if old_hashes.get(cid) != clean_metadatas[i]["content_hash"]]
    for offset in range(0, len(changed), EMBED_BATCH):
        batch = changed[offset: offset + EMBED_BATCH]
        collection.upsert(
            ids=[ids[i] for i in batch],
            documents=[documents[i] for i in batch],
            metadatas=[chroma_metadatas[i] for i in batch],
            embeddings=[generate_embedding(documents[i]) for i in batch],
        )

    warnings = []
    if info.get("ocr_pages"):
        warnings.append(f"Scanned pages read with OCR (Tesseract; check quotes from them): "
                        f"{sorted(set(info['ocr_pages']))}")
    if info.get("low_text_pages"):
        from apra.tools.documents import ocr
        warnings.append(f"Low-text pages (figures, or scans OCR could not read"
                        f"{'' if ocr.available() else ' - OCR is off: install Tesseract'}): "
                        f"{sorted(set(info['low_text_pages']))}")
    if info.get("references_start_page"):
        warnings.append(f"Reference list excluded from page {info['references_start_page']} onward.")
    if status == "reused_stored_sources":
        warnings.append("PDF missing or unreadable; index rebuilt from stored source passages.")
    if unverified_pages:
        warnings.append(f"{unverified_pages} chunk(s) could not be matched to page text; "
                        f"they carry their block's first page (page_verified=false).")

    pages_with_chunks = sorted({m["page"] for m in clean_metadatas})
    page_count = int(info.get("page_count") or 0)
    _write_manifest(_manifest(
        pdf_path, status, info,
        extracted_blocks=len(chunks),
        chunks=len(documents),
        pages_with_indexed_text=pages_with_chunks,
        # includes pages whose text was excluded on purpose (references/appendix)
        pages_without_indexed_text=[p for p in range(1, page_count + 1) if p not in set(pages_with_chunks)],
        chunks_page_unverified=unverified_pages,
        unknown_page_blocks=info.get("unknown_page_blocks", 0),
        extraction_cache_carried_over=carried,
        new_or_changed_embeddings=len(changed),
        stale_vectors_removed=len(stale),
        warnings=warnings,
    ))

    return (
        f"Ready: {pdf_path.name}\n"
        f"Pages: {info.get('page_count', '?')} | "
        f"Extracted blocks: {len(chunks)} | "
        f"Indexed pieces: {len(documents)} "
        f"(new/changed embeddings: {len(changed)}, stale removed: {len(stale)}"
        + (f", cached extractions carried over: {carried}" if carried else "") + ")"
        + "".join("\nWARNING: " + w for w in warnings)
    )


def ingest_pdfs() -> str:
    """Index every PDF in the papers folder plus any paper already in the source registry."""
    pdf_files = sorted(config.PAPERS_DIR.glob("*.pdf"))
    all_names = sorted({p.name for p in pdf_files} | set(get_evidence_store().list_stored_filenames()))
    if not all_names:
        return f"No PDFs found in {config.PAPERS_DIR} or the SQLite evidence store."

    by_name = {p.name: p for p in pdf_files}
    results = []
    for name in all_names:
        try:
            results.append(index_pdf(by_name.get(name, config.PAPERS_DIR / name)))
        except Exception as error:
            message = format_ollama_error(error)
            # Re-running is safe: only chunks whose hash is not yet in the index get embedded.
            _write_manifest(_manifest(by_name.get(name, config.PAPERS_DIR / name), "failed", {},
                                      error=message, retryable=True))
            results.append(f"Failed to process {name}: {message}")
    return "\n\n".join(results)


def remove_paper(filename: str) -> str:
    """Take a paper out of APRA: its vectors, stored passages, cached facts and manifest go; the PDF itself is
    moved to research_library/removed_papers (not deleted) so it can be put back and indexed again."""
    import shutil
    name = Path(filename).name
    pdf = config.PAPERS_DIR / name
    if not pdf.is_file() and load_manifest(name) is None:
        raise ValueError(f"{name} is not in your papers.")
    get_collection().delete(where={"filename": name})
    get_evidence_store().sync_document_sources(name, [])      # no chunks left: sources, extractions, dossier go
    manifest_path(name).unlink(missing_ok=True)
    moved = ""
    if pdf.is_file():
        bin_dir = config.LIBRARY_DIR / "removed_papers"
        bin_dir.mkdir(parents=True, exist_ok=True)
        target = bin_dir / name
        if target.exists():
            target = bin_dir / f"{pdf.stem}_{int(pdf.stat().st_mtime)}{pdf.suffix}"
        shutil.move(str(pdf), str(target))
        moved = f" The PDF was moved to {target}."
    return f"Removed {name} from your papers and the search index.{moved}"
