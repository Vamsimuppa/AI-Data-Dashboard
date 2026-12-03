"""
fed_decoder.py
--------------
Compares each Fed (FOMC) statement with the one before it, word by word, and explains
what changed in plain English.

Statements come straight from federalreserve.gov. Each one lives at
https://www.federalreserve.gov/newsevents/pressreleases/monetaryYYYYMMDDa.htm
where YYYYMMDD is the decision day.
"""

import difflib
import html
import re
from datetime import date

import requests
import streamlit as st

from ai_helper import ask_ai

HEADERS = {"User-Agent": "Mozilla/5.0 (DoDifferentThings Fed Decoder)"}
URL = "https://www.federalreserve.gov/newsevents/pressreleases/monetary{}a.htm"

# Decision days (the second day of each meeting). Source: federalreserve.gov FOMC calendars.
DECISION_DAYS = [
    "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17",
    "2025-10-29", "2025-12-10",
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16",
    "2026-10-28", "2026-12-09",
    "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15",
    "2027-11-17",  # Oct 26-27, 2027 is a strategy meeting with no policy decision
]

STOP_AT = ("for media inquiries", "implementation note", "last update", "related information",
           "board of governors of the federal reserve system")


def statement_url(day: str) -> str:
    return URL.format(day.replace("-", ""))


def extract_statement(page_html: str) -> list[str]:
    """Pull the statement paragraphs out of a Fed press-release page."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(page_html, "html.parser")
    root = soup.find(id="article") or soup
    paras = [re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip() for p in root.find_all("p")]
    paras = [p for p in paras if p]
    # start at the first real paragraph of the statement
    # Newer statements open with "The Federal Open Market Committee approved the following
    # statement for release by a 10 – 2 vote:"; older ones start with the economy paragraph.
    start = next((i for i, p in enumerate(paras) if "approved the following statement" in p), None)
    if start is None:
        start = next((i for i, p in enumerate(paras)
                      if len(p) > 120 and ("Committee" in p or "indicators" in p.lower())), 0)
    out, seen_vote = [], False
    for p in paras[start:]:
        if p.lower().startswith(STOP_AT):
            break
        # after the vote paragraph, only a dissent line can still belong to the statement
        if seen_vote and not (p.startswith("Voting against") or "preferred" in p):
            break
        out.append(p)
        if p.startswith("Voting for"):
            seen_vote = True
    return out


@st.cache_data(ttl=10 * 60, show_spinner="Reading the Fed statement...")
def fetch_statement(day: str):
    """Returns (paragraphs, error). An empty list with an error when it isn't published yet."""
    if date.fromisoformat(day) > date.today():
        return [], "not_yet"
    try:
        r = requests.get(statement_url(day), headers=HEADERS, timeout=15)
        if r.status_code == 404:
            return [], "not_yet"
        r.raise_for_status()
        # The Fed's pages are UTF-8; decoding them as Latin-1 turns "–" into "â€“"
        paras = extract_statement(r.content.decode("utf-8", errors="replace"))
        return (paras, None) if paras else ([], "unreadable")
    except Exception as e:
        return [], f"error: {type(e).__name__}"


# ------------------------------------------------------------------ reading a statement
FRACTIONS = {"1/4": 0.25, "1/2": 0.5, "3/4": 0.75}


def _to_num(txt: str) -> float:
    txt = txt.strip()
    m = re.match(r"(\d+)(?:-(\d/\d))?$", txt)
    if m:
        return int(m.group(1)) + FRACTIONS.get(m.group(2) or "", 0)
    m = re.match(r"(\d/\d)$", txt)
    return FRACTIONS.get(m.group(1), 0.0) if m else float("nan")


