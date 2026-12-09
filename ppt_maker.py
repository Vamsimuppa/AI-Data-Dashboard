"""
Slides page
-----------
1. Slide Maker: type a topic -> a free open-source AI model writes the slides -> a real
   PowerPoint file (.pptx) with speaker notes. Optional: add a data file and it adds
   chart slides with real numbers (native PowerPoint charts you can edit).
2. My Tableau dashboard: the owner's Tableau Public dashboard, live on the page.

The chatbot on Home sends "make a presentation on ..." requests here.
"""

import html
import io
import json
import re
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

MAX_DECKS = 6                     # per visitor, per visit: keeps the free AI plan free
AUDIENCES = ["Managers / leadership", "My team", "Clients", "Students / class", "Interview panel"]
TYPES = ("bullets", "steps", "compare", "idea")

THEMES = {
    "Midnight": dict(bg="0F172A", panel="1E293B", title="F8FAFC", text="CBD5E1", accent="2DD4BF",
                     accent2="F59E0B", muted="64748B", font="Calibri"),
    "Clean": dict(bg="FFFFFF", panel="F1F5F9", title="0F172A", text="334155", accent="2563EB",
                  accent2="F97316", muted="94A3B8", font="Calibri"),
    "Warm": dict(bg="FBF7F0", panel="F1E8DA", title="3B2A1E", text="5B4636", accent="C2410C",
                 accent2="0F766E", muted="A8977F", font="Georgia"),
}


# ================================================================== the outline
def _fallback(topic: str, n: int) -> dict:
    """A skeleton deck for when no AI is available. Every point says what to add."""
    base = [
        {"type": "bullets", "title": f"Why {topic} matters",
         "bullets": ["Add the main reason this matters to your audience",
                     "Add one fact or example you can back up", "Add what happens if nothing changes"]},
        {"type": "bullets", "title": "Where we are today",
         "bullets": ["Describe the current situation", "Name the biggest problem", "Who is affected"]},
        {"type": "compare", "title": "Today vs. where we want to be", "left_title": "Today",
         "left": ["Add a pain point", "Add another"], "right_title": "Goal",
         "right": ["Add the better outcome", "Add another"]},
        {"type": "steps", "title": "How we get there",
         "steps": ["Step one: what and who", "Step two", "Step three", "Step four"]},
        {"type": "idea", "title": "The one thing to remember",
         "statement": f"Write the single sentence you want people to remember about {topic}."},
        {"type": "bullets", "title": "Risks and how we handle them",
         "bullets": ["Add a risk and its fix", "Add another"]},
    ]
    slides = (base * 2)[:max(3, n - 2)]
    return {"title": topic.strip().title() if topic.islower() else topic.strip(),
            "subtitle": "Draft outline: replace the guide text with your points",
            "slides": slides, "takeaways": ["Add your first takeaway", "Add your second takeaway",
                                            "Add the decision or next step you need"]}


def _json_block(text: str):
    text = re.sub(r"```(?:json)?", "", text)
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        return json.loads(text[a:b + 1])
    except Exception:
        return None


def _clean(x, limit=170) -> str:
    x = re.sub(r"\s+", " ", str(x or "")).strip().strip("*").strip()
    return x[:limit].rstrip() + ("…" if len(x) > limit else "")


def _strs(v, k=6, limit=170) -> list[str]:
    return [_clean(s, limit) for s in (v if isinstance(v, list) else []) if _clean(s)][:k]


def normalise(d: dict, topic: str, n: int) -> dict:
    """Make whatever the AI sent safe to build: known types, short text, sane counts."""
    out = {"title": _clean(d.get("title") or topic, 90), "subtitle": _clean(d.get("subtitle"), 140),
           "slides": [], "takeaways": _strs(d.get("takeaways"), 4)}
    for s in d.get("slides") or []:
        if not isinstance(s, dict):
            continue
        t = str(s.get("type", "bullets")).lower()
        t = t if t in TYPES else "bullets"
        sl = {"type": t, "title": _clean(s.get("title"), 90), "notes": _clean(s.get("notes"), 900)}
        if t == "bullets":
            sl["bullets"] = _strs(s.get("bullets"), 5)
        elif t == "steps":
            sl["steps"] = _strs(s.get("steps") or s.get("bullets"), 5, 120)
        elif t == "compare":
            sl.update(left_title=_clean(s.get("left_title"), 40) or "Before",
                      right_title=_clean(s.get("right_title"), 40) or "After",
                      left=_strs(s.get("left"), 4, 110), right=_strs(s.get("right"), 4, 110))
        else:
            sl["statement"] = _clean(s.get("statement") or (s.get("bullets") or [""])[0], 200)
        if sl["title"] and any(sl.get(k) for k in ("bullets", "steps", "left", "right", "statement")):
            out["slides"].append(sl)
    out["slides"] = out["slides"][:max(3, n - 2)]
    if not out["slides"]:
        return _fallback(topic, n)
    return out


