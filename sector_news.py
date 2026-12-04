"""
sector_news.py
--------------
Sector News: the important company and industry news for the USA and India,
sector by sector, with a small "sector mood" number from each sector's index.

* News: Google News search per sector and country (free), last 2 days
* Only the important stories: results, deals, big orders, regulator decisions,
  leadership changes, layoffs... Stock tips and "stocks to watch" lists are dropped
* Company tags on every headline, and a "My companies" feed
* Sector mood: the day's move of a sector index or fund (Nifty IT, US tech fund...)
* AI sector brief (free open-source model through Groq), with a built-in fallback
"""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests
import streamlit as st

from market_data import changes, load_prices
from news_feeds import HEADERS, _parse_date, _same_story, _strip_html, ago, importance

COUNTRY_FLAG = {"US": "🇺🇸", "IN": "🇮🇳"}
COUNTRY_NAME = {"US": "USA", "IN": "India"}

# key: (emoji, name, {country: (mood ticker, mood label), extra search words, [companies]})
# Company names double as search words and tags. "Name|Alias|Alias" = one company, several spellings.
SECTORS = {
    "tech": ("💻", "Tech & IT", {
        "US": ("XLK", "US tech sector fund (XLK)", ["semiconductor", "AI chips"],
               ["Nvidia", "Apple", "Microsoft", "Alphabet|Google", "Meta Platforms|Meta", "Broadcom", "Oracle",
                "Salesforce", "AMD|Advanced Micro Devices", "Intel", "IBM", "Adobe", "Cisco", "Qualcomm", "Micron"]),
        "IN": ("^CNXIT", "Nifty IT", ["IT sector", "IT services"],
               ["Infosys", "TCS|Tata Consultancy", "Wipro", "HCLTech|HCL Technologies|HCL Tech", "Tech Mahindra",
                "LTIMindtree", "Persistent Systems", "Coforge", "Mphasis"])}),
    "banks": ("🏦", "Banking & Finance", {
        "US": ("XLF", "US financials fund (XLF)", ["bank earnings", "Wall Street banks"],
               ["JPMorgan|JP Morgan", "Bank of America", "Goldman Sachs", "Morgan Stanley", "Wells Fargo",
                "Citigroup|Citi", "Visa", "Mastercard", "BlackRock", "Berkshire Hathaway", "American Express"]),
        "IN": ("^NSEBANK", "Bank Nifty", ["RBI", "banking sector", "NBFC"],
               ["HDFC Bank", "ICICI Bank", "SBI|State Bank of India", "Kotak Mahindra Bank|Kotak Bank", "Axis Bank",
                "IndusInd Bank", "Bajaj Finance", "Bank of Baroda", "PNB|Punjab National Bank", "Federal Bank"])}),
    "pharma": ("💊", "Pharma & Healthcare", {
        "US": ("XLV", "US health care fund (XLV)", ["FDA approval", "drug trial"],
               ["Eli Lilly|Lilly", "Johnson & Johnson|J&J", "UnitedHealth", "Pfizer", "Merck", "AbbVie", "Moderna",
                "Amgen", "Bristol Myers|Bristol-Myers", "Gilead", "Regeneron", "Novo Nordisk"]),
        "IN": ("^CNXPHARMA", "Nifty Pharma", ["pharma sector", "USFDA"],
               ["Sun Pharma|Sun Pharmaceutical", "Cipla", "Dr Reddy's|Dr. Reddy's|Dr Reddys", "Divi's|Divis Laboratories",
                "Lupin", "Apollo Hospitals", "Zydus", "Aurobindo Pharma", "Biocon", "Max Healthcare"])}),
    "consumer": ("🛒", "Consumer & Retail", {
        "US": ("XLY", "US consumer fund (XLY)", ["retail sales", "consumer spending"],
               ["Walmart", "Amazon", "Costco", "Procter & Gamble|P&G", "Coca-Cola", "PepsiCo", "Nike",
                "McDonald's", "Starbucks", "Target", "Home Depot"]),
        "IN": ("^CNXFMCG", "Nifty FMCG", ["FMCG", "consumer demand"],
               ["Hindustan Unilever|HUL", "ITC", "Nestle India", "Britannia", "Titan", "Asian Paints",
                "Tata Consumer", "Dabur", "Trent", "DMart|Avenue Supermarts"])}),
    "energy": ("⚡", "Energy & Oil", {
        "US": ("XLE", "US energy fund (XLE)", ["oil prices", "OPEC"],
               ["ExxonMobil|Exxon", "Chevron", "ConocoPhillips", "NextEra", "SLB|Schlumberger", "Occidental"]),
        "IN": ("^CNXENERGY", "Nifty Energy", ["power sector", "crude oil"],
               ["Reliance Industries|Reliance", "ONGC", "NTPC", "Power Grid", "Coal India", "Adani Green",
                "Adani Power", "BPCL", "Indian Oil|IOC", "Tata Power"])}),
    "auto": ("🚗", "Auto & EV", {
        "US": ("CARZ", "Global auto fund (CARZ)", ["electric vehicles", "auto industry"],
               ["Tesla", "General Motors|GM", "Ford", "Rivian", "Lucid", "Stellantis", "Toyota"]),
        "IN": ("^CNXAUTO", "Nifty Auto", ["auto sales", "electric vehicles"],
               ["Tata Motors", "Maruti Suzuki|Maruti", "Mahindra & Mahindra|M&M", "Bajaj Auto", "Hero MotoCorp",
                "Eicher Motors|Royal Enfield", "TVS Motor", "Ola Electric"])}),
    "industrials": ("🏗️", "Industrials & Infra", {
        "US": ("XLI", "US industrials fund (XLI)", ["defense contract", "manufacturing"],
               ["Boeing", "Caterpillar", "GE Aerospace|General Electric", "Honeywell", "Lockheed Martin", "RTX",
                "Union Pacific", "UPS", "Deere", "3M"]),
        "IN": ("^CNXINFRA", "Nifty Infrastructure", ["infrastructure", "defence order"],
               ["Larsen & Toubro|L&T", "Adani Enterprises", "Adani Ports", "HAL|Hindustan Aeronautics",
                "BEL|Bharat Electronics", "Siemens", "UltraTech Cement|UltraTech", "Grasim", "BHEL"])}),
    "telecom": ("📡", "Telecom & Media", {
        "US": ("XLC", "US communication fund (XLC)", ["streaming", "telecom"],
               ["Verizon", "AT&T", "T-Mobile", "Netflix", "Disney", "Comcast", "Warner Bros"]),
        "IN": ("BHARTIARTL.NS", "Bharti Airtel (largest telecom stock)", ["telecom tariff", "TRAI"],
               ["Bharti Airtel|Airtel", "Jio|Reliance Jio", "Vodafone Idea", "Indus Towers", "Zee Entertainment|Zee",
                "Sun TV", "PVR Inox"])}),
    "metals": ("⛏️", "Metals & Real estate", {
        "US": ("XLB", "US materials fund (XLB)", ["steel", "copper", "housing market"],
               ["Freeport-McMoRan|Freeport", "Nucor", "Newmont", "Prologis", "Simon Property"]),
        "IN": ("^CNXMETAL", "Nifty Metal", ["steel prices", "real estate"],
               ["Tata Steel", "JSW Steel", "Hindalco", "Vedanta", "NMDC", "SAIL", "DLF", "Godrej Properties",
                "Lodha|Macrotech", "Oberoi Realty"])}),
}

