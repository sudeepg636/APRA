"""General web search via DuckDuckGo (ddgs) with page-open checks.

'Page opened' means content was retrieved - not that its claims are true.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

REGION = "in-en"
# news mode only for news; "current" questions ("who is the current PM") are facts a plain web search answers
# better (news mode returned a story about another minister)
LATEST_KEYWORDS = ["latest", "recent", "today", "this week", "breaking",
                   "new developments", "latest news", "updates"]


class _quiet_fd2:
    """Silence file descriptor 2 for a moment: a native HTML parser writes warnings there directly."""
    def __enter__(self):
        import os
        import sys
        try:
            sys.stderr.flush()
            self.saved = os.dup(2)
            self.null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(self.null, 2)
        except OSError:
            self.saved = None
        return self

    def __exit__(self, *exc):
        import os
        if self.saved is not None:
            os.dup2(self.saved, 2)
            os.close(self.saved)
            os.close(self.null)
        return False


def verify_source(ddgs, url):
    """Open a webpage and retrieve its content (accessibility check, not fact check)."""
    if not url or not url.startswith("https://"):
        return {"status": "Not verified", "domain": "Unknown", "content": "Invalid or non-HTTPS URL."}
    domain = urlparse(url).netloc
    try:
        import contextlib
        import io
        # the HTML parser prints "foster parenting not implemented" (to stderr, from native code)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), _quiet_fd2():
            page = ddgs.extract(url)
        if not isinstance(page, dict):
            return {"status": "Incomplete", "domain": domain, "content": "Unexpected extraction response."}
        content = page.get("content", "")
        if isinstance(content, bytes):
            content = content.decode("utf-8", errors="replace")
        if not content or len(content.strip()) < 100:
            return {"status": "Incomplete", "domain": domain, "content": "Insufficient webpage content retrieved."}
        # the whole page (capped): compact() picks the part that answers the question, not just the opening
        return {"status": "Page opened", "domain": domain, "content": content[:40000]}
    except Exception as error:
        return {"status": "Could not access", "domain": domain, "content": str(error)}


# Measured on this network (2026-12-07, 6 queries, 2 regions): google 6/7 calls answered, yandex 5/7, bing 5/8,
# yahoo 4/8, auto 5/11; brave, duckduckgo, mojeek and wikipedia 0/12. Several only answer with region wt-wt.
TEXT_BACKENDS = ("google", "yandex", "bing", "yahoo", "auto")
REGIONS = (REGION, "wt-wt")


SEARCH_BUDGET_S = 40      # all engines together; a refusing engine can hang for its whole timeout


def text_search(ddgs, query, max_results, rounds: int = 2, budget: float | None = None):
    import time
    deadline = time.monotonic() + (SEARCH_BUDGET_S if budget is None else budget)
    for attempt in range(rounds):
        for backend in TEXT_BACKENDS:
            for region in REGIONS:
                if time.monotonic() > deadline:
                    return []          # out of time: the caller falls back to Wikipedia
                try:
                    results = ddgs.text(query, region=region, safesearch="moderate", max_results=max_results,
                                        backend=backend)
                    if results:
                        return results
                except Exception:             # noqa: BLE001 - DDGSException "No results found": next one
                    continue
        if attempt < rounds - 1:
            time.sleep(3)
    return []


def wikipedia_results(query: str, max_results: int = 3, timeout: int = 15) -> list:
    """Last resort when every search engine refuses: Wikipedia's own search API (reliable, no key).
    Returns results in the same form as search_results, with the article's opening as content."""
    import json
    import urllib.parse
    import urllib.request
    headers = {"User-Agent": "APRA-research-assistant/1.0 (local research tool)"}

    def get(params: dict) -> dict:
        url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({**params, "format": "json"})
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    # key words only, in the question's order: the whole question ("who is the current ...") finds the wrong pages
    words = [w for w in re.findall(r"[A-Za-z0-9.]+", query) if w.lower() in query_terms(query)]
    hits = get({"action": "query", "list": "search", "srsearch": " ".join(words) or query, "srlimit": max_results})
    titles = [h["title"] for h in hits.get("query", {}).get("search", [])]
    if not titles:
        return []
    by_title = {}
    for t in titles:     # one request per page: with several titles the API fills in only one page's text
        # no exchars: the API caps it near 1,200 characters (the intro only); best_excerpt picks the part needed
        for p in get({"action": "query", "prop": "extracts|info", "explaintext": 1,
                      "inprop": "url", "redirects": 1, "titles": t}).get("query", {}).get("pages", {}).values():
            p["extract"] = (p.get("extract") or "")[:40000]
            by_title[t] = p
    out = []
    for t in titles:
        p = by_title.get(t, {})
        out.append({"title": f"{t} - Wikipedia", "url": p.get("fullurl", f"https://en.wikipedia.org/wiki/"
                                                                       f"{urllib.parse.quote(t.replace(' ', '_'))}"),
                    # no date: the last-edit date made the model treat 2023 history as news from today
                    "publisher": "Wikipedia", "date": "", "snippet": "",
                    "content": p.get("extract", ""), "status": "Page opened"})
    return out


