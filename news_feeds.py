"""
news_feeds.py
-------------
Free news for the News page and "Why did it move?".

  load_market_news()  headlines from free public RSS feeds, tagged by region and ranked
  load_fed_news()     the Federal Reserve's own press-release feeds
  news_for_day()      headlines about a market on a given day (GDELT, then Google News; both free)
  KEY_DATES           official release and decision dates
"""

import re
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests
import streamlit as st

HEADERS = {"User-Agent": "Mozilla/5.0 (DoDifferentThings news reader)"}

# name, url, region ("" = decide from the headline)
FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html", ""),
    ("CNBC Markets", "https://www.cnbc.com/id/15839069/device/rss/rss.html", ""),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", ""),
    ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex", ""),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml", "UK & Europe"),
    ("The Economic Times", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", "India"),
    ("Livemint Markets", "https://www.livemint.com/rss/markets", "India"),
    ("South China Morning Post", "https://www.scmp.com/rss/92/feed", "China & Asia"),
]
FED_FEEDS = [
    ("Monetary policy", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    ("All press releases", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("Speeches", "https://www.federalreserve.gov/feeds/speeches.xml"),
]

# ------------------------------------------------------------------ importance
# One of these alone makes a story "very important"
VERY_IMPORTANT = [
    r"\bfed\b", "federal reserve", "fomc", "powell", "rate cut", "rate hike", "interest rate",
    "central bank", "bank of england", r"\brbi\b", "reserve bank of india", r"\becb\b",
    "people's bank of china", r"\bpboc\b", "inflation", r"\bcpi\b", "jobs report", "payrolls",
    "unemployment rate", r"\bgdp\b", "recession", "tariff", "trade war", "sanction",
    r"(?<!price )(?<!bidding )(?<!talent )(?<!console )\bwar\b",
    "invasion", "oil price", r"\bopec\b",
]
# Big-move words count only when the story is also about markets or companies
BIG_MOVES = ["crash", "plunge", "soar", "record high", "sell-off", "selloff", "biggest drop",
             "biggest gain", "tumble", "surge", "rout"]
IMPORTANT = [
    "earnings", "results", "profit", "revenue", "guidance", "apple", "microsoft", "nvidia", "amazon",
    "alphabet", "google", "meta", "tesla", "reliance", "\\btcs\\b", "infosys", "hdfc", "alibaba",
    "tencent", "stocks", "shares", "markets", "nifty", "sensex", "s&p 500", "dow", "nasdaq", "ftse",
    "dax", "hang seng", "nikkei", "shanghai", "yield", "treasury", "dollar", "gold", "bond",
    r"\bjobs\b", "hiring", "layoffs", "retail sales", "manufacturing", "housing", "rupee", r"\byen\b",
    "consumer", "economy", "economic",
]
REGIONS = {
    "India": ["india", "nifty", "sensex", "rbi", "rupee", "mumbai", "reliance", "tcs", "infosys",
              "hdfc", "adani", "sebi", "mcx", "₹", "lakh", "crore", " rs ", "rs.", " nse", " bse",
              "dalal street", "gift nifty", "tata", "wipro", "icici", "bajaj", "mahindra", "zomato"],
    "China & Asia": ["china", "chinese", "beijing", "shanghai", "hong kong", "hang seng", "yuan",
                     "vietnam", "singapore", "indonesia", "kospi", "malaysia", "thailand", "philippines",
                     "pboc", "japan", "nikkei", "tokyo", "yen", "asia", "korea", "taiwan",
                     "alibaba", "tencent"],
    "UK & Europe": ["uk ", "britain", "british", "london", "ftse", "bank of england", "sterling",
                    "pound", "europe", "european", "ecb", "euro ", "eurozone", "germany", "dax",
                    "france", "paris"],
    "US": ["fed", "federal reserve", "wall street", "s&p", "dow", "nasdaq", "treasury", "u.s.",
           "us ", "america", "washington", "powell", "white house"],
}


def importance(title: str, summary: str = "") -> tuple[str, int]:
    # Judge by the headline: summaries often mention unrelated topics
    head = f" {title} ".lower()
    text = f" {title} {summary} ".lower()
    big = sum(bool(re.search(p, head)) for p in VERY_IMPORTANT)
    moves = sum(w in head for w in BIG_MOVES)
    mid = sum(bool(re.search(p, head)) for p in IMPORTANT) + (
        1 if any(re.search(p, text) for p in IMPORTANT) and not big else 0)
    score = big * 3 + moves * 2 + mid
    tips = re.search(r"stocks? to buy|which .* to buy|right time to buy|target price|stop loss|"
                     r"technical picks|buy or sell|prediction|rates? today|prices? today|"
                     r"share price today|market live|live updates", head)
    if tips:
        return "Other", score
    # a headline that only asks what might happen ("Can gold hit ...?", "will it rebound?") is never top priority
    guess = title.strip().endswith("?") and re.search(
        r"\b(can|will|should|could|is it|what next|time to|how high|how low)\b", head)
    if (big or (moves and mid)) and not guess:
        return "Very important", score
    if guess and (big or moves or mid):
        return "Important", score
    if mid >= 2 or moves or (mid and len(title) > 40):
        return "Important", score
    return "Other", score


def region_of(title: str, summary: str, default: str) -> str:
    """Decide by the headline's words first; the source's home region only breaks ties."""
    text = f" {title} ".lower()
    best, hits = (default or "US"), 0
    for reg, words in REGIONS.items():
        n = sum(w in text for w in words)
        if n > hits or (n == hits and n > 0 and reg == default):
            best, hits = reg, n
    if hits == 0:      # nothing in the headline: let the summary decide before the source's home region
        summary_text = f" {summary} ".lower()
        counts = {reg: sum(w in summary_text for w in words) for reg, words in REGIONS.items()}
        top = max(counts, key=counts.get)
        if counts[top] > 0:
            return top
    return best


# ------------------------------------------------------------------ RSS reading
def _parse_date(entry) -> datetime | None:
    for key in ("published", "updated", "pubDate"):
        val = entry.get(key)
        if val:
            try:
                d = parsedate_to_datetime(val)
                return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
            except Exception:
                pass
    for key in ("published_parsed", "updated_parsed"):
        if entry.get(key):
            return datetime(*entry[key][:6], tzinfo=timezone.utc)
    return None


def _read_feed(url: str):
    import feedparser

    r = requests.get(url, headers=HEADERS, timeout=12)
    r.raise_for_status()
    return feedparser.parse(r.content).entries


def _strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def _same_story(a: str, b: str) -> bool:
    wa = set(re.findall(r"[a-z0-9]+", a.lower()))
    wb = set(re.findall(r"[a-z0-9]+", b.lower()))
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) > 0.7


@st.cache_data(ttl=15 * 60, show_spinner="Loading the latest news...")
def load_market_news(max_age_hours: int = 48):
    """Returns (items, working_sources, failed_sources). Items are dicts, newest first."""
    items, ok, failed = [], [], []
    now = datetime.now(timezone.utc)
    for name, url, default_region in FEEDS:
        try:
            entries = _read_feed(url)
            ok.append(name)
        except Exception:
            failed.append(name)
            continue
        for e in entries[:40]:
            title = _strip_html(e.get("title", ""))
            link = e.get("link", "")
            if not title or not link.startswith("http"):
                continue
            summary = _strip_html(e.get("summary", ""))[:400]
            when = _parse_date(e)
            if when and now - when > timedelta(hours=max_age_hours):
                continue
            level, score = importance(title, summary)
            items.append({"title": title, "link": link, "source": name, "when": when,
                          "summary": summary, "level": level, "score": score,
                          "region": region_of(title, summary, default_region)})
    # newest first, then drop the same story told by several sources (keep the first)
    items.sort(key=lambda x: x["when"] or datetime(1970, 1, 1, tzinfo=timezone.utc), reverse=True)
    unique = []
    for it in items:
        if not any(_same_story(it["title"], u["title"]) for u in unique):
            unique.append(it)
    return unique, ok, failed


@st.cache_data(ttl=15 * 60, show_spinner=False)
def load_fed_news(limit: int = 8):
    """Latest Federal Reserve releases and speeches. Returns (items, failed)."""
    items, failed, seen = [], [], set()
    for name, url in FED_FEEDS:
        try:
            for e in _read_feed(url)[:15]:
                link = e.get("link", "")
                if link in seen or not link.startswith("https://www.federalreserve.gov"):
                    continue
                seen.add(link)
                items.append({"title": _strip_html(e.get("title", "")), "link": link,
                              "when": _parse_date(e), "kind": "Speech" if name == "Speeches" else "Release"})
        except Exception:
            failed.append(name)
    items.sort(key=lambda x: x["when"] or datetime(1970, 1, 1, tzinfo=timezone.utc), reverse=True)
    return items[:limit], failed


def ago(when: datetime | None) -> str:
    if not when:
        return ""
    mins = int((datetime.now(timezone.utc) - when).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 1)} min ago"
    if mins < 48 * 60:
        return f"{mins // 60} h ago"
    return when.strftime("%b %-d")


