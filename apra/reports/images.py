"""The user's pictures for a report: caption each one with the vision model and decide where it goes.

    pics = describe_images(Path("images"), topic, llm, cache_dir)
    -> [{"path", "caption", "kind": screenshot|photo|chart|diagram|other, "shows", "on_topic", "section"}]

* screenshots / charts / diagrams become numbered figures in the "Screenshots" section
  (Phase-I: end of System Design; full report: Results), with a caption describing what they show
  (never "Screenshot 1").
* photos (project reviews, team, expo) go to an unnumbered gallery after the last chapter.
* on_topic=False means the model saw content that does not match the report topic; the image is
  still used (the user asked for it) but the run reports it, so the user can check.
Answers are cached by the image's content hash, so a re-run does not call the model again.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import List, Optional

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
SYSTEM = ("You caption figures for a university engineering project report. Look carefully at the image and "
          "answer only with the JSON.")
SCHEMA = {"type": "object", "required": ["shows", "kind", "caption", "on_topic"], "properties": {
    "shows": {"type": "string"},
    "kind": {"type": "string", "enum": ["screenshot", "photo", "chart", "diagram", "other"]},
    "caption": {"type": "string"},
    "on_topic": {"type": "boolean"}}}


def _validate(d: dict) -> dict:
    cap = re.sub(r"\s+", " ", str(d.get("caption", ""))).strip().strip(".")
    cap = re.sub(r"^(this|the) (figure|image|screenshot|photo) (shows|displays|depicts)\s+", "", cap, flags=re.I)
    if not 3 <= len(cap.split()) <= 16:
        raise ValueError("caption must be 3-16 words")
    if re.match(r"^(screenshot|image|figure|photo)\s*\d*$", cap, re.I):
        raise ValueError("the caption must say what the image shows, not 'Screenshot N'")
    return {"shows": str(d.get("shows", "")).strip()[:300], "kind": d.get("kind", "other"),
            "caption": cap[:1].upper() + cap[1:], "on_topic": bool(d.get("on_topic", True))}


def list_images(folder: Path) -> List[Path]:
    return sorted((p for p in Path(folder).iterdir() if p.suffix.lower() in IMAGE_EXT),
                  key=lambda p: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p.stem.lower())])


def describe_image(path: Path, topic: str, llm, cache_dir: Optional[Path] = None) -> dict:
    key = hashlib.sha256(Path(path).read_bytes()).hexdigest()[:20] + "_" + hashlib.sha1(topic.encode()).hexdigest()[:6]
    cache = cache_dir / f"img_{key}.json" if cache_dir else None
    if cache and cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    user = (f"Report topic: {topic}\n\nDescribe this image for the report:\n"
            "- shows: one sentence on what is visible (program, commands, numbers, people, slide text)\n"
            "- kind: screenshot (software screen/terminal), photo (people, room, hardware), chart, diagram or other\n"
            "- caption: a formal figure caption of 5-12 words saying what it shows, e.g. 'Terminal output of "
            "the hping3 SYN flood test in Kali Linux'; never 'Screenshot 1'\n"
            f"- on_topic: true only if the image is clearly about '{topic}'")
    d = llm.chat_json(SYSTEM, user, SCHEMA, _validate, retries=2, images=[str(path)])
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(d, indent=1), encoding="utf-8")
    return d


def describe_images(folder: Path, topic: str, llm, cache_dir: Optional[Path] = None, log=print) -> List[dict]:
    out = []
    for p in list_images(folder):
        try:
            d = describe_image(p, topic, llm, cache_dir)
        except Exception as e:                 # noqa: BLE001 - a picture the model cannot read: plain caption
            log(f"  image {p.name}: could not caption ({str(e)[:80]})")
            d = {"shows": "", "kind": "screenshot", "caption": _from_name(p), "on_topic": True}
        d = {**d, "path": str(p), "file": p.name}
        d["section"] = "Project Reviews" if d["kind"] == "photo" else "Screenshots"
        log(f"  image {p.name}: {d['kind']}, '{d['caption']}'{'' if d['on_topic'] else ' (NOT on the topic)'}")
        out.append(d)
    # two pictures with the same caption (e.g. two steps of one test): number them so each figure is distinct
    seen: dict = {}
    for d in out:
        key = d["caption"].lower()
        seen[key] = seen.get(key, 0) + 1
    count: dict = {}
    for d in out:
        key = d["caption"].lower()
        if seen[key] > 1:
            count[key] = count.get(key, 0) + 1
            d["caption"] = f"{d['caption']} (view {count[key]} of {seen[key]})"
    return out


def _from_name(p: Path) -> str:
    words = re.sub(r"[_\-]+|\d+", " ", p.stem).strip()
    return (words[:1].upper() + words[1:]) if words else "Project image"