EVENTS = (r"\bresults?\b|earnings|quarter|\bq[1-4]\b|profit|revenue|guidance|outlook|forecast|merger|acqui|buyout|"
          r"takeover|\bstake\b|\bdeal\b|\border\b|orders|contract|\bwins?\b|layoffs?|job cuts|\bceo\b|\bcfo\b|chairman|"
          r"resign|appoint|steps down|\bfda\b|usfda|approval|recall|\btrial\b|\bsebi\b|\brbi\b|\bsec\b|antitrust|"
          r"\bprobe\b|lawsuit|penalty|\bfined?\b|\bipo\b|listing|buyback|dividend|bankrupt|default|downgrade|upgrade|"
          r"rating|plant|factory|invest|launch|record|tariff|sanction|strike|\bban\b|shutdown|price hike|price cut")
BIG_EVENTS = (r"\bresults?\b|earnings|\bprofit|\bloss\b|merger|acqui|takeover|buyout|billion|\bbn\b|"
              r"\d[\d,]* ?crore (deal|order)|\bceo\b|\bcfo\b|steps down|resign|fda approv|usfda|layoffs?|job cuts|"
              r"bankrupt|default|sebi (order|bans?|penal)|rbi (penal|bans?|action|curbs)|\bsec (charges|probe|sues)|"
              r"antitrust|recall|\bipo\b")