def read_decision(paras: list[str]) -> dict:
    """Pick out the rate range, the action and the vote from a statement."""
    text = " ".join(paras)
    info = {"low": None, "high": None, "action": "unknown", "for": None, "against": [], "dissent": "",
            "against_n": 0}
    m = re.search(r"target range for the federal funds rate (?:by [\d\-/]+ percentage point )?"
                  r"(?:at|to) ([\d\-/]+) to ([\d\-/]+) percent", text)
    if m:
        info["low"], info["high"] = _to_num(m.group(1)), _to_num(m.group(2))
    low = text.lower()
    if re.search(r"decided to (raise|increase)", low):
        info["action"] = "raised"
    elif re.search(r"decided to (lower|reduce|cut)", low):
        info["action"] = "lowered"
    elif re.search(r"decided to maintain", low):
        info["action"] = "held"
    def names(chunk: str) -> list[str]:
        found = []
        for part in re.split(r";\s*", chunk.strip().rstrip(".")):
            part = re.sub(r"^and\s+", "", part.strip())
            who = part.split(", who ")[0]
            who = re.sub(r",\s*(Chair|Vice Chair)$", "", who)
            if ";" in chunk:
                found.append(who.strip())
            else:
                found += [n.strip() for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", who) if n.strip()]
        return [n for n in found if n]

    vf = re.search(r"Voting for (?:the|this) (?:monetary policy )?action (?:was|were) (.+?)(?=\s+Voting against|\Z)", text)
    if vf:
        info["for"] = len(names(vf.group(1)))
    # newer format: "...approved the following statement for release by a 10 – 2 vote"
    vc = re.search(r"by an? (\d+)\s*[–—-]\s*(\d+) vote", text)
    if vc:
        info["for"], info["against_n"] = int(vc.group(1)), int(vc.group(2))
    elif re.search(r"by a unanimous vote|unanimously", text):
        info["against_n"] = 0
    va = re.search(r"Voting against (?:the|this) (?:monetary policy )?action (?:was|were) (.+?)\Z", text)
    if va:
        info["against"] = names(va.group(1))
        why = re.findall(r"who (preferred[^;]*?)(?:;|\.(?:\s|$)|$)", va.group(1))
        info["dissent"] = "; ".join(w.strip() for w in why)
        info["against_n"] = max(info["against_n"], len(info["against"]))
    return info


def rate_text(info: dict) -> str:
    def f(x):
        return f"{x:.2f}%"
    if info["low"] is None:
        return "not found"
    return f"{f(info['low'])} – {f(info['high'])}"


# ------------------------------------------------------------------ comparing
# see-through colors, so they look right on both light and dark backgrounds
DEL_STYLE = ("background:rgba(229,72,77,0.16);color:#e5484d;text-decoration:line-through;"
             "padding:0 3px;border-radius:3px")
INS_STYLE = ("background:rgba(48,164,108,0.18);color:#30a46c;text-decoration:none;font-weight:600;"
             "padding:0 3px;border-radius:3px")


def list_changes(old: list[str], new: list[str]) -> list[dict]:
    """
    Every change as a plain "Before -> Now" pair, for people who don't want to read
    marked-up text. Changes only 1-2 words apart are joined into one phrase.
    """
    out = []
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        olds, news = old[i1:i2], new[j1:j2]
        for k in range(max(len(olds), len(news))):
            o = olds[k] if k < len(olds) else ""
            n = news[k] if k < len(news) else ""
            if not o:
                out.append({"Type": "New paragraph", "Before": "", "Now": n})
                continue
            if not n:
                out.append({"Type": "Removed paragraph", "Before": o, "Now": ""})
                continue
            a, b = o.split(), n.split()
            ops = [x for x in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
                   if x[0] != "equal"]
            groups = []
            for x in ops:
                if groups and x[1] - groups[-1][2] <= 2 and x[3] - groups[-1][4] <= 2:
                    groups[-1] = (groups[-1][0], groups[-1][1], x[2], groups[-1][3], x[4])
                else:
                    groups.append(x)
            for _, a1, a2, b1, b2 in groups:
                out.append({"Type": "Changed wording", "Before": " ".join(a[a1:a2]),
                            "Now": " ".join(b[b1:b2])})
    return out


def word_diff_html(old: str, new: str) -> str:
    """Words removed in red strike-through, words added in green."""
    a, b = old.split(), new.split()
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.append(html.escape(" ".join(a[i1:i2])))
        if op in ("delete", "replace"):
            out.append(f'<del style="{DEL_STYLE}">' + html.escape(" ".join(a[i1:i2])) + "</del>")
        if op in ("insert", "replace"):
            out.append(f'<ins style="{INS_STYLE}">' + html.escape(" ".join(b[j1:j2])) + "</ins>")
    return " ".join(out)


def compare_statements(old: list[str], new: list[str]):
    """
    Returns (paragraph_rows, stats). Each row: {"html", "changed", "kind"}.
    Paragraphs are matched in order so a new or dropped paragraph shows clearly.
    """
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    rows, added_words, removed_words = [], 0, 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            rows += [{"html": html.escape(p), "changed": False, "kind": "same"} for p in new[j1:j2]]
            continue
        olds, news = old[i1:i2], new[j1:j2]
        for k in range(max(len(olds), len(news))):
            o = olds[k] if k < len(olds) else ""
            n = news[k] if k < len(news) else ""
            ws = difflib.SequenceMatcher(None, o.split(), n.split(), autojunk=False)
            for tag, a1, a2, b1, b2 in ws.get_opcodes():
                if tag in ("delete", "replace"):
                    removed_words += a2 - a1
                if tag in ("insert", "replace"):
                    added_words += b2 - b1
            kind = "new paragraph" if not o else "removed paragraph" if not n else "edited"
            rows.append({"html": word_diff_html(o, n), "changed": True, "kind": kind})
    total = max(len(" ".join(new).split()), 1)
    similarity = difflib.SequenceMatcher(None, " ".join(old).split(), " ".join(new).split(),
                                         autojunk=False).ratio() * 100
    return rows, {"added": added_words, "removed": removed_words, "words": total,
                  "similarity": similarity, "changed_paras": sum(r["changed"] for r in rows)}


# ------------------------------------------------------------------ explaining
def explain(old_day, new_day, old_paras, new_paras, old_info, new_info, stats, api_key):
    """Plain-English explanation: AI when a key is set, otherwise built from the facts."""
    prompt = (
        "You explain Federal Reserve statements to everyday readers. Compare the PREVIOUS and "
        "the NEW FOMC statement below. In under 180 words: 1) one headline sentence on the "
        "decision; 2) 3-5 bullets, each naming a specific wording change and what it likely "
        "signals (more worried about inflation, more confident about jobs, and so on); 3) one "
        "line on what to watch next. Quote only short phrases. Say 'may' or 'likely' when "
        "interpreting. No investment advice.\n\n"
        f"PREVIOUS ({old_day}):\n" + "\n\n".join(old_paras) +
        f"\n\nNEW ({new_day}):\n" + "\n\n".join(new_paras))
    text, error = ask_ai(prompt, api_key, max_tokens=700)
    if text:
        return text, "Explained by AI"

    lines = []
    act = new_info["action"]
    rng = rate_text(new_info)
    if act in ("raised", "lowered"):
        lines.append(f"**The Fed {act} its interest rate** to a range of **{rng}**.")
    elif act == "held":
        lines.append(f"**The Fed kept its interest rate the same**, at **{rng}**.")
    else:
        lines.append(f"The target range in this statement is **{rng}**.")
    if new_info["against"]:
        who = ", ".join(new_info["against"])
        pref = f" They {new_info['dissent'].replace('preferred', 'wanted')}." if new_info["dissent"] else ""
        lines.append(f"- **Not everyone agreed:** {len(new_info['against'])} voted against ({who}).{pref}")
    elif new_info["for"]:
        lines.append(f"- **Everyone agreed:** all {new_info['for']} voting members voted for it.")
    if old_info["against"] and not new_info["against"]:
        lines.append("- Last time some members disagreed; this time the vote was united.")
    lines.append(f"- **{stats['changed_paras']} paragraph(s) changed**: {stats['added']} words added, "
                 f"{stats['removed']} removed. The statement is {stats['similarity']:.0f}% the same as last time.")
    watch = {"held": "Watch whether the next statement keeps this wording or starts hinting at a move.",
             "raised": "Watch for hints about whether more increases are coming.",
             "lowered": "Watch for hints about whether more cuts are coming."}.get(act, "")
    if watch:
        lines.append(f"- {watch}")
    return "\n".join(lines), "Automatic summary · add an Anthropic API key in the sidebar for a fuller explanation"
