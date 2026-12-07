"""
dq_checker.py
-------------
Data quality checker and reconciliation, inside SQL Lab.

Check one table:  missing values, duplicate rows and IDs, impossible numbers, future or
                  very old dates, unusual values, inconsistent spellings, freshness.
Reconcile two:    row counts, records missing on either side, values that don't match, totals.

Every check is a SQL query (DuckDB) that is shown on the page, so it can be copied,
learned from, or opened in the SQL editor.
"""

import io
import re
from datetime import date

import numpy as np
import pandas as pd
import streamlit as st

PASS, WARN, FAIL, INFO = "✅ Pass", "⚠️ Warning", "❌ Fail", "ℹ️ Info"
PENALTY = {FAIL: 15, WARN: 5, PASS: 0, INFO: 0}
NON_NEGATIVE = r"qty|quantity|units|price|amount|revenue|sales|cost|count|spend|salary|age|stock|inventory|orders"
MAX_ROWS = 200  # problem rows shown and exported per check


def is_text(s: pd.Series) -> bool:
    return not pd.api.types.is_datetime64_any_dtype(s) and (s.dtype == object or pd.api.types.is_string_dtype(s))


def qi(name: str) -> str:
    """Quote a column or table name for SQL."""
    return '"' + str(name).replace('"', '""') + '"'


def _df(con, sql: str) -> pd.DataFrame:
    return con.sql(sql).df()


def _row(con, sql: str):
    return con.sql(sql).fetchall()[0]


def _one(con, sql: str):
    return _row(con, sql)[0]


def guess_key(df: pd.DataFrame) -> str | None:
    """A column that looks like an ID: name ends in id/no/code/number and values are mostly unique."""
    cands = [c for c in df.columns if re.search(r"(^|_)(id|no|number|code|key)$", str(c), re.I)]
    cands.sort(key=lambda c: (0 if str(c).lower().endswith("id") else 1, df.columns.get_loc(c)))
    for c in cands:
        s = df[c].dropna()
        if len(s) and s.nunique() / len(df) > 0.9:
            return c
    return cands[0] if cands else None


