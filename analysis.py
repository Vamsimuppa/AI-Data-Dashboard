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
