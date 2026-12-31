"""Prompt screening: read a message before the Coordinator decides what to do with it.

The Coordinator's rules and router model used to see the raw message. Real messages (75 from the user's
chats, 2026-12-07) showed what goes wrong with that:
  * a 138,000-character pasted specification behind "remember this as my final year project" was routed
    as a report edit - the rules matched words inside the pasted document
  * "which is my uni ?", "What programming language do I prefer?" went to general chat (they ask for a
    saved fact), "who is the cm of karnataka" to general chat (the answer changes: web)
  * "Search the latest AI developments" to scholarly paper search (no papers asked for: web)
  * "continue" to the papers, "cancel" with nothing pending to a report edit, "exiyt" to chat
  * trivial messages paid a 3-14 s router-model call

screen() is deterministic and fast. It returns:
  instruction - the user's own words: a pasted document split off, filler words ("bro", "pls") and
                common short forms ("u", "abt") normalised, typos of commands fixed
  pasted      - the pasted document, if any (handlers still get the whole message)
  kind        - question | command | statement | follow_up | reply | greeting | exit
  signals     - what the message contains (paths, report ids, personal, current_events, code ...)
  intent      - decided here only when the message is unambiguous; otherwise None and the
                Coordinator's rules / router model decide on the instruction, with the signals as hints
  reasons     - why, for the trace and /debug
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import List, Optional

# ------------------------------------------------------------------ normalising
_FILLER = re.compile(r"(?i)(?:^|(?<=\s))(?:bro|bruh|dude|yaar|da|ra|machi|pls|plz|please|kindly|hey apra|apra,)"
                     r"(?=[\s,.!?]|$)[,.!]?")
_SHORT = {"u": "you", "ur": "your", "abt": "about", "wat": "what", "wht": "what", "whats": "what is", "wats": "what is",
          "whts": "what is", "pls": "please", "thx": "thanks",
          "plz": "please", "r": "are", "n": "and", "info": "information", "uni": "university", "clg": "college",
          "py": "python", "b4": "before", "bcoz": "because", "coz": "because", "msg": "message", "doc": "document",
          "docs": "documents", "pdfs": "pdfs", "ppr": "paper", "pprs": "papers"}
_COMMAND_WORDS = ["exit", "quit", "cancel", "continue", "help", "yes", "no", "stop"]

# ------------------------------------------------------------------ signals
PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|]+|file:///[^\s\"'<>|]+")
REPORT_ID_RE = re.compile(r"\bRPT-\d{8}-[0-9a-f]{6,}\b", re.I)
URL_RE = re.compile(r"https?://\S+")
USN_RE = re.compile(r"\b\d[A-Z]{2}\d{2}[A-Z]{2,3}\d{3}\b", re.I)
_QUESTION = re.compile(r"(?i)^(what|which|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did|can|could|"
                       r"will|would|should|shall|may|tell me|explain|describe|define|list|show me|give me)\b")
_PERSONAL_Q = re.compile(r"(?i)\b(my|i|me|mine)\b")
# what a user asks about themselves: answered from saved facts, never from the papers or the web
_ABOUT_ME = re.compile(r"(?i)\b(university|college|school|name|age|branch|department|semester|year of study|usn|"
                       r"study|studies|studying|hours|prefer|preferred|favourite|favorite|language|hobby|hobbies|"
                       r"goal|goals|city|home|birthday|email|phone|skills?|interests?)\b")
_WHO_AM_I = re.compile(r"(?i)^\W*(who am i|what do you know about me|what have you saved|tell me about me|"
                       r"what('?s| is) my name)\W*$")
_REMEMBER = re.compile(r"(?i)\b(remember|save|store|keep|note|memori[sz]e)\b")
# facts that change: offices, prices, results, news
_CURRENT = re.compile(r"(?i)\b(who is the (current |present |new )?(pm|cm|president|prime minister|chief minister|"
                      r"ceo|cto|founder|governor|captain|coach|chairman|head)|current|currently|today'?s?|"
                      r"this (week|month|year)|latest|recent news|news|price of|stock price|weather|"
                      r"who won|winner of|score of|election|released? (date|today)|right now)\b")
_SEARCH = re.compile(r"(?i)\b(search|look up|google|find out|browse)\b")
_PAPER_WORDS = re.compile(r"(?i)\b(papers?|articles?|publications?|preprints?|journals?|literature|studies|"
                          r"arxiv|openalex|scholar|citations?|pdfs?)\b")
_REPORT_WORDS = re.compile(r"(?i)\b(report|chapter|section|table of contents|cover page|certificate|front page|"
                           r"guide|students?|usn|hod|coordinator|principal|diagram|figure|logo)\b")
_CODE = re.compile(r"(?i)\b(code|script|program|snippet|function|class|implement(ation)?|example in|regex|sql "
                   r"query|python|java|javascript|c\+\+|bash|powershell)\b")
_CODE_ASK = re.compile(r"(?i)\b(write|give|show|generate|make|create|need|want)\b[^.?!]{0,40}\b(code|script|program|"
                       r"snippet|function)\b|\b(code|script|program) (for|to|that)\b")
# "give project ideas in cyber security", "suggest a topic for my major project": brainstorming, not a search
IDEAS = re.compile(r"(?i)\b(ideas?|suggestions?|brainstorm)\b|\b(list of|some|good|few|best) (project |research )?"
                   r"(topics|titles)\b|\btopics? (i|we) (can|could|should)\b|\bsuggest\b[^.?!]{0,40}\b(topics?|projects?|titles?)\b|"
                    r"\b(which|what) (project|topic|title)s? (should|can|could)\b")


def asks_ideas(text: str) -> bool:
    """A request for new ideas; 'expand idea 4' / 'the 2nd idea' points at an earlier list instead."""
    return bool(IDEAS.search(text)) and not re.search(r"(?i)\bideas?\s*(no\.?|number|#)?\s*\d|\b\d+(st|nd|rd|th)\s+idea",
                                                      text)


# "save all this in a md file", "can you save this in a file" (user, 2026-12-08: went to memory)
SAVE_FILE = re.compile(r"(?i)\b(save|export|write|put|store|keep|copy)\b[^.?!]{0,60}\b(files?|md|markdown|txt|"
                       r"text file|notes? file)\b")
_ANSWER_REF = re.compile(r"(?i)\b(this|that|it|all|above|answer|response|conversation|chat|session|plan|ideas?|"
                         r"list|everything)\b")


_SMALL_TALK = re.compile(r"(?i)^\W*(hi|hello|hey|hai|hii+|good (morning|afternoon|evening|night)|thanks?( you)?|"
                         r"thank u|ok(ay)?|cool|nice|great|bye|see you|tell me a joke|joke|how are you|"
                         r"introduce yourself)\b")
_FOLLOW_UP = re.compile(r"(?i)^\W*(continue|go on|carry on|more|tell me more|explain more|elaborate|keep going|"
                        r"and\??|then\??|what else|next|expand( on)? (that|it|this)|say more|in detail|"
                        r"more details?)\W*$")
_REPLY = re.compile(r"(?i)^\W*(yes|yeah|yep|no|nope|ok|okay|cancel|stop|skip|go ahead|proceed|all|none|"
                    r"download\s+(all|none|\d+(\s*(,|and|&|-|to)\s*\d+)*))\W*$")
_EXIT = re.compile(r"(?i)^\W*(exit|quit|bye|goodbye|close|/exit)\W*$")
# a pasted document: markdown headings, quotes, code fences or a very long tail after a short instruction
_PASTE_START = re.compile(r"(?:^|\s)(#{1,6}\s+\S|\*\*\S|```|>\s+\S|---\s)")
PASTE_MIN_CHARS = 600


@dataclass
class Screen:
    text: str
    instruction: str
    pasted: str = ""
    kind: str = "statement"
    signals: List[str] = field(default_factory=list)
    paths: List[str] = field(default_factory=list)
    report_ids: List[str] = field(default_factory=list)
    urls: List[str] = field(default_factory=list)
    usns: List[str] = field(default_factory=list)
    intent: Optional[str] = None
    reasons: List[str] = field(default_factory=list)
    pasted_title: str = ""

    def has(self, signal: str) -> bool:
        return signal in self.signals

    def summary(self) -> str:
        """One line for /debug and the run trace: what APRA understood the message to be."""
        parts = [self.kind]
        if self.pasted:
            parts.append(f"pasted document ({len(self.pasted):,} chars{', ' + self.pasted_title if self.pasted_title else ''})")
        if self.signals:
            parts.append("signals: " + ", ".join(self.signals))
        if self.intent:
            parts.append(f"-> {self.intent} ({'; '.join(self.reasons)})")
        return " | ".join(parts)

    def hints(self) -> str:
        """For the router model: facts about the message it should weigh."""
        out = [f"message kind: {self.kind}"]
        if self.signals:
            out.append("contains: " + ", ".join(self.signals))
        if self.pasted:
            out.append(f"the user pasted a document of {len(self.pasted):,} characters; decide on the instruction")
        return "; ".join(out)


# ------------------------------------------------------------------ steps
def split_paste(text: str) -> tuple:
    """'remember this as my project # APRA - ... (138k chars)' -> ('remember this as my project', '# APRA ...')."""
    if len(text) < PASTE_MIN_CHARS:
        return text, ""
    m = _PASTE_START.search(text, 1)
    if m and m.start() <= 400 and len(text) - m.start() >= PASTE_MIN_CHARS // 2:
        return text[:m.start()].strip(), text[m.start():].strip()
    nl = text.find("\n")                              # a short first line, then the document
    if 0 < nl <= 300 and len(text) - nl >= PASTE_MIN_CHARS:
        return text[:nl].strip(), text[nl:].strip()
    return text, ""


def pasted_title(pasted: str) -> str:
    """'# APRA - Agentic Personal Research Assistant**Project specification...' -> 'APRA - Agentic ...'."""
    m = re.match(r"\s*#{1,6}\s+(.+?)(?:\*\*|\s>\s|\n|#|$)", pasted)
    t = m.group(1) if m else pasted.strip().split("\n", 1)[0]
    t = re.sub(r"[*_`]+", "", t).replace("�", "-")
    t = re.sub(r"\s+", " ", t).strip(" -—:")
    return t[:100] if 3 <= len(t) <= 160 else ""


def normalise(text: str) -> str:
    """Filler words out, short forms spelled out, typos of one-word commands fixed. Paths stay as written."""
    protected = {}

    def keep(m):
        key = f"\x00{len(protected)}\x00"
        protected[key] = m.group(0)
        return key
    t = PATH_RE.sub(keep, text)
    t = URL_RE.sub(keep, t)
    t = _FILLER.sub(" ", t)
    t = re.sub(r"\S*[\\/]\S*|\S+\.(?:md|pdf|docx?|txt|py|json|png|jpe?g)\b", keep, t)   # relative paths, files
    t = re.sub(r"\b([A-Za-z]{1,5})\b", lambda m: _SHORT.get(m.group(1).lower(), m.group(1))
               if m.group(1).lower() in _SHORT and m.group(1).islower() else m.group(1), t)
    t = re.sub(r"\s+", " ", t).strip(" ,")
    words = t.split()
    if len(words) == 1 and words[0].lower().strip("!.?") not in _COMMAND_WORDS:
        close = difflib.get_close_matches(words[0].lower().strip("!.?"), _COMMAND_WORDS, n=1, cutoff=0.75)
        if close:
            t = close[0]
    for key, value in protected.items():
        t = t.replace(key, value)
    return t


def screen(text: str, pending: bool = False) -> Screen:
    """pending: APRA is waiting for an answer (a shortlist, a clarification, a names check)."""
    raw = (text or "").strip()
    instruction, pasted = split_paste(raw)
    instruction = normalise(instruction)
    s = Screen(text=raw, instruction=instruction, pasted=pasted, pasted_title=pasted_title(pasted) if pasted else "")
    low = instruction.lower()

    s.paths = [p.rstrip(".,;:)'\"") for p in PATH_RE.findall(instruction)]
    s.report_ids = [r.upper() for r in REPORT_ID_RE.findall(raw)]
    s.urls = URL_RE.findall(instruction)
    s.usns = [u.upper() for u in USN_RE.findall(instruction)]
    sig = s.signals
    for name, cond in (("path", s.paths), ("report_id", s.report_ids), ("url", s.urls), ("usn", s.usns),
                       ("pasted_document", pasted), ("papers", _PAPER_WORDS.search(low)),
                       ("report", _REPORT_WORDS.search(low)), ("personal", _PERSONAL_Q.search(low)),
                       ("remember", _REMEMBER.search(low)), ("current_events", _CURRENT.search(low)),
                       ("search", _SEARCH.search(low)), ("code", _CODE_ASK.search(low)),
                       ("quoted", re.search(r"[\"“][^\"”]{3,}[\"”]", raw))):
        if cond:
            sig.append(name)

    # kind
    if _EXIT.match(low):
        s.kind = "exit"
    elif _FOLLOW_UP.match(low):
        s.kind = "follow_up"
    elif _REPLY.match(low):
        s.kind = "reply"
    elif _SMALL_TALK.match(low) and len(low.split()) <= 6:
        s.kind = "greeting"
    elif low.endswith("?") or _QUESTION.match(low):
        s.kind = "question"
    elif re.match(r"(?i)^(i need|i want|need|want|can you|could you|write|generate|create|make|find|search|"
                  r"download|change|update|add|remove|summari[sz]e|compare|read|open|save|remember|draft|draw)\b",
                  low):
        s.kind = "command"

    _decide(s, low, pending)
    return s


def _decide(s: Screen, low: str, pending: bool) -> None:
    """Only clear cases; anything else is left to the Coordinator's rules and router model."""
    sig = s.has

    def pick(intent: str, why: str):
        s.intent = intent
        s.reasons.append(why)

    if s.kind == "exit":
        return pick("exit", "a request to stop the chat")
    if SAVE_FILE.search(low) and _ANSWER_REF.search(low) and not sig("pasted_document") and not sig("report_id"):
        return pick("save_answer", "save APRA's answer to a file")
    from apra.chat.memory_handler import MEMORY_COMMAND
    if MEMORY_COMMAND.search(low):          # "save that finding" looks like a follow-up but is a command
        return pick("memory", "a memory command (save / recall / correct / forget)")
    if s.kind == "reply" and not pending:
        if re.match(r"(?i)^\W*(yes|yeah|yep|no|nope|ok|okay)\W*$", low):
            return pick("chat", "a short reply")
        return pick("no_pending", "an answer to a question APRA did not ask (nothing is waiting)")
    if s.kind == "follow_up":
        return pick("chat", "continues the previous answer")
    if s.kind == "greeting":
        return pick("chat", "small talk")
    if sig("pasted_document") and sig("remember"):
        return pick("save_document", "a pasted document to keep")
    if _WHO_AM_I.match(low):
        return pick("memory", "asks what APRA knows about the user")
    if s.kind == "question" and sig("personal") and _ABOUT_ME.search(low) and not (
            sig("papers") or sig("report") or sig("path") or re.search(r"\bproject\b", low)):
        return pick("memory", "asks for a saved fact about the user")
    if sig("code") and not (sig("papers") or sig("report") or sig("path")):
        return pick("chat", "asks for code")
    if asks_ideas(low) and not (sig("papers") or sig("path") or sig("report_id")):
        return pick("chat", "asks for ideas or suggestions (an answer, not a paper search)")
    if sig("current_events") and not (sig("papers") or sig("report") or sig("path") or sig("personal")):
        return pick("web_search", "the answer changes over time: look it up")
    if sig("search") and not (sig("papers") or sig("report") or sig("path") or sig("personal")) and \
            re.search(r"(?i)\b(latest|news|developments?|updates?|web|internet|online|today|trends?)\b", low):
        return pick("web_search", "a web search (no papers asked for)")
