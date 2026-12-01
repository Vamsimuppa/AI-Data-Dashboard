"""
AI Data Dashboard — web app
---------------------------
Tabs:
  Analyze          upload any file → briefing, charts, forecast, unusual numbers,
                   "Ask your data" chat, and an editable AI report (Word/PDF)
  Compare          two files side by side
  Survey           Likert-scale survey analysis for research
  Convert & merge  convert one file, batch convert many, merge many into one
  Live prices      commodity futures with a briefing

Run locally:
    streamlit run app.py
"""

import hashlib
import io
import os
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from ai_helper import AI_MODEL, ask_ai
from analysis import compare, find_unusual, forecast, forecast_sentence
from ask_data import answer_question, suggested_questions
from converter import TARGETS, convert, merge_tables
from data_loader import SUPPORTED, load_tables, prepare_table
from ocr import ocr_available
from report import (DEFAULT_STYLE, FONTS, draft_report, make_chart_images, to_docx,
                    to_pdf, to_preview_html)
from survey import (alpha_label, compare_groups, cronbach_alpha, detect_survey,
                    distribution, item_summary)

st.set_page_config(page_title="AI Data Dashboard", page_icon="📊", layout="wide")
FILE_TYPES = [e.lstrip(".") for e in SUPPORTED]


# ================================================================== helpers
def server_api_key() -> str | None:
    """Key set by the app owner (Streamlit secrets or environment variable)."""
    try:
        if "ANTHROPIC_API_KEY" in st.secrets:
            return st.secrets["ANTHROPIC_API_KEY"]
    except Exception:  # no secrets file
        pass
    return os.getenv("ANTHROPIC_API_KEY")


def api_key() -> str | None:
    return server_api_key() or st.session_state.get("user_api_key") or None


@st.cache_data(show_spinner="Reading file...")
def cached_tables(file_bytes: bytes, filename: str):
    return load_tables(file_bytes, filename)


def file_id(file_bytes: bytes, name: str) -> str:
    return hashlib.md5(file_bytes).hexdigest()[:10] + name


def pick_table(file_bytes, filename, key):
    """Read a file and let the person pick one of its tables. Returns prepared data or None."""
    try:
        tables = cached_tables(file_bytes, filename)
    except Exception as e:
        st.error(f"Couldn't read **{filename}**: {e}")
        return None
    names = [n for n, _ in tables]
    choice = st.selectbox(f"Found {len(tables)} table(s) in {filename}:", names,
                          key=f"pick_{key}") if len(tables) > 1 else names[0]
    raw = dict(tables)[choice]
    df, date_col, num_cols, label_col = prepare_table(raw)
    return {"df": df, "date": date_col, "nums": num_cols, "label": label_col,
            "table": choice, "file": filename}


def time_series_stats(df, date_col, cols) -> pd.DataFrame:
    rows = []
    for c in cols:
        s = df[[date_col, c]].dropna()
        if s.empty:
            continue
        first, last = s[c].iloc[0], s[c].iloc[-1]
        prev = s[c].iloc[-2] if len(s) > 1 else None
        rows.append({"Measure": c, "Latest": last,
                     "Latest date": s[date_col].iloc[-1].strftime("%Y-%m-%d"),
                     "Change vs previous %": (last / prev - 1) * 100 if prev else None,
                     "Change since start %": (last / first - 1) * 100 if first else None,
                     "Highest": s[c].max(), "Lowest": s[c].min(), "Average": s[c].mean()})
    return pd.DataFrame(rows)


def category_stats(df, label_col, cols) -> pd.DataFrame:
    rows = []
    for c in cols:
        s = df[c].dropna()
        if s.empty:
            continue
        row = {"Measure": c, "Total": s.sum(), "Average": s.mean(),
               "Highest": s.max(), "Lowest": s.min(), "Rows": int(s.count())}
        if label_col:
            row["Highest is"] = str(df.loc[s.idxmax(), label_col])
            row["Lowest is"] = str(df.loc[s.idxmin(), label_col])
        rows.append(row)
    return pd.DataFrame(rows)


