"""
markets_news.py
---------------
The "Markets" and "News" pages.

Markets: world indexes, market mood, compare, "Why did it move?", Market time machine.
News:    top market news, Fed watch, Fed Decoder, key dates.
All data comes from free public sources; each section says where.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import html

import streamlit as st

from ai_helper import ask_ai, current_api_key
from fed_decoder import (DECISION_DAYS, DEL_STYLE, INS_STYLE, compare_statements, explain,
                         fetch_statement, list_changes, read_decision, rate_text, statement_url)
from market_data import biggest_moves, changes, load_history, load_prices, time_machine
from news_feeds import (KEY_DATES, KEY_DATES_CHECKED, ago, load_fed_news, load_market_news,
                        news_for_day)

ET = ZoneInfo("America/New_York")

# ------------------------------------------------------------------ what we track
# region, name, ticker (Yahoo Finance), exchange time zone, local open-close hours
INDEXES = [
    ("🇺🇸 United States", "S&P 500", "^GSPC", "America/New_York", (9.5, 16)),
    ("🇺🇸 United States", "Dow Jones", "^DJI", "America/New_York", (9.5, 16)),
    ("🇺🇸 United States", "Nasdaq", "^IXIC", "America/New_York", (9.5, 16)),
    ("🇬🇧 United Kingdom", "FTSE 100", "^FTSE", "Europe/London", (8, 16.5)),
    ("🇪🇺 Europe", "DAX (Germany)", "^GDAXI", "Europe/Berlin", (9, 17.5)),
    ("🇪🇺 Europe", "Euro Stoxx 50", "^STOXX50E", "Europe/Berlin", (9, 17.5)),
    ("🇮🇳 India", "Nifty 50", "^NSEI", "Asia/Kolkata", (9.25, 15.5)),
    ("🇮🇳 India", "Sensex", "^BSESN", "Asia/Kolkata", (9.25, 15.5)),
    ("🇨🇳 China", "Shanghai Composite", "000001.SS", "Asia/Shanghai", (9.5, 15)),
    ("🇭🇰 Hong Kong", "Hang Seng", "^HSI", "Asia/Hong_Kong", (9.5, 16)),
    ("🇯🇵 Japan", "Nikkei 225", "^N225", "Asia/Tokyo", (9, 15.5)),
]
MOOD = [  # name, ticker, unit, what it tells you
    ("Fear gauge (VIX)", "^VIX", "", "Higher means investors expect bigger swings"),
    ("US 10-year yield", "^TNX", "%", "The cost of long-term borrowing in the US"),
    ("US dollar index", "DX-Y.NYB", "", "The dollar against major currencies"),
    ("Gold", "GC=F", "$/oz", "Often rises when people want safety"),
    ("Crude oil (WTI)", "CL=F", "$/bbl", "Feeds into fuel and shipping costs"),
]
NAME = {t: n for _, n, t, _, _ in INDEXES}
TZ_OF = {t: (tz, hours) for _, _, t, tz, hours in INDEXES}
ALL_TICKERS = tuple([t for _, _, t, _, _ in INDEXES] + [t for _, t, _, _ in MOOD])

# Fed meetings: (first day, decision day, note). Source: federalreserve.gov
FOMC = [
    ("2026-12-08", "2026-12-09", "With economic projections"),
    ("2027-01-26", "2027-01-27", ""),
    ("2027-03-16", "2027-03-17", "With economic projections"),
    ("2027-04-27", "2027-04-28", ""),
    ("2027-06-08", "2027-06-09", "With economic projections"),
    ("2027-07-27", "2027-07-28", ""),
    ("2027-09-14", "2027-09-15", "With economic projections"),
    ("2027-10-26", "2027-10-27", "Strategy meeting, no rate decision"),
    ("2027-11-16", "2027-11-17", ""),
]
FED_RATE_FALLBACK = ("3.75% – 4.00%", "Held steady on October 28, 2026")


def today_et() -> date:
    return datetime.now(ET).date()


def market_status(tz, hours):
    now = datetime.now(ZoneInfo(tz))
    h = now.hour + now.minute / 60
    is_open = now.weekday() < 5 and hours[0] <= h < hours[1]
    return ("🟢 Open" if is_open else "⚪ Closed"), now.strftime("%H:%M")


def spark(s: pd.Series, up: bool):
    tail = s.iloc[-30:]
    fig = go.Figure(go.Scatter(x=tail.index, y=tail.values, mode="lines", hoverinfo="skip",
                               line=dict(width=2, color="#16a34a" if up else "#dc2626")))
    fig.update_layout(height=60, margin=dict(l=0, r=0, t=0, b=0), xaxis=dict(visible=False),
                      yaxis=dict(visible=False), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)")
    return fig


def fmt_pct(v):
    return "–" if v is None or pd.isna(v) else f"{v:+.2f}%"


# ================================================================== MARKETS
ALL_NAMES = {**NAME, **{t: n for n, t, _, _ in MOOD}}
REGION = {t: r for r, _, t, _, _ in INDEXES}


def open_chart(ticker: str):
    st.session_state["mk_index"] = ticker


def close_chart():
    st.session_state.pop("mk_index", None)
    st.session_state.pop("mk_table", None)  # forget the clicked table row


def chart_button(ticker: str, label: str = "Open chart →", key: str | None = None):
    st.button(label, key=key or f"open_{ticker}", type="tertiary", on_click=open_chart, args=(ticker,))


def jump(view: str, ticker: str):
    """Leave the chart page for another Markets view, keeping the same index."""
    close_chart()
    st.session_state["mk_view"] = view
    if view == "Why did it move?" and ticker in NAME:
        st.session_state["why_market"] = NAME[ticker]
    if view == "Time machine" and ticker in NAME:
        st.session_state["tm_markets"] = [NAME[ticker]]


def index_detail(ticker: str):
    name = ALL_NAMES.get(ticker, ticker)
    st.button("← Back to Markets", on_click=close_chart, key="det_back")
    options = list(ALL_NAMES)
    pick = st.selectbox("Index", options, index=options.index(ticker), format_func=ALL_NAMES.get,
                        key="det_pick", label_visibility="collapsed")
    if pick != ticker:
        st.session_state["mk_index"] = pick
        st.rerun()
    st.subheader(f"{REGION.get(ticker, '📊')} {name}")

    prices, sources, loaded = load_prices(ALL_TICKERS)
    if ticker not in prices:
        st.warning(f"{name} isn't available right now. Please try again in a few minutes.")
        return
    s = prices[ticker]
    c = changes(s)
    year = s[s.index >= s.index[-1] - pd.Timedelta(days=365)]
    hi, lo = year.max(), year.min()
    one_year = (s.iloc[-1] / year.iloc[0] - 1) * 100 if len(year) > 1 else float("nan")
    if ticker in TZ_OF:
        st.caption(f"{market_status(*TZ_OF[ticker])[0]} · last price {c['As of']} · source: "
                   f"{sources.get(ticker, '')}")
    m = st.columns([1.7, 1, 1, 1, 1, 1.3])
    m[0].metric("Last", f"{c['Last']:,.2f}", f"{c['1 day %']:+.2f}% today",
                delta_color="inverse" if ticker == "^VIX" else "normal")
    for col, (label, key) in zip(m[1:4], [("1 week", "1 week %"), ("1 month", "1 month %"),
                                          ("This year", "Year to date %")]):
        col.metric(label, fmt_pct(c[key]))
    m[4].metric("1 year", fmt_pct(one_year))
    m[5].metric("From 1-year high", fmt_pct((s.iloc[-1] / hi - 1) * 100))

    period = st.segmented_control("Period", ["1M", "3M", "6M", "1Y", "5Y", "Max"], default="6M",
                                  key="det_period") or "6M"
    if period in ("5Y", "Max"):
        hist, _ = load_history((ticker,))
        full = hist.get(ticker, s)
    else:
        full = s
    days = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366, "5Y": 1827}.get(period)
    view = full[full.index >= full.index[-1] - pd.Timedelta(days=days)] if days else full
    show_avg = st.toggle("Show 50-day and 200-day averages", value=False, key="det_avg")
    up = view.iloc[-1] >= view.iloc[0]
    color = "#16a34a" if up else "#dc2626"
    fig = go.Figure(go.Scatter(x=view.index, y=view.values, mode="lines", name=name,
                               line=dict(color=color, width=2), fill="tozeroy",
                               fillcolor="rgba(22,163,74,0.08)" if up else "rgba(220,38,38,0.08)"))
    if show_avg:
        for n, dash in ((50, "dot"), (200, "dash")):
            avg = full.rolling(n).mean().reindex(view.index)
            fig.add_trace(go.Scatter(x=avg.index, y=avg.values, mode="lines", name=f"{n}-day average",
                                     line=dict(width=1.5, dash=dash, color="#6b7280")))
    pad = (view.max() - view.min()) * 0.08 or view.iloc[-1] * 0.02
    change = (view.iloc[-1] / view.iloc[0] - 1) * 100
    fig.update_layout(height=430, margin=dict(l=10, r=10, t=45, b=10), hovermode="x unified",
                      title=f"{name}: {change:+.1f}% over {period}",
                      yaxis=dict(range=[view.min() - pad, view.max() + pad]),
                      legend=dict(orientation="h", y=-0.12))
    st.plotly_chart(fig, width="stretch", key="det_chart")
    st.caption(f"1-year range: {lo:,.2f} to {hi:,.2f}. Prices may be delayed. For education only, "
               "not investment advice.")

    if ticker in NAME:
        b1, b2, _ = st.columns([1, 1, 2])
        b1.button("🤔 Why did it move?", on_click=jump, args=("Why did it move?", ticker),
                  key="det_why", width="stretch")
        b2.button("⏳ Time machine", on_click=jump, args=("Time machine", ticker),
                  key="det_tm", width="stretch")


def page_markets():
    st.title("Markets")
    st.caption("The world's main stock indexes, the signals that move them, and tools to "
               "understand them. For education only, not investment advice.")
    if st.session_state.get("mk_index"):
        index_detail(st.session_state["mk_index"])
        return
    view = st.segmented_control("View", ["World markets", "Why did it move?", "Time machine"],
                                default=None if "mk_view" in st.session_state else "World markets", key="mk_view", label_visibility="collapsed")
    view = view or "World markets"
    st.divider()
    if view == "World markets":
        world_markets()
    elif view == "Why did it move?":
        why_did_it_move()
    else:
        market_time_machine()


def world_markets():
    prices, sources, loaded = load_prices(ALL_TICKERS)
    if not prices:
        st.error("Market prices couldn't be loaded right now. The free data sources may be busy; "
                 "please try again in a few minutes.")
        return
    st.caption(f"Prices checked at {loaded.astimezone(ET):%-I:%M %p ET, %b %-d}. They can be "
               "delayed by 15 minutes or more. Refreshes every 15 minutes.")

    st.subheader("World indexes")
    per_row = 4
    for start in range(0, len(INDEXES), per_row):
        cols = st.columns(per_row)
        for col, (region, name, ticker, tz, hours) in zip(cols, INDEXES[start:start + per_row]):
            status, _ = market_status(tz, hours)
            with col.container(border=True):
                st.caption(f"{region} · {status}")
                if ticker not in prices:
                    st.metric(name, "–")
                    st.caption("Not available right now")
                    continue
                c = changes(prices[ticker])
                last = c["Last"]   # big index levels drop the decimals so the number fits the card
                st.metric(name, f"{last:,.0f}" if last >= 10000 else f"{last:,.2f}", f"{c['1 day %']:+.2f}% today")
                st.plotly_chart(spark(prices[ticker], c["1 day %"] >= 0), width="stretch",
                                config={"displayModeBar": False}, key=f"spark_{ticker}")
                chart_button(ticker)

    st.subheader("Market mood")
    cols = st.columns(len(MOOD))
    for col, (name, ticker, unit, help_text) in zip(cols, MOOD):
        if ticker not in prices:
            col.metric(name, "–", help=help_text)
            continue
        c = changes(prices[ticker])
        val = (f"{c['Last']:,.0f}" if c["Last"] >= 1000 else f"{c['Last']:,.2f}") + ("%" if unit == "%" else "")
        label = name + (f" ({unit})" if unit and unit != "%" else "")
        col.metric(label, val, f"{c['1 day %']:+.2f}%", help=help_text,
                   delta_color="inverse" if ticker == "^VIX" else "normal")
        with col:
            chart_button(ticker)

    st.subheader("Compare indexes")
    left, right = st.columns([3, 1])
    available = [n for _, n, t, _, _ in INDEXES if t in prices]
    names = {n: t for _, n, t, _, _ in INDEXES}
    default = [n for n in ["S&P 500", "FTSE 100", "Nifty 50", "Shanghai Composite"] if n in available]
    picked = left.multiselect("Indexes", available, default=default, key="mk_compare")
    period = right.radio("Period", ["1M", "6M", "1Y"], horizontal=True, index=1, key="mk_period")
    days = {"1M": 21, "6M": 126, "1Y": 252}[period]
    if picked:
        frames = []
        for n in picked:
            s = prices[names[n]].iloc[-days:]
            frames.append(pd.DataFrame({"Date": s.index, "Change %": (s / s.iloc[0] - 1) * 100, "Index": n}))
        fig = px.line(pd.concat(frames), x="Date", y="Change %", color="Index",
                      title=f"Change over {period}, starting from 0%")
        fig.add_hline(y=0, line_dash="dot", line_color="gray")
        fig.update_layout(height=380, margin=dict(l=10, r=10, t=45, b=10))
        st.plotly_chart(fig, width="stretch")

    st.subheader("All markets")
    table = []
    for region, name, ticker, tz, hours in INDEXES + [("📊 Mood", n, t, "America/New_York", (9.5, 16))
                                                      for n, t, _, _ in MOOD]:
        if ticker not in prices:
            continue
        c = changes(prices[ticker])
        table.append({"_t": ticker, "Market": region.split(" ", 1)[1], "Name": name, "Last": c["Last"],
                      "1 day %": c["1 day %"], "1 week %": c["1 week %"], "1 month %": c["1 month %"],
                      "Year to date %": c["Year to date %"], "As of": c["As of"],
                      "Source": sources.get(ticker, "")})
    tdf = pd.DataFrame(table).round(2)
    st.caption("Click a row to open its chart.")
    event = st.dataframe(tdf.drop(columns="_t"), width="stretch", hide_index=True,
                         on_select="rerun", selection_mode="single-row", key="mk_table")
    rows = event.selection.rows if event else []
    if rows:
        open_chart(tdf.iloc[rows[0]]["_t"])
        st.rerun()
    missing = [NAME.get(t, t) for t in ALL_TICKERS if t not in prices]
    if missing:
        st.caption("Not available right now: " + ", ".join(missing))
    st.caption("Sources: Yahoo Finance, with FRED (St. Louis Fed) as a free backup for some markets.")


# ------------------------------------------------------------------ Why did it move?
def why_did_it_move():
    st.subheader("🤔 Why did it move?")
    st.write("Pick a market and a day. You'll see how much it moved and the news from that day.")
    prices, _, _ = load_prices(ALL_TICKERS)
    available = [(n, t) for _, n, t, _, _ in INDEXES if t in prices]
    if not available:
        st.error("Market prices couldn't be loaded right now. Please try again in a few minutes.")
        return
    c1, c2 = st.columns(2)
    name = c1.selectbox("Market", [n for n, _ in available], key="why_market")
    ticker = dict(available)[name]
    s = prices[ticker]
    moves = biggest_moves(s, days=90)
    options = {f"{d:%a %b %-d, %Y}: {m:+.2f}%": d for d, m in zip(moves["Date"], moves["Move %"])}
    choice = c2.selectbox("Day (biggest moves of the last 3 months)", list(options) + ["Pick another date…"],
                          key="why_day")
    if choice == "Pick another date…":
        picked = c2.date_input("Date", value=s.index[-1].date(), min_value=s.index[-90].date()
                               if len(s) > 90 else s.index[0].date(), max_value=s.index[-1].date(),
                               key="why_date")
        day = pd.Timestamp(picked)
        if day not in s.index:
            later = s.index[s.index >= day]
            if later.empty:
                st.info("No trading on that day.")
                return
            day = later[0]
            st.caption(f"No trading on {picked:%b %-d}; showing the next trading day, {day:%b %-d}.")
    else:
        day = pd.Timestamp(options[choice])

    pos = s.index.get_loc(day)
    if pos == 0:
        st.info("Pick a later day: there is no earlier price to compare with.")
        return
    move = (s.iloc[pos] / s.iloc[pos - 1] - 1) * 100
    typical = (s.pct_change() * 100).iloc[max(0, pos - 60):pos].abs().mean()
    size = abs(move) / typical if typical else float("nan")
    word = "rose" if move > 0 else "fell"
    m1, m2, m3 = st.columns(3)
    m1.metric(f"{name} on {day:%b %-d, %Y}", f"{s.iloc[pos]:,.2f}", f"{move:+.2f}%")
    m2.metric("A normal day moves about", f"{typical:.2f}%")
    m3.metric("This move was", f"{size:.1f}× normal" if not pd.isna(size) else "–")

    window = s.iloc[max(0, pos - 40):pos + 15]
    fig = go.Figure(go.Scatter(x=window.index, y=window.values, mode="lines", name=name))
    fig.add_trace(go.Scatter(x=[day], y=[s.iloc[pos]], mode="markers", name="This day",
                             marker=dict(size=13, color="#dc2626" if move < 0 else "#16a34a")))
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=30, b=10), showlegend=False,
                      title=f"{name} around {day:%b %-d}")
    st.plotly_chart(fig, width="stretch")

    st.markdown(f"**News from {day:%b %-d} and the morning after**")
    items, error, news_source = news_for_day(ticker, day.strftime("%Y-%m-%d"))
    if error:
        st.warning(error + " Try again in a minute.")
        return
    if not items:
        st.info("No headlines were found for that day. Try another day from the list.")
        return

    prompt = (f"On {day:%B %d, %Y}, the {name} index {word} {abs(move):.2f}% (a normal day moves "
              f"about {typical:.2f}%). Based ONLY on these headlines from that day, explain in "
              "under 120 words, for everyday readers, the most likely reasons. If the headlines "
              "don't explain it, say so. Mention the headline you rely on. No investment advice.\n\n"
              + "\n".join(f"- {i['title']} ({i['source']})" for i in items))
    text, _ = ask_ai(prompt, current_api_key(), 400)
    if text:
        st.markdown(text)
        st.caption("Explained by AI from the headlines below. Check the articles before relying on it.")
    else:
        st.caption("Most relevant headlines first. The free AI is busy right now; try again in a minute "
                   "for a short written explanation.")
    for it in items:
        tag = {"Very important": "🔴 ", "Important": "🟠 "}.get(it["level"], "")
        st.markdown(f"- {tag}[{it['title']}]({it['link']}) · *{it['source']}*")
    st.caption(f"News search: {news_source or 'GDELT and Google News'} (free). Headlines may be from "
               "the day before to the day after, before or after the market closed.")


# ------------------------------------------------------------------ Market time machine
def market_time_machine():
    st.subheader("⏳ Market time machine")
    st.write("If you had invested on any day in the past, what would it be worth today?")
    c1, c2, c3 = st.columns([1, 1, 2])
    start = c1.date_input("Invested on", value=date(2020, 3, 23), min_value=date(1970, 1, 1),
                          max_value=today_et() - timedelta(days=7), key="tm_date")
    amount = c2.number_input("Amount", min_value=1.0, value=1000.0, step=100.0, key="tm_amount")
    picked = c3.multiselect("Markets", [n for _, n, _, _, _ in INDEXES],
                            default=["S&P 500", "FTSE 100", "Nifty 50", "Shanghai Composite", "Nikkei 225"],
                            key="tm_markets")
    if not picked:
        return
    tickers = tuple(t for _, n, t, _, _ in INDEXES if n in picked)
    hist, _ = load_history(tickers)
    results, too_early, curves = [], [], []
    for t in tickers:
        if t not in hist:
            too_early.append(f"{NAME[t]} (not available right now)")
            continue
        r = time_machine(hist[t], pd.Timestamp(start), amount)
        if r is None:
            too_early.append(f"{NAME[t]} (data starts {hist[t].index[0]:%b %Y})")
            continue
        results.append({"Market": NAME[t], **{k: v for k, v in r.items() if k != "path"}})
        curves.append(pd.DataFrame({"Date": r["path"].index, "Value": r["path"].values, "Market": NAME[t]}))
    if too_early:
        st.caption("Left out: " + "; ".join(too_early))
    if not results:
        st.info("None of these markets have data going back that far. Try a later date.")
        return
    res = pd.DataFrame(results).sort_values("Value now", ascending=False)
    best = res.iloc[0]
    st.markdown(f"**{amount:,.0f}** invested on **{start:%B %-d, %Y}** would now be worth "
                f"**{best['Value now']:,.0f}** in the **{best['Market']}**, the best of these "
                f"({best['Total %']:+,.0f}%).")
    cols = st.columns(min(len(res), 5))
    for col, (_, r) in zip(cols, res.head(5).iterrows()):
        with col.container(border=True):
            st.metric(r["Market"], f"{r['Value now']:,.0f}", f"{r['Total %']:+,.1f}%")
            per_year = f"{r['Per year %']:+.1f}% a year" if not pd.isna(r["Per year %"]) else "less than a year"
            st.caption(f"{per_year} · worst fall {r['Worst fall %']:.0f}%")
    fig = px.line(pd.concat(curves), x="Date", y="Value", color="Market",
                  title=f"Growth of {amount:,.0f} since {start:%b %-d, %Y}")
    fig.add_hline(y=amount, line_dash="dot", line_color="gray")
    fig.update_layout(height=420, margin=dict(l=10, r=10, t=45, b=10))
    st.plotly_chart(fig, width="stretch")
    show = res.assign(**{"Start date": res["Start date"].dt.strftime("%Y-%m-%d")})
    st.dataframe(show.round(2), width="stretch", hide_index=True)
    st.caption("Index prices only: dividends are not included, so real returns would be somewhat "
               "higher. Each market is in its own currency, so the amount means 1,000 dollars, "
               "pounds, rupees and so on. 'Worst fall' is the biggest drop from a high along the "
               "way. Past results don't predict the future.")


# ================================================================== NEWS
def page_news():
    st.title("News")
    st.caption("The market news that matters, collected automatically from free sources, plus "
               "everything about the US Federal Reserve.")
    view = st.segmented_control("View", ["Top news", "Sector news", "Fed watch", "Fed Decoder", "Key dates"],
                                default=None if "news_view" in st.session_state else "Top news", key="news_view", label_visibility="collapsed")
    view = view or "Top news"
    st.divider()
    from sector_news import sector_news_view
    {"Top news": top_news, "Sector news": sector_news_view, "Fed watch": fed_watch,
     "Fed Decoder": fed_decoder_view, "Key dates": key_dates}[view]()


def top_news():
    items, ok, failed = load_market_news()
    f1, f2 = st.columns([2, 1])
    region = f1.segmented_control("Region", ["All", "US", "UK & Europe", "India", "China & Asia"],
                                  default="All", key="news_region") or "All"
    only_big = f2.toggle("Only very important", value=True, key="news_big")
    if not items:
        st.warning("News couldn't be loaded right now. Please try again in a few minutes.")
        return
    shown = [x for x in items if (region == "All" or x["region"] == region)
             and (x["level"] == "Very important" if only_big else x["level"] != "Other")]
    if not shown and only_big:
        st.info("No very important stories in this region right now. Showing important ones instead.")
        shown = [x for x in items if (region == "All" or x["region"] == region) and x["level"] != "Other"]
    for it in shown[:40]:
        with st.container(border=True):
            tag = "🔴 Very important" if it["level"] == "Very important" else "🟠 Important"
            st.markdown(f"**[{it['title']}]({it['link']})**")
            st.caption(f"{tag} · {it['region']} · {it['source']} · {ago(it['when'])}")
    if not shown:
        st.info("No headlines for this filter right now.")
    st.caption(f"From: {', '.join(ok)}. Updated every 15 minutes. Importance is decided by topic "
               "(central banks, inflation, jobs, big companies, oil, wars, big market moves)."
               + (f" Not reachable right now: {', '.join(failed)}." if failed else ""))


def latest_decision():
    """Most recent published statement: (day, info) or (None, None)."""
    today = today_et()
    for day in reversed([d for d in DECISION_DAYS if date.fromisoformat(d) <= today]):
        paras, err = fetch_statement(day)
        if paras:
            return day, read_decision(paras)
        if err not in ("not_yet",):
            break
    return None, None


def fed_watch():
    st.subheader("🏛️ Fed watch")
    today = today_et()
    upcoming = [m for m in FOMC if date.fromisoformat(m[1]) >= today]
    day, info = latest_decision()
    if info and info["low"] is not None:
        rate, note = rate_text(info), f"{info['action'].capitalize()} on {date.fromisoformat(day):%B %-d, %Y}"
    else:
        rate, note = FED_RATE_FALLBACK
    c1, c2, c3 = st.columns(3)
    with c1.container(border=True):
        st.metric("Fed interest rate (target range)", rate)
        st.caption(note)
    if upcoming:
        s, e = date.fromisoformat(upcoming[0][0]), date.fromisoformat(upcoming[0][1])
        days = (s - today).days
        when = "today" if days <= 0 <= (e - today).days else f"in {days} days"
        with c2.container(border=True):
            st.metric("Next Fed meeting", f"{s:%b %-d}–{e:%-d, %Y}", when, delta_color="off")
            st.caption(f"Decision on {e:%A, %B %-d} at 2:00 p.m. ET. {upcoming[0][2]}".strip())
    with c3.container(border=True):
        st.metric(f"Meetings left in {today.year}", sum(1 for m in upcoming if m[0].startswith(str(today.year))))
        st.caption("The Fed meets 8 times a year.")

    with st.expander("📅 Full Fed meeting calendar", expanded=True):
        cal = pd.DataFrame([{"Meeting": f"{date.fromisoformat(a):%b %-d}–{date.fromisoformat(b):%-d, %Y}",
                             "Decision": f"{date.fromisoformat(b):%a %b %-d}, 2:00 p.m. ET",
                             "Note": n or "—"} for a, b, n in upcoming])
        st.dataframe(cal, width="stretch", hide_index=True)
        st.caption("Source: [federalreserve.gov](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm). "
                   "Dates are tentative until confirmed at the meeting before.")

    st.markdown("**Latest from the Federal Reserve**")
    fed_items, failed = load_fed_news()
    if fed_items:
        for it in fed_items:
            kind = "🎤 " if it["kind"] == "Speech" else ""
            when = it["when"].astimezone(ET).strftime("%b %-d, %Y") if it["when"] else ""
            st.markdown(f"- **{when}** · {kind}[{it['title']}]({it['link']})")
        st.caption("Straight from the Federal Reserve's own news feeds, updated every 15 minutes.")
    else:
        st.info("The Fed's news feed isn't answering right now. See "
                "[federalreserve.gov](https://www.federalreserve.gov/newsevents/pressreleases.htm).")


def fed_decoder_view():
    st.subheader("🔍 Fed Decoder")
    st.write("Every Fed statement compared with the one before it: what the Fed decided, "
             "and exactly which words it changed.")
    today = today_et()
    past = [d for d in DECISION_DAYS if date.fromisoformat(d) <= today][1:]
    nxt = next((d for d in DECISION_DAYS if date.fromisoformat(d) > today), None)
    if nxt:
        st.info(f"Next statement: **{date.fromisoformat(nxt):%A, %B %-d, %Y} at 2:00 p.m. ET**. "
                "It will be decoded here automatically within minutes.")
    labels = {f"{date.fromisoformat(d):%B %-d, %Y}": d for d in reversed(past)}
    pick = st.selectbox("Statement", list(labels), key="dec_pick")
    new_day = labels[pick]
    old_day = DECISION_DAYS[DECISION_DAYS.index(new_day) - 1]
    new, err_new = fetch_statement(new_day)
    old, err_old = fetch_statement(old_day)
    if not new:
        if err_new == "not_yet" and date.fromisoformat(new_day) == today:
            st.info("Today's statement comes out at 2:00 p.m. ET. Refresh this page after that.")
        else:
            st.error("This statement couldn't be read right now. Please try again in a minute, or "
                     f"read it on [federalreserve.gov]({statement_url(new_day)}).")
        return
    if not old:
        st.error(f"The previous statement ({old_day}) couldn't be read right now. Please try again.")
        return
    info_new, info_old = read_decision(new), read_decision(old)
    rows, stats = compare_statements(old, new)

    c1, c2, c3 = st.columns(3)
    move = {"raised": "Raised", "lowered": "Lowered", "held": "Held"}.get(info_new["action"], "–")
    c1.metric("Decision", move, rate_text(info_new), delta_color="off")
    votes = f"{info_new['for']}–{info_new.get('against_n', len(info_new['against']))}" if info_new["for"] else "–"
    c2.metric("Vote (for–against)", votes)
    c3.metric("Same as last statement", f"{stats['similarity']:.0f}%",
              f"{stats['changed_paras']} paragraph(s) changed", delta_color="off")

    text, source = explain(old_day, new_day, old, new, info_old, info_new, stats, current_api_key())
    st.markdown("**What changed, in plain English**")
    st.markdown(text)
    st.caption(source)

    od, nd = date.fromisoformat(old_day), date.fromisoformat(new_day)
    st.markdown(f"**Before → Now: {od:%B %-d} statement vs {nd:%B %-d, %Y} statement**")
    changes = list_changes(old, new)
    if changes:
        cell = "padding:8px 10px;border-top:1px solid rgba(128,128,128,0.25);vertical-align:top"
        body = "".join(
            f"<tr><td style='{cell};color:#e5484d'>{html.escape(c['Before']) or '<i>(nothing — new)</i>'}</td>"
            f"<td style='{cell};text-align:center;opacity:.6'>→</td>"
            f"<td style='{cell};color:#30a46c;font-weight:600'>{html.escape(c['Now']) or '<i>(removed)</i>'}</td></tr>"
            for c in changes)
        st.html("<table style='width:100%;border-collapse:collapse;font-size:0.98rem;line-height:1.5'>"
                f"<thead><tr><th style='text-align:left;padding:6px 10px;width:42%'>Before ({od:%b %-d})</th>"
                "<th style='width:6%'></th>"
                f"<th style='text-align:left;padding:6px 10px'>Now ({nd:%b %-d})</th></tr></thead>"
                f"<tbody>{body}</tbody></table>")
    else:
        st.success("Nothing changed: the wording is exactly the same as last time.")

    with st.expander("See the full statement with every change marked"):
        st.html(
            "<div style='display:flex;flex-wrap:wrap;gap:6px 18px;font-size:0.92rem;margin:0 0 6px'>"
            f"<span><del style=\"{DEL_STYLE}\">red, crossed out</del> = in the {od:%B %-d} statement, removed now</span>"
            f"<span><ins style=\"{INS_STYLE}\">green</ins> = new in the {nd:%B %-d} statement</span>"
            "<span>normal text = no change</span></div>")
        only = st.toggle("Show only changed paragraphs", value=True, key="dec_only")
        for r in rows:
            if only and not r["changed"]:
                continue
            label = {"new paragraph": "🆕 New paragraph", "removed paragraph": "🗑️ Removed paragraph",
                     "edited": "✏️ Changed"}.get(r["kind"], "")
            with st.container(border=True):
                if label:
                    st.caption(label)
                st.html(f"<div style='line-height:1.7;font-size:1rem'>{r['html']}</div>")
    st.caption(f"Sources: [statement of {pick}]({statement_url(new_day)}) and "
               f"[the one before]({statement_url(old_day)}) on federalreserve.gov.")


def key_dates():
    st.subheader("📅 Dates that move markets")
    today = today_et()
    region = st.segmented_control("Region", ["All", "US", "UK & Europe", "India"], default="All",
                                  key="kd_region") or "All"
    rows = []
    for d, t, event, reg, url in KEY_DATES:
        day = date.fromisoformat(d)
        if day < today or (region != "All" and reg != region):
            continue
        n = (day - today).days
        if not t:
            from home_page import event_time
            t = f"{event_time(d, t, event):%-I:%M %p ET}".replace("AM", "a.m.").replace("PM", "p.m.")
            if event.startswith("Reserve Bank of India"):
                t = "about " + t + " (previous evening)" if event_time(d, '', event).date() < day else "about " + t
        rows.append({"Date": f"{day:%a %b %-d, %Y}", "Time": t, "Event": event, "Region": reg,
                     "When": "Today" if n == 0 else "Tomorrow" if n == 1 else f"In {n} days",
                     "Source": url})
    if not rows:
        st.info("No upcoming dates in this list.")
        return
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True,
                 column_config={"Source": st.column_config.LinkColumn("Official source",
                                                                      display_text="Open")})
    st.caption(f"Dates taken from official government and central-bank websites, checked on "
               f"{KEY_DATES_CHECKED}. Times are US Eastern; central banks outside the US announce "
               "at their usual times: Bank of England 12:00 London, ECB 2:15 p.m. Frankfurt, RBI about "
               "10:00 a.m. India time.")