def _search(ddgs, query, max_results, is_latest, today):
    if not is_latest:
        print("\nSearch mode: GENERAL WEB SEARCH")
        return text_search(ddgs, query, max_results)

    print("\nSearch mode: RECENT NEWS")
    attempts = [
        ("Weekly", lambda: ddgs.news(query=query, region=REGION, timelimit="w", max_results=max_results, backend="auto")),
        ("Monthly", lambda: ddgs.news(query=query, region=REGION, timelimit="m", max_results=max_results, backend="auto")),
        ("Recent web", lambda: ddgs.text(query=f"{query} {today}", region=REGION, safesearch="moderate",
                                         timelimit="m", max_results=max_results, backend="auto")),
    ]
    for label, call in attempts:
        try:
            results = call()
            if results:
                return results
            print(f"\n{label} search returned nothing.")
        except Exception as error:
            print(f"{label} search failed: {error}")
    return text_search(ddgs, query, max_results, rounds=1, budget=20)


_QSTOP = {"what", "which", "who", "whom", "when", "where", "how", "why", "is", "are", "was", "were", "the", "a", "an",
          "of", "in", "on", "for", "to", "and", "or", "current", "currently", "latest", "recent", "today", "now",
          "new", "news", "this", "that", "about", "search", "web", "internet", "online", "find", "tell", "me",
          "please", "bro", "give", "show", "list", "do", "does", "did", "can", "you", "i", "my", "with", "at", "by",
          "week", "month", "year", "updates", "update"}


def query_terms(query: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in _QSTOP and not re.fullmatch(r"\d{4}", w)
            and len(w) > 1}


def on_query(item: dict, terms: set) -> bool:
    """A result that mentions none of the question's key words is off-topic (news search returns those)."""
    if not terms:
        return True
    text = " ".join(str(item.get(k, "")) for k in ("title", "body", "description", "content")).lower()
    words = set(re.findall(r"[a-z0-9]+", text))
    return len(terms & words) >= min(2, len(terms))