def rule_based_briefing(stats: pd.DataFrame, is_time: bool) -> str:
    if stats.empty:
        return "No numeric data to summarize."
    if "1 week %" in stats.columns:  # commodity prices from the Live prices tab
        from dashboard import rule_summary

        return rule_summary(stats)
    lines = []
    if is_time:
        s = stats.dropna(subset=["Change since start %"]).sort_values("Change since start %")
        if not s.empty:
            top, bottom = s.iloc[-1], s.iloc[0]
            lines.append(f"**{top['Measure']}** changed the most over the period "
                         f"({top['Change since start %']:+.1f}%), while **{bottom['Measure']}** "
                         f"changed the least ({bottom['Change since start %']:+.1f}%).")
        for _, r in stats.iterrows():
            pos = "at its highest point" if r["Latest"] >= r["Highest"] else (
                "at its lowest point" if r["Latest"] <= r["Lowest"] else
                f"between its low of {r['Lowest']:,.2f} and high of {r['Highest']:,.2f}")
            lines.append(f"- {r['Measure']} is now {r['Latest']:,.2f}, {pos}.")
    else:
        for _, r in stats.iterrows():
            extra = (f" (highest: {r['Highest is']}, lowest: {r['Lowest is']})"
                     if "Highest is" in r and pd.notna(r.get("Highest is")) else "")
            lines.append(f"- **{r['Measure']}**: total {r['Total']:,.2f}, "
                         f"average {r['Average']:,.2f}{extra}.")
    return "\n".join(lines)


@st.cache_data(show_spinner="Writing briefing...")
def briefing(stats: pd.DataFrame, context: str, is_time: bool, key: str | None):
    prompt = (
        "You are a business analyst writing for busy managers who are not data experts. "
        "Using ONLY the statistics below, write a short briefing (under 200 words): one "
        "headline sentence, then 3-5 bullet points on the most important patterns and what "
        "they could mean for the business. Don't invent causes you cannot see in the data; "
        "use 'possibly' when speculating. Don't give investment advice.\n\n"
        f"Context: {context}\n\n" + stats.round(2).to_string(index=False))
    text, error = ask_ai(prompt, key, max_tokens=700)
    if text:
        return text, f"Written by AI ({AI_MODEL})"
    note = " (AI unavailable: " + error + ")" if error else \
        " · add an Anthropic API key in the sidebar for an AI-written briefing"
    return rule_based_briefing(stats, is_time), "Automatic summary" + note


def chart(fig, height=320):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=45, b=10))
    return fig


def sample_sales() -> tuple[bytes, str]:
    dates = pd.date_range("2025-01-01", periods=23, freq="MS")
    rng = np.random.default_rng(7)
    revenue = 42000 + np.arange(23) * 1100 + rng.normal(0, 1500, 23)
    revenue[15] *= 0.72  # one unusual drop to show the alerts
    costs = 30000 + np.arange(23) * 520 + rng.normal(0, 700, 23)
    df = pd.DataFrame({"Month": dates.strftime("%b %Y"),
                       "Revenue ($)": [f"${v:,.0f}" for v in revenue],
                       "Costs ($)": [f"${v:,.0f}" for v in costs],
                       "New customers": (120 + np.arange(23) * 5 + rng.normal(0, 8, 23)).astype(int)})
    return df.to_csv(index=False).encode(), "sample_sales.csv"


def sample_survey() -> tuple[bytes, str]:
    rng = np.random.default_rng(11)
    n = 120
    scale = ["Strongly disagree", "Disagree", "Neutral", "Agree", "Strongly agree"]
    team = rng.choice(["Sales", "Operations", "IT"], n)
    boost = np.where(team == "IT", 0.7, np.where(team == "Sales", -0.3, 0))
    base = rng.normal(3.3, 0.8, n) + boost

    def item(shift, noise=0.7):
        return np.clip(np.round(base + shift + rng.normal(0, noise, n)), 1, 5).astype(int)

    df = pd.DataFrame({
        "Respondent": range(1, n + 1),
        "Team": team,
        "Years at company": rng.choice(["Under 2", "2-5", "Over 5"], n),
        "I understand how AI tools can help my work": [scale[v - 1] for v in item(0.2)],
        "I use AI tools at least weekly": [scale[v - 1] for v in item(-0.4)],
        "My company supports learning new tech skills": [scale[v - 1] for v in item(0)],
        "I would like more AI training": [scale[v - 1] for v in item(0.6, 0.9)],
        "Overall job satisfaction (1-5)": item(0.1, 0.9),
        "Comments": rng.choice(["More hands-on workshops would help a lot",
                                "I need clearer guidance on which tools are allowed",
                                "", "Training sessions are too short to be useful"], n),
    })
    return df.to_csv(index=False).encode(), "sample_ai_survey.csv"


