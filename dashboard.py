"""
AI-Powered Commodity Market Dashboard
-------------------------------------
Downloads daily prices for a few key commodities, calculates simple trend
statistics, asks an AI model to explain what happened in plain English, and
saves everything as one HTML dashboard you can open in any browser.

Run:
    python dashboard.py            # real market data (needs internet)
    python dashboard.py --sample   # made-up sample data, works offline

Output:
    output/dashboard.html
"""

import argparse
import os
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# Commodities to track: display name -> (Yahoo Finance ticker, unit)
COMMODITIES = {
    "Copper": ("HG=F", "USD/lb"),
    "Gold": ("GC=F", "USD/oz"),
    "Crude Oil (WTI)": ("CL=F", "USD/bbl"),
    "Silver": ("SI=F", "USD/oz"),
}

LOOKBACK = "6mo"
OUTPUT_DIR = Path("output")
AI_MODEL = os.getenv("AI_MODEL", "claude-haiku-5-5")


# ---------------------------------------------------------------- data
def load_real_data() -> dict[str, pd.Series]:
    """Download daily closing prices from Yahoo Finance."""
    import yfinance as yf

    data = {}
    for name, (ticker, _) in COMMODITIES.items():
        df = yf.download(ticker, period=LOOKBACK, interval="1d",
                         progress=False, auto_adjust=False)
        if df.empty:
            print(f"  ! No data for {name} ({ticker}), skipping")
            continue
        close = df["Close"]
        if isinstance(close, pd.DataFrame):  # newer yfinance returns a frame
            close = close.iloc[:, 0]
        data[name] = close.dropna()
        print(f"  ✓ {name}: {len(data[name])} days")
    return data


def load_sample_data() -> dict[str, pd.Series]:
    """Generate realistic-looking random prices so the project runs offline."""
    rng = np.random.default_rng(42)
    dates = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=126)
    start_prices = {"Copper": 4.8, "Gold": 2600, "Crude Oil (WTI)": 72, "Silver": 31}
    data = {}
    for name, start in start_prices.items():
        returns = rng.normal(0.0004, 0.015, len(dates))
        data[name] = pd.Series(start * np.exp(np.cumsum(returns)), index=dates)
    return data


# ---------------------------------------------------------------- stats
def pct_change(series: pd.Series, days_back: int) -> float | None:
    if len(series) <= days_back:
        return None
    old, new = series.iloc[-1 - days_back], series.iloc[-1]
    return (new / old - 1) * 100