def write_outline(topic: str, audience: str, n: int, facts: str = "") -> tuple[dict, str]:
    """(outline, who wrote it). n counts every slide, including title and closing."""
    from market_chat import ask_any
    body = n - 2
    system = ("You are a senior business analyst who writes clear, persuasive presentation decks. "
              "You answer with JSON only, no other text.")
    prompt = f"""Write a {n}-slide presentation.
TOPIC: {topic}
AUDIENCE: {audience}

Return JSON exactly in this shape:
{{"title": "...", "subtitle": "one line",
  "slides": [ {body} slide objects ],
  "takeaways": ["3 short takeaways or next steps"]}}

Each slide object is ONE of these:
{{"type":"bullets","title":"...","bullets":["3-5 points, max 18 words each"],"notes":"what to say"}}
{{"type":"steps","title":"...","steps":["3-5 steps, 'Name: short detail'"],"notes":"..."}}
{{"type":"compare","title":"...","left_title":"...","left":["2-4 points"],"right_title":"...","right":["2-4 points"],"notes":"..."}}
{{"type":"idea","title":"...","statement":"one memorable sentence","notes":"..."}}

Rules:
- Exactly {body} slides in "slides". Mix the types; use "idea" at most once.
- Slide titles state the point (e.g. "Manual reports cost us 2 days a month"), not just a label.
- Speaker notes: 2-4 natural sentences the presenter can say.
- Write for the audience: managers want impact and decisions, students want clear explanations.
- Do NOT invent statistics, survey results, quotes or company names. Use a number only if it is in DATA FACTS below.
{('DATA FACTS (real, computed from the uploaded file):' + chr(10) + facts) if facts else 'There is no data file.'}
"""
    text, who = ask_any(prompt, system, max_tokens=3000)
    d = _json_block(text) if text else None
    if not d:
        return _fallback(topic, n), ("" if text is None else "fallback")
    return normalise(d, topic, n), who


# ================================================================== outline <-> editable text
def to_text(o: dict) -> str:
    lines = [f"TITLE: {o['title']}", f"SUBTITLE: {o.get('subtitle', '')}", ""]
    for s in o["slides"]:
        lines.append(f"## {s['title']} [{s['type']}]")
        if s["type"] == "bullets":
            lines += [f"- {b}" for b in s["bullets"]]
        elif s["type"] == "steps":
            lines += [f"- {b}" for b in s["steps"]]
        elif s["type"] == "compare":
            lines += [f"Left: {s['left_title']}"] + [f"- {b}" for b in s["left"]]
            lines += [f"Right: {s['right_title']}"] + [f"- {b}" for b in s["right"]]
        else:
            lines.append(f"- {s['statement']}")
        if s.get("notes"):
            lines.append(f"Notes: {s['notes']}")
        lines.append("")
    lines.append("## Key takeaways [closing]")
    lines += [f"- {t}" for t in o.get("takeaways", [])]
    return "\n".join(lines)