# buy/sell calls and opinion pieces: never "important"
OPINION = (r"says buy|buy the (stock|dip)|\bbuy\b.{0,30}\bnow\b|\b(top|best) picks?\b|undervalued|overvalued|"
           r"gone too far|times .{0,20}earnings|price target|\bshould (you|investors)\b|is it time to|"
           r"reasons? to (buy|sell|own)|\bbull(ish)? case|\bbear(ish)? case|stock forecast|could (double|soar|crash)|"
           r"\b(upside|downside) of \d|\bmy (top|favorite)\b|dividend stocks? (to|for)|\bvs\.? .{0,30}: which\b|"
           r"share price (today|live|target|trades)|near 52-week (low|high)|\bhits? 52-week|\bzooms\b|\bskyrockets\b")
OPINION_SOURCES = ("seeking alpha", "motley fool", "fool.com", "zacks", "investorplace", "simply wall st",
                   "marketbeat", "gurufocus", "tipranks", "equitypandit", "kotak neo", "stocktwits", "linkedin",
                   "fxempire", "the globe and mail motley", "24/7 wall st", "insidermonkey", "insider monkey",
                   "benzinga ratings", "trade brains", "stock market news today")
NOISE = (r"stocks? to (buy|watch|sell)|shares to (buy|watch)|target price|multibagger|should you buy|top picks|"
         r"stock tips|technical (view|picks|analysis)|penny stock|buy or sell|prediction|stocks in focus|"
         r"\blive( updates| blog)?\b|sensex today|nifty today|quiz|horoscope|\bbuzzing stocks\b|stock market today")


# ------------------------------------------------------------------ companies
def companies(sector: str, country: str) -> list[tuple[str, list[str]]]:
    """[(display name, [spellings])]."""
    return [(c.split("|")[0], c.split("|")) for c in SECTORS[sector][2][country][3]]


def all_companies() -> dict[str, tuple[str, str, list[str]]]:
    """{display name: (sector, country, spellings)}."""
    out = {}
    for key in SECTORS:
        for ctry in ("US", "IN"):
            for name, spell in companies(key, ctry):
                out[name] = (key, ctry, spell)
    return out


def _alias_re(alias: str) -> re.Pattern:
    """Short all-caps names (TCS, ITC, GM, L&T) must match in capitals; others ignore case."""
    flags = 0 if (alias.upper() == alias and len(alias) <= 5) or "&" in alias else re.I
    return re.compile(r"(?<![A-Za-z])" + re.escape(alias) + r"(?![A-Za-z])", flags)


# names that are also everyday words: skip them in these phrases
NOT_THE_COMPANY = {
    "Visa": r"h-?1b|immigra|student visa|travel visa|work visa|golden visa|visa (fee|rule|policy|applic|holder|ban)",
    "Target": r"price target|target price|targets? (of|for)|to target|targeted|on target|target (rate|range)",
    "Titan": r"titanic|titans?\b(?! company)",
    "Ford": r"afford",
    "Meta": r"metal|metaverse",
}


def tag_companies(title: str, pool: list[tuple[str, list[str]]]) -> list[str]:
    found = []
    for name, spell in pool:
        if any(_alias_re(a).search(title) for a in spell):
            neg = NOT_THE_COMPANY.get(name)
            if neg and re.search(neg, title, re.I):
                continue
            found.append(name)
    return found


