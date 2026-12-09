"""
home_page.py
------------
The Home page: a living picture of the world's markets.

  💓 heartbeat line (beats faster when markets are nervous)
  ✍️ today in one sentence
  🌍 living globe (day and night, markets glowing green or red) + ⛅ market weather report
  ⏰ live countdown to the next big event
  🕰️ one year ago today
  🏁 world market race (this year, animated)
"""

import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from ai_helper import ask_ai, current_api_key
from market_data import changes, load_prices
from markets_news import ALL_TICKERS, FOMC, INDEXES, market_status
from news_feeds import KEY_DATES

ET = ZoneInfo("America/New_York")

# Exchange cities for the globe: ticker -> (city, lat, lon)
CITIES = {
    "^GSPC": ("New York", 40.71, -74.01), "^DJI": ("New York", 40.71, -74.01),
    "^IXIC": ("New York", 40.71, -74.01), "^FTSE": ("London", 51.51, -0.13),
    "^GDAXI": ("Frankfurt", 50.11, 8.68), "^STOXX50E": ("Frankfurt", 50.11, 8.68),
    "^NSEI": ("Mumbai", 19.08, 72.88), "^BSESN": ("Mumbai", 19.08, 72.88),
    "000001.SS": ("Shanghai", 31.23, 121.47), "^HSI": ("Hong Kong", 22.32, 114.17),
    "^N225": ("Tokyo", 35.68, 139.69),
}
# One index stands for each city in the weather report
WEATHER_CITIES = [("Tokyo", "^N225"), ("Shanghai", "000001.SS"), ("Hong Kong", "^HSI"),
                  ("Mumbai", "^NSEI"), ("Frankfurt", "^GDAXI"), ("London", "^FTSE"),
                  ("New York", "^GSPC")]
NAME = {t: n for _, n, t, _, _ in INDEXES}
MARKETS_PAGE = None  # set by app.py so the Time machine button can open the Markets page
PAGES = {}  # all pages, set by app.py, so the chat's buttons can open them
TZ = {t: (tz, hours) for _, _, t, tz, hours in INDEXES}


# ------------------------------------------------------------------ small helpers
def go_chart(ticker: str):
    """Open the chart page for one index on the Markets page."""
    st.session_state["mk_index"] = ticker
    st.session_state.pop("mk_table", None)
    if MARKETS_PAGE is not None:
        st.switch_page(MARKETS_PAGE)

def weather(pct: float) -> tuple[str, str]:
    if pd.isna(pct):
        return "🌫️", "No data"
    if pct >= 1:
        return "☀️", "Sunny"
    if pct >= 0.3:
        return "🌤️", "Mostly sunny"
    if pct > -0.3:
        return "⛅", "Calm"
    if pct > -1:
        return "🌧️", "Rainy"
    return "⛈️", "Stormy"


def fear_level(vix: float) -> tuple[str, str]:
    if pd.isna(vix):
        return "unknown", "#888"
    if vix < 15:
        return "calm", "#16a34a"
    if vix < 20:
        return "normal", "#2f54eb"
    if vix < 30:
        return "nervous", "#d97706"
    return "scared", "#dc2626"


def subsolar_point(when: datetime) -> tuple[float, float]:
    """Latitude and longitude where the sun is straight overhead right now."""
    day = when.timetuple().tm_yday
    decl = -23.44 * math.cos(math.radians(360 / 365 * (day + 10)))
    hours = when.hour + when.minute / 60 + when.second / 3600
    lon = (12 - hours) * 15
    return decl, ((lon + 180) % 360) - 180


def night_polygon(sub_lat: float, sub_lon: float):
    """Outline of the half of the Earth that is in darkness."""
    lat_s = math.radians(sub_lat if abs(sub_lat) > 0.1 else 0.1)
    lons = np.linspace(-180, 180, 361)
    lats = np.degrees(np.arctan(-np.cos(np.radians(lons - sub_lon)) / np.tan(lat_s)))
    pole = 90 if sub_lat < 0 else -90
    return list(lons) + [180, -180, -180], list(lats) + [pole, pole, lats[0]]