def from_text(text: str) -> dict:
    o = {"title": "", "subtitle": "", "slides": [], "takeaways": []}
    cur, side = None, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        up = line.upper()
        if up.startswith("TITLE:"):
            o["title"] = line[6:].strip()
        elif up.startswith("SUBTITLE:"):
            o["subtitle"] = line[9:].strip()
        elif line.startswith("#"):
            m = re.match(r"#+\s*(.*?)\s*(?:\[(\w+)\])?\s*$", line)
            title, kind = m.group(1), (m.group(2) or "bullets").lower()
            if kind == "closing":
                cur = "closing"
                continue
            kind = kind if kind in TYPES else "bullets"
            cur = {"type": kind, "title": title, "notes": "", "bullets": [], "steps": [], "left": [],
                   "right": [], "left_title": "Before", "right_title": "After", "statement": ""}
            o["slides"].append(cur)
            side = None
        elif cur is None:
            continue
        elif up.startswith("NOTES:") and isinstance(cur, dict):
            cur["notes"] = line[6:].strip()
        elif up.startswith("LEFT:") and isinstance(cur, dict):
            cur["left_title"], side = line[5:].strip(), "left"
        elif up.startswith("RIGHT:") and isinstance(cur, dict):
            cur["right_title"], side = line[6:].strip(), "right"
        else:
            item = re.sub(r"^[-*•]\s*", "", line)
            if cur == "closing":
                o["takeaways"].append(item)
            elif cur["type"] == "compare":
                cur[side or "left"].append(item)
            elif cur["type"] == "steps":
                cur["steps"].append(item)
            elif cur["type"] == "idea":
                cur["statement"] = (cur["statement"] + " " + item).strip()
            else:
                cur["bullets"].append(item)
    return normalise(o, o["title"] or "My presentation", len(o["slides"]) + 2 or 5)


# ================================================================== a data file -> real facts and charts
MEASURE_ORDER = ["revenue", "sales", "amount", "total", "profit", "value", "spend", "cost", "price", "qty|quantity|units"]
GROUP_ORDER = ["category", "segment", "region", "department", "channel", "product", "type", "country", "state",
               "city", "team"]


def _money(name: str) -> bool:
    return bool(re.search(r"revenue|sales|amount|profit|price|cost|spend|value", name, re.I))


def _fmt(v: float, money: bool) -> str:
    a = abs(v)
    s = f"{v / 1e6:,.1f}M" if a >= 1e6 else f"{v / 1e3:,.1f}K" if a >= 1e4 else f"{v:,.0f}"
    return ("$" + s) if money else s


def data_story(df: pd.DataFrame, name: str) -> dict:
    """Pick a measure, a grouping and a date column; work out real facts and chart data."""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    nums = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and df[c].notna().mean() > 0.6
            and not re.search(r"(^|_| )id$|key$|zip|phone|year", c, re.I)]
    if not nums:
        return {}
    measure = next((c for w in MEASURE_ORDER for c in nums if re.search(w, c, re.I)), nums[0])
    money = _money(measure)
    texts = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])
             and not pd.api.types.is_datetime64_any_dtype(df[c])
             and 2 <= df[c].nunique() <= 30 and df[c].notna().mean() > 0.6]
    group = next((c for w in GROUP_ORDER for c in texts if re.search(w, c, re.I)), texts[0] if texts else None)
    when = None
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            when = c
            break
        if not pd.api.types.is_numeric_dtype(df[c]) and re.search(r"date|month|time|day|period", c, re.I):
            parsed = pd.to_datetime(df[c], errors="coerce")
            if parsed.notna().mean() > 0.8:
                df[c], when = parsed, c
                break

    total = float(df[measure].sum())
    out = {"name": name, "measure": measure, "money": money, "rows": len(df), "facts": [], "charts": []}
    out["facts"].append(f"The file has {len(df):,} rows. Total {measure}: {_fmt(total, money)}.")
    if group:
        g = df.groupby(group)[measure].sum().sort_values(ascending=False).head(8)
        top, share = g.index[0], (g.iloc[0] / total * 100 if total else 0)
        out["facts"].append(f"Largest {group}: {top} with {_fmt(g.iloc[0], money)} ({share:.0f}% of the total).")
        if len(g) > 1:
            out["facts"].append(f"Smallest of the top {len(g)} {group} values: {g.index[-1]} "
                                f"with {_fmt(g.iloc[-1], money)}.")
        out["charts"].append({"kind": "bar", "title": f"{top} leads {measure.lower()} with {share:.0f}% of the total",
                              "labels": [str(x) for x in g.index], "values": [float(v) for v in g.values],
                              "note": f"{measure} by {group}, top {len(g)}. Source: {name}."})
    if when:
        m = (df.dropna(subset=[when]).set_index(when)[measure].resample("MS").sum())
        m = m[m.index.notna()]
        if len(m) >= 3:
            # leave out a last month that is clearly only partly there
            first, last = float(m.iloc[0]), float(m.iloc[-1])
            best = m.idxmax()
            change = (last - first) / abs(first) * 100 if first else 0
            out["facts"].append(f"Monthly {measure}: {_fmt(first, money)} in {m.index[0]:%b %Y}, "
                                f"{_fmt(last, money)} in {m.index[-1]:%b %Y} ({change:+.0f}%). "
                                f"Best month: {best:%b %Y} ({_fmt(float(m.max()), money)}).")
            word = "grew" if change > 5 else "fell" if change < -5 else "held steady"
            out["charts"].append({"kind": "line", "title": f"Monthly {measure.lower()} {word}"
                                  + (f" {abs(change):.0f}%" if word != "held steady" else "")
                                  + f", peaking in {best:%b %Y}",
                                  "labels": [f"{d:%b %y}" for d in m.index], "values": [float(v) for v in m.values],
                                  "note": f"{measure} per month. Source: {name}."})
    return out


