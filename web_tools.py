"""
Free research tools for the agent (no API keys, no cost)
--------------------------------------------------------
web_search   Wikipedia (background facts) + Google News (anything recent), with links
find_papers  Crossref, the free scholarly database: real papers with DOIs and ready APA citations,
             so students never get made-up sources
calculate    a safe calculator for exact maths and statistics (no code is run, only arithmetic)

Results are cached for 30 minutes so repeated questions don't hit the sites again.
"""

import ast
import html
import math
import operator
import re
import statistics
from datetime import datetime, timezone

import requests
import streamlit as st

UA = {"User-Agent": "DoDifferentThings/1.0 (educational project; github.com/Vamsimuppa/AI-Data-Dashboard)"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", str(s or "")))).strip()


# ================================================================== web search
@st.cache_data(ttl=1800, show_spinner=False)
def wikipedia(query: str, k: int = 3) -> list[dict]:
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=12, params={
        "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": k, "prop": "extracts|info",
        "exintro": 1, "explaintext": 1, "exsentences": 6, "inprop": "url", "format": "json", "formatversion": 2})
    r.raise_for_status()
    pages = sorted(r.json().get("query", {}).get("pages", []), key=lambda p: p.get("index", 99))
    return [{"title": p["title"], "text": _clean(p.get("extract", ""))[:900], "url": p.get("fullurl", ""),
             "source": "Wikipedia"} for p in pages if p.get("extract")]


@st.cache_data(ttl=1800, show_spinner=False)
def news(query: str, k: int = 6, country: str = "US") -> list[dict]:
    import feedparser
    lang = "en-IN" if country == "IN" else "en-US"
    r = requests.get("https://news.google.com/rss/search", headers=UA, timeout=12,
                     params={"q": f"{query} when:14d", "hl": lang, "gl": country, "ceid": f"{country}:en"})
    r.raise_for_status()
    out = []
    for e in feedparser.parse(r.content).entries[:k]:
        title = _clean(e.get("title", ""))
        src = e.get("source")
        source = src.get("title", "") if isinstance(src, dict) else ""
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3]
        when = ""
        if e.get("published_parsed"):
            when = datetime(*e.published_parsed[:6], tzinfo=timezone.utc).strftime("%b %-d, %Y")
        if title and str(e.get("link", "")).startswith("http"):
            out.append({"title": title, "text": "", "url": e["link"], "source": source or "Google News", "date": when})
    return out


def web_search(query: str, recent: bool = False) -> tuple[str, list[dict]]:
    """(text for the AI, sources). Wikipedia for background; Google News when recent or as a top-up."""
    results, errors = [], []
    if not recent:
        try:
            results += wikipedia(query)
        except Exception as e:
            errors.append(f"Wikipedia ({type(e).__name__})")
    if recent or len(results) < 2:
        try:
            results += news(query)
        except Exception as e:
            errors.append(f"news ({type(e).__name__})")
    if not results:
        return ("ERROR: no web results" + (f": {', '.join(errors)} unavailable" if errors else "") +
                ". Say you couldn't find it online."), []
    lines = []
    for i, r in enumerate(results, 1):
        meta = r["source"] + (f", {r['date']}" if r.get("date") else "")
        lines.append(f"[{i}] {r['title']} ({meta}) {r['url']}\n{r['text']}".rstrip())
    return ("Web results. Cite them as markdown links like [title](url):\n" + "\n\n".join(lines)), results


# ================================================================== research papers
def _apa_authors(authors: list[dict]) -> str:
    names = []
    for a in authors[:20]:
        fam = a.get("family") or a.get("name") or ""
        giv = " ".join(f"{p[0]}." for p in re.split(r"[\s\-]+", a.get("given", "")) if p)
        if fam:
            names.append(f"{fam}, {giv}".strip(", "))
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + ", & " + names[-1]


def apa(p: dict) -> str:
    """APA 7 style reference from Crossref metadata."""
    auth = _apa_authors(p["authors"])
    year = f"({p['year']})" if p["year"] else "(n.d.)"
    parts = [f"{auth} {year}." if auth else f"{p['title']}. {year}."]
    if auth:
        parts.append(f"{p['title']}.")
    if p["journal"]:
        vol = f", {p['volume']}" if p.get("volume") else ""
        iss = f"({p['issue']})" if p.get("issue") else ""
        pg = f", {p['page']}" if p.get("page") else ""
        parts.append(f"*{p['journal']}*{vol}{iss}{pg}.")
    parts.append(f"https://doi.org/{p['doi']}")
    return " ".join(parts)


@st.cache_data(ttl=3600, show_spinner=False)
def _terms(text: str) -> set[str]:
    stop = {"the", "and", "for", "with", "from", "into", "how", "what", "why", "does", "affect", "effect", "effects",
            "impact", "study", "studies", "research", "paper", "papers", "recent", "about", "on", "of", "in", "a", "an",
            "to", "its", "their", "role"}
    return {w[:6] for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in stop}


