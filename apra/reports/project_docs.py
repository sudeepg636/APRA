"""The author's own project knowledge: the brief plus project documents (design notes, a spec,
an earlier report). Chapters about the author's system are written from this, never from papers.

    docs = ProjectDocs.load(brief, [Path("docs/APRA_Project_Specification_v3.md")])
    docs.context("System Architecture agents orchestrator", max_chars=5000)   # brief head + best chunks
    docs.all_text                                                            # for the number/attribution checks

Projects the user reports on more than once are kept in report_profile.json ("projects"), so
"a VTU report on APRA" finds its brief and documents without asking again.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Sequence

CHUNK_CHARS = 1100
_WORD = re.compile(r"[a-z][a-z0-9+#.-]{2,}")
_STOP = set("the and for with from that this are was were been into such also than then these those has have had "
            "not but all any each both per via its their which can may will shall should must use used using "
            "our your they them what when where who how one two three more most other some only over under".split())


def read_text(path: Path) -> str:
    suf = path.suffix.lower()
    if suf in (".md", ".txt", ".rst"):
        return path.read_text(encoding="utf-8", errors="replace")
    if suf == ".docx":
        import docx
        d = docx.Document(str(path))
        out = []
        for p in d.paragraphs:
            if p.text.strip():
                st = (p.style.name or "").lower() if p.style is not None else ""
                out.append(("# " if st.startswith("heading") else "") + p.text.strip())
        for t in d.tables:
            out += [" | ".join(c.text.strip() for c in r.cells) for r in t.rows]
        return "\n\n".join(out)
    if suf == ".pdf":
        import pymupdf
        from apra import config
        from apra.tools.documents.ocr import ocr_page
        with pymupdf.open(str(path)) as doc:            # scanned pages: Tesseract OCR
            return "\n\n".join(t if len(t.strip()) >= config.LOW_TEXT_PAGE_CHARS else (ocr_page(page) or t)
                               for page, t in ((pg, pg.get_text()) for pg in doc))
    if suf == ".json":                     # report_agent job.json: its "brief"
        import json
        d = json.loads(path.read_text(encoding="utf-8"))
        return str(d.get("brief") or "")
    raise ValueError(f"unsupported project document type: {path.name}")


def _terms(text: str) -> List[str]:
    return [w.rstrip(".") for w in _WORD.findall(text.lower()) if w not in _STOP]


@dataclass
class Chunk:
    heading: str
    text: str
    source: str
    terms: Dict[str, int] = field(default_factory=dict)


def chunk_text(text: str, source: str) -> List[Chunk]:
    """Split on markdown headings, then on paragraphs, into ~CHUNK_CHARS pieces with their heading."""
    text = re.sub(r"[*_`]{1,3}", "", text)
    out: List[Chunk] = []
    heading, buf = "", []

    def flush():
        body = "\n".join(buf).strip()
        if len(body) > 40:
            out.append(Chunk(heading, body, source))
        buf.clear()

    for para in re.split(r"\n\s*\n", text):
        p = para.strip()
        if not p:
            continue
        m = re.match(r"^#{1,6}\s+(.+)$", p.split("\n")[0])
        if m:
            flush()
            heading = m.group(1).strip()[:120]
            p = "\n".join(p.split("\n")[1:]).strip()
            if not p:
                continue
        if sum(len(x) for x in buf) + len(p) > CHUNK_CHARS and buf:
            flush()
        buf.append(p[:CHUNK_CHARS * 2])
    flush()
    for c in out:
        for t in _terms(f"{c.heading} {c.heading} {c.text}"):
            c.terms[t] = c.terms.get(t, 0) + 1
    return out


class ProjectDocs:
    def __init__(self, brief: str = "", chunks: Optional[List[Chunk]] = None, sources: Sequence[str] = ()):
        self.brief = brief.strip()
        self.chunks = chunks or []
        self.sources = list(sources)
        n = max(len(self.chunks), 1)
        df: Dict[str, int] = {}
        for c in self.chunks:
            for t in c.terms:
                df[t] = df.get(t, 0) + 1
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    @classmethod
    def load(cls, brief: str = "", files: Sequence[Path] = ()) -> "ProjectDocs":
        chunks, sources = [], []
        for f in files:
            f = Path(f)
            if not f.exists():
                continue
            text = read_text(f)
            if f.suffix.lower() == ".json":         # a brief stored in a job file
                brief = brief or text
                continue
            chunks += chunk_text(text, f.name)
            sources.append(f.name)
        return cls(brief, chunks, sources)

    @property
    def all_text(self) -> str:
        return "\n".join([self.brief] + [c.text for c in self.chunks])

    @property
    def words(self) -> int:
        return len(self.all_text.split())

    def search(self, query: str, k: int = 6) -> List[Chunk]:
        q = set(_terms(query))
        scored = []
        for i, c in enumerate(self.chunks):
            s = sum(self.idf.get(t, 0) * (1 + math.log(c.terms[t])) for t in q if t in c.terms)
            if s > 0:
                scored.append((s, -i, c))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [c for _, _, c in scored[:k]]

    def context(self, query: str, max_chars: int = 5000) -> str:
        """The brief (always) plus the project-document passages most relevant to this section."""
        parts = [self.brief[:1800]] if self.brief else []
        size = len(parts[0]) if parts else 0
        for c in self.search(query, k=10):
            piece = (f"[{c.heading}] " if c.heading else "") + c.text
            if size + len(piece) > max_chars:
                piece = piece[:max(0, max_chars - size)]
                if len(piece) < 300:
                    break
            parts.append(piece)
            size += len(piece)
        return "\n\n".join(parts)


# ------------------------------------------------------------------ the project registry (report_profile.json)
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def find_project(profile: dict, title: str) -> Optional[dict]:
    """The saved project whose title (or alias) matches this request best, if any."""
    best, best_score = None, 0.0
    t = _norm(title)
    for p in profile.get("projects", []):
        for name in [p.get("title", "")] + list(p.get("aliases", [])):
            n = _norm(name)
            if not n:
                continue
            score = 1.0 if (n in t or t in n) else SequenceMatcher(None, n, t).ratio()
            if score > best_score:
                best, best_score = p, score
    return best if best_score >= 0.6 else None


def project_docs_for(project: dict, root: Path) -> ProjectDocs:
    files = [(root / f) if not Path(f).is_absolute() else Path(f) for f in project.get("documents", [])]
    return ProjectDocs.load(project.get("brief", ""), files)