# ================================================================== building the .pptx
def _rgb(h):
    return RGBColor.from_string(h)


def _box(slide, x, y, w, h, color, shape=MSO_SHAPE.RECTANGLE):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    s.fill.solid()
    s.fill.fore_color.rgb = _rgb(color)
    s.line.fill.background()
    s.shadow.inherit = False
    return s


def _text(slide, x, y, w, h, text, size, color, font, bold=False, align=PP_ALIGN.LEFT,
          anchor=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for m in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, m, Emu(0))
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    r.font.size, r.font.bold, r.font.name = Pt(size), bold, font
    r.font.color.rgb = _rgb(color)
    return tf


def _points(slide, x, y, w, h, items, th, size=20, marker="■", anchor=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for m in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, m, Emu(0))
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(size * 0.7)
        a = p.add_run()
        a.text = marker + "  "
        a.font.size, a.font.name = Pt(size * 0.55), th["font"]
        a.font.color.rgb = _rgb(th["accent"])
        r = p.add_run()
        r.text = item
        r.font.size, r.font.name = Pt(size), th["font"]
        r.font.color.rgb = _rgb(th["text"])


def _fit(items: list[str], big=22, small=16) -> int:
    chars = sum(len(i) for i in items)
    return big if chars < 220 else 20 if chars < 330 else 18 if chars < 450 else small


def _frame(prs, th, title, num, deck):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = _rgb(th["bg"])
    _box(s, 0.6, 0.55, 0.12, 0.75, th["accent"])
    _text(s, 0.95, 0.45, 11.6, 1.0, title, 30 if len(title) < 55 else 25, th["title"], th["font"], bold=True,
          anchor=MSO_ANCHOR.MIDDLE)
    _text(s, 0.6, 6.95, 9, 0.3, deck, 10, th["muted"], th["font"])
    _text(s, 11.7, 6.95, 1.0, 0.3, str(num), 10, th["muted"], th["font"], align=PP_ALIGN.RIGHT)
    return s


def _notes(slide, text):
    if text:
        slide.notes_slide.notes_text_frame.text = text


def _chart(slide, c, th):
    data = CategoryChartData()
    data.categories = c["labels"]
    data.add_series(c.get("series", "Value"), c["values"])
    kind = XL_CHART_TYPE.BAR_CLUSTERED if c["kind"] == "bar" else XL_CHART_TYPE.LINE_MARKERS
    if c["kind"] == "bar":    # biggest at the top
        data = CategoryChartData()
        data.categories = list(reversed(c["labels"]))
        data.add_series("Value", list(reversed(c["values"])))
    gf = slide.shapes.add_chart(kind, Inches(0.8), Inches(1.6), Inches(11.7), Inches(4.9), data)
    ch = gf.chart
    ch.has_title = False
    ch.has_legend = False
    ch.font.size, ch.font.name = Pt(12), th["font"]
    ch.font.color.rgb = _rgb(th["text"])
    plot = ch.plots[0]
    ser = plot.series[0]
    money = c.get("money")
    fmt = '"$"#,##0' if money else "#,##0"
    if c["kind"] == "bar":
        plot.gap_width = 60
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = _rgb(th["accent"])
        plot.has_data_labels = True
        dl = plot.data_labels
        dl.number_format, dl.number_format_is_linked = fmt, False
        dl.position = XL_LABEL_POSITION.OUTSIDE_END
        dl.font.size = Pt(12)
        dl.font.color.rgb = _rgb(th["text"])
        ch.value_axis.visible = False
        ch.value_axis.has_major_gridlines = False
    else:
        ser.format.line.color.rgb = _rgb(th["accent"])
        ser.format.line.width = Pt(3)
        ser.smooth = False
        ser.marker.format.fill.solid()
        ser.marker.format.fill.fore_color.rgb = _rgb(th["accent"])
        ser.marker.format.line.color.rgb = _rgb(th["accent"])
        ch.value_axis.tick_labels.number_format = fmt
        ch.value_axis.tick_labels.number_format_is_linked = False
        ch.value_axis.major_gridlines.format.line.color.rgb = _rgb(th["panel"])
        ch.value_axis.format.line.fill.background()
    ch.category_axis.format.line.color.rgb = _rgb(th["muted"])
    ch.category_axis.tick_labels.font.size = Pt(11)