# ------------------------------------------------------------------ pieces
def heartbeat(vix: float):
    level, color = fear_level(vix)
    speed = {"calm": 2.8, "normal": 2.0, "nervous": 1.3, "scared": 0.8}.get(level, 2.0)
    amp = {"calm": 0.55, "normal": 0.75, "nervous": 0.95, "scared": 1.0}.get(level, 0.75)
    beats = "".join(
        f"L{x} 30 L{x + 40} 30 L{x + 48} {30 - 22 * amp:.0f} L{x + 56} {30 + 26 * amp:.0f} "
        f"L{x + 64} {30 - 10 * amp:.0f} L{x + 70} 30 " for x in range(0, 1200, 120))
    vix_txt = "–" if pd.isna(vix) else f"{vix:.1f}"
    components.html(f"""
    <style>
      @keyframes ddt-draw {{ from {{ stroke-dashoffset: 2400; }} to {{ stroke-dashoffset: 0; }} }}
      .ddt-hb path {{ stroke-dasharray: 1200 1200; animation: ddt-draw {speed * 5:.1f}s linear infinite; }}
      @media (prefers-reduced-motion: reduce) {{ .ddt-hb path {{ animation: none; stroke-dasharray: none; }} }}
    </style>
    <div class="ddt-hb" style="display:flex;align-items:center;gap:14px;margin:0;font-family:sans-serif">
      <svg viewBox="0 0 1200 60" preserveAspectRatio="none" style="flex:1;height:46px;min-width:0">
        <path d="M0 30 {beats}" fill="none" stroke="{color}" stroke-width="2.4"
              stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
      </svg>
      <div style="font:600 13px/1.3 sans-serif;color:{color};white-space:nowrap;text-align:right">
        Market heartbeat: {level}<br><span style="opacity:.75;font-weight:500">VIX {vix_txt}</span>
      </div>
    </div>""", height=58)


@st.cache_data(ttl=900, show_spinner=False)
def _sentence_ai(prompt: str, _has_key: bool) -> str | None:
    """Cached for 15 minutes: the same market facts don't use the free AI limit again for every visitor."""
    text, _ = ask_ai(prompt, current_api_key(), 80)
    return text


def one_sentence(prices) -> tuple[str, str]:
    moves = {NAME[t]: changes(prices[t])["1 day %"] for t in NAME if t in prices}
    if not moves:
        return "Markets are taking a breath. Prices will appear here shortly.", ""
    best = max(moves, key=moves.get)
    worst = min(moves, key=moves.get)
    up = sum(v > 0 for v in moves.values())
    extra = []
    for t, label in (("GC=F", "gold"), ("CL=F", "oil")):
        if t in prices:
            c = changes(prices[t])["1 day %"]
            if abs(c) >= 1:
                extra.append(f"{label} {'jumped' if c > 0 else 'slid'} {abs(c):.1f}%")
    facts = (f"{up} of {len(moves)} markets rose. Best: {best} {moves[best]:+.2f}%. Worst: "
             f"{worst} {moves[worst]:+.2f}%. " + ("Also " + " and ".join(extra) + "." if extra else ""))
    prompt = ("Write ONE short, vivid sentence (max 26 words) summing up today's world markets "
              "for everyday readers, using only these facts. No investment advice, no emoji.\n\n" + facts)
    text = _sentence_ai(prompt, bool(current_api_key()))
    if text:
        return text.strip().strip('"'), "Written by AI from today's numbers"
    mood = ("a good day for most of the world" if up > len(moves) * 0.65 else
            "a tough day for most of the world" if up < len(moves) * 0.35 else "a mixed day")
    sentence = (f"It was {mood}: {best} led the way ({moves[best]:+.1f}%), while {worst} "
                f"{'lagged' if moves[worst] > 0 else 'fell the most'} ({moves[worst]:+.1f}%)")
    sentence += (", and " + " and ".join(extra) + "." if extra else ".")
    return sentence, "Built from today's numbers"


