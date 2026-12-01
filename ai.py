"""
ai.py
-----
Everything that talks to the AI model, with simple fallbacks so the app still
works when no API key is set.

    ask_data(question, df, context, history, api_key)  -> answer text
    write_report(stats, df, context, api_key)          -> report in Markdown
    briefing(stats, context, is_time, api_key)         -> (text, source label)
"""

import os
import re

import pandas as pd

AI_MODEL = os.getenv("AI_MODEL", "claude-haiku-5-5")
MAX_ROWS_FOR_AI = 400  # send the full table when it is small enough


def _call(api_key: str, system: str, messages: list[dict], max_tokens: int = 900) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    msg = client.messages.create(model=AI_MODEL, max_tokens=max_tokens,
                                 system=system, messages=messages)
    return msg.content[0].text.strip()


def describe_data(df: pd.DataFrame, context: str) -> str:
    """A compact text description of the dataset for the AI to read."""
    parts = [f"Context: {context}", f"Rows: {len(df)}, columns: {len(df.columns)}",
             "Column types: " + ", ".join(f"{c} ({t})" for c, t in df.dtypes.astype(str).items())]
    numeric = df.select_dtypes("number")
    if not numeric.empty:
        parts.append("Summary statistics:\n" + numeric.describe().round(3).to_string())
    if len(df) <= MAX_ROWS_FOR_AI:
        parts.append("Full data (CSV):\n" + df.to_csv(index=False))
    else:
        parts.append(f"First 60 rows of {len(df)} (CSV):\n" + df.head(60).to_csv(index=False))
    return "\n\n".join(parts)


# ------------------------------------------------------------------ chat
def ask_data(question: str, df: pd.DataFrame, context: str,
             history: list[dict] | None = None, api_key: str | None = None) -> str:
    if api_key:
        system = (
            "You are a careful data analyst. Answer questions about the user's dataset "
            "using ONLY the data provided. Show the key numbers you used. If the data "
            "can't answer the question, say so plainly. Keep answers short and clear "
            "for business readers. Don't give investment advice.\n\n"
            + describe_data(df, context)
        )
        msgs = [m for m in (history or [])[-8:] if m["role"] in ("user", "assistant")]
        msgs.append({"role": "user", "content": question})
        try:
            return _call(api_key, system, msgs, max_tokens=700)
        except Exception as e:
            return f"The AI couldn't answer right now ({e}). Here's a quick answer instead:\n\n" \
                   + simple_answer(question, df)
    return simple_answer(question, df)


def simple_answer(question: str, df: pd.DataFrame) -> str:
    """Keyword-based answers for common questions when no AI is available."""
    q = question.lower()
    numeric = list(df.select_dtypes("number").columns)
    if not numeric:
        return "I couldn't find number columns to answer that."
    # Which column is the question about?
    col = next((c for c in numeric if c.lower().split(" (")[0] in q), None)
    targets = [col] if col else numeric
    text_cols = [c for c in df.columns if c not in numeric]
    label = text_cols[0] if text_cols else None

    def where(idx):
        return f" ({label}: {df.loc[idx, label]})" if label is not None else ""

    def fmt(v):
        return f"{v:,.2f}"

    lines = []
    for c in targets:
        s = df[c].dropna()
        if s.empty:
            continue
        if any(w in q for w in ("highest", "max", "most", "biggest", "best", "top", "peak")):
            lines.append(f"Highest {c}: {fmt(s.max())}{where(s.idxmax())}")
        elif any(w in q for w in ("lowest", "min", "least", "smallest", "worst")):
            lines.append(f"Lowest {c}: {fmt(s.min())}{where(s.idxmin())}")
        elif any(w in q for w in ("average", "mean", "typical")):
            lines.append(f"Average {c}: {fmt(s.mean())}")
        elif any(w in q for w in ("total", "sum", "overall")):
            lines.append(f"Total {c}: {fmt(s.sum())}")
        elif any(w in q for w in ("grow", "change", "increase", "decrease", "trend")):
            change = (s.iloc[-1] / s.iloc[0] - 1) * 100 if s.iloc[0] else float("nan")
            lines.append(f"{c} went from {fmt(s.iloc[0])} to {fmt(s.iloc[-1])} ({change:+.1f}%)")
        elif any(w in q for w in ("how many", "count", "rows")):
            lines.append(f"{c} has {s.count()} values")
            break
        else:
            lines.append(f"{c}: total {fmt(s.sum())}, average {fmt(s.mean())}, "
                         f"range {fmt(s.min())} to {fmt(s.max())}")
    note = ("\n\n_Quick answer without AI. Add an API key in the sidebar for full answers "
            "to any question._")
    return ("\n".join(f"- {l}" for l in lines) or "I couldn't answer that from the data.") + note