def upload_or_sample(label, key, sample_fn, sample_label):
    up = st.file_uploader(label, type=FILE_TYPES, key=f"up_{key}")
    if st.button(sample_label, key=f"sample_btn_{key}"):
        st.session_state[f"sample_{key}"] = True
    if up:
        st.session_state[f"sample_{key}"] = False
        return up.getvalue(), up.name, False
    if st.session_state.get(f"sample_{key}"):
        data, name = sample_fn()
        return data, name, True
    return None, None, False


# ================================================================== sidebar
with st.sidebar:
    st.header("Settings")
    if server_api_key():
        st.success("AI is on for this app.")
    else:
        st.text_input("Anthropic API key (optional)", type="password", key="user_api_key",
                      help="Used only in this session for AI briefings, chat and reports. "
                           "Without it, every feature still works with built-in logic.")
    st.caption("Reads: " + ", ".join(SUPPORTED))
    st.caption("Scanned PDFs and photos: " + ("OCR ready ✓" if ocr_available()
                                               else "OCR not installed"))
    st.caption("For education only. Not financial advice.")

st.title("📊 AI Data Dashboard")
st.write("Upload a file and get charts, forecasts, answers and a ready-to-edit report.")

tab_analyze, tab_compare, tab_survey, tab_convert, tab_market = st.tabs(
    ["Analyze", "Compare files", "Survey analyzer", "Convert & merge", "Live prices"])