def real_url(url: str) -> str:
    """An absolute http(s) address; an engine's redirect ('//duckduckgo.com/l/?uddg=...', '...?url=...')
    is unwrapped; a relative tracking link ('/go/v1/AXA3...', seen 2026-12-08) gives ''."""
    from urllib.parse import parse_qs, unquote, urlparse as _up
    url = (url or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    if re.match(r"(?i)https?://", url):
        qs = parse_qs(_up(url).query)
        for key in ("uddg", "url", "u", "q", "RU"):
            for v in qs.get(key, []):
                v = unquote(v)
                if re.match(r"(?i)https?://", v) and _up(v).netloc != _up(url).netloc:
                    return v
        m = re.search(r"/RU=([^/]+)/", url)          # Yahoo: the target inside the path
        if m and re.match(r"(?i)https?://", unquote(m.group(1))):
            return unquote(m.group(1))
        return url
    return ""


def search_results(query: str, max_results: int = 4, open_pages: bool = True) -> list:
    """Structured results: [{title, url, publisher, date, snippet, content, status}], off-topic ones removed."""
    from ddgs import DDGS
    is_latest = any(k in query.lower() for k in LATEST_KEYWORDS)
    today = datetime.now().strftime("%B %d, %Y")
    terms = query_terms(query)
    out = []
    with DDGS(timeout=10) as ddgs:
        raw = _search(ddgs, query, max_results + 3, is_latest, today) or []
        if is_latest and not [r for r in raw if on_query(r, terms)]:
            raw = _search(ddgs, query, max_results + 3, False, today) or []     # news missed: plain web search
        for r in raw:                         # only real web addresses can be cited and opened
            r["url"] = real_url(r.get("url", r.get("href", "")))
        raw = [r for r in raw if r["url"]]
        kept = [r for r in raw if on_query(r, terms)]
        if not kept and terms:     # strict filter emptied the list: keep results sharing at least one key word
            kept = [r for r in raw if on_query(r, set(sorted(terms, key=len, reverse=True)[:1]))]
        if not kept:               # every engine refused: Wikipedia's own API still answers most fact questions
            print("\nSearch engines gave nothing: trying Wikipedia.")
            try:
                return wikipedia_results(query, min(max_results, 3))
            except Exception as error:        # noqa: BLE001
                print(f"Wikipedia search failed: {error}")
                return []
        for item in kept:
            url = item.get("url", item.get("href", ""))
            ver = verify_source(ddgs, url) if open_pages else {"status": "Not opened", "domain": urlparse(url).netloc,
                                                               "content": ""}
            out.append({"title": item.get("title", ""), "url": url,
                        "publisher": item.get("source", item.get("publisher", "")) or ver["domain"],
                        "date": item.get("date", item.get("published", "")),
                        "snippet": item.get("body", item.get("description", "")),
                        "content": ver["content"] if ver["status"] == "Page opened" else "",
                        "status": ver["status"]})
            if len(out) >= max_results:
                break
    return out


def best_excerpt(text: str, terms: set, size: int = 450) -> str:
    """The window of the page that mentions the question's key words most (sentence-aligned), not its opening:
    'Narendra Modi ... current officeholder' sits mid-page on Wikipedia."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= size or not terms:
        return text[:size]
    starts = [0] + [m.end() for m in re.finditer(r"[.!?]\s", text)]
    best, best_score = 0, -1
    low = text.lower()
    now_words = ("current", "incumbent", "since 20", "assumed office", "took oath", "sworn in", "latest", "as of")
    for s in starts:
        window = low[s:s + size]
        # distinct key words (a paragraph repeating 'prime minister' five times is not the answer) + present-tense cues
        score = sum(t in window for t in terms) + 2 * sum(w in window for w in now_words)
        if score > best_score:
            best, best_score = s, score
    return text[best:best + size]


def compact(results: list, per_result: int = 450, query: str = "") -> str:
    """Results as short numbered blocks that fit the small model's context (about 2,000 characters): the
    search engine's snippet plus the part of the page that best matches the question."""
    terms = query_terms(query)
    blocks = []
    for n, r in enumerate(results, 1):
        snippet = re.sub(r"\s+", " ", r.get("snippet") or "").strip()[:220]
        page = best_excerpt(r.get("content") or "", terms, per_result) if r.get("content") else ""
        blocks.append(f"[{n}] {r['title']} ({r.get('publisher') or ''}{', ' + r['date'][:10] if r.get('date') else ''})\n"
                      f"URL: {r['url']}\n{snippet}" + (f"\nPage: {page}" if page else ""))
    return "\n\n".join(blocks)


def search_web(query: str, max_results: int = 3) -> str:
    """Tool form for the chat agent: compact, filtered results (the full page dumps overflowed its context)."""
    if not query or not query.strip():
        return "Please provide a search query."
    try:
        import ddgs  # noqa: F401
    except ImportError:
        return "Web search unavailable: the 'ddgs' package is not installed (pip install ddgs)."
    today = datetime.now().strftime("%B %d, %Y")
    print(f"\nSearching the web: {query}")
    try:
        results = search_results(query, max_results)
    except Exception as error:                # noqa: BLE001
        return f"Web search error: {error}"
    if not results:
        return "No search results about this were found. Try a broader query or search again later."
    return (f"Web results ({today}); a page that opened is not proof its claims are true. Cite the URLs.\n\n"
            + compact(results, query=query))
