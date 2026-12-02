"""
market_data.py
--------------
Free market prices for the Markets page.

Main source: Yahoo Finance (through the yfinance library, no key needed).
Backup:      FRED, the St. Louis Fed's free data service (no key needed), for the
             markets it covers. Every series remembers where it came from.
"""

import io
from datetime import datetime, timezone

import pandas as pd
import requests
import streamlit as st

HEADERS = {"User-Agent": "Mozilla/5.0 (DoDifferentThings market dashboard)"}

# Yahoo ticker -> FRED series used when Yahoo fails (FRED has these for free)
FRED_BACKUP = {
    "^GSPC": "SP500",          # S&P 500
    "^DJI": "DJIA",            # Dow Jones
    "^IXIC": "NASDAQCOM",      # Nasdaq Composite
    "^N225": "NIKKEI225",      # Nikkei 225
    "^VIX": "VIXCLS",          # VIX
    "^TNX": "DGS10",           # US 10-year yield
    "CL=F": "DCOILWTICO",      # WTI crude oil
}


def _clean(s: pd.Series) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce").dropna()
    idx = pd.to_datetime(s.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    s.index = idx.normalize()
    return s[~s.index.duplicated(keep="last")].sort_index()


def _yahoo(tickers: list[str], period: str) -> dict[str, pd.Series]:
    import yfinance as yf

    out = {}
    try:
        df = yf.download(tickers, period=period, interval="1d", progress=False,
                         auto_adjust=False, group_by="ticker", threads=True)
    except Exception:
        return out
    for t in tickers:
        try:
            col = df[t]["Close"] if len(tickers) > 1 else df["Close"]
            if isinstance(col, pd.DataFrame):
                col = col.iloc[:, 0]
            s = _clean(col)
            if len(s) >= 2:
                out[t] = s
        except Exception:
            continue
    return out


def _fred(series_id: str, start: str) -> pd.Series | None:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        s = _clean(df.set_index(df.columns[0])[df.columns[1]])
        return s if len(s) >= 2 else None
    except Exception:
        return None


@st.cache_data(ttl=15 * 60, show_spinner="Loading market prices...")
def load_prices(tickers: tuple[str, ...], period: str = "2y"):
    """
    Returns (prices, sources, loaded_at):
      prices  {ticker: Series of daily closes}
      sources {ticker: "Yahoo Finance" | "FRED (backup)"}
    """
    prices = _yahoo(list(tickers), period)
    sources = {t: "Yahoo Finance" for t in prices}
    start = (pd.Timestamp.today() - pd.Timedelta(days=760)).strftime("%Y-%m-%d")
    for t in tickers:
        if t not in prices and t in FRED_BACKUP:
            s = _fred(FRED_BACKUP[t], start)
            if s is not None:
                prices[t], sources[t] = s, "FRED (backup)"
    return prices, sources, datetime.now(timezone.utc)


@st.cache_data(ttl=12 * 60 * 60, show_spinner="Loading long-term history...")
def load_history(tickers: tuple[str, ...]):
    """Full daily history for the time machine. Returns (prices, sources)."""
    prices = _yahoo(list(tickers), "max")
    sources = {t: "Yahoo Finance" for t in prices}
    for t in tickers:
        if t not in prices and t in FRED_BACKUP:
            s = _fred(FRED_BACKUP[t], "1950-01-01")
            if s is not None:
                prices[t], sources[t] = s, "FRED (backup)"
    return prices, sources


def changes(s: pd.Series) -> dict:
    """Last value and % change over 1 day, 1 week, 1 month and year to date."""
    def pct(n):
        return (s.iloc[-1] / s.iloc[-1 - n] - 1) * 100 if len(s) > n else float("nan")
    ytd = s[s.index >= pd.Timestamp(s.index[-1].year, 1, 1)]
    prev_year = s[s.index < pd.Timestamp(s.index[-1].year, 1, 1)]
    base = prev_year.iloc[-1] if len(prev_year) else (ytd.iloc[0] if len(ytd) else float("nan"))
    return {"Last": s.iloc[-1], "1 day %": pct(1), "1 week %": pct(5), "1 month %": pct(21),
            "Year to date %": (s.iloc[-1] / base - 1) * 100, "As of": s.index[-1].strftime("%b %-d, %Y")}


def biggest_moves(s: pd.Series, days: int = 90, top: int = 8) -> pd.DataFrame:
    """Largest one-day moves (up or down) in the last `days` calendar days."""
    r = (s.pct_change() * 100).dropna()
    r = r[r.index >= r.index[-1] - pd.Timedelta(days=days)]
    picked = r.reindex(r.abs().sort_values(ascending=False).index).head(top)
    return pd.DataFrame({"Date": picked.index, "Move %": picked.values})


def time_machine(s: pd.Series, start: pd.Timestamp, amount: float = 1000.0):
    """
    What `amount` invested at the close on (or just after) `start` is worth now.
    Returns dict or None when the series doesn't go back that far.
    """
    after = s[s.index >= start]
    if after.empty or s.index[0] > start + pd.Timedelta(days=7):
        return None
    first_day, first = after.index[0], after.iloc[0]
    last_day, last = s.index[-1], s.iloc[-1]
    years = max((last_day - first_day).days / 365.25, 1e-9)
    growth = last / first
    path = s[s.index >= first_day] / first * amount
    peak_drop = ((path / path.cummax()) - 1).min() * 100
    return {"Start date": first_day, "Value now": amount * growth, "Total %": (growth - 1) * 100,
            "Per year %": (growth ** (1 / years) - 1) * 100 if years >= 1 else float("nan"),
            "Worst fall %": peak_drop, "Years": years, "path": path}