# ------------------------------------------------------------------ news for a past day (GDELT)
MARKET_QUERIES = {  # words that describe each market in news
    "^GSPC": '("S&P 500" OR "Wall Street" OR "US stocks")',
    "^DJI": '("Dow Jones" OR "Wall Street" OR "US stocks")',
    "^IXIC": '(Nasdaq OR "tech stocks" OR "Wall Street")',
    "^FTSE": '("FTSE 100" OR "London stocks" OR "UK stocks")',
    "^GDAXI": '(DAX OR "German stocks" OR "European stocks")',
    "^STOXX50E": '("European stocks" OR "Stoxx 600" OR "Euro Stoxx")',
    "^NSEI": '(Nifty OR Sensex OR "Indian stocks" OR "Dalal Street")',
    "^BSESN": '(Sensex OR Nifty OR "Indian stocks" OR "Dalal Street")',
    "000001.SS": '("Shanghai Composite" OR "China stocks" OR "Chinese stocks")',
    "^HSI": '("Hang Seng" OR "Hong Kong stocks")',
    "^N225": '(Nikkei OR "Japanese stocks" OR "Tokyo stocks")',
}


# Plain search words for Google News (a free backup when GDELT doesn't answer)
SIMPLE_QUERIES = {
    "^GSPC": ("Wall Street stocks S&P 500", "US"), "^DJI": ("Dow Jones stocks", "US"),
    "^IXIC": ("Nasdaq stocks", "US"), "^FTSE": ("FTSE 100 London stocks", "GB"),
    "^GDAXI": ("DAX German stocks", "GB"), "^STOXX50E": ("European stocks", "GB"),
    "^NSEI": ("Nifty Sensex stock market", "IN"), "^BSESN": ("Sensex Nifty stock market", "IN"),
    "000001.SS": ("China stocks Shanghai Composite", "US"), "^HSI": ("Hang Seng Hong Kong stocks", "US"),
    "^N225": ("Nikkei Japan stocks", "US"),
}