# ================================================================== analyze
with tab_analyze:
    data, name, is_sample = upload_or_sample(
        "Upload a data file (Excel, CSV, Word, PDF, JSON, scanned page or photo)",
        "analyze", sample_sales, "Or try it with sample sales data")
    if data:
        if is_sample:
            st.info("Showing **sample data** (made-up numbers for a demo company).")
        t = pick_table(data, name, "analyze")
        if t:
            df, date_col, num_cols, label_col = t["df"], t["date"], t["nums"], t["label"]
            with st.expander("Detected columns (change if needed)"):
                options = ["(none)"] + list(df.columns)
                date_col = st.selectbox("Date column", options,
                                        index=options.index(date_col) if date_col else 0)
                date_col = None if date_col == "(none)" else date_col
                num_cols = st.multiselect("Number columns to analyze",
                                          [c for c in df.columns if c != date_col],
                                          default=num_cols)
                if date_col and not pd.api.types.is_datetime64_any_dtype(df[date_col]):
                    df[date_col] = pd.to_datetime(df[date_col], errors="coerce", format="mixed")
                    df = df.dropna(subset=[date_col]).sort_values(date_col)

            if not num_cols:
                st.warning("No number columns were found. Pick them under 'Detected columns'.")
                st.dataframe(df, width="stretch")
            else:
                is_time = date_col is not None
                stats = (time_series_stats(df, date_col, num_cols) if is_time
                         else category_stats(df, label_col, num_cols))
                context = f"File '{name}', table '{t['table']}', {len(df)} rows" + (
                    f", from {df[date_col].min():%Y-%m-%d} to {df[date_col].max():%Y-%m-%d}"
                    if is_time else "")
                fid = file_id(data, name)

                # Forecast and alerts for the first measure feed the report too
                extras = {}
                if is_time:
                    res = forecast(df, date_col, num_cols[0], 3)
                    if res:
                        extras["Outlook"] = forecast_sentence(num_cols[0], res[1], res[2], date_col)
                flags_total = sum(len(find_unusual(df, date_col, c)) for c in num_cols)
                extras["Unusual numbers"] = (f"{flags_total} unusual value(s) were flagged for review."
                                             if flags_total else "No unusual values were flagged.")

                sub_over, sub_fc, sub_ask, sub_rep = st.tabs(
                    ["Overview", "Forecast & alerts", "Ask your data", "Report"])

                # ---------- overview
                with sub_over:
                    text, source = briefing(stats, context, is_time, api_key())
                    st.subheader("Briefing")
                    st.markdown(text)
                    st.caption(source)
                    st.subheader("Key numbers")
                    cols = st.columns(min(4, len(stats)))
                    for i, (_, r) in enumerate(stats.head(4).iterrows()):
                        if is_time:
                            d = r["Change vs previous %"]
                            cols[i].metric(r["Measure"], f"{r['Latest']:,.2f}",
                                           f"{d:+.1f}% vs previous" if pd.notna(d) else None)
                        else:
                            cols[i].metric(r["Measure"] + " (total)", f"{r['Total']:,.2f}")
                    st.subheader("Charts")
                    ccols = st.columns(2)
                    for i, c in enumerate(num_cols):
                        if is_time:
                            fig = px.line(df, x=date_col, y=c, markers=len(df) < 40, title=c)
                        elif label_col:
                            fig = px.bar(df.head(30), x=label_col, y=c, title=c)
                        else:
                            fig = px.histogram(df, x=c, title=f"Distribution of {c}")
                        ccols[i % 2].plotly_chart(chart(fig), width="stretch")
                    st.subheader("Summary table")
                    st.dataframe(stats.round(2), width="stretch", hide_index=True)
                    st.download_button("Download summary (CSV)", stats.round(4).to_csv(index=False),
                                       file_name="summary.csv", mime="text/csv")
                    with st.expander("See the cleaned data"):
                        st.dataframe(df, width="stretch")

                # ---------- forecast and alerts
                with sub_fc:
                    if is_time:
                        st.subheader("Forecast")
                        fc_col = st.selectbox("Measure to forecast", num_cols, key="fc_col")
                        periods = st.slider("How far ahead", 1, 12, 3, key="fc_periods")
                        res = forecast(df, date_col, fc_col, periods)
                        if res is None:
                            st.info("A forecast needs at least 4 dated values.")
                        else:
                            hist, fc, info = res
                            fig = go.Figure()
                            fig.add_trace(go.Scatter(x=hist[date_col], y=hist[fc_col],
                                                     name="Actual", mode="lines+markers"))
                            fig.add_trace(go.Scatter(x=hist[date_col], y=hist["Trend"],
                                                     name="Trend", line=dict(dash="dot")))
                            fig.add_trace(go.Scatter(
                                x=list(fc[date_col]) + list(fc[date_col])[::-1],
                                y=list(fc["High"]) + list(fc["Low"])[::-1], fill="toself",
                                fillcolor="rgba(47,84,235,0.15)", line=dict(width=0),
                                name="Likely range", hoverinfo="skip"))
                            fig.add_trace(go.Scatter(x=fc[date_col], y=fc["Forecast"],
                                                     name="Forecast", mode="lines+markers",
                                                     line=dict(dash="dash")))
                            st.plotly_chart(chart(fig, 380), width="stretch")
                            st.markdown(forecast_sentence(fc_col, fc, info, date_col))
                            st.caption("A simple straight-line trend. It can't see future events, "
                                       "so treat it as a rough guide.")
                            st.dataframe(fc.assign(**{date_col: fc[date_col].dt.strftime("%Y-%m-%d")})
                                         .round({"Forecast": 2, "Low": 2, "High": 2}), width="stretch",
                                         hide_index=True)
                    else:
                        st.info("Forecasting needs a date column. Pick one under "
                                "'Detected columns' if your data has dates.")

                    st.subheader("Unusual numbers")
                    sens = st.slider("Sensitivity (lower finds more)", 2.0, 5.0, 3.0, 0.5,
                                     key="sens")
                    any_flag = False
                    for c in num_cols:
                        flags = find_unusual(df, date_col, c, sens)
                        if flags.empty:
                            continue
                        any_flag = True
                        st.markdown(f"**{c}**: {len(flags)} unusual value(s)")
                        show = [x for x in [date_col, label_col, c, "Checked", "Amount",
                                            "Direction", "How unusual"] if x]
                        table = flags[show].copy()
                        if date_col:
                            table[date_col] = table[date_col].dt.strftime("%Y-%m-%d")
                        st.dataframe(table, width="stretch", hide_index=True)
                    if not any_flag:
                        st.success("Nothing unusual at this sensitivity.")

                # ---------- ask your data
                with sub_ask:
                    hist_key = f"chat_{fid}"
                    history = st.session_state.setdefault(hist_key, [])
                    st.write("Ask a question about this table in plain English.")
                    sugg = suggested_questions(date_col, num_cols, label_col)
                    scols = st.columns(len(sugg)) if sugg else []
                    clicked = None
                    for i, q in enumerate(sugg):
                        if scols[i].button(q, key=f"sugg_{i}"):
                            clicked = q
                    with st.form("ask_form", clear_on_submit=True):
                        typed = st.text_input("Your question",
                                              placeholder="e.g. Which month had the highest revenue?")
                        sent = st.form_submit_button("Ask")
                    question = clicked or (typed if sent and typed.strip() else None)
                    if question:
                        with st.spinner("Thinking..."):
                            ans, src = answer_question(question, df, date_col, num_cols,
                                                       label_col, api_key(), history)
                        history += [{"role": "user", "content": question},
                                    {"role": "assistant", "content": ans, "source": src}]
                    for m in reversed(history):
                        with st.chat_message(m["role"]):
                            st.markdown(m["content"])
                            if m.get("source"):
                                st.caption(m["source"])
                    if history and st.button("Clear chat"):
                        st.session_state[hist_key] = []
                        st.rerun()

                # ---------- report
                with sub_rep:
                    st.write("Draft a report, edit the text, style it, and download it as "
                             "Word or PDF.")
                    rep_key = f"report_{fid}"
                    title = st.text_input("Report title", value=f"{Path(name).stem.replace('_', ' ').title()} Report")
                    label = "Draft again" if rep_key in st.session_state else "Draft report"
                    if st.button(label, type="primary", key="draft_btn"):
                        with st.spinner("Writing report..."):
                            text_b, _ = briefing(stats, context, is_time, api_key())
                            md, src = draft_report(title, context, stats, df, text_b,
                                                   extras, api_key())
                        st.session_state[rep_key] = md
                        st.session_state[f"{rep_key}_src"] = src
                        st.session_state.pop(f"{rep_key}_editor", None)
                    if rep_key not in st.session_state:
                        st.info("Click **Draft report** to write a first version you can edit.")
                    else:
                        st.caption(st.session_state.get(f"{rep_key}_src", ""))
                        left, right = st.columns([1, 1])
                        with left:
                            st.markdown("**Edit text**")
                            st.caption("Formatting: `# Title` · `## Heading` · `**bold**` · `*italic*` · "
                                       "`__underline__` · `- bullet` · `1. numbered`")
                            md = st.text_area("Report text", st.session_state[rep_key],
                                              height=460, label_visibility="collapsed",
                                              key=f"{rep_key}_editor")
                            st.session_state[rep_key] = md
                            st.markdown("**Style**")
                            s1, s2 = st.columns(2)
                            style = {
                                "title_font": s1.selectbox("Heading font", FONTS,
                                                           index=FONTS.index(DEFAULT_STYLE["title_font"])),
                                "body_font": s2.selectbox("Body font", FONTS,
                                                          index=FONTS.index(DEFAULT_STYLE["body_font"])),
                                "body_size": s1.slider("Text size (pt)", 9, 16, DEFAULT_STYLE["body_size"]),
                                "line_spacing": s2.slider("Line spacing", 1.0, 2.0,
                                                          DEFAULT_STYLE["line_spacing"], 0.05),
                                "heading_color": s1.color_picker("Heading color",
                                                                 DEFAULT_STYLE["heading_color"]),
                                "text_color": s2.color_picker("Text color", DEFAULT_STYLE["text_color"]),
                                "align": s1.radio("Paragraphs", ["Left", "Justified", "Center"],
                                                  horizontal=True),
                                "include_charts": s2.checkbox("Add charts to the file", True),
                            }
                        with right:
                            st.markdown("**Preview**")
                            st.html(to_preview_html(md, style))
                        charts = make_chart_images(df, date_col, num_cols, label_col) \
                            if style["include_charts"] else None
                        stem = title.strip().replace(" ", "_") or "report"
                        d1, d2, d3 = st.columns(3)
                        d1.download_button("Download Word", to_docx(md, style, charts),
                                           file_name=f"{stem}.docx", type="primary",
                                           mime=TARGETS["Word"][1])
                        d2.download_button("Download PDF", to_pdf(md, style, charts),
                                           file_name=f"{stem}.pdf", mime="application/pdf")
                        d3.download_button("Download text (Markdown)", md.encode(),
                                           file_name=f"{stem}.md", mime="text/markdown")
                        st.caption("PDF files use the closest built-in font: Helvetica, Times "
                                   "or Courier. Word files keep your exact font choice.")