# ------------------------------------------------------------------ news
def _google(query: str, country: str) -> list[dict]:
    lang = "en-IN" if country == "IN" else "en-US"
    r = requests.get("https://news.google.com/rss/search", headers=HEADERS, timeout=15,
                     params={"q": query, "hl": lang, "gl": country, "ceid": f"{country}:en"})
    r.raise_for_status()
    import feedparser

    out = []
    for e in feedparser.parse(r.content).entries[:80]:
        title = _strip_html(e.get("title", ""))
        src = e.get("source")
        source = src.get("title", "") if isinstance(src, dict) else ""
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3]
        if title and e.get("link", "").startswith("http"):
            out.append({"title": title, "link": e["link"], "source": source or "Google News", "when": _parse_date(e)})
    return out


def _rank(items: list[dict], pool, country: str) -> list[dict]:
    now = datetime.now(timezone.utc)
    ranked = []
    for it in items:
        t = it["title"]
        if re.search(NOISE, t, re.I):
            continue
        opinion = bool(re.search(OPINION, t, re.I)) or any(o in it["source"].lower() for o in OPINION_SOURCES)
        if it["when"] and now - it["when"] > timedelta(hours=72):
            continue
        comps = tag_companies(t, pool)
        events = len(set(m.group(0).lower() for m in re.finditer(EVENTS, t, re.I)))
        level0, base = importance(t)
        score = 2 * min(events, 2) + (2 if comps else 0) + (3 if level0 == "Very important" else 1 if level0 == "Important" else 0)
        big = bool(re.search(BIG_EVENTS, t, re.I))
        if opinion:
            level = "Other"            # buy calls and opinion pieces only show under "smaller stories"
        elif big and comps:
            level = "Very important"   # a named company + a big event (results, deal, CEO change, FDA, layoffs...)
        elif (events and comps) or (level0 == "Very important" and (big or events)):
            level = "Important"        # a named company + a real event, or major policy news (RBI, Fed, FDA...)
        else:
            level = "Other"
        score += (3 if big else 0) - (6 if opinion else 0)
        ranked.append({**it, "companies": comps, "score": score, "level": level, "country": country})
    ranked.sort(key=lambda x: (x["score"], x["when"] or datetime(1970, 1, 1, tzinfo=timezone.utc)), reverse=True)
    unique = []
    for it in ranked:
        if not any(_same_story(it["title"], u["title"]) for u in unique):
            unique.append(it)
    return unique


def _fetch_sector(key: str, country: str) -> tuple[list[dict], str | None]:
    _, _, extra, comps = SECTORS[key][2][country]
    names = [c.split("|")[0] for c in comps][:12]
    terms = [f'"{n}"' if " " in n else n for n in names] + [f'"{w}"' for w in extra]
    try:
        raw = _google("(" + " OR ".join(terms) + ") when:2d", country)
    except Exception as e:
        return [], type(e).__name__
    return _rank(raw, companies(key, country), country), None


@st.cache_data(ttl=30 * 60, show_spinner="Collecting sector news…")
def load_all(countries: tuple[str, ...]) -> tuple[dict, list[str]]:
    """{(sector, country): [stories]} for every sector, and the ones that failed."""
    jobs = [(k, c) for k in SECTORS for c in countries]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda kc: _fetch_sector(*kc), jobs))
    data, failed = {}, []
    for (k, c), (items, err) in zip(jobs, results):
        data[(k, c)] = items
        if err:
            failed.append(f"{SECTORS[k][1]} ({COUNTRY_NAME[c]})")
    data["_loaded"] = datetime.now(timezone.utc)
    return data, failed