def _gdelt(ticker: str, d: date):
    q = MARKET_QUERIES.get(ticker, '("stock market" OR stocks)') + " sourcelang:english"
    start = datetime(d.year, d.month, d.day) - timedelta(hours=6)
    end = start + timedelta(hours=36)
    params = {"query": q, "mode": "artlist", "format": "json", "maxrecords": 75,
              "sort": "hybridrel", "startdatetime": start.strftime("%Y%m%d%H%M%S"),
              "enddatetime": end.strftime("%Y%m%d%H%M%S")}
    r = requests.get("https://api.gdeltproject.org/api/v2/doc/doc", params=params,
                     headers=HEADERS, timeout=15)
    r.raise_for_status()
    arts = r.json().get("articles", []) if r.text.strip().startswith("{") else []
    return [(_strip_html(a.get("title", "")), a.get("url", ""), a.get("domain", "")) for a in arts]


def _google_news(ticker: str, d: date):
    words, country = SIMPLE_QUERIES.get(ticker, ("stock market", "US"))
    q = f"{words} after:{d - timedelta(days=1):%Y-%m-%d} before:{d + timedelta(days=2):%Y-%m-%d}"
    lang = {"IN": "en-IN", "GB": "en-GB"}.get(country, "en-US")
    url = "https://news.google.com/rss/search"
    r = requests.get(url, params={"q": q, "hl": lang, "gl": country, "ceid": f"{country}:en"},
                     headers=HEADERS, timeout=15)
    r.raise_for_status()
    import feedparser

    out = []
    for e in feedparser.parse(r.content).entries[:60]:
        title = _strip_html(e.get("title", ""))
        source = (e.get("source") or {}).get("title", "") if isinstance(e.get("source"), dict) else ""
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3]
        out.append((title, e.get("link", ""), source or "Google News"))
    return out