# ------------------------------------------------------------------ briefing
def rule_based_briefing(stats: pd.DataFrame, is_time: bool) -> str:
    if stats.empty:
        return "No numeric data to summarize."
    lines = []
    if is_time and "Change since start %" in stats:
        s = stats.dropna(subset=["Change since start %"]).sort_values("Change since start %")
        if not s.empty:
            top, bottom = s.iloc[-1], s.iloc[0]
            lines.append(f"**{top['Measure']}** grew the most over the period "
                         f"({top['Change since start %']:+.1f}%), while **{bottom['Measure']}** "
                         f"changed the least ({bottom['Change since start %']:+.1f}%).")
        for _, r in stats.iterrows():
            pos = "at its highest point" if r["Latest"] >= r["Highest"] else (
                "at its lowest point" if r["Latest"] <= r["Lowest"] else
                f"between its low of {r['Lowest']:,.2f} and high of {r['Highest']:,.2f}")
            lines.append(f"- {r['Measure']} is now {r['Latest']:,.2f}, {pos}.")
    elif "Total" in stats:
        for _, r in stats.iterrows():
            extra = (f" (highest: {r['Highest is']}, lowest: {r['Lowest is']})"
                     if "Highest is" in r and pd.notna(r.get("Highest is")) else "")
            lines.append(f"- **{r['Measure']}**: total {r['Total']:,.2f}, "
                         f"average {r['Average']:,.2f}{extra}.")
    else:  # commodity stats from dashboard.py
        for _, r in stats.iterrows():
            lines.append(f"- **{r['Commodity']}**: {r['Last price']:,.2f} {r['Unit']}, "
                         f"{r['1 month %']:+.1f}% over the past month.")
    return "\n".join(lines)


def briefing(stats: pd.DataFrame, context: str, is_time: bool,
             api_key: str | None = None) -> tuple[str, str]:
    if api_key:
        try:
            text = _call(api_key,
                         "You are a business analyst writing for busy managers who are not "
                         "data experts.",
                         [{"role": "user", "content":
                           "Using ONLY the statistics below, write a short briefing (under 200 "
                           "words): one headline sentence, then 3-5 bullet points on the most "
                           "important patterns and what they could mean for the business. "
                           "Don't invent causes you can't see in the data; use 'possibly' when "
                           "speculating. Don't give investment advice.\n\n"
                           f"Context: {context}\n\n" + stats.round(2).to_string(index=False)}])
            return text, f"Written by AI ({AI_MODEL})"
        except Exception as e:
            return rule_based_briefing(stats, is_time), f"Automatic summary (AI failed: {e})"
    return rule_based_briefing(stats, is_time), \
        "Automatic summary · add an Anthropic API key in the sidebar for an AI-written briefing"


# ------------------------------------------------------------------ report
def write_report(stats: pd.DataFrame, df: pd.DataFrame, context: str, is_time: bool,
                 title: str, api_key: str | None = None) -> str:
    """Return a full business report in Markdown, ready for the editor."""
    if api_key:
        try:
            return _call(
                api_key,
                "You write clear, professional business reports in Markdown for managers "
                "who are not data experts. Use only facts from the data given.",
                [{"role": "user", "content":
                  f"Write a report titled '{title}'. Structure: '# {title}', then sections "
                  "'## Executive summary' (3-4 sentences), '## Key findings' (4-6 bullets with "
                  "numbers), '## What this means for the business', '## Recommendations' "
                  "(3-5 numbered, practical), '## About the data' (source, period, caveats). "
                  "Use **bold** for key numbers. Under 600 words. Don't invent causes; mark "
                  "speculation with 'possibly'.\n\n" + describe_data(df, context)
                  + "\n\nPrepared statistics:\n" + stats.round(2).to_string(index=False)}],
                max_tokens=1600)
        except Exception:
            pass
    return template_report(stats, df, context, is_time, title)


def template_report(stats, df, context, is_time, title) -> str:
    """A structured report written from the numbers, used when no AI is available."""
    findings = rule_based_briefing(stats, is_time)
    findings = re.sub(r"^(?!- )(.+)$", r"- \1", findings, flags=re.M)  # make every line a bullet
    table_cols = [c for c in stats.columns if c not in ("Latest date",)][:6]
    header = "| " + " | ".join(table_cols) + " |"
    sep = "| " + " | ".join("---" for _ in table_cols) + " |"
    rows = []
    for _, r in stats[table_cols].iterrows():
        rows.append("| " + " | ".join(
            f"{v:,.2f}" if isinstance(v, (int, float)) and pd.notna(v) else str(v)
            for v in r) + " |")
    return f"""# {title}

## Executive summary

This report summarizes {len(df)} rows of data ({context}). It highlights the main changes and the highest and lowest values for each measure.

## Key findings

{findings}

## Summary table

{header}
{sep}
{chr(10).join(rows)}

## What this means for the business

Write your interpretation here: what is going well, what needs attention, and why.

## Recommendations

1. Add your first recommendation here.
2. Add your second recommendation here.

## About the data

Source: {context}. Figures were cleaned automatically (currency symbols, commas and percent signs removed).
"""