@st.cache_data(ttl=30 * 60, show_spinner="Finding news about your companies…")
def load_companies(names: tuple[str, ...]) -> list[dict]:
    book = all_companies()

    def one(name):
        key, ctry, spell = book[name]
        try:
            raw = _google(f'"{name}" when:3d', ctry)
        except Exception:
            return []
        return _rank(raw, [(name, spell)], ctry)

    with ThreadPoolExecutor(max_workers=6) as pool:
        lists = list(pool.map(one, names[:10]))
    merged = []
    for lst in lists:
        for it in lst:
            if it["companies"] and not any(_same_story(it["title"], u["title"]) for u in merged):
                merged.append(it)
    merged.sort(key=lambda x: x["when"] or datetime(1970, 1, 1, tzinfo=timezone.utc), reverse=True)
    return merged


def stories(data: dict, key: str, countries, include_other=False) -> list[dict]:
    items = [it for c in countries for it in data.get((key, c), [])]
    items.sort(key=lambda x: (x["level"] == "Very important", x["score"],
                              x["when"] or datetime(1970, 1, 1, tzinfo=timezone.utc)), reverse=True)
    return items if include_other else [x for x in items if x["level"] != "Other"]


# ------------------------------------------------------------------ sector mood
MOOD_TICKERS = tuple(SECTORS[k][2][c][0] for k in SECTORS for c in ("US", "IN"))


def load_mood() -> dict:
    """{ticker: {"1 day %", "1 week %", "Year to date %", "As of"}} for the sector indexes that loaded."""
    try:
        prices, _, _ = load_prices(MOOD_TICKERS, period="1y")
    except Exception:
        return {}
    out = {}
    for t, s in prices.items():
        try:
            if len(s) > 5:
                out[t] = changes(s)
        except Exception:
            pass
    return out


def mood_text(mood: dict, key: str, country: str, short=False) -> str:
    t, label = SECTORS[key][2][country][:2]
    m = mood.get(t)
    flag = COUNTRY_FLAG[country]
    if not m or m["1 day %"] != m["1 day %"]:
        return f"{flag} —" if short else f"{flag} {label}: not available"
    d = m["1 day %"]
    dot = "🟢" if d > 0.05 else "🔴" if d < -0.05 else "⚪"
    return f"{flag} {dot} {d:+.1f}%" if short else f"{flag} {dot} **{label} {d:+.2f}%** today ({m['1 week %']:+.1f}% this week)"


# ------------------------------------------------------------------ AI brief
@st.cache_data(ttl=30 * 60, show_spinner=False)
def sector_brief(sector_name: str, country_label: str, headlines: tuple[str, ...]) -> tuple[str | None, str]:
    from market_chat import ask_any

    prompt = (f"Here are today's most important {sector_name} news headlines for {country_label}:\n"
              + "\n".join(f"- {h}" for h in headlines[:12]) +
              f"\n\nIn 2 or 3 short sentences of plain English, say what is happening in the {sector_name} sector "
              "right now. Name the companies involved. Use 'may' or 'likely' when interpreting. Only use the "
              "headlines above. No investment advice. No bullet points, no heading.")
    return ask_any(prompt, "You are a careful business news editor who writes short, factual summaries.", 300)


def fallback_brief(items: list[dict]) -> str:
    counts = {}
    for it in items:
        for c in it["companies"]:
            counts[c] = counts.get(c, 0) + 1
    top = sorted(counts.items(), key=lambda x: -x[1])[:4]
    n = len(items)
    s = f"{n} important stor{'y' if n == 1 else 'ies'} in the last two days."
    if top:
        s += " Most in the news: " + ", ".join(f"{c} ({k})" for c, k in top) + "."
    return s


# ------------------------------------------------------------------ for the chatbot
SECTOR_WORDS = {
    "tech": r"\btech\b|technology|\bit (sector|stocks|companies|services)\b|software|semiconductor|chip",
    "banks": r"\bbanks?\b|banking|financ|lender|nbfc",
    "pharma": r"pharma|drug|healthcare|health care|hospital|\bfda\b",
    "consumer": r"consumer|retail|fmcg",
    "energy": r"energy|\boil\b|power (sector|companies)|\bgas\b",
    "auto": r"\bautos?\b|car makers?|carmakers?|\bev\b|electric vehicle|vehicle",
    "industrials": r"industrial|infra|defen[cs]e|construction|cement|aerospace",
    "telecom": r"telecom|media|streaming",
    "metals": r"metal|steel|mining|real estate|realty|property",
}