def calculate_stats(data: dict[str, pd.Series]) -> pd.DataFrame:
    rows = []
    for name, s in data.items():
        rows.append({
            "Commodity": name,
            "Unit": COMMODITIES[name][1],
            "Last price": s.iloc[-1],
            "As of": s.index[-1].strftime("%Y-%m-%d"),
            "1 day %": pct_change(s, 1),
            "1 week %": pct_change(s, 5),
            "1 month %": pct_change(s, 21),
            "6M high": s.max(),
            "6M low": s.min(),
            "Volatility % (daily)": s.pct_change().std() * 100,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- AI summary
def ai_summary(stats: pd.DataFrame, is_sample: bool) -> tuple[str, str]:
    """Return (summary_text, source_label). Falls back to a rule-based summary."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if api_key and not is_sample:
        try:
            import anthropic

            client = anthropic.Anthropic(api_key=api_key)
            prompt = (
                "You are a market analyst writing for business readers who are "
                "not commodity experts. Using ONLY the statistics below, write a "
                "short briefing (under 180 words): one headline sentence, then "
                "3-4 bullet points on the most notable moves and what they could "
                "mean for businesses (e.g. manufacturing costs, energy, safe-haven "
                "demand). Do not invent news or causes you cannot see in the data; "
                "say 'possible' when speculating. Do not give investment advice.\n\n"
                + stats.round(2).to_string(index=False)
            )
            msg = client.messages.create(
                model=AI_MODEL,
                max_tokens=600,
                messages=[{"role": "user", "content": prompt}],
            )
            return msg.content[0].text.strip(), f"AI summary ({AI_MODEL})"
        except Exception as e:  # keep the dashboard working even if AI fails
            print(f"  ! AI summary failed ({e}); using rule-based summary")

    return rule_summary(stats), "Rule-based summary (add an API key for AI analysis)"


def rule_summary(stats: pd.DataFrame) -> str:
    """Plain-English summary of commodity stats, no AI needed."""
    s = stats.dropna(subset=["1 week %"]).sort_values("1 week %")
    best, worst = s.iloc[-1], s.iloc[0]
    most_volatile = stats.sort_values("Volatility % (daily)").iloc[-1]
    lines = [
        f"**{best['Commodity']}** was the strongest performer this week "
        f"({best['1 week %']:+.1f}%), while **{worst['Commodity']}** was the weakest "
        f"({worst['1 week %']:+.1f}%).",
    ]
    for _, r in stats.iterrows():
        near_high = r["Last price"] >= 0.97 * r["6M high"]
        near_low = r["Last price"] <= 1.03 * r["6M low"]
        note = " — close to its 6-month high" if near_high else (
            " — close to its 6-month low" if near_low else "")
        lines.append(f"- {r['Commodity']}: {r['1 month %']:+.1f}% over the past month{note}.")
    lines.append(
        f"- {most_volatile['Commodity']} had the biggest daily swings "
        f"(about {most_volatile['Volatility % (daily)']:.1f}% per day on average)."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------- dashboard
def fmt_pct(v):
    if v is None or pd.isna(v):
        return "<td>–</td>"
    cls = "up" if v > 0 else "down" if v < 0 else ""
    return f'<td class="{cls}">{v:+.2f}%</td>'


def md_to_html(text: str) -> str:
    """Tiny markdown converter for bold text and bullet lists."""
    import re

    html, in_list = [], False
    for line in text.splitlines():
        line = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", line.strip())
        if not line:
            continue
        if line.startswith(("- ", "• ", "* ")):
            if not in_list:
                html.append("<ul>")
                in_list = True
            html.append(f"<li>{line[2:]}</li>")
        else:
            if in_list:
                html.append("</ul>")
                in_list = False
            html.append(f"<p>{line.lstrip('#').strip()}</p>")
    if in_list:
        html.append("</ul>")
    return "\n".join(html)


def build_charts(data: dict[str, pd.Series]) -> str:
    divs = []
    for i, (name, s) in enumerate(data.items()):
        fig = go.Figure(go.Scatter(
            x=s.index, y=s.values, mode="lines",
            line=dict(color="#2f54eb", width=2),
            fill="tozeroy", fillcolor="rgba(47,84,235,0.08)",
            hovertemplate="%{x|%b %d}: %{y:,.2f}<extra></extra>",
        ))
        lo, hi = s.min(), s.max()
        pad = (hi - lo) * 0.1
        fig.update_layout(
            title=dict(text=f"{name} ({COMMODITIES[name][1]})", font=dict(size=15)),
            height=280, margin=dict(l=50, r=20, t=45, b=35),
            yaxis=dict(range=[lo - pad, hi + pad], gridcolor="#e6e9f2"),
            xaxis=dict(gridcolor="#e6e9f2"),
            plot_bgcolor="white", paper_bgcolor="white",
        )
        # Embed the chart library inside the file (first chart only) so the
        # dashboard works offline and in previews that block outside scripts.
        divs.append(fig.to_html(full_html=False,
                                include_plotlyjs=True if i == 0 else False,
                                config={"responsive": True, "displaylogo": False}))
    return "\n".join(f'<div class="chart">{d}</div>' for d in divs)


def build_dashboard(data, stats, summary, summary_source, is_sample) -> str:
    rows = "".join(
        f"<tr><td><strong>{r['Commodity']}</strong><br><small>{r['Unit']}</small></td>"
        f"<td>{r['Last price']:,.2f}</td>"
        f"{fmt_pct(r['1 day %'])}{fmt_pct(r['1 week %'])}{fmt_pct(r['1 month %'])}"
        f"<td>{r['6M low']:,.2f} – {r['6M high']:,.2f}</td></tr>"
        for _, r in stats.iterrows()
    )
    banner = ('<div class="banner">SAMPLE DATA — these prices are randomly '
              'generated for demonstration. Run without --sample for real data.</div>'
              if is_sample else "")
    generated = datetime.now().strftime("%B %d, %Y at %H:%M")

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Commodity Market Dashboard</title>
<style>
  body {{ font-family: Inter, system-ui, sans-serif; background:#f4f6fa; color:#141a2e;
         margin:0; padding:24px 16px; }}
  .wrap {{ max-width:1100px; margin:0 auto; }}
  h1 {{ margin:0 0 4px; font-size:1.9rem; }}
  .sub {{ color:#5b6380; margin:0 0 20px; }}
  .banner {{ background:#fff4d6; border:1px solid #f0d58a; padding:10px 14px;
            border-radius:8px; margin-bottom:16px; font-weight:600; }}
  .card {{ background:white; border:1px solid #dde2ee; border-radius:12px;
          padding:20px; margin-bottom:20px; }}
  .card h2 {{ margin:0 0 12px; font-size:1.15rem; }}
  .source {{ font-size:.8rem; color:#5b6380; }}
  table {{ width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; }}
  th, td {{ text-align:left; padding:10px 8px; border-bottom:1px solid #eef0f6; }}
  th {{ font-size:.78rem; text-transform:uppercase; letter-spacing:.05em; color:#5b6380; }}
  .up {{ color:#16a34a; font-weight:600; }} .down {{ color:#dc2626; font-weight:600; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr)); gap:16px; }}
  .chart {{ min-width:0; background:white; border:1px solid #dde2ee; border-radius:12px; overflow:hidden; }}
  .table-wrap {{ overflow-x:auto; }}
  footer {{ color:#5b6380; font-size:.8rem; margin-top:24px; }}
  @media (max-width:500px) {{ .grid {{ grid-template-columns:1fr; }} }}
</style></head>
<body><div class="wrap">
  <h1>Commodity Market Dashboard</h1>
  <p class="sub">Daily prices, trends and an AI-written briefing · Generated {generated}</p>
  {banner}
  <div class="card">
    <h2>Today's briefing</h2>
    {md_to_html(summary)}
    <p class="source">{summary_source}</p>
  </div>
  <div class="card table-wrap">
    <h2>Price overview</h2>
    <table>
      <tr><th>Commodity</th><th>Last price</th><th>1 day</th><th>1 week</th>
          <th>1 month</th><th>6-month range</th></tr>
      {rows}
    </table>
  </div>
  <div class="grid">{build_charts(data)}</div>
  <footer>Data: Yahoo Finance (futures front-month). For education only — not investment advice.</footer>
</div></body></html>"""


# ---------------------------------------------------------------- main
def main():
    parser = argparse.ArgumentParser(description="Build the commodity market dashboard.")
    parser.add_argument("--sample", action="store_true",
                        help="use randomly generated sample data (no internet needed)")
    args = parser.parse_args()

    print("1/4 Loading data...")
    data = load_sample_data() if args.sample else load_real_data()
    if not data:
        raise SystemExit("No data loaded. Check your internet connection or try --sample.")

    print("2/4 Calculating statistics...")
    stats = calculate_stats(data)

    print("3/4 Writing briefing...")
    summary, source = ai_summary(stats, args.sample)

    print("4/4 Building dashboard...")
    OUTPUT_DIR.mkdir(exist_ok=True)
    out = OUTPUT_DIR / "dashboard.html"
    out.write_text(build_dashboard(data, stats, summary, source, args.sample),
                   encoding="utf-8")
    stats.round(4).to_csv(OUTPUT_DIR / "latest_stats.csv", index=False)
    print(f"\nDone! Open {out.resolve()} in your browser.")


if __name__ == "__main__":
    main()