def build_pptx(o: dict, theme: str, audience: str, story: dict | None = None, author: str = "") -> bytes:
    th = THEMES.get(theme, THEMES["Midnight"])
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    deck = o["title"]
    charts = (story or {}).get("charts", [])

    # 1 title
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = _rgb(th["bg"])
    _box(s, 0, 0, 0.35, 7.5, th["accent"])
    _box(s, 9.6, -1.2, 5.0, 5.0, th["panel"], MSO_SHAPE.OVAL)
    _box(s, 11.2, 4.6, 2.6, 2.6, th["accent2"], MSO_SHAPE.OVAL)
    _text(s, 1.1, 2.0, 9.6, 2.2, deck, 46 if len(deck) < 40 else 38, th["title"], th["font"], bold=True,
          anchor=MSO_ANCHOR.BOTTOM)
    if o.get("subtitle"):
        _text(s, 1.1, 4.35, 9.0, 1.0, o["subtitle"], 20, th["text"], th["font"])
    _text(s, 1.1, 6.4, 9, 0.4, " · ".join(x for x in (author, f"For: {audience}", f"{date.today():%B %Y}") if x),
          12, th["muted"], th["font"])
    _notes(s, f"Welcome everyone. Today: {deck}.")

    # 2 agenda
    items = [x["title"] for x in o["slides"][:1] + charts + o["slides"][1:]]
    s = _frame(prs, th, "What we'll cover", 2, deck)
    show = items[:8]
    cols = 2 if len(show) > 4 else 1
    per = (len(show) + cols - 1) // cols
    for i, t in enumerate(show):
        cx, cy = 0.95 + (i // per) * 6.0, 1.75 + (i % per) * 1.18
        _box(s, cx, cy, 0.62, 0.62, th["accent"], MSO_SHAPE.OVAL)
        _text(s, cx, cy, 0.62, 0.62, str(i + 1), 18, th["bg"], th["font"], bold=True, align=PP_ALIGN.CENTER,
              anchor=MSO_ANCHOR.MIDDLE)
        _text(s, cx + 0.85, cy - 0.05, 4.9 if cols == 2 else 10.5, 0.8, t, 16 if cols == 2 else 19,
              th["text"], th["font"], anchor=MSO_ANCHOR.MIDDLE)
    _notes(s, "Here is the plan for the next few minutes.")

    num = 3
    order = list(o["slides"])
    # data slides go right after the first content slide: evidence early
    blocks = order[:1] + [{"type": "chart", **c} for c in charts] + order[1:]
    for sl in blocks:
        s = _frame(prs, th, sl["title"], num, deck)
        t = sl["type"]
        if t == "bullets":
            _box(s, 0.6, 1.65, 12.1, 5.0, th["panel"], MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.04
            _points(s, 1.1, 2.0, 11.1, 4.3, sl["bullets"], th, _fit(sl["bullets"]), anchor=MSO_ANCHOR.MIDDLE)
        elif t == "steps":
            n = max(1, len(sl["steps"]))
            w = (12.1 - 0.3 * (n - 1)) / n
            for i, st_ in enumerate(sl["steps"]):
                x = 0.6 + i * (w + 0.3)
                name, _, detail = st_.partition(":") if ":" in st_[:45] else (st_, "", "")
                _box(s, x, 1.8, w, 4.6, th["panel"], MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.06
                _box(s, x, 1.8, w, 0.12, th["accent"] if i % 2 == 0 else th["accent2"])
                _text(s, x + 0.3, 2.15, w - 0.6, 0.8, f"{i + 1:02d}", 34, th["accent"], th["font"], bold=True)
                _text(s, x + 0.3, 3.1, w - 0.6, 1.1, name.strip(), 18 if n > 3 else 20, th["title"],
                      th["font"], bold=True)
                if detail.strip():
                    _text(s, x + 0.3, 4.25, w - 0.6, 2.0, detail.strip(), 13 if n > 3 else 15, th["text"],
                          th["font"])
        elif t == "compare":
            for i, (head, pts, col) in enumerate([(sl["left_title"], sl["left"], th["muted"]),
                                                  (sl["right_title"], sl["right"], th["accent"])]):
                x = 0.6 + i * 6.25
                _box(s, x, 1.65, 5.85, 5.0, th["panel"], MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.04
                _box(s, x, 1.65, 5.85, 0.9, col, MSO_SHAPE.RECTANGLE)
                _text(s, x + 0.4, 1.65, 5.1, 0.9, head, 20, th["bg"] if i else th["title"], th["font"],
                      bold=True, anchor=MSO_ANCHOR.MIDDLE)
                _points(s, x + 0.4, 2.85, 5.1, 3.6, pts, th, min(18, _fit(pts, 18, 14)))
            _box(s, 6.3, 3.8, 0.72, 0.72, th["accent2"], MSO_SHAPE.OVAL)
            _text(s, 6.3, 3.8, 0.72, 0.72, "→", 22, th["bg"], th["font"], bold=True, align=PP_ALIGN.CENTER,
                  anchor=MSO_ANCHOR.MIDDLE)
        elif t == "idea":
            _box(s, 0.6, 1.65, 12.1, 5.0, th["panel"], MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.04
            _text(s, 1.2, 1.7, 1.5, 1.5, "“", 110, th["accent"], "Georgia", bold=True)
            _text(s, 1.6, 2.4, 10.2, 3.6, sl["statement"], 34 if len(sl["statement"]) < 110 else 28,
                  th["title"], th["font"], bold=True, anchor=MSO_ANCHOR.MIDDLE)
        elif t == "chart":
            _chart(s, {**sl, "money": story.get("money")}, th)
            _text(s, 0.8, 6.55, 11.5, 0.35, sl["note"], 11, th["muted"], th["font"])
            sl["notes"] = sl.get("notes") or f"This chart comes straight from the data. {sl['title']}."
        _notes(s, sl.get("notes"))
        num += 1

    # closing
    s = _frame(prs, th, "Key takeaways", num, deck)
    tk = o.get("takeaways") or ["Add your takeaway"]
    for i, t in enumerate(tk[:4]):
        y = 1.8 + i * 1.15
        _box(s, 0.6, y, 8.2, 0.95, th["panel"], MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.15
        _box(s, 0.6, y, 0.12, 0.95, th["accent"])
        _text(s, 1.0, y, 7.6, 0.95, t, 17, th["text"], th["font"], anchor=MSO_ANCHOR.MIDDLE)
    _box(s, 9.3, 1.8, 3.4, 4.45, th["accent"], MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.06
    _text(s, 9.3, 2.3, 3.4, 1.5, "Thank you", 32, th["bg"], th["font"], bold=True, align=PP_ALIGN.CENTER,
          anchor=MSO_ANCHOR.MIDDLE)
    _text(s, 9.5, 3.9, 3.0, 1.2, "Questions?", 22, th["bg"], th["font"], align=PP_ALIGN.CENTER,
          anchor=MSO_ANCHOR.MIDDLE)
    _notes(s, "To sum up: " + " ".join(tk) + " Happy to take questions.")

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ================================================================== preview on the page
def preview_html(o: dict, theme: str, story: dict | None) -> str:
    th = {k: (v if k == "font" else "#" + v) for k, v in THEMES[theme].items()}
    e = html.escape
    cards = [("title", o["title"], [o.get("subtitle", "")])]
    cards.append(("agenda", "What we'll cover", [x["title"] for x in o["slides"]][:4]))
    charts = (story or {}).get("charts", [])
    body = o["slides"][:1] + [{"type": "chart", **c} for c in charts] + o["slides"][1:]
    for s in body:
        pts = (s.get("bullets") or s.get("steps") or (s.get("left", []) + s.get("right", []))
               or ([s["statement"]] if s.get("statement") else []) or ["📈 PowerPoint chart: " + s.get("note", "")])
        cards.append((s["type"], s["title"], pts[:4]))
    cards.append(("closing", "Key takeaways", o.get("takeaways", [])[:3]))
    out = []
    for i, (kind, title, pts) in enumerate(cards, 1):
        if kind == "title":
            inner = (f'<div style="position:absolute;left:0;top:0;bottom:0;width:4%;background:{th["accent"]}"></div>'
                     f'<div style="position:absolute;left:10%;bottom:30%;right:20%;font-size:15px;font-weight:700;'
                     f'color:{th["title"]};line-height:1.15">{e(title)}</div>'
                     f'<div style="position:absolute;left:10%;top:74%;right:20%;font-size:9px;color:{th["text"]}">'
                     f'{e(pts[0])}</div>')
        else:
            lis = "".join(f'<li style="margin:2px 0">{e(p[:80])}</li>' for p in pts if p)
            inner = (f'<div style="position:absolute;left:5%;top:7%;width:1.2%;height:11%;background:{th["accent"]}"></div>'
                     f'<div style="position:absolute;left:8%;top:6%;right:5%;font-size:10.5px;font-weight:700;'
                     f'color:{th["title"]};line-height:1.2">{e(title)}</div>'
                     f'<ul style="position:absolute;left:5%;top:27%;right:5%;margin:0;padding-left:12px;'
                     f'font-size:8px;color:{th["text"]};line-height:1.3">{lis}</ul>')
        out.append(f'<figure style="margin:0"><div style="position:relative;aspect-ratio:16/9;background:{th["bg"]};'
                   f'border-radius:8px;overflow:hidden;border:1px solid rgba(128,128,128,.3);'
                   f'font-family:{th["font"]},sans-serif">{inner}</div>'
                   f'<figcaption style="font-size:11px;opacity:.7;margin-top:4px">{i} · {e(kind)}</figcaption></figure>')
    return ('<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px">'
            + "".join(out) + "</div>")


# ================================================================== Tableau
def tableau_url() -> str:
    try:
        url = st.secrets.get("TABLEAU_URL", "")
    except Exception:
        url = ""
    if not url:
        try:
            url = json.loads(Path(__file__).with_name("profile.json").read_text("utf-8")).get("tableau_url", "")
        except Exception:
            url = ""
    return url.strip()


def embed_url(url: str) -> str | None:
    """Accept a Tableau Public link in any of its usual shapes; return the embeddable view link."""
    url = url.strip().split("?")[0].split("#")[0]
    m = re.search(r"public\.tableau\.com/(?:app/profile/[^/]+/)?viz/([^/]+)/([^/]+)", url) or \
        re.search(r"public\.tableau\.com/(?:shared/)?views/([^/]+)/([^/]+)", url)
    if not m:
        return None
    return f"https://public.tableau.com/views/{m.group(1)}/{m.group(2)}?:showVizHome=no&:embed=true&:toolbar=yes"


def tableau_view():
    saved = tableau_url()
    st.markdown("#### 📊 Shop Performance Dashboard (Tableau Public)")
    st.caption("Built in Tableau from a star schema (sales facts + customer, date and product tables). "
               "Click a bar or use the filters: it's live. Made-up sample data.")
    url = saved or st.session_state.get("tab_try", "")
    if not saved:
        st.info("The live Tableau dashboard is being published and will appear here soon. Meanwhile, the "
                "**SQL Lab → Tableau & Power BI pack** has the same star-schema data model, KPI formulas and a "
                "build guide you can download.")
        with st.expander("Preview any Tableau Public dashboard here"):
            st.caption("Paste a Tableau Public link to view it on this page. (Site owner: to show your own "
                       "dashboard to everyone, add it as `tableau_url` in profile.json or `TABLEAU_URL` in Secrets.)")
            url = st.text_input("Tableau Public link", key="tab_try",
                                placeholder="https://public.tableau.com/app/profile/…/viz/…/Dashboard1")
    if url:
        e = embed_url(url)
        if not e:
            st.warning("That doesn't look like a Tableau Public dashboard link. Open your dashboard on "
                       "public.tableau.com and copy the address from the browser bar.")
            return
        if hasattr(st, "iframe"):
            st.iframe(e, height=860)
        else:                                    # older Streamlit
            components.iframe(e, height=860, scrolling=True)
        st.link_button("Open in Tableau Public ↗", e.split("?")[0] + "?:showVizHome=no")


# ================================================================== the page
def _author() -> str:
    try:
        return json.loads(Path(__file__).with_name("profile.json").read_text("utf-8")).get("name", "")
    except Exception:
        return ""


def slide_maker():
    st.markdown("#### 🎞️ Slide Maker")
    st.caption("Type a topic. A free open-source AI model writes the slides and speaker notes, and you get "
               "a real PowerPoint file. Add a data file and it also builds chart slides from your real numbers.")

    auto = st.session_state.pop("ppt_auto", False)
    with st.form("ppt_form"):
        topic = st.text_input("Topic", key="ppt_topic", max_chars=200,
                              placeholder="e.g. Why our team should move monthly reports to a dashboard")
        c1, c2, c3 = st.columns(3)
        audience = c1.selectbox("Audience", AUDIENCES, key="ppt_aud")
        n = c2.slider("Number of slides", 5, 12, 8, key="ppt_n")
        theme = c3.selectbox("Look", list(THEMES), key="ppt_theme")
        data = st.file_uploader("Optional: a data file for chart slides (CSV or Excel)",
                                type=["csv", "xlsx", "xls"], key="ppt_data")
        go = st.form_submit_button("✨ Make my slides", type="primary")

    if (go or auto) and topic.strip():
        used = st.session_state.get("ppt_used", 0)
        if used >= MAX_DECKS:
            st.warning("That's all the decks for this visit. Refresh later to make more.")
        else:
            story = None
            if data is not None:
                try:
                    from data_loader import load_tables
                    tables = load_tables(data.getvalue(), data.name)
                    story = data_story(tables[0][1], data.name) if tables else None
                except Exception as ex:
                    st.warning(f"Couldn't read the data file ({type(ex).__name__}). Making the deck without charts.")
            with st.spinner("Writing your slides… (about 10–20 seconds)"):
                outline, who = write_outline(topic.strip(), audience,
                                             n - len((story or {}).get("charts", [])),
                                             "\n".join((story or {}).get("facts", [])))
            st.session_state.update(ppt_outline=outline, ppt_who=who, ppt_story=story,
                                    ppt_used=used + 1, ppt_text=to_text(outline))
    elif go:
        st.warning("Type a topic first.")

    o = st.session_state.get("ppt_outline")
    if not o:
        st.markdown("**Ideas to try:** *How AI is changing banking* · *Q3 sales review for managers* · "
                    "*Onboarding plan for new analysts* · *Why data quality matters*")
        return
    who = st.session_state.get("ppt_who")
    story = st.session_state.get("ppt_story")
    if who in ("", "fallback"):
        st.warning("The AI isn't available right now, so this is a ready-made outline with guide text. "
                   "Edit it below, then download.")
    theme = st.session_state.get("ppt_theme", "Midnight")
    audience = st.session_state.get("ppt_aud", AUDIENCES[0])

    with st.expander("✏️ Edit the words", expanded=False):
        st.caption("Each `## Title [type]` starts a slide. Types: bullets, steps, compare (use Left:/Right:), "
                   "idea. Lines starting with `-` are points. `Notes:` is what you say. Chart slides from "
                   "your data are added automatically.")
        edited = st.text_area("Slides", key="ppt_text", height=420, label_visibility="collapsed")
        if st.button("Apply changes"):
            st.session_state["ppt_outline"] = from_text(edited)
            st.rerun()

    st.html(preview_html(o, theme, story))
    pptx = build_pptx(o, theme, audience, story, _author())
    name = re.sub(r"[^A-Za-z0-9]+", "_", o["title"]).strip("_")[:60] or "presentation"
    c1, c2 = st.columns([1, 2], vertical_alignment="center")
    c1.download_button("⬇️ Download PowerPoint (.pptx)", pptx, f"{name}.pptx", type="primary",
                       mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
    c2.caption(f"{2 + len(o['slides']) + len((story or {}).get('charts', [])) } slides with speaker notes"
               + (f" · written by {who}" if who and who != "fallback" else "")
               + " · opens in PowerPoint, Keynote and Google Slides. Check facts before presenting.")


def page_slides():
    st.title("🎞️ Slides & Tableau")
    pick = st.segmented_control("View", ["🎞️ Slide Maker", "📊 My Tableau dashboard"], key="slides_view",
                                default=None if "slides_view" in st.session_state else "🎞️ Slide Maker",
                                label_visibility="collapsed")
    if pick == "📊 My Tableau dashboard":
        tableau_view()
    else:
        slide_maker()
