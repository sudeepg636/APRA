"""Stage 6 - deterministic review. No second LLM call: a 4B model is a poor judge of its own writing, but
Python is excellent at catching the specific things that go wrong with small models."""
from __future__ import annotations
import re
from dataclasses import dataclass
from .agent import Job, Task, norm
from .drafting import _NON_LATIN

@dataclass
class Issue:
    level: str          # error | warn | info
    where: str          # task id / "report"
    msg: str
    task_id: str = ""   # set when `refine` can fix it by regenerating that slot
    fix: str = ""       # "longer" | "rewrite"

LEAKS = [(r"^\s*(sure|certainly|of course|here is|here's|here are|as an ai|i cannot|i can't)\b", "chatty preamble"),
         (r"```|\*\*|^#{1,4}\s|<think>|</think>", "markdown or reasoning tags leaked"),
         (r"lorem ipsum|\[insert|\btodo\b|\bTBD\b|\.\.\.\.", "placeholder text"),
         (r"\bin conclusion,? this (section|paragraph)\b|\bthis section (will )?(discuss|describe)s?\b", "meta-commentary about the section")]
FIGURE = re.compile(r"\b\d+(?:\.\d+)?\s?%|\b(?:accuracy|precision|recall|f1|latency|throughput)\D{0,20}\d+(?:\.\d+)?|\b\d{3,}\s(?:packets|samples|users|devices|records|requests)\b", re.I)
CITE = re.compile(r"\[\d+\]|\([A-Z][a-z]+(?: et al\.?)?,? \d{4}\)")

def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.split()) >= 8]

def review(job: Job) -> list[Issue]:
    issues: list[Issue] = []
    spec_text = job.data["brief"] + " " + job.facts_text()
    seen: dict[str, str] = {}
    total_words = 0
    for t in job.tasks():
        d = job.load_draft(t)
        err = job.last_error(t)
        if not d:
            issues.append(Issue("error", t.id, f"not generated" + (f" ({err})" if err else ""), t.id, "rewrite"))
            continue
        r = d["result"]
        if t.kind in ("abstract", "section"):
            body = " ".join(r.get("paragraphs", []))
            words = len(body.split()); total_words += words
            if words < t.words * 0.55:
                issues.append(Issue("warn", t.id, f"short: {words} words (target ~{t.words})", t.id, "longer"))
            if t.kind == "abstract" and words < 100:
                issues.append(Issue("warn", t.id, f"abstract is only {words} words (VTU abstracts are usually 150-250)", t.id, "longer"))
            if _NON_LATIN.search(body):
                issues.append(Issue("error", t.id, "contains non-English characters", t.id, "rewrite"))
            for pat, why in LEAKS:
                if re.search(pat, body, re.I | re.M):
                    issues.append(Issue("error", t.id, why, t.id, "rewrite")); break
            figs = {m.group(0).strip() for m in FIGURE.finditer(body)}
            unver = [f for f in figs if norm(f) not in norm(spec_text)]
            if unver:
                issues.append(Issue("warn", t.id, "numbers not in your brief/facts, verify or delete: " + "; ".join(sorted(unver)[:4]),
                                    t.id, "rewrite"))
            if CITE.search(body) and not job.data.get("references"):
                issues.append(Issue("warn", t.id, "text cites a source but you have no references list", t.id, "rewrite"))
            sents = _sentences(body)
            if len({norm(s) for s in sents}) < len(sents):
                issues.append(Issue("warn", t.id, "repeats the same sentence inside the section", t.id, "rewrite"))
            for s in sents:
                k = norm(s)
                if k in seen and seen[k] != t.id:
                    issues.append(Issue("warn", t.id, f"sentence also appears in '{seen[k]}': \"{s[:60]}...\"", t.id, "rewrite")); break
                seen.setdefault(k, t.id)
        elif t.kind == "table" and t.key == "custom":
            issues.append(Issue("warn", t.id, f"table '{t.caption}' was written by the model: check every cell "
                                              f"(replace with your real data via `tables add --csv` if needed)"))
        elif t.kind == "table":
            issues.append(Issue("warn", t.id, "Status column is blank on purpose: fill in your REAL test results before submitting"))
        elif t.kind == "flowchart":
            if len(r.get("steps", [])) < 5:
                issues.append(Issue("info", t.id, "flowchart is very short"))
    m = job.meta
    if not m.students: issues.append(Issue("warn", "meta", "no students: the cover, certificate and declaration will be empty"))
    if not m.guide: issues.append(Issue("warn", "meta", "no guide: certificate signature block will be incomplete"))
    if not m.hod: issues.append(Issue("warn", "meta", "no HoD: certificate signature block will be incomplete"))
    if not job.data.get("references"):
        issues.append(Issue("warn", "report", "no references yet: add real ones with `refs` (the model must not invent them)"))
    issues.append(Issue("info", "report", f"about {total_words} words of body text (~{max(1, round(total_words / 300))} pages at 12 pt, 1.5 spacing); "
                                          f"VTU mini projects are usually 30-50 pages including figures"))
    order = {"error": 0, "warn": 1, "info": 2}
    return sorted(issues, key=lambda i: order[i.level])

def render_review(issues: list[Issue]) -> str:
    out = ["# Review", ""]
    icon = {"error": "ERROR", "warn": "WARN ", "info": "info "}
    for i in issues:
        out.append(f"- [{icon[i.level]}] {i.where}: {i.msg}")
    n_e = sum(i.level == "error" for i in issues); n_w = sum(i.level == "warn" for i in issues)
    out += ["", f"{n_e} error(s), {n_w} warning(s)."]
    return "\n".join(out) + "\n"

def refine(job: Job, llm, issues: list[Issue], on_event=None, max_slots: int = 12) -> int:
    """One automatic repair pass: regenerate slots flagged as too short / leaked / non-English / repeated.
    Only touches the flagged slots; capped so a bad model can't loop forever. Returns slots regenerated."""
    fixed, seen = 0, set()
    for i in issues:
        if not i.task_id or i.task_id in seen or i.level == "info" or fixed >= max_slots:
            continue
        if "numbers not in your brief" in i.msg:
            note = "Do not use any numbers, percentages or statistics. Describe qualitatively."
        elif i.fix == "longer":
            note = "The previous draft was too short. Write fuller, more detailed paragraphs."
        elif "not generated" in i.msg:
            note = None
        else:
            note = "Write clean plain academic English only. No markdown, no greetings, no repeated sentences."
        seen.add(i.task_id)
        t = next((x for x in job.tasks() if x.id == i.task_id), None)
        if t is None or t.kind == "table" and note: continue
        words = int(t.words * 1.35) if i.fix == "longer" else None
        before = job.is_done(t)
        job.redo(t, llm, note=note if note is not None else t.note, words=words, on_event=on_event)
        fixed += 1
    return fixed
