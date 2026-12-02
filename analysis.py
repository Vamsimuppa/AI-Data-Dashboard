"""
analysis.py
-----------
Phase 2 analysis tools:
    forecast()    simple trend forecast with a likely range
    find_unusual() flags numbers that jump or drop far more than usual
    compare()     compares two tables side by side
"""

import numpy as np
import pandas as pd


# ------------------------------------------------------------------ forecast
def forecast(df, date_col, col, periods=3):
    """
    Fit a straight-line trend and extend it `periods` steps ahead.
    Returns (history_df, forecast_df, info) or None when there's too little data.
    """
    d = df[[date_col, col]].dropna().sort_values(date_col)
    if len(d) < 4:
        return None
    t0 = d[date_col].iloc[0]
    x = (d[date_col] - t0).dt.total_seconds().to_numpy() / 86400  # days
    y = d[col].to_numpy(dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    fitted = slope * x + intercept
    resid_sd = float(np.std(y - fitted, ddof=2)) if len(d) > 2 else 0.0
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float(((y - fitted) ** 2).sum()) / ss_tot if ss_tot else 0.0

    step = d[date_col].diff().median()
    freq = pd.infer_freq(d[date_col]) if len(d) >= 3 else None
    if freq:  # regular calendar steps, e.g. month starts or quarter ends
        future_dates = list(pd.date_range(d[date_col].iloc[-1], periods=periods + 1,
                                          freq=freq)[1:])
    else:
        future_dates = [d[date_col].iloc[-1] + step * (k + 1) for k in range(periods)]
    fx = np.array([(fd - t0).total_seconds() / 86400 for fd in future_dates])
    pred = slope * fx + intercept
    # Wider range further out: about 95% of past ups and downs
    widen = np.sqrt(1 + np.arange(1, periods + 1) / len(d))
    fc = pd.DataFrame({date_col: future_dates, "Forecast": pred,
                       "Low": pred - 1.96 * resid_sd * widen,
                       "High": pred + 1.96 * resid_sd * widen})
    step_days = step.total_seconds() / 86400
    info = {
        "per_step": slope * step_days,
        "step_label": _step_label(step_days),
        "r2": r2,
        "reliability": "strong" if r2 >= 0.7 else "moderate" if r2 >= 0.4 else "weak",
    }
    hist = d.assign(Trend=fitted)
    return hist, fc, info


def _step_label(days: float) -> str:
    if days <= 1.5:
        return "day"
    if days <= 8:
        return "week"
    if days <= 35:
        return "month"
    if days <= 100:
        return "quarter"
    return "year"


def forecast_sentence(col, fc, info, date_col) -> str:
    last = fc.iloc[-1]
    direction = "up" if info["per_step"] > 0 else "down"
    return (f"If the past trend continues, **{col}** goes {direction} by about "
            f"{abs(info['per_step']):,.2f} per {info['step_label']}, reaching about "
            f"**{last['Forecast']:,.2f}** by {last[date_col]:%b %d, %Y} "
            f"(likely range {last['Low']:,.2f} to {last['High']:,.2f}). "
            f"The trend fits the past data {info['reliability']}ly (R-squared = {info['r2']:.2f}).")


# ------------------------------------------------------------------ unusual numbers
def find_unusual(df, date_col, col, sensitivity=3.0) -> pd.DataFrame:
    """
    Flag unusual values using a robust score (median and MAD), which isn't thrown
    off by the outliers themselves. With dates, it looks at the change from the
    previous value; otherwise at the values themselves.
    """
    d = df.dropna(subset=[col]).copy()
    if date_col:
        d = d.sort_values(date_col)
        series = d[col].pct_change() * 100
        what = "change vs previous (%)"
    else:
        series = d[col]
        what = "value"
    s = series.dropna()
    if len(s) < 5:
        return pd.DataFrame()
    median = s.median()
    mad = (s - median).abs().median() * 1.4826
    if mad == 0:
        mad = s.std() or 1
    score = (series - median) / mad
    flagged = d.loc[score.abs() >= sensitivity].copy()
    if flagged.empty:
        return flagged
    flagged["Checked"] = what
    flagged["Amount"] = series.loc[flagged.index].round(2)
    flagged["How unusual"] = score.loc[flagged.index].abs().round(1)
    flagged["Direction"] = np.where(series.loc[flagged.index] > median, "Jump up", "Drop")
    return flagged


# ------------------------------------------------------------------ compare
def compare(a, b, name_a="File A", name_b="File B", label_a=None, label_b=None,
            nums_a=(), nums_b=()):
    """Return (summary_df, row_diff_df_or_None, only_a, only_b)."""
    common = [c for c in nums_a if c in nums_b]
    rows = []
    for c in common:
        ta, tb = a[c].sum(), b[c].sum()
        rows.append({"Measure": c, f"{name_a} total": ta, f"{name_b} total": tb,
                     "Difference": tb - ta,
                     "Change %": (tb / ta - 1) * 100 if ta else np.nan,
                     f"{name_a} average": a[c].mean(), f"{name_b} average": b[c].mean()})
    summary = pd.DataFrame(rows)

    row_diff = None
    if label_a and label_b and common:
        left = a[[label_a] + common].groupby(label_a, as_index=False).sum()
        right = b[[label_b] + common].groupby(label_b, as_index=False).sum()
        merged = left.merge(right, left_on=label_a, right_on=label_b, how="outer",
                            suffixes=(f" ({name_a})", f" ({name_b})"))
        key = merged[label_a].fillna(merged[label_b]) if label_a != label_b else merged[label_a]
        out = pd.DataFrame({"Item": key.astype(str)})
        for c in common:
            ca, cb = f"{c} ({name_a})", f"{c} ({name_b})"
            out[ca], out[cb] = merged[ca], merged[cb]
            out[f"{c} change"] = merged[cb] - merged[ca]
        first_a, first_b = f"{common[0]} ({name_a})", f"{common[0]} ({name_b})"
        out.insert(1, "Status", np.select(
            [merged[first_a].isna(), merged[first_b].isna()],
            [f"Only in {name_b}", f"Only in {name_a}"], default="In both"))
        row_diff = out
    only_a = [c for c in a.columns if c not in b.columns]
    only_b = [c for c in b.columns if c not in a.columns]
    return summary, row_diff, only_a, only_b


# ------------------------------------------------------------------ compare many periods
import re as _re

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def guess_period(filename: str):
    """
    Guess the month a file covers from its name, e.g. 'sales_2026_07.xlsx',
    'report-2026-07.csv', 'October 2026.pdf', 'sales_oct.xlsx'.
    Returns (sort_key, pretty_label) or (None, None).
    """
    name = filename.rsplit(".", 1)[0].lower()
    m = _re.search(r"(20\d{2})[-_ .]?(0[1-9]|1[0-2])(?!\d)", name)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return (y, mo), pd.Timestamp(year=y, month=mo, day=1).strftime("%b %Y")
    m = _re.search(r"(0[1-9]|1[0-2])[-_ .](20\d{2})", name)
    if m:
        mo, y = int(m.group(1)), int(m.group(2))
        return (y, mo), pd.Timestamp(year=y, month=mo, day=1).strftime("%b %Y")
    for word in _re.findall(r"[a-z]+", name):
        key = word[:3]
        full = ["january", "february", "march", "april", "may", "june", "july", "august",
                "september", "october", "november", "december"][_MONTHS[key] - 1] if key in _MONTHS else ""
        if full and len(word) >= 3 and (full.startswith(word) or word == "sept"):
            y = _re.search(r"20\d{2}", name)
            year = int(y.group(0)) if y else 0
            label = pd.Timestamp(year=year or 2000, month=_MONTHS[key], day=1).strftime(
                "%b %Y" if year else "%b")
            return (year, _MONTHS[key]), label
    return None, None


def fmt_num(v) -> str:
    """1234.0 -> '1,234'; 1234.5 -> '1,234.50'."""
    try:
        return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"
    except (TypeError, ValueError):
        return str(v)


def compare_many(periods):
    """
    periods: list of dicts in time order, each {"label", "df", "label_col", "nums"}.
    Returns dict with:
      measures   numbers that every file has
      totals     one row per period: total of each measure + % change vs previous
      items      {measure: table of item x period, with change and status} (if items found)
      highlights list of plain-English sentences
    """
    labels = [p["label"] for p in periods]
    measures = [c for c in periods[0]["nums"] if all(c in p["nums"] for p in periods[1:])]
    out = {"measures": measures, "totals": pd.DataFrame(), "items": {}, "highlights": []}
    if not measures:
        return out

    rows = []
    for p in periods:
        row = {"Period": p["label"]}
        for c in measures:
            row[c] = p["df"][c].sum()
        rows.append(row)
    totals = pd.DataFrame(rows)
    for c in measures:
        totals[f"{c} vs previous %"] = totals[c].pct_change() * 100
    out["totals"] = totals

    has_items = all(p["label_col"] for p in periods)
    if has_items:
        for c in measures:
            frames = []
            for p in periods:
                g = p["df"].groupby(p["df"][p["label_col"]].astype(str).str.strip())[c].sum()
                frames.append(g.rename(p["label"]))
            table = pd.concat(frames, axis=1)[labels]
            first, last = table[labels[0]], table[labels[-1]]
            table["Change (first → last)"] = last - first
            table["Change %"] = (last / first - 1) * 100
            present = table[labels].notna()

            def status(row):
                seen = [lab for lab in labels if row[lab]]
                if len(seen) == len(labels):
                    return "In every period"
                if not row[labels[0]] and row[labels[-1]]:
                    return f"New from {seen[0]}"
                if row[labels[0]] and not row[labels[-1]]:
                    return f"Dropped after {seen[-1]}"
                return "Comes and goes"
            table.insert(0, "Status", present.apply(status, axis=1))
            table.index.name = "Item"
            out["items"][c] = table.reset_index()

    # Highlights in plain English
    hl = []
    for c in measures[:3]:
        t = totals[c]
        ch = (t.iloc[-1] / t.iloc[0] - 1) * 100 if t.iloc[0] else float("nan")
        direction = "rose" if ch > 0 else "fell" if ch < 0 else "stayed flat"
        hl.append(f"**{c}** {direction} from {fmt_num(t.iloc[0])} in {labels[0]} to "
                  f"{fmt_num(t.iloc[-1])} in {labels[-1]} ({ch:+.1f}%).")
        pc = totals[f"{c} vs previous %"]
        if pc.notna().sum() >= 2:
            up, down = pc.idxmax(), pc.idxmin()
            hl.append(f"Biggest jump in {c}: **{labels[up]}** ({pc[up]:+.1f}% vs the period before). "
                      f"Biggest drop: **{labels[down]}** ({pc[down]:+.1f}%).")
    if out["items"]:
        c = measures[0]
        t = out["items"][c].dropna(subset=["Change (first → last)"])
        if not t.empty:
            g, d = t.loc[t["Change (first → last)"].idxmax()], t.loc[t["Change (first → last)"].idxmin()]
            hl.append(f"Strongest grower in {c}: **{g['Item']}** ({'+' if g['Change (first → last)'] >= 0 else ''}{fmt_num(g['Change (first → last)'])}). "
                      f"Weakest: **{d['Item']}** ({'+' if d['Change (first → last)'] >= 0 else ''}{fmt_num(d['Change (first → last)'])}).")
        new = out["items"][c][out["items"][c]["Status"].str.startswith("New")]["Item"].tolist()
        gone = out["items"][c][out["items"][c]["Status"].str.startswith("Dropped")]["Item"].tolist()
        if new:
            hl.append("New items: " + ", ".join(f"**{x}**" for x in new) + ".")
        if gone:
            hl.append("Dropped items: " + ", ".join(f"**{x}**" for x in gone) + ".")
    out["highlights"] = hl
    return out