def detect(question: str):
    """(sector keys, countries, company names) a question is about."""
    q = question.lower()
    secs = [k for k, pat in SECTOR_WORDS.items() if re.search(pat, q)]
    ctrs = [c for c, pat in (("IN", r"india|indian|nifty|sensex|nse|bse"), ("US", r"\bus\b|u\.s\.|usa|america|wall street|s&p|nasdaq|dow"))
            if re.search(pat, q)]
    comps = []
    for name, (key, ctry, spell) in all_companies().items():
        if any(_alias_re(a).search(question) for a in spell if len(a) > 2 or a.isupper()):
            comps.append(name)
            secs.append(key) if key not in secs else None
            ctrs.append(ctry) if ctry not in ctrs else None
    return secs[:2], ctrs or ["US", "IN"], comps[:3]


def news_for_chat(question: str) -> tuple[str, list[str]]:
    """Extra lines for the chatbot's data, and the sectors it used."""
    secs, ctrs, comps = detect(question)
    if not secs:
        return "", []
    data, _ = load_all(("US", "IN"))
    lines = []
    for k in secs:
        items = stories(data, k, ctrs)
        if comps:
            items = [it for it in items if set(it["companies"]) & set(comps)] or items
        if not items:
            continue
        lines.append(f"SECTOR NEWS: {SECTORS[k][1]} ({', '.join(COUNTRY_NAME[c] for c in ctrs)}), last 2 days:")
        lines += [f"- {it['title']} ({it['source']}, {ago(it['when'])})" for it in items[:8]]
    return "\n".join(lines), secs


# ------------------------------------------------------------------ page
def _story(it: dict, show_sector: str = ""):
    with st.container(border=True):
        st.markdown(f"**[{it['title']}]({it['link']})**")
        tag = {"Very important": "🔴 Very important", "Important": "🟠 Important"}.get(it["level"], "⚪ Other")
        bits = [tag, f"{COUNTRY_FLAG[it['country']]} {COUNTRY_NAME[it['country']]}"]
        if show_sector:
            bits.append(show_sector)
        bits += [it["source"], ago(it["when"])]
        st.caption(" · ".join(b for b in bits if b))
        if it["companies"]:
            st.markdown(" ".join(f":blue-badge[{c}]" for c in it["companies"]))


