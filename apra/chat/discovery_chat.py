"""Chat side of discovery: 'find papers on X since 2021' -> shortlist -> 'download 1,3' -> files indexed.

Nothing is downloaded without the user's reply naming what to take (spec 33.3: approve before download).
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import List, Optional, Tuple

from apra.tools.discovery.screening import Criteria

DISCOVER_RE = (r"\b(find|search(?: for)?|discover|look (?:for|up)|get|fetch|download|suggest|recommend|show me)\b"
               r"(?: me)?(?: (?:some|a few|more|new|recent|the latest|latest|good|relevant|top|the best|best|\d+))*"
               r"(?: (?:research|academic|scholarly|scientific|online|open[- ]access|free))*"
               r"(?: [a-z\-]+){0,2}?"                         # any words: "search for intended research papers"
               r" (papers?|articles?|publications?|literature|studies|preprints?)\b")
# "conduct a detailed research on X", "do research about X"
RESEARCH_RE = (r"\b(conduct|do|perform|carry out|start)\b(?: (?:a|an|some|the|my|deep|detailed|thorough|"
               r"complete|full|proper|literature))* (research|literature search|literature study)\b"
               r"(?: work)? (?:on|about|into|regarding|for)\b")
_NOT_DISCOVERY = (r"\b(in|from) (my|the) (library|papers|indexed|pdfs)\b|\b(i have|you have|indexed|i ingested|"
                  r"i added)\b|\bfrom [a-z]:[\\/]|\b(papers?|pdfs?) (in|inside) [a-z]:[\\/]")  # local papers: ingest


def is_discovery(text: str) -> bool:
    low = text.lower()
    return bool(re.search(DISCOVER_RE, low) or re.search(RESEARCH_RE, low)) and not re.search(_NOT_DISCOVERY, low)


_QUOTED = r"[\"“”]([^\"“”]{6,200})[\"“”]"
# where the topic ends when the message goes on to ask for more ("..., download them ... and ask me")
_TOPIC_END = (r"(?i)\s*(?:[,;]|\.\s|\b(?:and|then)\s+(?:then\s+)?(?:please\s+)?(?:download|search|find|get|save|"
              r"put|store|keep|ask|write|generate|make|create|prepare|tell|show|give|after)\b|\bbefore\b|"
              r"\b(?:download|save|store|put|keep) (?:them|it|those|these|the papers)\b|\bin (?:a|my|the) "
              r"(?:new |separate |different |own )?folder\b).*$")


def parse_followup(text: str) -> dict:
    """What the user wants after the search, said in the same message:
    folder - 'new' (a folder for this topic) or a path they named; report - a report is wanted next;
    confirm - ask them (front-matter names) before writing it."""
    low = text.lower()
    paths = [x.rstrip(".,;:)'\"") for x in re.findall(r"[A-Za-z]:[\\/][^\s\"'<>|]+", text)]
    folder = paths[0] if paths else ("new" if re.search(r"\b(new|separate|seperate|different|own) folder\b|"
                                                         r"\bfolder (for|of) (it|this|them|the topic)\b", low) else "")
    report = bool(re.search(r"\breport\b", low))
    confirm = report and bool(re.search(r"\b(ask|check with|confirm with|tell|show) me\b|\bbefore (generating|"
                                        r"writing|making|creating|starting|preparing)\b|\b(names?|students?|"
                                        r"guide|coordinator|hod)\b", low))
    return {"folder": folder, "report": report, "confirm": confirm}


def parse_request(text: str, now_year: Optional[int] = None) -> Tuple[str, Criteria]:
    now_year = now_year or datetime.now().year
    t = re.sub(r"\s+", " ", text).strip()
    c = {}
    m = re.search(r"(?i)\b(?:since|from|after) (\d{4})\b", t)
    if m:
        c["from_year"] = int(m.group(1)) + (1 if re.search(r"(?i)\bafter \d{4}", m.group(0)) else 0)
    m = re.search(r"(?i)\b(?:last|past) (\d{1,2}|two|three|five|ten) years\b", t)
    if m:
        n = {"two": 2, "three": 3, "five": 5, "ten": 10}.get(m.group(1).lower()) or int(m.group(1))
        c["from_year"] = now_year - n + 1
    m = re.search(r"(?i)\b(?:before|until|up to) (\d{4})\b", t)
    if m:
        c["to_year"] = int(m.group(1)) - (1 if m.group(0).lower().startswith("before") else 0)
    if re.search(r"(?i)\b(open[- ]access|free(ly available)?|downloadable)( papers?| ones)?( only)?\b|\bonly "
                 r"(open[- ]access|free)\b", t):
        c["open_access_only"] = True
    m = re.search(r"(?i)\b(?:top|best|first|find|get|show me|download)? ?(\d{1,2}) (?:\w+ ){0,3}?(?:papers?|"
                  r"articles?|publications?|studies)\b", t)
    if m and 1 <= int(m.group(1)) <= 30:
        c["shortlist_size"] = int(m.group(1))
    ex = re.findall(r"(?i)\b(?:excluding|exclude|except|not about|without|but not) ([a-z0-9][a-z0-9 \-]{1,40}?)"
                    r"(?=,| and | since| from| after| before| in the| last| only|[.?!]|$)", t)
    if ex:
        c["exclude_terms"] = [e.strip() for e in ex]
    q = re.search(_QUOTED, t)
    if q:                                          # a quoted topic is exactly what the user means
        return re.sub(r"\s+", " ", q.group(1)).strip(" .,"), Criteria(**c)
    low = t.lower()
    found = [(m.start(), pat) for pat in (RESEARCH_RE, DISCOVER_RE) for m in [re.search(pat, low)] if m]
    lead = min(found)[1] if found else DISCOVER_RE        # the topic follows whichever phrase comes first
    topic = re.sub(r"(?i)^.*?" + lead + r"\s*(?:on|about|for|related to|regarding|in|covering|that "
                   r"(?:discuss|cover|study))?\s*(?:the )?(?:topic )?", "", t, count=1)
    topic = re.sub(_TOPIC_END, "", topic)
    topic = re.sub(r"(?i)\b(?:since|from|after|before|until|up to) \d{4}\b|\b(?:(?:from|in|over|during) )?(?:the )?(?:last|past) "
                   r"(?:\d{1,2}|two|three|five|ten) years\b|\b(?:that are )?(?:open[- ]access|freely available|"
                   r"free|downloadable)(?: papers?| ones)?(?: only)?\b|\bonly\b|\b(?:excluding|exclude|except|"
                   r"not about|without|but not) [^,.?!]*", " ", topic)
    topic = re.sub(r"(?i)\b(please|bro|for me|online|on the (?:web|internet))\b", " ", topic)
    topic = re.sub(r"\s+", " ", topic).strip(" ,.?!-")
    return topic, Criteria(**c)


def render_shortlist(run) -> str:
    works = run.shortlisted()
    ok = [r for r in run.provider_results if r["status"] in ("ok", "empty")]
    provs = sorted({r["provider"] for r in run.provider_results})
    failed = sorted({r["provider"] for r in run.provider_results if r["status"] in ("error", "rate_limited")} -
                    {r["provider"] for r in ok})
    head = (f"Searched {', '.join(p for p in provs if p not in failed)} with {len(run.strategy.queries)} "
            f"queries ({'; '.join(run.strategy.queries)}).")
    if failed:
        head += f" Not available right now: {', '.join(failed)}."
    if run.criteria.model_dump(exclude_defaults=True, exclude={"shortlist_size"}):
        head += " Filters: " + ", ".join(run.works[0].decision.criteria if run.works and run.works[0].decision
                                         else []) + "."
    if not works:
        dropped = len(run.works)
        return head + (f"\nNone of the {dropped} papers found passed screening (they were off-topic or outside "
                       f"your filters). Try a broader topic or fewer filters." if dropped else
                       "\nNo papers were found. Check the internet connection or try other words.")
    lines = [head, f"{len(run.works)} distinct papers found; the {len(works)} most relevant:", ""]
    for n, w in enumerate(works, 1):
        who = (w.authors[0].split()[-1] + (" et al." if len(w.authors) > 1 else "")) if w.authors else "unknown"
        where = w.venue or ("arXiv" if w.arxiv_id else "")
        state = (f"already in your library ({w.in_library})" if w.in_library else
                 "free PDF" if w.pdf_locations else "no free PDF - record only")
        lines.append(f"{n}. {w.title}")
        lines.append(f"   {who}, {w.publication_year or 'n.d.'}{', ' + where[:60] if where else ''} | "
                     f"score {w.score:.2f} | {state}")
        lines.append(f"   why: {'; '.join(r for r in w.decision.reasons if 'PDF' not in r)}")
    free = [n for n, w in enumerate(works, 1) if w.pdf_locations and not w.in_library]
    lines += ["", "Nothing is downloaded until you choose. Reply for example:",
              f"  download {', '.join(map(str, free[:3])) or '1, 2'}     - those papers",
              "  download all          - every paper with a free PDF",
              "  cancel                - nothing",
              "Papers without a free PDF are saved as records (title, abstract, link) only."]
    return "\n".join(lines)


def parse_approval(text: str, n: int) -> Optional[List[int]]:
    """[] = cancel; None = this message is not an answer to the shortlist."""
    t = text.strip().lower().strip(" .!")
    if re.fullmatch(r"(cancel|none|no|nothing|stop|skip|no thanks|leave it|don'?t download)( thanks)?", t):
        return []
    if re.fullmatch(r"(yes|ok|okay|sure|go ahead)?[, ]*(download|get|take|fetch)?( them)? ?(all|everything|"
                    r"all of them|all free( ones)?|all open[- ]access( ones)?)( please)?|yes( please)?|"
                    r"download them|get them", t):
        return list(range(1, n + 1))
    m = re.fullmatch(r"(?:(?:please )?(?:download|get|take|fetch|add|choose|pick)(?: papers?| numbers?)?:? ?)?"
                     r"((?:\d{1,2}(?: ?- ?\d{1,2})?)(?:(?: ?, ?| and | & | )\d{1,2}(?: ?- ?\d{1,2})?)*)"
                     r"(?: please)?", t)
    if not m:
        return None
    picks: List[int] = []
    for a, b in re.findall(r"(\d{1,2})(?: ?- ?(\d{1,2}))?", m.group(1)):
        lo, hi = int(a), int(b or a)
        picks += [i for i in range(lo, hi + 1) if 1 <= i <= n and i not in picks]
    return picks


def render_acquisition(results, indexed_summary: str = "") -> str:
    got = [r for r in results if r.status == "downloaded"]
    held = [r for r in results if r.status == "already_in_library"]
    rec = [r for r in results if r.status == "metadata_only"]
    bad = [r for r in results if r.status == "failed"]
    lines = []
    if got:
        lines.append(f"Downloaded {len(got)} paper(s) into the research library:")
        lines += [f"  {r.filename}  ({r.bytes // 1024} KB, from {r.source_url})" for r in got]
    if held:
        lines.append(f"Already in your library, not downloaded again: {', '.join(r.filename for r in held)}")
    def link(r) -> str:                          # where the user can get it by hand
        return f"\n    open in your browser: https://doi.org/{r.key[4:]}" if r.key.startswith("doi:") else ""
    if rec:
        lines.append(f"No free copy found anywhere (OpenAlex, arXiv), saved as records only ({len(rec)}):")
        lines += [f"  {r.title[:70]}{link(r)}" for r in rec]
    if bad:
        lines.append("Could not get the PDF, also after searching for another free copy (saved as records):")
        lines += [f"  {r.title[:70]}: {r.attempts[-1][1] if r.attempts else 'no permitted location'}{link(r)}"
                  for r in bad]
    if rec or bad:
        lines.append("If you can get them (e.g. through your college library), save the PDFs in a folder and say "
                     "'ingest <folder>'.")
    if indexed_summary:
        lines += ["", indexed_summary]
    if not lines:
        lines.append("Nothing was chosen, so nothing was downloaded.")
    return "\n".join(lines)
