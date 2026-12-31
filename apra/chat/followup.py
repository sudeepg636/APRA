"""Follow-ups that change how the last answer is given (user, 2026-12-08: after "how to install and setup mongodb
in windows?" the message "give step by step answer bro" was searched on the web as it stood and returned AI
homework sites - "it doesnt understand the context in which i asked").

style_followup(text, previous) -> the instruction ("step by step", "in detail", ...) when the message only asks
for the previous question again in another form; None when it names something new ("explain RAG step by
step" is a new question). The previous question is then answered again, by the same route (web, papers,
chat), with the instruction.
"""
from __future__ import annotations

import re
from typing import Callable, List, Optional, Sequence, Tuple

STYLE = re.compile(
    r"\b(step[- ]?by[- ]?step|in steps|steps|in detail|detailed|details?|more detail(?:s|ed)?|simpl(?:e|er|y)|"
    r"in simple (?:words|terms|language)|easy|easier|shorter|short(?:ly)?|brief(?:ly)?|summar(?:y|ise|ize)|"
    r"in points|bullet(?:s| points?)?|points|with (?:an? )?examples?|examples?|elaborate|longer|full|complete|"
    r"properly|clearly|again|better|eli5|like i'?m (?:5|five)|in (?:a )?table|as a table|tabular|code|commands?|"
    r"numbered|in order|one by one|beginner|beginners|clear)\b", re.I)

FILLER = set("""give gimme me the a an answer answers it that this those these bro bruh da pls please plz can could
you u explain tell show write say make now in with and as ok okay then but i want need more of to way format form
version one do how what so just reply response instead again also for us it's its same bit little lot much your
some kindly sir mam re rewrite redo repeat once proper way wise wala manner same thing above previous last""".split())


def _words(text: str) -> list:
    return re.findall(r"[a-z0-9]+", text.lower())


def style_followup(text: str, previous: str) -> Optional[str]:
    """The style instruction when `text` only re-asks `previous` in another form, else None."""
    if not previous or not STYLE.search(text) or len(_words(text)) > 14:
        return None
    rest = STYLE.sub(" ", text.lower())
    left = [w for w in _words(rest) if w not in FILLER and len(w) > 1]
    prev = set(_words(previous))
    if any(w not in prev for w in left):        # names something new: a new question
        return None
    return re.sub(r"\s+", " ", text).strip(" ?.!")


def restate(previous: str, instruction: str) -> str:
    """The previous question with the user's instruction, as one standalone request."""
    return f"{previous.strip().rstrip('?.!')} - answer: {instruction}"


# ------------------------------------------------------------------ references to the previous answer
# user, 2026-12-08: "expand idea 4" after a list of 10 ideas wrote a new list - APRA did not know idea 4.
_NOUN = r"(?:idea|point|item|option|step|topic|project|title|suggestion|question|answer|one)s?"
_ORD = {w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh "
                                     "twelfth".split(), 1)}
_REF = re.compile(rf"(?i)\b(?:the\s+)?(?:(?:{_NOUN})\s*(?:no\.?|number|#)?\s*#?(\d{{1,2}})\b|"
                  rf"(\d{{1,2}})(?:st|nd|rd|th)\s+{_NOUN}\b|({'|'.join(_ORD)})\s+{_NOUN}\b|"
                  rf"(?:no\.?|number|#)\s*(\d{{1,2}})\b)")
_ITEM = re.compile(r"^\s*(?:\*\*)?(\d{1,2})[.)](?:\*\*)?\s+(.*)$")


def list_items(answer: str) -> dict:
    """{n: text} of the numbered list in an answer; an item runs on until the next item or an unindented line."""
    items, cur = {}, None
    for line in (answer or "").splitlines():
        m = _ITEM.match(line)
        if m:
            cur = int(m.group(1))
            items[cur] = [m.group(2).strip()]
        elif cur is not None and line.strip() and (line[:1].isspace() or line.lstrip()[:1] in "-*"):
            items[cur].append(line.strip())
        elif cur is not None and line.strip():
            cur = None
    return {n: [re.sub(r"\*\*|__", "", t) for t in v] for n, v in items.items()}


def numbered_reference(text: str, previous_answer: str) -> Optional[str]:
    """'expand idea 4' -> 'expand "Zero Trust Simulator" (item 4 of your previous answer: Scope: ...)'."""
    m = _REF.search(text or "")
    if not m:
        return None
    n = int(m.group(1) or m.group(2) or m.group(4) or 0) or _ORD.get((m.group(3) or "").lower(), 0)
    item = list_items(previous_answer).get(n)
    if not item:
        return None
    title = item[0].rstrip(":").strip()
    details = " ".join(item[1:])[:600]
    return (text[:m.start()] + f'"{title}"' + text[m.end():]).strip() + (
        f" (item {n} of your previous answer: {details})" if details else "")