def sector_news_view():
    st.caption("The important company and industry news for the USA and India, sector by sector. Updated every 30 "
               "minutes from Google News. The colored number is the sector index's move today.")
    c1, c2 = st.columns([1, 2], vertical_alignment="center")
    where = c1.segmented_control("Country", ["Both", "🇺🇸 USA", "🇮🇳 India"], default="Both", key="sn_country") or "Both"
    countries = {"Both": ["US", "IN"], "🇺🇸 USA": ["US"], "🇮🇳 India": ["IN"]}[where]
    labels = ["🗺️ All sectors", "⭐ My companies"] + [f"{e} {n}" for e, n, _ in SECTORS.values()]
    keys = ["overview", "mine"] + list(SECTORS)
    if st.session_state.get("sn_pick") not in labels:
        st.session_state["sn_pick"] = labels[0]
    pick = st.pills("Sector", labels, key="sn_pick", label_visibility="collapsed") or labels[0]
    view = keys[labels.index(pick)]

    data, failed = load_all(("US", "IN"))
    mood = load_mood()
    if failed and len(failed) >= len(SECTORS):
        st.warning("Sector news couldn't be loaded right now. Please try again in a few minutes.")
        return

    if view == "overview":
        cols = st.columns(3)
        for i, (key, (emoji, name, _)) in enumerate(SECTORS.items()):
            items = stories(data, key, countries)
            with cols[i % 3].container(border=True, height=230):
                st.markdown(f"**{emoji} {name}**")
                st.caption("  ·  ".join(mood_text(mood, key, c, short=True) for c in countries))
                if items:
                    top = items[0]
                    st.markdown(f"[{top['title']}]({top['link']})")
                    st.caption(f"{COUNTRY_FLAG[top['country']]} {top['source']} · {ago(top['when'])} · "
                               f"{len(items)} important stor{'y' if len(items) == 1 else 'ies'}")
                else:
                    st.caption("No big stories in the last two days.")
                st.button("Open →", key=f"sn_open_{key}", type="tertiary",
                          on_click=lambda k=key: st.session_state.update(sn_pick=labels[keys.index(k)]))
        st.caption(f"Updated {ago(data['_loaded'])}. Sector moves come from Yahoo Finance and can be about 15 minutes late. "
                   "News is for information only, not investment advice.")
        return

    if view == "mine":
        book = all_companies()
        st.session_state.setdefault("sn_follow", [])
        follow = st.multiselect(
            "Companies you follow", sorted(book), key="sn_follow", max_selections=10,
            format_func=lambda n: f"{n}  ·  {COUNTRY_FLAG[book[n][1]]} {SECTORS[book[n][0]][1]}",
            placeholder="Pick up to 10 companies, for example Nvidia, Infosys, HDFC Bank")
        if not follow:
            st.info("Pick some companies above to get one feed with only their news.")
            return
        items = load_companies(tuple(sorted(follow)))
        if not items:
            st.info("No news about these companies in the last three days.")
        for it in items[:40]:
            _story(it, SECTORS[book[it["companies"][0]][0]][1] if it["companies"] else "")
        st.caption("Your list is kept while this page is open.")
        return

    emoji, name, _ = SECTORS[view]
    st.subheader(f"{emoji} {name}")
    mcols = st.columns(len(countries))
    for col, c in zip(mcols, countries):
        t, label = SECTORS[view][2][c][:2]
        m = mood.get(t)
        if m and m["1 day %"] == m["1 day %"]:
            col.metric(f"{COUNTRY_FLAG[c]} {label} · today", f"{m['1 day %']:+.2f}%",
                       f"{m['1 week %']:+.1f}% this week", delta_color="normal",
                       help=f"Year to date: {m['Year to date %']:+.1f}% · as of {m['As of']}")
        else:
            col.metric(f"{COUNTRY_FLAG[c]} {label}", "not available")

    show_all = st.toggle("Show smaller stories too", value=False, key="sn_all")
    items = stories(data, view, countries, include_other=show_all)
    if not items:
        st.info("No big stories in this sector in the last two days. Turn on **Show smaller stories too** to see everything.")
        return

    heads = tuple(it["title"] for it in items if it["level"] != "Other")[:12]
    with st.container(border=True):
        st.markdown("**🧠 What's happening**")
        text, who = sector_brief(name, " and ".join(COUNTRY_NAME[c] for c in countries), heads) if heads else (None, "")
        if text:
            st.markdown(text)
            st.caption(f"Written by {who} from the headlines below · may contain mistakes · not investment advice")
        else:
            st.markdown(fallback_brief(items))
            st.caption("Add a free GROQ_API_KEY in Settings → Secrets for an AI summary." if who == "no_key"
                       else "Automatic summary")

    counts = {}
    for it in items:
        for c in it["companies"]:
            counts[c] = counts.get(c, 0) + 1
    chosen = None
    if counts:
        opts = [c for c, _ in sorted(counts.items(), key=lambda x: -x[1])]
        chosen = st.pills("Companies in the news (click one to filter)", opts, key=f"sn_comp_{view}",
                          format_func=lambda c: f"{c} ({counts[c]})")
    shown = [it for it in items if not chosen or chosen in it["companies"]]
    limit = 60 if show_all else 25
    for it in shown[:limit]:
        _story(it)
    if len(shown) > limit:
        st.caption(f"Showing the top {limit} of {len(shown)} stories.")
    if failed:
        st.caption("Some sources didn't answer: " + ", ".join(failed[:4]) + ("…" if len(failed) > 4 else ""))
    st.caption("News is for information only, not investment advice.")