def find_papers(query: str, k: int = 5, since: int | None = None) -> list[dict]:
    """Real journal articles, ranked by how well the title matches the topic, how often they're cited, and relevance."""
    flt = "type:journal-article" + (f",from-pub-date:{since}" if since else "")
    r = requests.get("https://api.crossref.org/works", headers=UA, timeout=20, params={
        "query.bibliographic": query, "rows": 40, "filter": flt, "sort": "relevance",
        "select": "DOI,title,author,issued,container-title,volume,issue,page,is-referenced-by-count,type"})
    r.raise_for_status()
    want = _terms(query)
    pool = []
    for idx, it in enumerate(r.json().get("message", {}).get("items", [])):
        title = _clean((it.get("title") or [""])[0])
        journal = _clean((it.get("container-title") or [""])[0])
        people = [a for a in it.get("author", []) if a.get("given") and a.get("family")]
        if not title or not it.get("DOI") or not journal or not people or len(title.split()) < 4:
            continue                       # skip items with no real authors or journal (often not real papers)
        overlap = len(want & _terms(title)) / max(1, len(want))
        if overlap == 0:
            continue
        cited = it.get("is-referenced-by-count", 0) or 0
        parts = (it.get("issued", {}).get("date-parts") or [[None]])[0]
        score = 3 * overlap + 0.8 * math.log1p(cited) + (40 - idx) / 40
        pool.append((score, {"title": title, "doi": it["DOI"], "authors": people,
                             "year": parts[0] if parts and parts[0] else None, "journal": journal,
                             "volume": it.get("volume", ""), "issue": it.get("issue", ""), "page": it.get("page", ""),
                             "cited": cited}))
    out = [p for _, p in sorted(pool, key=lambda x: -x[0])[:k]]
    for p in out:
        p["apa"] = apa(p)
        p["url"] = f"https://doi.org/{p['doi']}"
    return out


# ================================================================== safe calculator
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {
    "sqrt": math.sqrt, "log": math.log, "ln": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "radians": math.radians, "degrees": math.degrees, "factorial": math.factorial, "comb": math.comb,
    "perm": math.perm, "abs": abs, "round": round, "min": min, "max": max, "sum": sum, "len": len,
    "floor": math.floor, "ceil": math.ceil, "mean": statistics.mean, "median": statistics.median,
    "mode": statistics.mode, "stdev": statistics.stdev, "pstdev": statistics.pstdev,
    "variance": statistics.variance, "pvariance": statistics.pvariance,
    "pct_change": lambda old, new: (new - old) / abs(old) * 100,
    "cagr": lambda start, end, years: ((end / start) ** (1 / years) - 1) * 100,
    "compound": lambda principal, rate_pct, years, per_year=1: principal * (1 + rate_pct / 100 / per_year) ** (per_year * years),
    "loan_payment": lambda principal, rate_pct, years, per_year=12: (
        principal / (years * per_year) if rate_pct == 0 else
        principal * (rate_pct / 100 / per_year) / (1 - (1 + rate_pct / 100 / per_year) ** (-years * per_year))),
    "zscore": lambda x, mu, sd: (x - mu) / sd,
    "normal_cdf": lambda z: 0.5 * (1 + math.erf(z / math.sqrt(2))),
}
_CONST = {"pi": math.pi, "e": math.e}


def _eval(node, depth=0):
    if depth > 60:
        raise ValueError("expression too complex")
    if isinstance(node, ast.Expression):
        return _eval(node.body, depth + 1)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONST:
        return _CONST[node.id]
    if isinstance(node, (ast.List, ast.Tuple)):
        if len(node.elts) > 10000:
            raise ValueError("list too long")
        return [_eval(x, depth + 1) for x in node.elts]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand, depth + 1))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = _eval(node.left, depth + 1), _eval(node.right, depth + 1)
        if isinstance(node.op, ast.Pow) and (abs(b) > 1000 or (abs(a) > 1e6 and abs(b) > 50)):
            raise ValueError("power too large")
        return _OPS[type(node.op)](a, b)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        args = [_eval(a, depth + 1) for a in node.args]
        if node.func.id in ("factorial", "comb", "perm") and any(isinstance(a, (int, float)) and a > 500 for a in args):
            raise ValueError("number too large")
        return _FUNCS[node.func.id](*args)
    raise ValueError(f"not allowed: {ast.dump(node)[:40]}")


def calculate(expression: str):
    """Evaluate arithmetic and statistics safely. Only numbers, lists, + - * / ** % and the functions above."""
    expr = str(expression).strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%(?!\s*[\d(.])", r"(\1/100)", expr)   # 5% -> (5/100); 10 % 3 stays modulo
    if len(expr) > 2000:
        raise ValueError("expression too long")
    value = _eval(ast.parse(expr, mode="eval"))
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("the result is not a finite number")
        value = round(value, 10)
    return value


FUNC_HELP = ("+ - * / ** %, sqrt, log/ln, exp, round, min, max, sum, mean, median, stdev, variance, factorial, comb, "
             "pct_change(old, new), cagr(start, end, years), compound(principal, rate_pct, years, per_year), "
             "loan_payment(principal, rate_pct, years, per_year=12), zscore(x, mean, sd), normal_cdf(z)")
