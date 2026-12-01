"""
survey.py
---------
Phase 3: survey analyzer for research data (e.g. questionnaires with
Likert-scale items such as 1-5 or "Strongly disagree" ... "Strongly agree").

    detect_survey(df)        finds rating items, group columns and open-text columns
    item_summary(...)        n, mean, SD, median and % positive (top-2 box) per item
    cronbach_alpha(items)    internal consistency of a set of items
    compare_groups(...)      Welch t-test (2 groups) or one-way ANOVA (3+ groups)
"""

import numpy as np
import pandas as pd

# Text scales, lowest to highest. Matching ignores case and extra spaces.
TEXT_SCALES = [
    ["strongly disagree", "disagree", "neutral", "agree", "strongly agree"],
    ["strongly disagree", "disagree", "neither agree nor disagree", "agree", "strongly agree"],
    ["strongly disagree", "disagree", "somewhat disagree", "neutral", "somewhat agree",
     "agree", "strongly agree"],
    ["very dissatisfied", "dissatisfied", "neutral", "satisfied", "very satisfied"],
    ["never", "rarely", "sometimes", "often", "always"],
    ["very poor", "poor", "fair", "good", "excellent"],
    ["poor", "fair", "good", "very good", "excellent"],
    ["very unlikely", "unlikely", "neutral", "likely", "very likely"],
    ["not at all important", "slightly important", "moderately important",
     "very important", "extremely important"],
]


def _norm(v) -> str:
    return " ".join(str(v).strip().lower().replace("’", "'").split())


def detect_survey(df: pd.DataFrame):
    """
    Returns (numeric_df, items, scales, groups, open_text)
      items:  rating columns converted to numbers
      scales: {item: (min, max, labels or None)}
      groups: columns that split respondents into 2-10 groups
    """
    out = df.copy()
    items, scales, groups, open_text = [], {}, [], []
    for col in df.columns:
        s = df[col].dropna()
        if s.empty:
            continue
        values = {_norm(v) for v in s}
        matched = False
        for scale in TEXT_SCALES:
            if values <= set(scale) and len(values) >= 2:
                mapping = {label: i + 1 for i, label in enumerate(scale)}
                out[col] = df[col].map(lambda v: mapping.get(_norm(v)) if pd.notna(v) else np.nan)
                items.append(col)
                scales[col] = (1, len(scale), scale)
                matched = True
                break
        if matched:
            continue
        num = pd.to_numeric(s, errors="coerce")
        if num.notna().all():
            is_int = (num % 1 == 0).all()
            lo, hi = num.min(), num.max()
            if is_int and lo >= 0 and hi <= 11 and num.nunique() <= 11 and hi - lo >= 2:
                out[col] = pd.to_numeric(df[col], errors="coerce")
                items.append(col)
                low_end = 0 if lo == 0 else 1
                high_end = int(max(hi, 5 if hi <= 5 else 7 if hi <= 7 else 10 if hi <= 10 else 11))
                scales[col] = (low_end, high_end, None)
            continue
        text = s.astype(str)
        text = text[text.str.strip() != ""]
        if text.str.len().mean() > 25:
            open_text.append(col)
        elif 2 <= text.nunique() <= 10 and text.nunique() < len(text):
            groups.append(col)
    return out, items, scales, groups, open_text


def item_summary(df, items, scales) -> pd.DataFrame:
    rows = []
    for c in items:
        s = df[c].dropna()
        lo, hi, _ = scales[c]
        top2 = (s >= hi - 1).mean() * 100 if len(s) else np.nan
        bottom2 = (s <= lo + 1).mean() * 100 if len(s) else np.nan
        rows.append({"Item": c, "Responses": int(s.count()), "Scale": f"{lo}–{hi}",
                     "Mean": s.mean(), "SD": s.std(), "Median": s.median(),
                     "% positive (top 2)": top2, "% negative (bottom 2)": bottom2})
    return pd.DataFrame(rows)


def distribution(df, item, scales) -> pd.DataFrame:
    lo, hi, labels = scales[item]
    counts = df[item].value_counts().reindex(range(lo, hi + 1), fill_value=0)
    total = counts.sum() or 1
    names = [labels[v - 1].title() if labels else str(v) for v in counts.index]
    return pd.DataFrame({"Answer": names, "Count": counts.values,
                         "Percent": counts.values / total * 100})


def cronbach_alpha(items_df: pd.DataFrame) -> float | None:
    d = items_df.dropna()
    k = d.shape[1]
    if k < 2 or len(d) < 3:
        return None
    item_var = d.var(axis=0, ddof=1).sum()
    total_var = d.sum(axis=1).var(ddof=1)
    if total_var == 0:
        return None
    return float(k / (k - 1) * (1 - item_var / total_var))


def alpha_label(alpha: float) -> str:
    if alpha >= 0.9:
        return "excellent"
    if alpha >= 0.8:
        return "good"
    if alpha >= 0.7:
        return "acceptable"
    if alpha >= 0.6:
        return "questionable"
    return "poor"


def compare_groups(df, group_col, item):
    """Return (table, test_name, statistic, p_value, plain_sentence)."""
    from scipy import stats

    d = df[[group_col, item]].dropna()
    table = (d.groupby(group_col)[item].agg(["count", "mean", "std"])
             .rename(columns={"count": "Responses", "mean": "Mean", "std": "SD"})
             .reset_index())
    samples = [g[item].to_numpy() for _, g in d.groupby(group_col) if len(g) >= 2]
    if len(samples) < 2:
        return table, None, None, None, "Each group needs at least 2 responses to compare."
    if len(samples) == 2:
        stat, p = stats.ttest_ind(*samples, equal_var=False)
        test = "Welch t-test"
    else:
        stat, p = stats.f_oneway(*samples)
        test = "One-way ANOVA"
    p_text = "p < 0.001" if p < 0.001 else f"p = {p:.3f}"
    best = table.sort_values("Mean").iloc[-1]
    worst = table.sort_values("Mean").iloc[0]
    if p < 0.05:
        sentence = (f"The groups differ on **{item}** ({p_text}). **{best[group_col]}** "
                    f"scored highest (mean {best['Mean']:.2f}) and **{worst[group_col]}** "
                    f"lowest ({worst['Mean']:.2f}).")
    else:
        sentence = (f"No clear difference between groups on **{item}** ({p_text}); the gaps "
                    "could be due to chance.")
    return table, test, float(stat), float(p), sentence