@st.cache_data(ttl=6 * 60 * 60, show_spinner="Looking up the news from that day...")
def news_for_day(ticker: str, day: str, max_items: int = 12):
    """
    Headlines about a market around `day` (YYYY-MM-DD). Tries GDELT first, then Google News,
    both free. Returns (items, error, source_used).
    """
    d = date.fromisoformat(day)
    found, used, errors = [], [], []
    for name, fn in (("GDELT", _gdelt), ("Google News", _google_news)):
        try:
            got = fn(ticker, d)
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}")
            continue
        if got:
            found += got
            used.append(name)
            break
    items = []
    for title, link, source in found:
        if not title or not link.startswith("http") or any(_same_story(title, i["title"]) for i in items):
            continue
        level, score = importance(title)
        items.append({"title": title, "link": link, "source": source, "score": score, "level": level})
    items.sort(key=lambda x: x["score"], reverse=True)
    relevant = [i for i in items if i["level"] != "Other"]
    if len(relevant) >= 3:  # hide unrelated stories when there are enough relevant ones
        items = relevant
    if not items and errors:
        return [], "The news search isn't answering right now (" + "; ".join(errors) + ").", ""
    return items[:max_items], None, " and ".join(used)


# ------------------------------------------------------------------ key dates (official sources)
# (date, time ET or "", event, region, source url)
KEY_DATES = [
    ("2026-12-04", "8:30 a.m. ET", "US jobs report (November)", "US", "https://www.bls.gov/schedule/2026/12_sched_list.htm"),
    ("2026-12-04", "", "Reserve Bank of India rate decision", "India", "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422"),
    ("2026-12-09", "2:00 p.m. ET", "Fed rate decision", "US", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    ("2026-12-10", "8:30 a.m. ET", "US inflation (CPI, November)", "US", "https://www.bls.gov/schedule/2026/12_sched_list.htm"),
    ("2026-12-15", "8:30 a.m. ET", "US producer prices (PPI, November)", "US", "https://www.bls.gov/schedule/2026/12_sched_list.htm"),
    ("2026-12-17", "", "Bank of England rate decision", "UK & Europe", "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"),
    ("2026-12-17", "", "European Central Bank rate decision", "UK & Europe", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"),
    ("2026-12-23", "8:30 a.m. ET", "US GDP (Q3, third estimate) and PCE inflation (November)", "US", "https://www.bea.gov/news/schedule"),
    ("2027-01-08", "8:30 a.m. ET", "US jobs report (December)", "US", "https://www.bls.gov/schedule/2027/01_sched_list.htm"),
    ("2027-01-13", "8:30 a.m. ET", "US inflation (CPI, December)", "US", "https://www.bls.gov/schedule/2027/01_sched_list.htm"),
    ("2027-01-27", "2:00 p.m. ET", "Fed rate decision", "US", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    ("2027-02-04", "", "Bank of England rate decision", "UK & Europe", "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"),
    ("2027-02-04", "", "European Central Bank rate decision", "UK & Europe", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"),
    ("2027-02-05", "8:30 a.m. ET", "US jobs report (January)", "US", "https://www.bls.gov/schedule/2027/02_sched_list.htm"),
    ("2027-02-05", "", "Reserve Bank of India rate decision", "India", "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422"),
    ("2027-02-11", "8:30 a.m. ET", "US inflation (CPI, January)", "US", "https://www.bls.gov/schedule/2027/02_sched_list.htm"),
    ("2027-03-17", "2:00 p.m. ET", "Fed rate decision", "US", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    ("2027-03-18", "", "Bank of England rate decision", "UK & Europe", "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"),
    ("2027-03-18", "", "European Central Bank rate decision", "UK & Europe", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"),
]
KEY_DATES_CHECKED = "December 2, 2026"
