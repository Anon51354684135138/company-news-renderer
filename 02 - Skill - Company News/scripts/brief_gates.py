"""Hard content gates for the PubCo Brief (added 2026-12-03 after the 12.03 F).

The rules below used to live only as prose in the routine prompt, and the 12.03
cloud brief broke every one of them: 6 of 9 items were Dec 1 news, the starred
lead was a Nov 29 story, sources included crypto blogs and aggregators, items
editorialized, and four items repeated the 12.02 brief. These checks run in
code before anything is rendered, so a brief that breaks them cannot be built.

check(content, run_date, prior_text) -> list of problem strings ([] = pass).
  - FRESHNESS: every Executive Summary item carries its event date as a 4th
    element; every non-roll-up section item's dateline must hold a date. Each
    date must fall in the single-session window computed HERE from run_date
    (never from the model): last trading day before run_date -> run_date.
  - SOURCES: every Executive Summary item has a link; no link may point at an
    aggregator / contributor / crypto-blog domain (sources.md "NOT gold-standard"
    list plus the 12.03 offenders).
  - WORDING: no editorializing, rating language, run notes or retired sections
    in any printed field.
  - REPEATS: no article link that already ran in the prior brief
    (prior_text=None means no prior was available; '' is an error).
"""
import datetime as dt
import re
from urllib.parse import parse_qsl, urlencode, urlparse

from brief_model import _is_pseudo_entry

# NYSE full-day closures. ponytail: hardcoded through 2027, derived from the
# exchange's holiday rules (not fetched); extend each year or the day after a
# 2028 holiday will reject the pre-holiday post-close session.
MARKET_HOLIDAYS = {dt.date.fromisoformat(d) for d in (
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
)}

BANNED_DOMAINS = (
    # sources.md: aggregators / contributor networks are never final sources
    "yahoo.com", "news.google.com", "seekingalpha.com", "fool.com", "benzinga.com",
    "investorplace.com", "stocktitan.net", "marketbeat.com", "gurufocus.com",
    "tipranks.com", "zacks.com", "finviz.com", "investing.com", "stockhouse.com",
    "simplywall.st", "insidermonkey.com", "barchart.com", "chartmill.com",
    "stockstory.org", "finanztrends.de", "goldesel.de", "itiger.com",
    # 12.03 brief offenders
    "cryptobriefing.com", "cryptotimes.io",
)

BANNED_PHRASES = [re.compile(p, re.I) for p in (
    r"\bimplications?\s*:", r"\bwatch for\b",
    r"\bmonitor(ing)? for\b", r"\bworth (watching|monitoring|keeping)\b",
    r"\bprice target", r"\bassessment:", r"proposed update", r"\brun notes?\b",
    r"\brun basis\b", r"\bunsearched\b", r"search budget", r"\bno reportable\b",
    r"\bno (material |new )?(news|developments)\b",
    r"\b(rated|rating of|upgraded to|downgraded to|reiterated) (an? )?(outperform|"
    r"overweight|underweight|buy|sell|hold|neutral)\b", r"\b(buy|sell) rating\b",
)]

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
# ISO, or "December 2, 2026" / "Dec. 2 2026" / "Sept. 2, 2026" / "June 22-23, 2026"
_DATE_RE = re.compile(
    r"(?P<iso>\d{4}-\d{2}-\d{2})|\b(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r"[a-z]*\.?\s+(?P<d1>\d{1,2})(?:\s*[–—-]\s*(?P<d2>\d{1,2}))?,?\s+(?P<y>\d{4})",
    re.I)
_URL_RE = re.compile(r"https?://[^\s\])>\"']+")


def window(run_date):
    """(start, end) dates of the single-session window for a run on run_date:
    the last trading day before run_date through run_date. Monday -> Friday;
    the day after a holiday reaches back past it."""
    start = run_date - dt.timedelta(days=1)
    while start.weekday() >= 5 or start in MARKET_HOLIDAYS:
        start -= dt.timedelta(days=1)
    return start, run_date


def _parse_date(text):
    """The LAST date written in the text (a range counts as its end day), or None.
    Tolerates weekday prefixes and trailing notes like "(after close)"."""
    found = None
    for m in _DATE_RE.finditer(str(text or "")):
        try:
            if m.group("iso"):
                found = dt.date.fromisoformat(m.group("iso"))
            else:
                found = dt.date(int(m.group("y")), _MONTHS[m.group("mon").lower()],
                                int(m.group("d2") or m.group("d1")))
        except ValueError:
            pass
    return found