# ================================================================== compare
with tab_compare:
    st.write("Compare two files, like this month vs. last month or two suppliers.")
    ca, cb = st.columns(2)
    with ca:
        up_a = st.file_uploader("File A (before / first)", type=FILE_TYPES, key="cmp_a")
        ta = pick_table(up_a.getvalue(), up_a.name, "cmp_a") if up_a else None
    with cb:
        up_b = st.file_uploader("File B (after / second)", type=FILE_TYPES, key="cmp_b")
        tb = pick_table(up_b.getvalue(), up_b.name, "cmp_b") if up_b else None
    if ta and tb:
        name_a, name_b = Path(ta["file"]).stem[:20], Path(tb["file"]).stem[:20]
        if name_a == name_b:
            name_a, name_b = "A", "B"
        summary, row_diff, only_a, only_b = compare(
            ta["df"], tb["df"], name_a, name_b, ta["label"], tb["label"], ta["nums"], tb["nums"])
        if summary.empty:
            st.warning("The two files have no number columns with the same name to compare.")
        else:
            prompt = ("Explain in under 120 words, for a manager, the most important differences "
                      "between these two datasets. Use only these numbers; no investment advice.\n\n"
                      + summary.round(2).to_string(index=False))
            text, _ = ask_ai(prompt, api_key(), 400)
            if not text:
                biggest = summary.reindex(summary["Change %"].abs().sort_values(ascending=False).index).iloc[0]
                text = (f"The biggest change is in **{biggest['Measure']}**: "
                        f"{biggest['Change %']:+.1f}% from {name_a} to {name_b} "
                        f"({biggest['Difference']:+,.2f}).")
            st.subheader("What changed")
            st.markdown(text)
            st.dataframe(summary.round(2), width="stretch", hide_index=True)
            long = summary.melt(id_vars="Measure", value_vars=[f"{name_a} total", f"{name_b} total"],
                                var_name="File", value_name="Total")
            st.plotly_chart(chart(px.bar(long, x="Measure", y="Total", color="File",
                                         barmode="group", title="Totals side by side")),
                            width="stretch")
            if row_diff is not None:
                st.subheader("Item by item")
                st.dataframe(row_diff.round(2), width="stretch", hide_index=True)
            if only_a or only_b:
                st.caption(f"Only in {name_a}: {', '.join(map(str, only_a)) or 'none'} · "
                           f"Only in {name_b}: {', '.join(map(str, only_b)) or 'none'}")
            st.download_button("Download comparison (Excel)",
                               convert([("Summary", summary)] + ([("Item by item", row_diff)]
                                                                 if row_diff is not None else []),
                                       "Excel")[0],
                               file_name="comparison.xlsx", mime=TARGETS["Excel"][1])