def globe(prices):
    now = datetime.now(timezone.utc)
    sub_lat, sub_lon = subsolar_point(now)
    nlon, nlat = night_polygon(sub_lat, sub_lon)
    fig = go.Figure()
    fig.add_trace(go.Scattergeo(lon=nlon, lat=nlat, mode="lines", fill="toself",
                                fillcolor="rgba(10,16,40,0.45)", line=dict(width=0),
                                hoverinfo="skip", showlegend=False))
    seen = set()
    for t, (city, lat, lon) in CITIES.items():
        if city in seen or t not in prices:
            continue
        seen.add(city)
        group = [x for x, c in CITIES.items() if c[0] == city and x in prices]
        lines = [f"{NAME[x]}: {changes(prices[x])['1 day %']:+.2f}%" for x in group]
        pct = changes(prices[group[0]])["1 day %"]
        status = market_status(*TZ[group[0]])[0]
        color = "#16a34a" if pct >= 0 else "#dc2626"
        size = 12 + min(abs(pct), 4) * 6
        if "Open" in status:  # a soft halo around open markets
            fig.add_trace(go.Scattergeo(lon=[lon], lat=[lat], mode="markers", hoverinfo="skip",
                                        marker=dict(size=size + 16, color=color, opacity=0.25),
                                        showlegend=False))
        fig.add_trace(go.Scattergeo(
            lon=[lon], lat=[lat], mode="markers+text", text=[city], textposition="top center",
            textfont=dict(size=12, color="#e8ebf5"),
            marker=dict(size=size, color=color, line=dict(width=1.5, color="white")),
            hovertemplate=f"<b>{city}</b> · {status}<br>" + "<br>".join(lines) + "<extra></extra>",
            showlegend=False))
    # Face the markets that are open now; if none are, face the sunny side of the Earth
    open_lons = [lon for t, (city, lat, lon) in CITIES.items()
                 if t in TZ and "Open" in market_status(*TZ[t])[0]]
    if open_lons:
        ang = np.radians(open_lons)
        center = float(np.degrees(np.arctan2(np.sin(ang).mean(), np.cos(ang).mean())))
    else:
        center = sub_lon
    fig.update_geos(projection_type="orthographic",
                    projection_rotation=dict(lon=center, lat=25),
                    showocean=True, oceancolor="#0d1a3a", showland=True, landcolor="#2a3a6b",
                    showcountries=True, countrycolor="#3e4f86", showcoastlines=False,
                    showframe=False, bgcolor="rgba(0,0,0,0)", lataxis_showgrid=True,
                    lonaxis_showgrid=True, lataxis_gridcolor="#1d2b55", lonaxis_gridcolor="#1d2b55")
    fig.update_layout(height=430, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key="home_globe")
    st.caption("The globe turns to face the markets open right now. Drag to spin it and point at a city "
               "for its numbers; click a city in the weather list to open its chart. Green rose "
               "today, red fell; bigger dots moved more; a glow means the market is open. The shadow "
               "is where it's night right now.")


def weather_report(prices):
    st.markdown("**⛅ Today's market weather**")
    for city, t in WEATHER_CITIES:
        if t not in prices:
            continue
        pct = changes(prices[t])["1 day %"]
        icon, word = weather(pct)
        if st.button(f"{icon} **{city}: {word.lower()}** · {NAME[t]} {pct:+.2f}%", key=f"wx_{t}",
                     type="tertiary"):
            go_chart(t)
    if "^VIX" in prices:
        vix = changes(prices["^VIX"])["Last"]
        level, color = fear_level(vix)
        if st.button(f"🌡️ **Fear temperature: {vix:.0f}°** · {level}", key="wx_vix", type="tertiary"):
            go_chart("^VIX")
        st.caption("Click any line to open its chart. The fear temperature is the VIX: under 15 is "
                   "calm, over 30 is scared.")


# Usual announcement times in each central bank's own city
LOCAL_TIMES = {
    "Bank of England": ("Europe/London", 12, 0),
    "European Central Bank": ("Europe/Berlin", 14, 15),
    "Reserve Bank of India": ("Asia/Kolkata", 10, 0),
}