# ------------------------------------------------------------------ one table
def check_table(con, table: str, df: pd.DataFrame, key: str | None) -> list[dict]:
    t, n = qi(table), len(df)
    out = []

    def add(check, column, status, bad, sql, why, fix, rows_sql=None):
        out.append({"Check": check, "Column": column or "(whole table)", "Status": status, "Problem rows": int(bad),
                    "Share": (bad / n * 100) if n else 0.0, "sql": sql, "why": why, "fix": fix, "rows_sql": rows_sql})

    # 1. missing values (empty text counts as missing)
    text = {c: is_text(df[c]) for c in df.columns}
    parts = []
    for c in df.columns:
        blank = f" + SUM(CASE WHEN TRIM(CAST({qi(c)} AS VARCHAR)) = '' THEN 1 ELSE 0 END)" if text[c] else ""
        parts.append(f"SELECT '{c}' AS column_name, COUNT(*) - COUNT({qi(c)}){blank} AS missing FROM {t}")
    sql = "\nUNION ALL\n".join(parts)
    miss = _df(con, sql).set_index("column_name")["missing"].fillna(0)
    for c in df.columns:
        m = int(miss.get(c, 0))
        share = m / n * 100 if n else 0
        status = PASS if m == 0 else FAIL if (c == key or share > 5) else WARN
        if m or c == key:
            add("Missing values", c, status, m,
                f"SELECT COUNT(*) - COUNT({qi(c)}) AS missing\nFROM {t}",
                f"{m:,} row(s) ({share:.1f}%) have no value in **{c}**." if m else f"Every row has a **{c}**.",
                "Fill the gaps from the source system, or agree a default with the data owner. "
                "If this is an ID column, these rows can't be joined to other tables.",
                f"SELECT *\nFROM {t}\nWHERE {qi(c)} IS NULL" + (f" OR TRIM(CAST({qi(c)} AS VARCHAR)) = ''" if text[c] else ""))
    if not any(r["Check"] == "Missing values" for r in out):
        add("Missing values", None, PASS, 0, sql, "No missing values in any column.", "")

    # 2. exact duplicate rows
    sql = f"SELECT COUNT(*) - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {t})) AS duplicate_rows\nFROM {t}"
    d = int(_one(con, sql))
    add("Duplicate rows", None, PASS if d == 0 else FAIL, d, sql,
        f"{d:,} row(s) are exact copies of another row." if d else "No row appears twice.",
        "Remove the copies (keep one of each). Duplicates usually come from loading the same file twice.",
        f"SELECT *, COUNT(*) AS copies\nFROM {t}\nGROUP BY ALL\nHAVING COUNT(*) > 1")

    # 3. duplicate IDs
    if key:
        sql = f"SELECT COUNT(*) AS rows_with_repeated_id\nFROM {t}\nWHERE {qi(key)} IN (\n    SELECT {qi(key)} FROM {t}\n    GROUP BY {qi(key)} HAVING COUNT(*) > 1\n)"
        k = int(_one(con, sql))
        add("Duplicate IDs", key, PASS if k == 0 else FAIL, k, sql,
            f"{k:,} row(s) share an ID with another row, so **{key}** isn't unique." if k else f"Every **{key}** is unique.",
            "Each record should have its own ID. Find out whether these are true duplicates or different records "
            "given the same ID by mistake.",
            f"SELECT {qi(key)}, COUNT(*) AS times\nFROM {t}\nGROUP BY {qi(key)}\nHAVING COUNT(*) > 1\nORDER BY times DESC")

    nums = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and c != key
            and not re.search(r"(^|_)(id|code|zip|year|month)$", str(c), re.I)]
    # 4. impossible negative numbers
    for c in nums:
        if not re.search(NON_NEGATIVE, str(c), re.I):
            continue
        sql = f"SELECT COUNT(*) AS negative_values\nFROM {t}\nWHERE {qi(c)} < 0"
        neg = int(_one(con, sql))
        if neg:
            add("Impossible values", c, FAIL, neg, sql,
                f"{neg:,} row(s) have a negative **{c}**, which shouldn't happen.",
                "Check whether these are returns or refunds recorded as negatives. If so, keep them in a separate "
                "column or table; if not, correct them at the source.",
                f"SELECT *\nFROM {t}\nWHERE {qi(c)} < 0")

    # 5. unusual values (robust: far from the median, in units of typical spread)
    for c in nums:
        s = df[c].dropna()
        if len(s) < 20 or s.nunique() < 5:
            continue
        # positive numbers (prices, amounts) are usually skewed: compare them on a log scale
        logscale = (s >= 0).mean() > 0.95
        x = f"LN(1 + {qi(c)})" if logscale else qi(c)
        only = f" WHERE {qi(c)} >= 0" if logscale else ""   # negatives are reported by "Impossible values"
        sql = (f"WITH stats AS (\n    SELECT MEDIAN({x}) AS med FROM {t}{only}\n),\nspread AS (\n"
               f"    SELECT MEDIAN(ABS({x} - med)) * 1.4826 AS mad FROM {t}, stats{only}\n)\n"
               f"SELECT COUNT(*) AS unusual_values\nFROM {t}, stats, spread\n"
               f"WHERE mad > 0 AND {qi(c)} >= {'0' if logscale else qi(c)} AND ABS({x} - med) / mad > 6")
        u = int(_one(con, sql))
        if u:
            add("Unusual values", c, WARN, u, sql,
                f"{u:,} value(s) in **{c}** are far outside the normal range (more than 6 times the typical spread "
                "from the median).",
                "Check them against the source: they may be typing mistakes (an extra zero) or real one-off events.",
                sql.replace("SELECT COUNT(*) AS unusual_values", f"SELECT {t}.*, ROUND(ABS({x} - med) / mad, 1) AS spreads_from_median")
                + "\nORDER BY spreads_from_median DESC")

    # 6. dates: future, very old, and freshness
    dates = [c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])]
    for c in dates:
        sql = f"SELECT COUNT(*) AS future_dates\nFROM {t}\nWHERE {qi(c)} > CURRENT_DATE"
        f = int(_one(con, sql))
        if f and not re.search(r"due|expir|end|deadline|plan|forecast|delivery", str(c), re.I):
            add("Future dates", c, WARN, f, sql, f"{f:,} row(s) have a **{c}** in the future.",
                "Usually a typing mistake in the year (2062 instead of 2026) or a wrong date format.",
                f"SELECT *\nFROM {t}\nWHERE {qi(c)} > CURRENT_DATE")
        sql = f"SELECT COUNT(*) AS very_old_dates\nFROM {t}\nWHERE {qi(c)} < DATE '1990-01-01'"
        o = int(_one(con, sql))
        if o:
            add("Very old dates", c, WARN, o, sql, f"{o:,} row(s) have a **{c}** before 1990.",
                "Often a placeholder such as 1900-01-01 used for 'unknown'. Replace it with an empty value.",
                f"SELECT *\nFROM {t}\nWHERE {qi(c)} < DATE '1990-01-01'")
    if dates:
        c = dates[0]
        sql = f"SELECT MAX({qi(c)}) AS latest, CURRENT_DATE - CAST(MAX({qi(c)}) AS DATE) AS days_old\nFROM {t}\nWHERE {qi(c)} <= CURRENT_DATE"
        latest, days = _row(con, sql)
        if latest is not None:
            status = PASS if days <= 7 else INFO   # old data is fine for history files, so no penalty
            add("Freshness", c, status, 0, sql,
                f"The newest **{c}** is {pd.Timestamp(latest):%b %-d, %Y}, {days} day(s) ago.",
                "If this data should be up to date, check that the latest load or export ran. "
                "(Ignore this if the file is a historical snapshot.)")

    # 7. inconsistent spellings in text categories
    texts = [c for c in df.columns if text[c] and 1 < df[c].nunique() <= 60 and c != key]
    for c in texts:
        sql = (f"WITH spellings AS (\n    SELECT {qi(c)} AS spelling,\n"
               f"           LOWER(REGEXP_REPLACE(TRIM({qi(c)}), '[^a-zA-Z0-9]', '', 'g')) AS normalized,\n"
               f"           COUNT(*) AS n\n    FROM {t}\n    WHERE {qi(c)} IS NOT NULL\n    GROUP BY 1, 2\n)\n"
               f"SELECT ARG_MAX(spelling, n) AS keep_this,\n       LIST(spelling ORDER BY n DESC) AS spellings,\n"
               f"       SUM(n) - MAX(n) AS rows_to_fix\nFROM spellings\nGROUP BY normalized\nHAVING COUNT(*) > 1")
        v = _df(con, sql)
        if len(v):
            bad_rows = int(v["rows_to_fix"].sum())
            ex = "; ".join(" / ".join(f"“{x}”" for x in sp) for sp in v["spellings"].head(3))
            add("Inconsistent spellings", c, WARN, bad_rows, sql,
                f"**{c}** has the same value written different ways: {ex}.",
                "Pick one spelling for each value (for example with a lookup table) so totals by "
                f"{c} aren't split. The **keep_this** column shows the most common spelling.", sql)

    # 8. email format
    for c in df.columns:
        if re.search(r"e-?mail", str(c), re.I):
            sql = (f"SELECT COUNT(*) AS bad_emails\nFROM {t}\nWHERE {qi(c)} IS NOT NULL\n"
                   f"  AND NOT REGEXP_MATCHES({qi(c)}, '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$')")
            b = int(_one(con, sql))
            add("Email format", c, PASS if b == 0 else WARN, b, sql,
                f"{b:,} email address(es) don't look valid." if b else "All email addresses look valid.",
                "Correct them at the source; invalid emails can't be contacted.",
                sql.replace("SELECT COUNT(*) AS bad_emails", "SELECT *"))
    return out