# ================================================================== survey
with tab_survey:
    st.write("Upload survey results (one row per respondent). Rating questions like 1–5 or "
             "'Strongly disagree … Strongly agree' are detected automatically.")
    data_s, name_s, sample_s = upload_or_sample("Survey file", "survey", sample_survey,
                                                "Or try a sample AI-adoption survey")
    if data_s:
        if sample_s:
            st.info("Showing a **sample survey** with 120 made-up responses.")
        try:
            raw_s = cached_tables(data_s, name_s)[0][1]
        except Exception as e:
            st.error(f"Couldn't read **{name_s}**: {e}")
            raw_s = None
        if raw_s is not None:
            sdf, items, scales, groups, open_text = detect_survey(raw_s)
            with st.expander("Detected questions (change if needed)"):
                items = st.multiselect("Rating questions", items, default=items)
                groups = st.multiselect("Group columns", [c for c in sdf.columns if c not in items],
                                        default=groups)
            if not items:
                st.warning("No rating questions were found.")
            else:
                summ = item_summary(sdf, items, scales)
                c1, c2, c3 = st.columns(3)
                c1.metric("Responses", len(sdf))
                c2.metric("Rating questions", len(items))
                alpha = cronbach_alpha(sdf[items]) if len(items) >= 2 else None
                c3.metric("Reliability (Cronbach's α)", f"{alpha:.2f}" if alpha is not None else "–",
                          alpha_label(alpha) if alpha is not None else None, delta_color="off")

                st.subheader("Results by question")
                st.dataframe(summ.round(2), width="stretch", hide_index=True)

                def scale_key(i):
                    lo, hi, labels = scales[i]
                    return (lo, hi, tuple(labels) if labels else None)
                groups_by_scale = {}
                for i in items:
                    groups_by_scale.setdefault(scale_key(i), []).append(i)
                dist_items = max(groups_by_scale.values(), key=len)
                same_scale = len(groups_by_scale) == 1
                dist = pd.concat([distribution(sdf, i, scales).assign(Question=i) for i in dist_items])
                fig = px.bar(dist, y="Question", x="Percent", color="Answer", orientation="h",
                             title="How people answered", color_discrete_sequence=
                             ["#c0392b", "#e67e22", "#bdc3c7", "#5dade2", "#1f618d", "#154360", "#0b2545"])
                fig.update_layout(xaxis_title="% of responses", yaxis_title=None, legend_title=None)
                st.plotly_chart(chart(fig, 120 + 45 * len(dist_items)), width="stretch")
                if not same_scale:
                    st.caption("Questions on a different scale are left out of this chart.")

                st.subheader("Reliability of a scale")
                scale_items = st.multiselect("Questions that measure the same idea", items,
                                             default=items[:min(4, len(items))], key="alpha_items")
                if len(scale_items) >= 2:
                    a = cronbach_alpha(sdf[scale_items])
                    if a is not None:
                        st.markdown(f"Cronbach's α = **{a:.2f}** ({alpha_label(a)}). Above 0.70 "
                                    "is usually considered acceptable for research.")

                if groups:
                    st.subheader("Compare groups")
                    g1, g2 = st.columns(2)
                    gcol = g1.selectbox("Group by", groups)
                    gitem = g2.selectbox("Question", items)
                    table, test, stat, p, sentence = compare_groups(sdf, gcol, gitem)
                    st.markdown(sentence)
                    if test:
                        st.caption(f"{test}: statistic = {stat:.2f}, p = {p:.4f}")
                    st.dataframe(table.round(2), width="stretch", hide_index=True)
                    st.plotly_chart(chart(px.box(sdf, x=gcol, y=gitem, points="all",
                                                 title=f"{gitem} by {gcol}")), width="stretch")

                if len(items) >= 2:
                    st.subheader("How the questions relate")
                    corr = sdf[items].corr().round(2)
                    st.plotly_chart(chart(px.imshow(corr, text_auto=True, zmin=-1, zmax=1,
                                                    color_continuous_scale="RdBu",
                                                    title="Correlation between questions"), 460),
                                    width="stretch")

                prompt = ("You're a research assistant. In under 180 words, summarize these "
                          "survey results for a business research report: main strengths, "
                          "weaknesses and one suggestion for further analysis. Use only these "
                          f"numbers.\nReliability alpha: {alpha}\n\n" + summ.round(2).to_string(index=False))
                text, _ = ask_ai(prompt, api_key(), 500)
                st.subheader("Summary")
                if text:
                    st.markdown(text)
                    st.caption("Written by AI")
                else:
                    best = summ.sort_values("Mean").iloc[-1]
                    worst = summ.sort_values("Mean").iloc[0]
                    st.markdown(f"Highest-rated: **{best['Item']}** (mean {best['Mean']:.2f}, "
                                f"{best['% positive (top 2)']:.0f}% positive). Lowest-rated: "
                                f"**{worst['Item']}** (mean {worst['Mean']:.2f}, "
                                f"{worst['% positive (top 2)']:.0f}% positive).")
                if open_text:
                    with st.expander(f"Open-ended answers ({', '.join(open_text)})"):
                        for c in open_text:
                            answers = raw_s[c].dropna().astype(str)
                            answers = answers[answers.str.strip() != ""]
                            st.markdown(f"**{c}** ({len(answers)} answers)")
                            st.dataframe(answers.value_counts().rename("Times given").head(15),
                                         width="stretch")
                st.download_button("Download survey results (Excel)",
                                   convert([("Results by question", summ),
                                            ("Answer distribution", dist)], "Excel")[0],
                                   file_name="survey_results.xlsx", mime=TARGETS["Excel"][1])