def event_time(day: str, t: str, event: str) -> datetime:
    for bank, (tz, hh, mm) in LOCAL_TIMES.items():
        if event.startswith(bank):
            return datetime.fromisoformat(day).replace(hour=hh, minute=mm, tzinfo=ZoneInfo(tz)).astimezone(ET)
    hh, mm = (8, 30) if t.startswith("8:30") else (14, 0)
    return datetime.fromisoformat(day).replace(hour=hh, minute=mm, tzinfo=ET)


def next_events(now_et: datetime, count: int = 3):
    events = []
    for _, decision, note in FOMC:
        if "no rate decision" in note:
            continue
        d = datetime.fromisoformat(decision).replace(hour=14, tzinfo=ET)
        events.append((d, "Fed rate decision"))
    for d, t, event, _, _ in KEY_DATES:
        if "Fed rate decision" in event:
            continue
        events.append((event_time(d, t, event), event))
    events = sorted(e for e in events if e[0] > now_et)
    return events[:count]


def countdown():
    now = datetime.now(ET)
    events = next_events(now)
    if not events:
        return
    main, *rest = events
    target_ms = int(main[0].timestamp() * 1000)
    others = " · ".join(f"{name} {when:%b %-d}" for when, name in rest)
    components.html(f"""
    <style>body{{margin:0}} @media (max-width:520px){{#cd{{margin-left:0!important;font-size:22px!important}}
      .nm{{font-size:17px!important}}}}</style>
    <div style="font-family:sans-serif;display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 18px;
                padding:14px 18px;border-radius:14px;background:linear-gradient(90deg,#14204a,#2f54eb);color:#fff">
      <div style="font-size:13px;letter-spacing:.08em;text-transform:uppercase;opacity:.8">Next big moment</div>
      <div class="nm" style="font-size:20px;font-weight:700">{main[1]}</div>
      <div id="cd" style="font-size:26px;font-weight:800;font-variant-numeric:tabular-nums;margin-left:auto"></div>
      <div style="flex-basis:100%;font-size:13px;opacity:.85">{main[0]:%A, %B %-d at %-I:%M %p ET}
        {(' · Then: ' + others) if others else ''}</div>
    </div>
    <script>
      const t = {target_ms};
      function tick() {{
        let s = Math.max(0, Math.floor((t - Date.now()) / 1000));
        const d = Math.floor(s / 86400); s %= 86400;
        const h = Math.floor(s / 3600); s %= 3600;
        const m = Math.floor(s / 60); s %= 60;
        document.getElementById('cd').textContent =
          (d ? d + 'd ' : '') + String(h).padStart(2,'0') + 'h ' + String(m).padStart(2,'0') + 'm ' + String(s).padStart(2,'0') + 's';
      }}
      tick(); setInterval(tick, 1000);
    </script>""", height=150)


def one_year_ago(prices):
    rows = []
    for t in NAME:
        if t not in prices:
            continue
        s = prices[t]
        target = s.index[-1] - pd.DateOffset(years=1)
        before = s[s.index <= target]
        if before.empty:
            continue
        rows.append((NAME[t], 1000 * s.iloc[-1] / before.iloc[-1], t))
    if not rows:
        return
    rows.sort(key=lambda r: r[1], reverse=True)
    st.subheader("🕰️ One year ago today")
    best, worst = rows[0], rows[-1]
    st.markdown(f"**1,000 put into the {best[0]} one year ago is {best[1]:,.0f} today.** "
                f"The same 1,000 in the {worst[0]} is {worst[1]:,.0f}.")
    cols = st.columns(4)
    for i, (name, val, t) in enumerate(rows[:8]):
        with cols[i % 4]:
            st.metric(name, f"{val:,.0f}", f"{val / 10 - 100:+.1f}%")
            if st.button("Open chart →", key=f"ya_{t}", type="tertiary"):
                go_chart(t)
    if st.button("Try any date in the Time machine →", key="home_tm"):
        st.session_state["mk_view"] = "Time machine"
        if MARKETS_PAGE is not None:
            st.switch_page(MARKETS_PAGE)