def score(checks: list[dict]) -> int:
    return max(0, 100 - sum(PENALTY[c["Status"]] for c in checks))


def grade(s: int) -> str:
    return ("Excellent" if s >= 90 else "Good" if s >= 75 else "Needs attention" if s >= 50 else "Poor")


# ------------------------------------------------------------------ two tables
def reconcile(con, src: str, tgt: str, skey: str, tkey: str, pairs: list[tuple[str, str]], tol: float):
    S, T, SK, TK = qi(src), qi(tgt), qi(skey), qi(tkey)
    sqls, res = {}, {}
    sqls["Row counts"] = f"SELECT (SELECT COUNT(*) FROM {S}) AS source_rows,\n       (SELECT COUNT(*) FROM {T}) AS target_rows"
    res["Row counts"] = _df(con, sqls["Row counts"])
    sqls["Missing in target"] = (f"SELECT s.*\nFROM {S} s\nLEFT JOIN {T} t ON t.{TK} = s.{SK}\nWHERE t.{TK} IS NULL")
    sqls["Missing in source"] = (f"SELECT t.*\nFROM {T} t\nLEFT JOIN {S} s ON s.{SK} = t.{TK}\nWHERE s.{SK} IS NULL")
    res["Missing in target"] = _df(con, sqls["Missing in target"])
    res["Missing in source"] = _df(con, sqls["Missing in source"])
    totals, mism = [], []
    for sc, tc in pairs:
        sql = (f"SELECT (SELECT SUM({qi(sc)}) FROM {S}) AS source_total,\n"
               f"       (SELECT SUM({qi(tc)}) FROM {T}) AS target_total")
        a, b = _row(con, sql)
        totals.append({"Measure": sc if sc == tc else f"{sc} ↔ {tc}", "Source total": a, "Target total": b,
                       "Difference": (b or 0) - (a or 0), "sql": sql})
        sql = (f"SELECT s.{SK} AS key,\n       s.{qi(sc)} AS source_value,\n       t.{qi(tc)} AS target_value,\n"
               f"       t.{qi(tc)} - s.{qi(sc)} AS difference\nFROM {S} s\nJOIN {T} t ON t.{TK} = s.{SK}\n"
               f"WHERE ABS(COALESCE(t.{qi(tc)}, 0) - COALESCE(s.{qi(sc)}, 0)) > {tol}\nORDER BY ABS(difference) DESC")
        d = _df(con, sql)
        d.insert(0, "measure", sc)
        mism.append(d)
        sqls[f"Value differences: {sc}"] = sql
    res["Totals"] = pd.DataFrame(totals)
    res["Value differences"] = pd.concat(mism, ignore_index=True) if mism else pd.DataFrame()
    sqls["Matched records"] = f"SELECT COUNT(DISTINCT s.{SK}) AS matched\nFROM {S} s\nJOIN {T} t ON t.{TK} = s.{SK}"
    res["Matched"] = int(_one(con, sqls["Matched records"]))
    return res, sqls