# ================================================================== convert & merge
with tab_convert:
    sub_one, sub_batch, sub_merge = st.tabs(["Convert one file", "Batch convert", "Merge files"])

    with sub_one:
        st.write("Turn the tables in a file into another format, for example a PDF table "
                 "into Excel, or a scanned page into a spreadsheet.")
        conv_file = st.file_uploader("File to convert", type=FILE_TYPES, key="convert_upload")
        if conv_file:
            try:
                conv_tables = cached_tables(conv_file.getvalue(), conv_file.name)
            except Exception as e:
                st.error(f"Couldn't read **{conv_file.name}**: {e}")
            else:
                st.success(f"Found {len(conv_tables)} table(s) in {conv_file.name}.")
                names = [n for n, _ in conv_tables]
                picked = st.multiselect("Tables to include", names, default=names)
                target = st.radio("Convert to", list(TARGETS), horizontal=True, key="one_target")
                clean = st.checkbox("Clean numbers and dates (turn '$1,200' into 1200)",
                                    value=target in ("Excel", "CSV", "JSON"), key="one_clean")
                chosen = [(n, df) for n, df in conv_tables if n in picked]
                if not chosen:
                    st.warning("Pick at least one table.")
                else:
                    if clean:
                        chosen = [(n, prepare_table(df)[0]) for n, df in chosen]
                    with st.expander("Preview"):
                        for n, df in chosen[:3]:
                            st.caption(n)
                            st.dataframe(df.head(20), width="stretch", hide_index=True)
                    stem = Path(conv_file.name).stem
                    out, ext, mime = convert(chosen, target, title=stem)
                    st.download_button(f"Download as {target}", out,
                                       file_name=f"{stem}_converted{ext}", mime=mime,
                                       type="primary")

    with sub_batch:
        st.write("Convert many files at once. You'll get one ZIP with every converted file.")
        files = st.file_uploader("Files", type=FILE_TYPES, accept_multiple_files=True,
                                 key="batch_upload")
        target_b = st.radio("Convert all to", list(TARGETS), horizontal=True, key="batch_target")
        clean_b = st.checkbox("Clean numbers and dates", value=target_b in ("Excel", "CSV", "JSON"),
                              key="batch_clean")
        if files:
            buf, report_rows, used = io.BytesIO(), [], set()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for f in files:
                    try:
                        tabs = cached_tables(f.getvalue(), f.name)
                        if clean_b:
                            tabs = [(n, prepare_table(df)[0]) for n, df in tabs]
                        out, ext, _ = convert(tabs, target_b, title=Path(f.name).stem)
                        out_name = f"{Path(f.name).stem}{ext}"
                        if out_name in used:  # e.g. report.pdf and report.docx
                            out_name = f"{Path(f.name).stem}_{Path(f.name).suffix.lstrip('.')}{ext}"
                        used.add(out_name)
                        z.writestr(out_name, out)
                        report_rows.append({"File": f.name, "Tables": len(tabs), "Result": "Converted"})
                    except Exception as e:
                        report_rows.append({"File": f.name, "Tables": 0, "Result": f"Skipped: {e}"})
            st.dataframe(pd.DataFrame(report_rows), width="stretch", hide_index=True)
            done = sum(r["Result"] == "Converted" for r in report_rows)
            if done:
                st.download_button(f"Download {done} converted file(s) (ZIP)", buf.getvalue(),
                                   file_name=f"converted_{target_b.lower()}.zip",
                                   mime="application/zip", type="primary")

    with sub_merge:
        st.write("Combine tables from many files into one, for example 12 monthly reports "
                 "into one yearly sheet. Columns are matched by name.")
        mfiles = st.file_uploader("Files to merge", type=FILE_TYPES, accept_multiple_files=True,
                                  key="merge_upload")
        add_src = st.checkbox("Add a 'Source file' column", True)
        if mfiles:
            named, problems = [], []
            for f in mfiles:
                try:
                    tabs = cached_tables(f.getvalue(), f.name)
                    named.append((f.name, tabs[0][1]))  # biggest table of each file
                except Exception as e:
                    problems.append(f"{f.name}: {e}")
            for p in problems:
                st.warning(f"Skipped {p}")
            if named:
                merged = merge_tables(named, add_src)
                st.success(f"Merged {len(named)} file(s) into {len(merged):,} rows and "
                           f"{merged.shape[1]} columns.")
                st.dataframe(merged.head(200), width="stretch", hide_index=True)
                target_m = st.radio("Download as", ["Excel", "CSV", "JSON"], horizontal=True,
                                    key="merge_target")
                out, ext, mime = convert([("Merged", merged)], target_m)
                st.download_button(f"Download merged {target_m}", out,
                                   file_name=f"merged{ext}", mime=mime, type="primary")


# ================================================================== market
with tab_market:
    st.write("Daily futures prices for copper, gold, crude oil and silver (last 6 months).")
    if st.button("Load live prices"):
        from dashboard import COMMODITIES, calculate_stats, load_real_data

        with st.spinner("Downloading prices..."):
            prices = load_real_data()
        if not prices:
            st.error("Couldn't download prices right now. Please try again later.")
        else:
            mstats = calculate_stats(prices)
            text, source = briefing(mstats, "Commodity futures prices, last 6 months", True, api_key())
            st.subheader("Briefing")
            st.markdown(text)
            st.caption(source)
            st.dataframe(mstats.round(2), width="stretch", hide_index=True)
            mcols = st.columns(2)
            for i, (cname, s) in enumerate(prices.items()):
                fig = px.line(x=s.index, y=s.values,
                              labels={"x": "Date", "y": COMMODITIES[cname][1]}, title=cname)
                mcols[i % 2].plotly_chart(chart(fig, 300), width="stretch")
