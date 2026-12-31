"""Web questions ("who is the current PM of India", "search the web for ...") answered without the tool agent.

Before: the chat model called the web tool, which returned three full page extracts plus instructions;
with the conversation history that passed the model's 4,096-token context and the turn crashed. Here
the search runs directly, results that do not mention the question's key words are dropped, and the
model answers from about 2,000 characters of results, citing the URLs.
"""
from __future__ import annotations

import re
from datetime import datetime

from apra import config

SYSTEM = ("Answer the user's question using ONLY the web results given, in 2-4 sentences - but when it asks how to "
          "do something (install, set up, configure, fix, use), give numbered steps (at most 12) with the exact "
          "commands or menu names from the results. Today's date is {today}; "
          "prefer the most recent results and say when a result is dated. A list of office-holders also names "
          "former ones: that is not a contradiction - the current holder is the one a result calls current, "
          "incumbent or in office, or the most recent. Give the answer first, plainly. If the results do not answer "
          "the question, say so. After the answer, list the sources you used as [n] URL. Do not invent facts or "
          "URLs.")
_ABBREV = {"cm": "chief minister", "pm": "prime minister", "ceo": "CEO chief executive", "vc": "vice chancellor",
           "hod": "head of department", "govt": "government", "usa": "United States", "uk": "United Kingdom"}


def expand(query: str) -> str:
    """'who is the cm of karnataka' -> '... chief minister ...': pages write the full title, and the
    off-topic filter needs the page's own words."""
    return re.sub(r"(?i)\b(" + "|".join(_ABBREV) + r")\b", lambda m: _ABBREV[m.group(1).lower()], query)


_ROLES = (r"cm|chief minister|pm|prime minister|president|vice president|governor|ceo|cto|cfo|chairman|chairperson|"
          r"chief justice|speaker|mayor|minister(?: of [a-z ]+)?|home minister|finance minister|captain|coach|"
          r"head|director|vice chancellor|vc|principal|king|queen|monarch|pope|secretary general|leader|founder|"
          r"owner|richest (?:man|person)|champion|world champion|winner")
_CHANGING = re.compile(
    rf"(?i)\bwho\s+(?:is|are|'s)\s+(?:the\s+)?(?:new\s+|present\s+|current\s+)?(?:{_ROLES})\b"   # office-holders
    rf"|\bwho\s+(?:won|wins|leads|runs|owns|heads)\b"
    r"|\b(price|exchange rate|interest rate|repo rate|stock price|share price|live score|match score|weather|"
    r"temperature|forecast|rankings?|standings|population|gdp|inflation rate|election results?|news)\b"
    r".{0,40}\b(of|in|for|today|now)\b"
    r"|\b(latest|newest|new) (version|release|model|update)\b"
    r"|\bhow much (?:is|does|are)\b.*\b(cost|worth|price)\b"
    # install / setup steps change with every release (user, 2026-12-08: mongodb on windows)
    r"|\bhow (?:to|do i|can i|should i)\s+(?:install|set ?up|setup|configure|download|upgrade|update|uninstall|"
    r"deploy)\b"
    r"|\b(?:install(?:ation)?|set ?up|setup) (?:guide|steps|instructions|process)\b"
    r"|\b(current|currently|latest|today'?s?|right now|as of now|this (?:week|month|year)|at present|nowadays)\b")


def needs_web(text: str) -> bool:
    """Facts that change over time: a 4b model's training data is out of date for them, and it answers
    them confidently anyway ('who is the cm of karnataka' -> an old CM with wrong dates)."""
    return bool(_CHANGING.search(text))


def search_query(text: str) -> str:
    q = re.sub(r"(?i)^\W*(?:(?:bro|hey|please|can you|could you)\W+)*(?:search|look up|google|find)\s+"
               r"(?:(?:on |in )?the (?:web|internet)|online)?\s*(?:for|about)?\s*", "", text.strip())
    return q.strip(" ?.!") or text.strip()


def answer_from_web(text: str, llm=None, search=None, log=print, style: str = "") -> str:
    """style: how the user wants it this time ('give step by step answer' after the question itself)."""
    from apra.tools.web.web_search import compact, search_results
    query = expand(search_query(text))
    log(f"Searching the web: {query}")
    error = ""
    try:
        results = (search or search_results)(query, 4)
    except ImportError:
        results, error = [], "the ddgs package is not installed (pip install ddgs)"
    except Exception as e:                    # noqa: BLE001
        results, error = [], str(e)[:120]
    if not results and search is None:        # search library crashed: Wikipedia's API as the fallback
        try:
            from apra.tools.web.web_search import wikipedia_results
            results = wikipedia_results(query, 3)
        except Exception as e:                # noqa: BLE001
            error = error or f"Wikipedia: {str(e)[:80]}"
    if not results:
        return ("I could not get any web results: the search engines (Google, Yandex, Bing, Yahoo) and Wikipedia "
                f"all failed{' (' + error + ')' if error else ''}. Check the internet connection; if it works, "
                "the engines are rate-limiting this computer - try again in a few minutes.")
    context = compact(results, query=query)
    today = datetime.now().strftime("%B %d, %Y")
    try:
        if llm is None:
            from report_agent.llm import OllamaLLM
            llm = OllamaLLM(config.model_for("chat"), num_ctx=config.MODEL_CONTEXT, temperature=0.1, timeout=180)
        system = SYSTEM.format(today=today) + (f" The user asked for this form of answer: '{style}' - follow it "
                                               "(numbered steps for 'step by step'; length as asked)." if style else "")
        answer = llm.chat(system, f"Question: {text}" + (f" ({style})" if style else "")
                          + f"\n\nWeb results:\n{context}").strip()
    except Exception as e:                    # noqa: BLE001
        answer = f"(the model is unavailable: {str(e)[:80]})"
    listed = "\n".join(f"  [{n}] {r['title']} - {r['url']}" for n, r in enumerate(results, 1))
    if not re.search(r"https?://", answer):
        answer += "\n\nSources:\n" + listed
    return answer + "\n\n(Web results, not verified: check the sources for anything important.)"