# ------------------------------------------------------------------ report
def excel_report(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, d in sheets.items():
            d2 = d.copy()
            for c in d2.columns:
                if isinstance(d2[c].dtype, pd.DatetimeTZDtype):
                    d2[c] = d2[c].dt.tz_localize(None)
                if d2[c].dtype == object:
                    d2[c] = d2[c].map(lambda v: ", ".join(map(str, v)) if isinstance(v, (list, np.ndarray)) else v)
            d2.head(5000).to_excel(xw, sheet_name=re.sub(r"[\[\]:*?/\\]", "", name)[:31], index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in list(col)[:200])
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
    return buf.getvalue()


def check_summary(table: str, n: int, checks: list[dict]) -> str:
    s = score(checks)
    bad = [c for c in checks if c["Status"] in (FAIL, WARN)]
    lines = [f"Data quality check: {table} ({n:,} rows) on {date.today():%B %-d, %Y}",
             f"Score: {s}/100 ({grade(s)}). {sum(c['Status'] == FAIL for c in checks)} failed check(s), "
             f"{sum(c['Status'] == WARN for c in checks)} warning(s).", ""]
    if bad:
        lines.append("Issues found:")
        for c in bad:
            col = "" if c["Column"] == "(whole table)" else f" in {c['Column']}"
            lines.append(f"- {c['Status'].split(' ', 1)[1]}: {c['Check']}{col}: {c['Problem rows']:,} row(s)")
    else:
        lines.append("No issues found.")
    return "\n".join(lines)


def recon_summary(src, tgt, res, tol) -> str:
    rc = res["Row counts"].iloc[0]
    lines = [f"Reconciliation: {src} (source) vs {tgt} (target) on {date.today():%B %-d, %Y}",
             f"Rows: {int(rc.source_rows):,} in source, {int(rc.target_rows):,} in target; {res['Matched']:,} matched.",
             f"Missing in target: {len(res['Missing in target']):,}. Missing in source: {len(res['Missing in source']):,}.",
             f"Values that differ by more than {tol}: {len(res['Value differences']):,}."]
    for _, r in res["Totals"].iterrows():
        lines.append(f"Total {r['Measure']}: source {r['Source total']:,.2f}, target {r['Target total']:,.2f}, "
                     f"difference {r['Difference']:,.2f}.")
    return "\n".join(lines)


def stakeholder_email(summary: str) -> tuple[str | None, str]:
    from market_chat import ask_any
    prompt = ("Write a short, professional email from a data analyst to business stakeholders about these data "
              "quality findings. Subject line first. Say what was checked, the main issues in plain business "
              "language (what they could affect, for example reports or totals), what the analyst will do next, "
              "and what the analyst needs from the data owner. Under 170 words. Don't invent numbers; use only "
              f"these facts:\n\n{summary}")
    text, who = ask_any(prompt + "\nWrite plain text only: no ** or other markdown.",
                        "You are a careful senior business analyst who writes clear, friendly emails.", 500)
    return (re.sub(r"\*\*|__|^#+\s*", "", text, flags=re.M) if text else text), who


# ------------------------------------------------------------------ page
def _open_in_editor(sql: str):
    st.session_state["sql_query"] = sql
    st.session_state["sql_notes"] = ([], "", "")
    st.session_state["sql_run"] = True
    st.session_state["sql_tool"] = "🧮 Query & AI"


def _share_block(summary: str, key: str):
    with st.expander("📨 Share with stakeholders: summary and email draft"):
        st.code(summary, language=None)
        if st.button("✍️ Draft an email with AI", key=f"{key}_mail"):
            with st.spinner("Writing the email…"):
                text, who = stakeholder_email(summary)
            st.session_state[f"{key}_email"] = (text, who)
        text, who = st.session_state.get(f"{key}_email", (None, ""))
        if text:
            st.text_area("Email draft (edit before sending)", text, height=260, key=f"{key}_emailbox")
            st.caption(f"Written by {who}. Check the facts before sending.")
        elif who == "no_key":
            st.info("Add a free GROQ_API_KEY in Settings → Secrets to draft emails with AI.")


def dq_view(tables: dict[str, pd.DataFrame], con):
    mode = st.segmented_control("Mode", ["🔍 Check one table", "⚖️ Reconcile two tables"],
                                default="🔍 Check one table", key="dq_mode", label_visibility="collapsed") \
        or "🔍 Check one table"
    names = list(tables)

    if mode == "🔍 Check one table":
        st.caption("Runs about a dozen SQL checks on a table and gives it a score out of 100. "
                   "Try **orders_export**: it has planted problems.")
        c1, c2 = st.columns(2)
        default = names.index("orders_export") if "orders_export" in names else 0
        table = c1.selectbox("Table to check", names, index=default, key="dq_table")
        df = tables[table]
        g = guess_key(df)
        opts = ["(no ID column)"] + list(df.columns)
        key = c2.selectbox("ID column (should be unique)", opts, index=opts.index(g) if g in opts else 0,
                           key=f"dq_key_{table}")
        key = None if key == "(no ID column)" else key
        try:
            checks = check_table(con, table, df, key)
        except Exception as e:
            st.error(f"The checks couldn't run on this table: {e}")
            return
        s = score(checks)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Data quality score", f"{s}/100", grade(s), delta_color="off")
        m2.metric("Rows checked", f"{len(df):,}")
        m3.metric("Failed checks", sum(c["Status"] == FAIL for c in checks))
        m4.metric("Warnings", sum(c["Status"] == WARN for c in checks))
        st.progress(s / 100)

        order = {FAIL: 0, WARN: 1, INFO: 2, PASS: 3}
        checks.sort(key=lambda c: (order[c["Status"]], -c["Problem rows"]))
        st.dataframe(pd.DataFrame(checks)[["Status", "Check", "Column", "Problem rows", "Share"]],
                     hide_index=True, width="stretch",
                     column_config={"Share": st.column_config.NumberColumn("Share of rows", format="%.1f%%")})

        st.markdown("##### Details: what's wrong, the SQL that found it, and how to fix it")
        sheets = {"Summary": pd.DataFrame(checks)[["Status", "Check", "Column", "Problem rows", "Share", "why", "fix", "sql"]]
                  .rename(columns={"why": "What we found", "fix": "How to fix", "sql": "SQL"})}
        for i, c in enumerate(checks):
            if c["Status"] == PASS:
                continue
            col = "" if c["Column"] == "(whole table)" else f" · {c['Column']}"
            with st.expander(f"{c['Status']} · {c['Check']}{col} · {c['Problem rows']:,} row(s)"):
                st.markdown(c["why"])
                if c["fix"]:
                    st.markdown(f"**How to fix:** {c['fix']}")
                st.code(c["sql"], language="sql")
                if c["rows_sql"]:
                    try:
                        rows = _df(con, c["rows_sql"] + ("" if "LIMIT" in c["rows_sql"] else f"\nLIMIT {MAX_ROWS}"))
                        st.caption(f"Problem rows (first {MAX_ROWS}):")
                        st.dataframe(rows, hide_index=True, width="stretch", height=min(320, 40 + 35 * len(rows)))
                        sheets[f"{i + 1} {c['Check']}"[:31]] = rows
                    except Exception:
                        pass
                    st.button("Open this SQL in the editor →", key=f"dq_open_{i}", type="tertiary",
                              on_click=_open_in_editor, args=(c["rows_sql"],))
        summary = check_summary(table, len(df), checks)
        st.download_button("⬇️ Download the data quality report (Excel)", excel_report(sheets),
                           f"data_quality_{table}.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
        _share_block(summary, "dq1")
        return

    # ---- reconcile
    st.caption("Compares a **source** table with a **target** table (for example orders vs the finance ledger): "
               "which records are missing on either side, and which values don't match. "
               "Try **orders_export** vs **finance_ledger**.")
    c1, c2 = st.columns(2)
    src = c1.selectbox("Source (the system of record)", names,
                       index=names.index("orders_export") if "orders_export" in names else 0, key="rc_src")
    tgt = c2.selectbox("Target (the copy or report to check)", names,
                       index=names.index("finance_ledger") if "finance_ledger" in names else min(1, len(names) - 1),
                       key="rc_tgt")
    if src == tgt:
        st.info("Pick two different tables.")
        return
    S, T = tables[src], tables[tgt]
    common = [c for c in S.columns if c in T.columns]
    gs, gt = guess_key(S), guess_key(T)
    k1, k2, k3 = st.columns([1, 1, 1])
    skey = k1.selectbox("Match records on (source)", list(S.columns),
                        index=list(S.columns).index(gs) if gs in S.columns else 0, key=f"rc_sk_{src}")
    tkey = k2.selectbox("… and (target)", list(T.columns),
                        index=list(T.columns).index(skey) if skey in T.columns else
                        (list(T.columns).index(gt) if gt in T.columns else 0), key=f"rc_tk_{tgt}")
    tol = k3.number_input("Allowed difference", min_value=0.0, value=0.01, step=0.01, format="%.2f", key="rc_tol",
                          help="Values that differ by less than this count as matching (for rounding).")
    snum = [c for c in S.columns if pd.api.types.is_numeric_dtype(S[c]) and c != skey]
    tnum = [c for c in T.columns if pd.api.types.is_numeric_dtype(T[c]) and c != tkey]
    default_pairs = [c for c in snum if c in tnum and not re.search(r"(^|_)id$", c)][:2]
    measures = st.multiselect("Numbers to compare (same name in both tables)", [c for c in snum if c in tnum],
                              default=default_pairs, key=f"rc_meas_{src}_{tgt}")
    if not measures and snum and tnum:
        st.caption("Or match columns with different names:")
        a, b = st.columns(2)
        sc = a.selectbox("Source number", snum, key="rc_sc")
        tc = b.selectbox("Target number", tnum, key="rc_tc")
        pairs = [(sc, tc)]
    else:
        pairs = [(m, m) for m in measures]
    try:
        res, sqls = reconcile(con, src, tgt, skey, tkey, pairs, tol)
    except Exception as e:
        st.error(f"The reconciliation couldn't run: {e}. Check that the match columns hold the same kind of values.")
        return
    rc = res["Row counts"].iloc[0]
    miss_t, miss_s, diffs = len(res["Missing in target"]), len(res["Missing in source"]), len(res["Value differences"])
    ok = miss_t == 0 and miss_s == 0 and diffs == 0
    (st.success if ok else st.warning)(
        "✅ The two tables reconcile: every record matches." if ok else
        f"The tables don't fully reconcile: **{miss_t:,}** record(s) missing in the target, **{miss_s:,}** extra in "
        f"the target, and **{diffs:,}** value difference(s).")
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Source rows", f"{int(rc.source_rows):,}")
    m2.metric("Target rows", f"{int(rc.target_rows):,}", f"{int(rc.target_rows - rc.source_rows):+,}", delta_color="off")
    m3.metric("Matched", f"{res['Matched']:,}")
    m4.metric("Missing in target", f"{miss_t:,}")
    m5.metric("Values differ", f"{diffs:,}")
    if len(res["Totals"]):
        st.markdown("##### Totals")
        st.dataframe(res["Totals"].drop(columns="sql"), hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="%,.2f")
                                    for c in ("Source total", "Target total", "Difference")})
    for title, frame, sql, fix in [
        ("❌ Missing in target", res["Missing in target"], sqls["Missing in target"],
         "These records exist in the source but never reached the target. Check the load or the filter that feeds it."),
        ("❌ Missing in source", res["Missing in source"], sqls["Missing in source"],
         "These records are in the target but not in the source: duplicates, test records or manual entries."),
        ("⚠️ Values that differ", res["Value differences"], "\n\n".join(v for k, v in sqls.items() if k.startswith("Value")),
         "Same record, different number. Small differences are often rounding or currency; big ones need a look at both systems.")]:
        with st.expander(f"{title} · {len(frame):,} row(s)", expanded=bool(len(frame)) and title.startswith("⚠️")):
            st.markdown(fix)
            st.code(sql, language="sql")
            if len(frame):
                st.dataframe(frame.head(MAX_ROWS), hide_index=True, width="stretch",
                             height=min(320, 40 + 35 * min(len(frame), MAX_ROWS)))
                st.button("Open this SQL in the editor →", key=f"rc_open_{title}", type="tertiary",
                          on_click=_open_in_editor, args=(sql.split("\n\n")[0],))
    summary = recon_summary(src, tgt, res, tol)
    st.download_button("⬇️ Download the reconciliation report (Excel)",
                       excel_report({"Summary": pd.DataFrame({"Result": summary.splitlines()}),
                                     "Totals": res["Totals"].drop(columns="sql"),
                                     "Missing in target": res["Missing in target"],
                                     "Missing in source": res["Missing in source"],
                                     "Values that differ": res["Value differences"]}),
                       f"reconciliation_{src}_vs_{tgt}.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
    _share_block(summary, "rc1")