def _links(content):
    """Yield (where, url) for every link in the brief."""
    for e in content.get("exec_items", ()):
        for _label, url in (e[2] if len(e) > 2 and e[2] else ()):
            yield e[0], url
    for _sector, items in content.get("sections", ()):
        for it in items:
            for _label, url in (it[3] or ()):
                yield it[0], url
    for key in ("adjacent", "market_notes"):
        for title, _text, _label, url in content.get(key, ()) or ():
            yield title, url


def _texts(content):
    """Yield (where, text) for every printed text field."""
    yield "date line", content.get("date_line", "")
    yield "coverage line", content.get("coverage_note", "")
    yield "adjacent note", content.get("adjacent_note") or ""
    for e in content.get("exec_items", ()):
        yield e[0], "%s %s" % (e[0], e[1])
        for label, _url in (e[2] if len(e) > 2 and e[2] else ()):
            yield e[0], label
    for _sector, items in content.get("sections", ()):
        for it in items:
            yield it[0], " ".join(str(x) for x in (it[0], it[1], it[4]) if x)
            if len(it) > 5 and it[5]:
                yield it[0], it[5]  # printed as "Assessment: ..."
            for label, _url in (it[3] or ()):
                yield it[0], label
    for key in ("adjacent", "market_notes"):
        for title, text, label, _url in content.get(key, ()) or ():
            yield title, " ".join((title, text, label))
    for key in ("trackers", "hygiene"):
        for t in content.get(key, ()) or ():
            yield key, t
    catchup = content.get("catchup")
    if catchup:
        body = catchup[1]
        for t in ([body] if isinstance(body, str) else body):
            yield "catch-up", t


def _host(url):
    return (urlparse(url).hostname or "").lower()


def _norm_url(url):
    """Comparable form: no scheme, no www, no trailing slash/punctuation, no
    fragment, no utm_* tracking parameters. '' for a bare domain."""
    u = urlparse(str(url).strip().rstrip(".,;"))
    host = (u.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    path = u.path.rstrip("/")
    if not path:
        return ""
    query = urlencode([(k, v) for k, v in parse_qsl(u.query)
                       if not k.lower().startswith("utm_")])
    return host + path + ("?" + query if query else "")


def check(content, run_date, prior_text=None):
    start, end = window(run_date)
    problems = []

    def in_window(where, raw):
        d = _parse_date(raw)
        if d is None:
            problems.append("%s: date %r is missing or unreadable (write Month D, YYYY "
                            "or YYYY-MM-DD)" % (where, raw))
        elif not start <= d <= end:
            problems.append("%s: dated %s, outside today's window %s to %s - stale "
                            "items go in Story Trackers as one line, never as items"
                            % (where, d, start, end))

    for e in content.get("exec_items", ()):
        in_window(e[0], e[3] if len(e) > 3 else "")
        if len(e) < 3 or not e[2]:
            problems.append("%s: Executive Summary item has no source link" % e[0])
    for _sector, items in content.get("sections", ()):
        for it in items:
            if not _is_pseudo_entry(it[0], it[1]):
                in_window(it[0], it[2])

    for where, url in _links(content):
        host = _host(url)
        if any(host == d or host.endswith("." + d) for d in BANNED_DOMAINS):
            problems.append("%s: source %s is an aggregator/unapproved site - cite the "
                            "primary filing/release or a Tier 1 outlet" % (where, host))

    for where, text in _texts(content):
        for pat in BANNED_PHRASES:
            m = pat.search(str(text))
            if m:
                problems.append("%s: banned wording %r (facts only; no commentary, "
                                "ratings, run notes or retired sections)"
                                % (where, m.group(0)))

    if prior_text is not None:
        if not prior_text.strip():
            problems.append("prior brief file is empty - re-read yesterday's brief from "
                            "Drive, or pass --no-prior if it truly cannot be read")
        ran = {_norm_url(u) for u in _URL_RE.findall(prior_text)} - {""}
        for where, url in _links(content):
            if _norm_url(url) in ran:
                problems.append("%s: link already ran in the prior brief (%s) - repeat "
                                "story; drop it or make it a one-line tracker"
                                % (where, url))
    return problems