_ASKS_MORE = re.compile(r"(?i)\b(expand|elaborate|explain|detail|details|more (?:about|on)|tell me (?:more )?about|"
                        r"go deeper|deep dive|break down|plan for|how (?:do|would|can) i (?:build|start|do))\b")


def _title_words(t: str) -> list:
    return [w for w in re.findall(r"[a-z0-9]+", t.lower()) if len(w) > 2 or w.isdigit()]


def named_reference(text: str, previous_answer: str) -> Optional[str]:
    """'expand this idea Blockchain Smart Contract Auditor' -> the same as 'expand idea 7' when the previous answer
    listed it: an item is named when the message asks for more and holds (nearly) all words of its title."""
    if not _ASKS_MORE.search(text or ""):
        return None
    words = set(_title_words(text))
    best, best_n = 0.0, 0
    for n, item in list_items(previous_answer).items():
        title = _title_words(item[0].split(":")[0])
        if len(title) < 2:
            continue
        share = sum(w in words for w in title) / len(title)
        if share > best:
            best, best_n = share, n
    if best < 0.75:
        return None
    item = list_items(previous_answer)[best_n]
    title = item[0].split(":")[0].strip()
    details = " ".join(item[1:])[:600]
    return f'expand "{title}"' + (f" (item {best_n} of your previous answer: {details})" if details else "")


# ------------------------------------------------------------------ messages that lean on the conversation
_LEANS = re.compile(r"(?i)\b(it|its|that|this|these|those|them|they|their|there|above|same|previous|earlier|"
                    r"last one|former|latter|what about|how about|and also)\b|^\s*(and|also|but|so|then)\b")
REWRITE_SYSTEM = (
    "You make the user's latest message self-contained for a search engine or assistant that cannot see the "
    "conversation. When the message continues the conversation, add what it leaves out: the thing 'it' / 'that' "
    "means, and the setting already given (operating system, program, project, topic). Keep the user's wording "
    "and intent; do not answer it. Only when the message is on a different subject, return it unchanged.\n"
    "Examples (conversation about installing MongoDB on Windows):\n"
    "  'how to setup mongosh' -> 'how to set up mongosh on Windows'\n"
    "  'what about compass' -> 'how to install MongoDB Compass on Windows'\n"
    "  'is it free' -> 'is MongoDB Community Edition free'\n"
    "  'who is the cm of karnataka' -> 'who is the cm of karnataka'\n"
    "Answer with JSON: {\"request\": \"...\"}.")
REWRITE_SCHEMA = {"type": "object", "required": ["request"], "properties": {"request": {"type": "string"}}}


def refers_back(text: str) -> bool:
    """A reference word ('it', 'that', 'the above', 'what about ...')."""
    return bool(_LEANS.search(text))


ON_TOPIC = 0.12      # user, 2026-12-09: follow-ups scored >= 0.15 with the last exchange, new subjects <= 0.08


def leans_on_context(text: str, closeness: Optional[Callable[[str], Optional[float]]] = None) -> bool:
    """A reference word, a very short message, or a short one on the conversation's subject ('how to setup
    mongosh' after MongoDB on Windows). closeness(text): how close it is to the last exchange (None: unknown).
    A short message on a new subject ('what are the limitations of REALM' after tea) skips the model rewrite."""
    n = len(_words(text))
    if refers_back(text) or n <= 3:
        return True
    if n > 6:
        return False
    near = closeness(text) if closeness else None
    return near is None or near >= ON_TOPIC


def with_context(text: str, history: Sequence[Tuple[str, str]], llm) -> str:
    """The message as a standalone request (one model call); unchanged without a usable model or history."""
    if llm is None or not history or not callable(getattr(llm, "chat_json", None)):
        return text
    convo = "\n".join(f"{role}: {t[:700]}" for role, t in history[-4:])
    try:
        d = llm.chat_json(REWRITE_SYSTEM, f"Conversation:\n{convo}\n\nLatest message: {text}", REWRITE_SCHEMA,
                          retries=1)
        out = (d.get("request") or "").strip()
    except Exception:                          # noqa: BLE001 - the message as it stands still works
        return text
    # a rewrite much longer than the conversation needs is the model answering, not rewriting
    return out if out and len(out) <= max(300, 4 * len(text)) else text