def market_race(prices):
    st.subheader(f"🏁 The {date.today().year} world market race")
    year_start = pd.Timestamp(date.today().year, 1, 1)
    data = {}
    for t in NAME:
        if t not in prices:
            continue
        s = prices[t]
        before = s[s.index < year_start]
        if before.empty:
            continue
        base = before.iloc[-1]
        this_year = s[s.index >= year_start]
        weekly = this_year.groupby(this_year.index.to_period("W-FRI")).tail(1)
        data[NAME[t]] = (weekly / base - 1) * 100
    if not data:
        st.caption("The race starts once this year's prices are loaded.")
        return
    df = pd.DataFrame(data).ffill().dropna(how="all")
    lo, hi = min(df.min().min(), 0) - 3, max(df.max().max(), 0) + 3

    def bars(row):
        r = row.dropna().sort_values()
        return go.Bar(x=r.values, y=r.index, orientation="h",
                      marker_color=["#16a34a" if v >= 0 else "#dc2626" for v in r.values],
                      text=[f"{v:+.1f}%" for v in r.values], textposition="outside",
                      cliponaxis=False)

    frames = [go.Frame(data=[bars(row)], name=f"{when:%b %-d}",
                       layout=go.Layout(title_text=f"Year to date, week of {when:%b %-d}"))
              for when, row in df.iterrows()]
    fig = go.Figure(data=[bars(df.iloc[-1])], frames=frames)
    fig.update_layout(
        height=470, margin=dict(l=10, r=40, t=50, b=10), xaxis=dict(range=[lo, hi], title="Change this year (%)"),
        title_text=f"Year to date, as of {df.index[-1]:%b %-d}", showlegend=False,
        updatemenus=[dict(type="buttons", x=0, y=-0.12, xanchor="left", direction="left", showactive=False,
                          bgcolor="#2563eb", bordercolor="#1d4ed8", font=dict(color="#ffffff", size=13),
                          pad=dict(l=6, r=6, t=4, b=4),
                          buttons=[dict(label="▶ Play the race", method="animate",
                                        args=[None, dict(frame=dict(duration=260, redraw=True),
                                                         transition=dict(duration=200), fromcurrent=False)]),
                                   dict(label="⏸ Pause", method="animate",
                                        args=[[None], dict(frame=dict(duration=0, redraw=False),
                                                           mode="immediate")])])])
    event = st.plotly_chart(fig, width="stretch", key="home_race", on_select="rerun",
                            selection_mode="points")
    by_name = {n: t for t, n in NAME.items()}
    for pt in ((event or {}).get("selection", {}).get("points", []) if event else []):
        if pt.get("y") in by_name:
            go_chart(by_name[pt["y"]])
    st.caption("Press Play to watch the year unfold week by week, or click a bar to open its chart. Index prices in each market's own "
               "currency, without dividends.")


# ------------------------------------------------------------------ the page
def page_home():
    prices, _, loaded = load_prices(ALL_TICKERS)
    vix = changes(prices["^VIX"])["Last"] if "^VIX" in prices else float("nan")
    heartbeat(vix)

    sentence, how = one_sentence(prices) if prices else ("Markets are loading…", "")
    st.html(f"""<div style="font-family:Georgia,'Times New Roman',serif;font-size:clamp(1.6rem,3.2vw,2.5rem);
                line-height:1.2;font-weight:600;letter-spacing:-.01em;margin:6px 0 2px">{sentence}</div>""")
    st.caption(f"Today in one sentence · {how}" + (f" · prices as of {loaded.astimezone(ET):%-I:%M %p ET}"
                                                  if prices else ""))
    if not prices:
        st.warning("Market prices couldn't be loaded right now. Please refresh in a few minutes.")
        return

    from market_chat import chat_box
    chat_box(prices, PAGES)

    left, right = st.columns([3, 2], vertical_alignment="center")
    with left:
        globe(prices)
    with right:
        weather_report(prices)

    countdown()
    one_year_ago(prices)
    market_race(prices)
    st.caption("Free data: Yahoo Finance and FRED. For education only, not investment advice.")
