"""
ask_data.py
-----------
"Ask your data": answers questions about an uploaded table.

With an API key, the AI answers from the table itself. Without one, a
built-in helper answers the common questions (highest, lowest, average,
total, count, trend, top N) so the feature still works.
"""

import re

import pandas as pd

from ai_helper import ask_ai, table_for_prompt


def suggested_questions(date_col, num_cols, label_col) -> list[str]:
    if not num_cols:
        return []
    a = num_cols[0]
    qs = [f"What is the highest {a}?", f"What is the average {a}?"]
    if date_col:
        qs.append(f"How has {a} changed over time?")
    if label_col:
        qs.append(f"Top 3 {label_col} by {a}")
    if len(num_cols) > 1:
        qs.append(f"What is the total {num_cols[1]}?")
    return qs


def _find_column(question: str, columns: list[str]) -> str | None:
    q = question.lower()
    # Longest name first, so "Net revenue" wins over "revenue"
    for col in sorted(columns, key=len, reverse=True):
        name = re.sub(r"\s*\(.*?\)", "", col).strip().lower()
        if name and name in q:
            return col
    for col in columns:  # any word of the column name
        words = [w for w in re.findall(r"[a-z]+", col.lower()) if len(w) > 3]
        if any(w in q for w in words):
            return col
    return None


def _where(df, idx, date_col, label_col) -> str:
    if label_col and pd.notna(df.loc[idx, label_col]):
        return f" ({df.loc[idx, label_col]})"
    if date_col:
        return f" on {df.loc[idx, date_col]:%Y-%m-%d}"
    return ""


def builtin_answer(question, df, date_col, num_cols, label_col) -> str | None:
    q = question.lower()
    if re.search(r"how many (rows|records|entries|items)|number of (rows|records)", q):
        return f"The table has **{len(df):,} rows**."
    col = _find_column(question, num_cols) or (num_cols[0] if num_cols else None)
    if col is None:
        return None
    s = df[col].dropna()
    if s.empty:
        return f"**{col}** has no numbers to work with."

    top = re.search(r"top\s+(\d+)", q)
    bottom = re.search(r"(bottom|lowest)\s+(\d+)", q)
    if top or bottom:
        n = int((top or bottom).group(1) if top else bottom.group(2))
        part = df.dropna(subset=[col]).sort_values(col, ascending=bool(bottom)).head(n)
        key = label_col or date_col
        lines = [f"- {r[key]:%Y-%m-%d}: {r[col]:,.2f}" if key == date_col and key
                 else f"- {r[key] if key else f'Row {i + 1}'}: {r[col]:,.2f}"
                 for i, r in part.iterrows()]
        return f"**{'Top' if top else 'Bottom'} {n} by {col}:**\n" + "\n".join(lines)
    if re.search(r"highest|max|most|largest|biggest|best|peak", q):
        i = s.idxmax()
        return f"The highest **{col}** is **{s.max():,.2f}**{_where(df, i, date_col, label_col)}."
    if re.search(r"lowest|min|least|smallest|worst", q):
        i = s.idxmin()
        return f"The lowest **{col}** is **{s.min():,.2f}**{_where(df, i, date_col, label_col)}."
    if re.search(r"average|mean|typical", q):
        return f"The average **{col}** is **{s.mean():,.2f}** across {s.count()} rows."
    if "median" in q:
        return f"The median **{col}** is **{s.median():,.2f}**."
    if re.search(r"total|sum|overall|altogether", q):
        return f"The total **{col}** is **{s.sum():,.2f}**."
    if re.search(r"trend|change|grow|increase|decrease|over time|went", q) and date_col:
        d = df[[date_col, col]].dropna()
        first, last = d[col].iloc[0], d[col].iloc[-1]
        pct = (last / first - 1) * 100 if first else float("nan")
        direction = "rose" if last > first else "fell" if last < first else "stayed flat"
        return (f"**{col}** {direction} from {first:,.2f} on {d[date_col].iloc[0]:%Y-%m-%d} "
                f"to {last:,.2f} on {d[date_col].iloc[-1]:%Y-%m-%d} ({pct:+.1f}%).")
    return None


def answer_question(question, df, date_col, num_cols, label_col, api_key, history=None):
    """Return (answer_markdown, source_label)."""
    prompt = (
        "You answer questions about a data table for business users. Use only the data "
        "below. Show the key number(s) in bold and keep the answer under 120 words. If the "
        "data can't answer the question, say so and suggest a question it can answer. "
        "Do not give investment advice.\n\n"
        f"Columns: {', '.join(map(str, df.columns))}\n"
        f"Date column: {date_col or 'none'}; number columns: {', '.join(num_cols) or 'none'}\n\n"
        f"DATA (CSV):\n{table_for_prompt(df)}\n"
    )
    if history:
        recent = history[-6:]
        prompt += "\nEarlier in this chat:\n" + "\n".join(
            f"{m['role'].title()}: {m['content']}" for m in recent)
    prompt += f"\n\nQuestion: {question}"
    answer, error = ask_ai(prompt, api_key, max_tokens=500)
    if answer:
        return answer, "AI answer"
    builtin = builtin_answer(question, df, date_col, num_cols, label_col)
    if builtin:
        note = "Built-in answer" + (f" (AI unavailable: {error})" if error else "")
        return builtin, note
    examples = "\n".join(f"- {q}" for q in suggested_questions(date_col, num_cols, label_col))
    return ("I can answer questions about the highest, lowest, average, total, trend or "
            "top N values. Try one of these, or add an API key in the sidebar for free-form "
            f"questions:\n{examples}"), "Built-in helper"
