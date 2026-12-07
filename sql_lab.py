"""
sql_lab.py
----------
SQL Lab: query your files with SQL.

* Every uploaded file becomes a SQL table (DuckDB, an in-memory SQL engine)
* A sample shop database (orders, customers, products) to practise on
* A SQL editor with results, an automatic chart and a CSV download
* "Ask in plain English": AI writes the SQL, runs it and explains it line by line
* Example queries for the SQL topics interviews ask about (joins, CTEs, window functions...)

Safety: each run uses a fresh in-memory database with file and internet access turned off,
so a query can only see the tables on this page.
"""

import re
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from ai_helper import ask_ai, current_api_key
from data_loader import SUPPORTED, load_tables, prepare_table

MAX_ROWS = 5000          # rows shown and downloaded per query
TIMEOUT_S = 10           # stop queries that run too long


# ------------------------------------------------------------------ sample shop database
@st.cache_data(show_spinner=False)
def sample_database() -> dict[str, pd.DataFrame]:
    """A made-up online shop: 3 related tables, Jan 2025 to Nov 2026."""
    rng = np.random.default_rng(42)
    cats = {"Electronics": [("Wireless Earbuds", 59, 31), ("Smart Watch", 199, 120), ("Bluetooth Speaker", 89, 47),
                            ("USB-C Charger", 25, 9), ("Laptop Stand", 45, 21)],
            "Home": [("Coffee Maker", 79, 41), ("Desk Lamp", 35, 14), ("Air Purifier", 149, 88), ("Blender", 65, 33)],
            "Fitness": [("Yoga Mat", 29, 11), ("Dumbbell Set", 99, 52), ("Running Shoes", 120, 64), ("Fitness Tracker", 79, 38)],
            "Office": [("Notebook Pack", 12, 4), ("Ergonomic Chair", 249, 150), ("Monitor Arm", 69, 30)]}
    products = []
    for cat, items in cats.items():
        for name, price, cost in items:
            products.append({"product_id": len(products) + 101, "product_name": name, "category": cat,
                             "list_price": float(price), "unit_cost": float(cost)})
    products = pd.DataFrame(products)

    regions = ["Northeast", "South", "Midwest", "West"]
    first = ["Ava", "Liam", "Mia", "Noah", "Zoe", "Ethan", "Isha", "Ravi", "Sara", "Omar", "Lena", "Jon", "Priya", "Leo", "Nina"]
    last = ["Patel", "Smith", "Garcia", "Chen", "Johnson", "Khan", "Lee", "Brown", "Rao", "Davis"]
    n_cust = 300
    signup = pd.to_datetime("2024-06-01") + pd.to_timedelta(rng.integers(0, 640, n_cust), unit="D")
    customers = pd.DataFrame({
        "customer_id": np.arange(1, n_cust + 1),
        "customer_name": [f"{rng.choice(first)} {rng.choice(last)}" for _ in range(n_cust)],
        "region": rng.choice(regions, n_cust, p=[.3, .28, .2, .22]),
        "segment": rng.choice(["Consumer", "Small Business", "Corporate"], n_cust, p=[.6, .25, .15]),
        "signup_date": signup.date,
    })

    days = pd.date_range("2025-01-01", "2026-11-30", freq="D")
    rows, oid = [], 50001
    for d in days:
        season = 1.0 + 0.35 * (d.month in (11, 12)) + 0.1 * (d.year == 2026)
        for _ in range(rng.poisson(3.2 * season)):
            c = int(rng.integers(1, n_cust + 1))
            if pd.Timestamp(customers.loc[c - 1, "signup_date"]) > d:
                continue
            p = products.iloc[int(rng.integers(0, len(products)))]
            rows.append({"order_id": oid, "order_date": d.date(), "customer_id": c, "product_id": int(p.product_id),
                         "quantity": int(rng.choice([1, 1, 1, 2, 2, 3, 4])),
                         "unit_price": float(p.list_price),
                         "discount": float(rng.choice([0, 0, 0, 0.05, 0.1, 0.15])),
                         "status": str(rng.choice(["Delivered"] * 17 + ["Returned", "Cancelled"]))})
            oid += 1
    orders = pd.DataFrame(rows)
    orders["order_date"] = pd.to_datetime(orders["order_date"])
    customers["signup_date"] = pd.to_datetime(customers["signup_date"])
    return {"orders": orders, "customers": customers, "products": products}


@st.cache_data(show_spinner=False)
def practice_tables() -> dict[str, pd.DataFrame]:
    """Two tables with planted problems, for the data quality checker:
    orders_export (an export of the orders, with mistakes) and finance_ledger (what finance booked)."""
    db = sample_database()
    o = db["orders"].merge(db["customers"][["customer_id", "region"]], on="customer_id", how="left")
    o["revenue"] = (o["quantity"] * o["unit_price"] * (1 - o["discount"])).round(2)
    o = o[["order_id", "order_date", "customer_id", "region", "product_id", "quantity", "unit_price", "discount",
           "revenue", "status"]].copy()
    clean = o.copy()
    rng = np.random.default_rng(3)
    idx = lambda k: rng.choice(o.index, k, replace=False)
    o.loc[idx(9), "customer_id"] = np.nan                         # missing customer IDs
    o.loc[idx(6), "region"] = None                                # missing regions
    bad = idx(5); o.loc[bad, "quantity"] = -o.loc[bad, "quantity"]  # negative quantities
    o.loc[bad, "revenue"] = -o.loc[bad, "revenue"]
    o.loc[idx(3), "order_date"] = pd.Timestamp("2027-03-15")      # dates in the future (year typo)
    o.loc[idx(2), "unit_price"] = 9999.0                          # an extra digit or two
    v = idx(24)
    o.loc[v[:8], "region"] = "north east"                         # inconsistent spellings
    o.loc[v[8:16], "region"] = "West "
    o.loc[v[16:], "region"] = "MIDWEST"
    o = pd.concat([o, o.sample(12, random_state=5)], ignore_index=True)   # the same rows loaded twice
    dup = o.sample(4, random_state=8).copy(); dup["quantity"] += 1         # a reused order ID
    o = pd.concat([o, dup], ignore_index=True).sort_values("order_date", kind="stable").reset_index(drop=True)
    o["customer_id"] = o["customer_id"].astype("Int64")

    led = clean[["order_id", "order_date", "revenue"]].copy()
    led = led.rename(columns={"order_date": "booked_date"})
    led = led.drop(led.sample(7, random_state=2).index)            # never reached finance
    r = led.sample(6, random_state=4).index
    led.loc[r[:3], "revenue"] = (led.loc[r[:3], "revenue"] + 0.5).round(2)   # small differences
    led.loc[r[3:], "revenue"] = (led.loc[r[3:], "revenue"] * 1.1).round(2)   # bigger differences
    extra = pd.DataFrame({"order_id": [99001, 99002, 99003], "booked_date": pd.to_datetime(["2026-11-03"] * 3),
                          "revenue": [150.0, 89.0, 45.5]})         # booked, but no such order
    led = pd.concat([led, extra], ignore_index=True).reset_index(drop=True)
    return {"orders_export": o, "finance_ledger": led}


SAMPLE_NOTE = ("**Sample shop database** (made-up data): `orders` (one row per order, Jan 2025 – Nov 2026), "
               "`customers` and `products`. Revenue of an order = `quantity * unit_price * (1 - discount)`. "
               "Plus two practice tables for the data quality checker: `orders_export` (an export with planted "
               "mistakes) and `finance_ledger` (what finance booked).")

EXAMPLES = [
    ("1 · Filter and sort: the 10 biggest orders", "SELECT, WHERE, ORDER BY, LIMIT",
     """SELECT order_id, order_date, quantity, unit_price,
       ROUND(quantity * unit_price * (1 - discount), 2) AS revenue
FROM orders
WHERE status = 'Delivered'
ORDER BY revenue DESC
LIMIT 10""",
     ["**SELECT** picks the columns to show, and makes a new one, `revenue`, from a calculation.",
      "**WHERE** keeps only delivered orders.",
      "**ORDER BY revenue DESC** sorts from biggest to smallest; **LIMIT 10** keeps the top 10."]),
    ("2 · Group and total: revenue by category", "GROUP BY, SUM, COUNT, JOIN",
     """SELECT p.category,
       COUNT(*) AS orders,
       ROUND(SUM(o.quantity * o.unit_price * (1 - o.discount)), 2) AS revenue
FROM orders o
JOIN products p ON p.product_id = o.product_id
WHERE o.status = 'Delivered'
GROUP BY p.category
ORDER BY revenue DESC""",
     ["**JOIN** connects each order to its product, so we can use the product's `category`.",
      "**GROUP BY p.category** makes one row per category.",
      "**COUNT(\\*)** counts orders and **SUM(...)** adds up revenue inside each group."]),
    ("3 · Join three tables: revenue by region and segment", "multi-table JOIN",
     """SELECT c.region, c.segment,
       COUNT(DISTINCT c.customer_id) AS customers,
       ROUND(SUM(o.quantity * o.unit_price * (1 - o.discount)), 2) AS revenue
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
JOIN products  p ON p.product_id  = o.product_id
WHERE o.status = 'Delivered'
GROUP BY c.region, c.segment
ORDER BY revenue DESC""",
     ["Two **JOINs** bring in the customer (region, segment) and the product for each order.",
      "**COUNT(DISTINCT ...)** counts each customer once, even if they ordered many times.",
      "Grouping by two columns gives one row per region-and-segment pair."]),
    ("4 · Month-over-month growth", "CTE (WITH), DATE_TRUNC, LAG window function",
     """WITH monthly AS (
    SELECT DATE_TRUNC('month', order_date) AS month,
           SUM(quantity * unit_price * (1 - discount)) AS revenue
    FROM orders
    WHERE status = 'Delivered'
    GROUP BY 1
)
SELECT month,
       ROUND(revenue, 2) AS revenue,
       ROUND(100 * (revenue / LAG(revenue) OVER (ORDER BY month) - 1), 1) AS mom_growth_pct
FROM monthly
ORDER BY month""",
     ["**WITH monthly AS (...)** is a CTE: a named, temporary result we can use like a table.",
      "**DATE_TRUNC('month', ...)** turns each date into the first day of its month, so we can total by month.",
      "**LAG(revenue) OVER (ORDER BY month)** looks at the previous month's revenue; dividing gives the growth %."]),
    ("5 · Top 3 products in each category", "ROW_NUMBER() window function, PARTITION BY",
     """WITH product_sales AS (
    SELECT p.category, p.product_name,
           SUM(o.quantity * o.unit_price * (1 - o.discount)) AS revenue
    FROM orders o JOIN products p ON p.product_id = o.product_id
    WHERE o.status = 'Delivered'
    GROUP BY p.category, p.product_name
)
SELECT category, product_name, ROUND(revenue, 2) AS revenue, rank_in_category
FROM (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY category ORDER BY revenue DESC) AS rank_in_category
    FROM product_sales
)
WHERE rank_in_category <= 3
ORDER BY category, rank_in_category""",
     ["**ROW_NUMBER() OVER (PARTITION BY category ORDER BY revenue DESC)** numbers products 1, 2, 3… "
      "separately inside each category.",
      "The outer **WHERE rank_in_category <= 3** keeps only the top 3 per category.",
      "This 'top N per group' pattern is one of the most common SQL interview questions."]),
    ("6 · Running total of revenue in 2026", "SUM() OVER (cumulative window)",
     """SELECT DATE_TRUNC('month', order_date) AS month,
       ROUND(SUM(quantity * unit_price * (1 - discount)), 2) AS revenue,
       ROUND(SUM(SUM(quantity * unit_price * (1 - discount))) OVER (ORDER BY DATE_TRUNC('month', order_date)), 2) AS running_total
FROM orders
WHERE status = 'Delivered' AND order_date >= DATE '2026-01-01'
GROUP BY 1
ORDER BY 1""",
     ["The inner **SUM(...)** totals each month.",
      "**SUM(...) OVER (ORDER BY month)** adds up every month so far, giving a year-to-date running total."]),
    ("7 · Year-over-year by month: 2025 vs 2026", "CASE WHEN inside SUM (conditional aggregation)",
     """SELECT MONTH(order_date) AS month_number,
       ROUND(SUM(CASE WHEN YEAR(order_date) = 2025 THEN quantity * unit_price * (1 - discount) END), 2) AS revenue_2025,
       ROUND(SUM(CASE WHEN YEAR(order_date) = 2026 THEN quantity * unit_price * (1 - discount) END), 2) AS revenue_2026,
       ROUND(100 * (SUM(CASE WHEN YEAR(order_date) = 2026 THEN quantity * unit_price * (1 - discount) END)
            / SUM(CASE WHEN YEAR(order_date) = 2025 THEN quantity * unit_price * (1 - discount) END) - 1), 1) AS yoy_pct
FROM orders
WHERE status = 'Delivered'
GROUP BY 1
ORDER BY 1""",
     ["**CASE WHEN YEAR(order_date) = 2025 THEN ... END** keeps a value only for 2025 orders (otherwise empty).",
      "Wrapping it in **SUM** totals just those, so one query builds side-by-side columns for each year.",
      "December 2026 is empty because the data stops in November."]),
    ("8 · Repeat customers", "HAVING (filter after grouping)",
     """SELECT c.customer_name, c.region,
       COUNT(*) AS orders,
       ROUND(SUM(o.quantity * o.unit_price * (1 - o.discount)), 2) AS lifetime_revenue
FROM orders o JOIN customers c ON c.customer_id = o.customer_id
WHERE o.status = 'Delivered'
GROUP BY c.customer_name, c.region
HAVING COUNT(*) >= 20
ORDER BY lifetime_revenue DESC""",
     ["**WHERE** filters rows *before* grouping; **HAVING** filters groups *after* grouping.",
      "**HAVING COUNT(\\*) >= 20** keeps only customers with 20 or more orders."]),
    ("9 · Order size buckets", "CASE WHEN to label rows",
     """SELECT CASE
           WHEN quantity * unit_price * (1 - discount) < 50  THEN '1 · Small (under $50)'
           WHEN quantity * unit_price * (1 - discount) < 200 THEN '2 · Medium ($50–199)'
           ELSE '3 · Large ($200+)'
       END AS order_size,
       COUNT(*) AS orders,
       ROUND(AVG(quantity * unit_price * (1 - discount)), 2) AS avg_order_value
FROM orders
WHERE status = 'Delivered'
GROUP BY 1
ORDER BY 1""",
     ["**CASE WHEN** gives every order a label, like an IF formula in Excel.",
      "Grouping by that label counts orders and averages their value in each bucket."]),
    ("10 · Data quality check", "COUNT vs COUNT(column), duplicates",
     """SELECT COUNT(*)                                   AS total_rows,
       COUNT(*) - COUNT(customer_id)              AS missing_customer_ids,
       COUNT(*) - COUNT(DISTINCT order_id)        AS duplicate_order_ids,
       SUM(CASE WHEN quantity <= 0 THEN 1 ELSE 0 END) AS bad_quantities,
       MIN(order_date)                            AS first_order,
       MAX(order_date)                            AS last_order
FROM orders""",
     ["**COUNT(\\*)** counts all rows; **COUNT(column)** skips empty values, so the difference = missing values.",
      "**COUNT(DISTINCT order_id)** counts unique IDs; fewer than total rows means duplicates.",
      "**MIN/MAX(order_date)** checks the data covers the dates you expect (freshness)."]),
]


# ------------------------------------------------------------------ tables from files
def sql_name(text: str, used: set) -> str:
    n = re.sub(r"[^0-9a-zA-Z]+", "_", str(text)).strip("_").lower() or "col"
    if n[0].isdigit():
        n = "t_" + n
    base, k = n, 2
    while n in used:
        n, k = f"{base}_{k}", k + 1
    used.add(n)
    return n


@st.cache_data(show_spinner=False)
def file_tables(data: bytes, filename: str) -> list[tuple[str, pd.DataFrame, dict]]:
    """[(table name, cleaned data with SQL-friendly column names, {sql column: original column})]."""
    out = []
    stem = filename.rsplit(".", 1)[0]
    found = load_tables(data, filename)
    for name, raw in found:
        df, *_ = prepare_table(raw)
        used = set()
        mapping = {sql_name(c, used): str(c) for c in df.columns}
        df = df.copy()
        df.columns = list(mapping)
        part = re.sub(r"(?i)^(sheet|table)\s*:?\s*", "", str(name))
        out.append((stem if len(found) == 1 else f"{stem}_{part}", df, mapping))
    return out


def connect(tables: dict[str, pd.DataFrame]):
    import duckdb
    con = duckdb.connect(config={"enable_external_access": False, "memory_limit": "512MB", "threads": 2})
    for name, df in tables.items():
        con.register(name, df)
    con.execute("SET lock_configuration = true")
    return con


# ------------------------------------------------------------------ running a query
def clean_sql(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", "", sql)
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
    return sql.strip().rstrip(";").strip()


def check_sql(sql: str) -> str | None:
    """None if the query is a single read-only query, otherwise a plain-English reason."""
    s = clean_sql(sql)
    if not s:
        return "Type a query first."
    no_strings = re.sub(r"'(?:[^']|'')*'", "''", s)
    if ";" in no_strings:
        return "Run one query at a time (remove the extra `;`)."
    first = no_strings.split(None, 1)[0].upper()
    if first not in ("SELECT", "WITH", "FROM", "DESCRIBE", "SUMMARIZE", "SHOW", "VALUES", "TABLE", "(SELECT"):
        import difflib
        typo = difflib.get_close_matches(first, ["SELECT", "WITH"], n=1, cutoff=0.6)
        if typo:
            return f"SQL couldn't understand **{first}**. Did you mean **{typo[0]}**?"
        return "SQL Lab runs read-only queries: start with SELECT or WITH (DESCRIBE, SUMMARIZE and SHOW also work)."
    return None


KEYWORDS = ["SELECT", "WITH", "FROM", "WHERE", "GROUP", "ORDER", "BY", "JOIN", "HAVING", "LIMIT", "AS", "ON"]


def friendly_error(raw: str, names: list[str]) -> str:
    """Turn a database error into a plain-English hint."""
    import difflib
    first = raw.split("\n")[0]
    near = lambda w, pool: (difflib.get_close_matches(w, pool, n=1, cutoff=0.6) or [None])[0]
    m = re.search(r'Referenced column "([^"]+)" not found', first)
    if m:
        cands = re.findall(r'"([^"]+)"', raw.split("Candidate bindings:", 1)[1]) if "Candidate bindings:" in raw else []
        guess = near(m.group(1), cands or names)
        return f"There's no column called **{m.group(1)}** here." + (f" Did you mean **{guess}**?" if guess else "")
    m = re.search(r'Table with name (\S+) does not exist', first)
    if m:
        t = m.group(1).strip('"!')
        guess = near(t, names)
        return f"There's no table called **{t}**." + (f" Did you mean **{guess}**?" if guess else
                                                      " See the 🗂️ tables list for the names you can use.")
    m = re.search(r'syntax error at or near "([^"]+)"', first)
    if m:
        w = m.group(1)
        guess = near(w, names) if w.upper() in KEYWORDS else near(w.upper(), KEYWORDS) or near(w, names)
        return (f"SQL couldn't understand the query near **{w}**." +
                (f" Did you mean **{guess}**?" if guess and guess.lower() != w.lower() else
                 " Check for a missing comma, bracket or quote."))
    m = re.search(r'column "([^"]+)" must appear in the GROUP BY', first)
    if m:
        return (f"**{m.group(1)}** must be in the GROUP BY list, or wrapped in a total such as "
                f"SUM({m.group(1)}), COUNT({m.group(1)}) or MAX({m.group(1)}).")
    m = re.search(r"Could not convert string '([^']*)' to (\w+)", first)
    if m:
        kind = {"INT64": "a whole number", "DOUBLE": "a number", "DATE": "a date", "TIMESTAMP": "a date"}.get(m.group(2), m.group(2))
        return f"'{m.group(1)}' isn't {kind}, so it can't be compared or calculated with that column."
    return first


def run_sql(con, sql: str):
    """(result, error, milliseconds, truncated)."""
    problem = check_sql(sql)
    if problem:
        return None, problem, 0, False
    timer = threading.Timer(TIMEOUT_S, con.interrupt)
    t0 = time.perf_counter()
    try:
        timer.start()
        df = con.sql(clean_sql(sql)).limit(MAX_ROWS + 1).df()
        ms = (time.perf_counter() - t0) * 1000
        return df.head(MAX_ROWS), None, ms, len(df) > MAX_ROWS
    except Exception as e:
        raw = str(e)
        if "INTERRUPT" in raw.upper():
            return None, f"The query took longer than {TIMEOUT_S} seconds and was stopped.", 0, False
        try:
            names = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()]
            names += [r[0] for r in con.execute("SELECT DISTINCT column_name FROM information_schema.columns").fetchall()]
        except Exception:
            names = []
        return None, friendly_error(raw, names) + "\n\n" + raw.split("\n")[0], 0, False
    finally:
        timer.cancel()


def auto_chart(df: pd.DataFrame):
    """A line chart over time, or a bar chart by category, picked from the result's columns."""
    if df is None or len(df) < 2 or len(df.columns) < 2:
        return None
    data = df.head(60).copy()
    is_id = lambda c: str(c).lower().endswith("_id") or str(c).lower() == "id"
    nums = [c for c in data.columns if pd.api.types.is_numeric_dtype(data[c]) and not is_id(c)]
    x = data.columns[0]
    if x in nums:
        others = [c for c in data.columns if c not in nums]
        x = others[0] if others else data.columns[0]  # all numbers: use the first column as the x-axis
    if is_id(x):
        data[x] = data[x].astype(str)
    ys = [c for c in nums if c != x][:3]
    if not ys:
        return None
    over_time = pd.api.types.is_datetime64_any_dtype(data[x]) or re.search(r"date|month|year|week|day", str(x), re.I)
    if over_time:
        fig = px.line(data, x=x, y=ys, markers=True)
    else:
        color = next((c for c in data.columns if c != x and data[c].dtype == object and data[c].nunique() <= 12), None)
        fig = px.bar(data.head(30), x=x, y=ys[0], color=color)
    fig.update_layout(height=340, margin=dict(l=10, r=10, t=30, b=10), legend_title_text="")
    return fig


# ------------------------------------------------------------------ AI: English -> SQL, and explanations
def schema_text(tables: dict[str, pd.DataFrame]) -> str:
    lines = []
    for name, df in tables.items():
        cols = ", ".join(f"{c} ({str(t).replace('64', '').replace('datetime[ns]', 'timestamp')})"
                         for c, t in df.dtypes.items())
        lines.append(f"TABLE {name} ({len(df):,} rows): {cols}")
        sample = df.head(3).to_dict("records")
        lines.append("  sample rows: " + "; ".join(str({k: (str(v)[:30]) for k, v in r.items()}) for r in sample))
    return "\n".join(lines)


def _ask(prompt: str, system: str) -> tuple[str | None, str]:
    from market_chat import _secret, ask_groq
    key = _secret("GROQ_API_KEY")
    if key:
        text, _ = ask_groq([{"role": "system", "content": system}, {"role": "user", "content": prompt}], key)
        if text:
            return text, "a free open-source AI model (Groq)"
    claude = current_api_key()
    if claude:
        text, _ = ask_ai(prompt, claude, max_tokens=1200, system=system)
        if text:
            return text, "Claude"
    if not key and not claude:
        return None, "no_key"
    return None, "failed"


SQL_SYSTEM = "You are a senior data analyst who writes correct, simple DuckDB SQL and explains it to beginners."


def parse_answer(text: str) -> tuple[str, list[str]]:
    m = re.search(r"```(?:sql)?\s*([\s\S]*?)```", text or "", re.I)
    sql = (m.group(1) if m else "").strip()
    expl = text.split("EXPLANATION:", 1)[1] if "EXPLANATION:" in (text or "") else ""
    bullets = [re.sub(r"^\s*[-*•\d.)]+\s*", "", b).strip() for b in expl.splitlines()]
    return sql, [b for b in bullets if b]


def english_to_sql(question: str, tables: dict, con):
    """(sql, explanation bullets, who answered, error or None)."""
    prompt = f"""Write ONE DuckDB SQL query that answers the question below, using ONLY these tables and columns:

{schema_text(tables)}

Rules:
- One read-only query that starts with SELECT or WITH. No comments, no semicolon.
- Use only the tables and columns listed. Use table aliases when joining.
- Round money and percentages to 2 decimals. Give columns short, clear names.
- Add ORDER BY for rankings or time, and LIMIT 100 unless the question needs every row.

Then explain the query for a beginner in 3 to 6 short bullet points. Start each bullet with the SQL part in bold (for example **GROUP BY category**) and say what it does.

Reply in exactly this format:
```sql
<the query>
```
EXPLANATION:
- <bullet>

Question: {question}"""
    text, who = _ask(prompt, SQL_SYSTEM)
    if not text:
        return None, [], who, who
    sql, bullets = parse_answer(text)
    if not sql:
        return None, [], who, "The AI didn't return a query. Try asking in a different way."
    result, err, _, _ = run_sql(con, sql)
    if err:  # one automatic fix attempt
        fix = (prompt + f"\n\nYour previous query was:\n```sql\n{sql}\n```\nIt failed with this error: {err}\n"
               "Write a corrected query in the same reply format.")
        text2, _ = _ask(fix, SQL_SYSTEM)
        sql2, bullets2 = parse_answer(text2 or "")
        if sql2:
            sql, bullets = sql2, bullets2 or bullets
    return sql, bullets, who, None


def explain_sql(sql: str, tables: dict) -> tuple[list[str], str]:
    prompt = (f"Tables:\n{schema_text(tables)}\n\nExplain this SQL query for a beginner in 3 to 6 short bullet points. "
              "Start each bullet with the SQL part in bold and say what it does. Then add one bullet starting with "
              "**Tip:** that suggests one improvement or a common mistake to avoid.\n\n"
              f"```sql\n{sql}\n```\n\nReply with only:\nEXPLANATION:\n- <bullet>")
    text, who = _ask(prompt, SQL_SYSTEM)
    if not text:
        return [], who
    return parse_answer("```sql\n```\n" + text)[1], who


# ------------------------------------------------------------------ the page
def _norm(sql: str) -> str:
    return re.sub(r"\s+", " ", clean_sql(sql or "")).lower()


def _set_query(sql: str, notes: list[str], source: str, run: bool = True):
    st.session_state["sql_query"] = sql
    st.session_state["sql_notes"] = (notes, source, _norm(sql))
    st.session_state["sql_run"] = run


def _load_example():
    title = st.session_state.get("sql_example")
    for t, topic, sql, notes in EXAMPLES:
        if t == title:
            _set_query(sql, notes, f"Example · {topic}")


DEMO_VIDEO = Path(__file__).parent / "sql_lab_demo.mp4"


def page_sql_lab():
    st.title("🧮 SQL Lab")
    st.caption("Ask your data questions in SQL or in plain English. Upload any business file and it becomes a SQL "
               "table; AI writes the query, runs it and explains it.")
    if DEMO_VIDEO.exists():
        with st.expander("▶️ New here? Watch the 2½-minute demo: what SQL Lab is for and how to use it",
                         expanded=not st.session_state.get("sql_seen_demo")):
            st.video(str(DEMO_VIDEO))
            st.caption("With voice and captions. The numbers in the demo come from the sample shop database (made-up data).")
        st.session_state["sql_seen_demo"] = True

    # ---- data
    with st.expander("📂 Data: the tables you can query", expanded=False):
        use_sample = st.checkbox("Include the sample shop database (orders, customers, products, and two practice "
                                 "tables with planted data problems)", value=True,
                                 key="sql_use_sample")
        ups = st.file_uploader("Add your own files: each table becomes a SQL table",
                               type=[e.lstrip(".") for e in SUPPORTED], accept_multiple_files=True, key="sql_files")
    tables: dict[str, pd.DataFrame] = {}
    renamed: dict[str, dict] = {}
    if use_sample:
        tables.update(sample_database())
        tables.update(practice_tables())
    used = set(tables)
    for up in ups or []:
        try:
            for name, df, mapping in file_tables(up.getvalue(), up.name):
                tname = sql_name(name, used)
                tables[tname] = df
                renamed[tname] = mapping
        except Exception as e:
            st.error(f"Couldn't read **{up.name}**: {e}")
    if not tables:
        st.info("Turn on the sample database or add a file to start.")
        return

    con = connect(tables)
    tool = st.segmented_control(
        "Tool", ["🧮 Query & AI", "✅ Data quality checker", "📦 Tableau & Power BI pack"], key="sql_tool",
        label_visibility="collapsed",
        default=None if "sql_tool" in st.session_state else "🧮 Query & AI") or "🧮 Query & AI"
    if tool == "✅ Data quality checker":
        from dq_checker import dq_view
        dq_view(tables, con)
        return
    if tool == "📦 Tableau & Power BI pack":
        from bi_pack import bi_view
        bi_view(tables, con)
        return

    with st.expander(f"🗂️ {len(tables)} table(s): click to see columns", expanded=False):
        if use_sample:
            st.markdown(SAMPLE_NOTE)
        tabs = st.tabs(list(tables))
        for tab, (name, df) in zip(tabs, tables.items()):
            with tab:
                info = pd.DataFrame({"column": df.columns, "type": [str(t) for t in df.dtypes],
                                     "example": [str(df[c].dropna().iloc[0])[:40] if df[c].notna().any() else ""
                                                 for c in df.columns]})
                if name in renamed:
                    info.insert(1, "original name", [renamed[name].get(c, c) for c in df.columns])
                st.caption(f"`{name}` · {len(df):,} rows")
                st.dataframe(info, hide_index=True, width="stretch")

    # ---- 1. plain English
    st.markdown("##### 💬 Ask in plain English")
    with st.form("sql_ask", clear_on_submit=False, border=False):
        c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
        q = c1.text_input("Question", placeholder="e.g. Which region had the highest revenue growth in 2026?",
                          label_visibility="collapsed")
        asked = c2.form_submit_button("Write SQL", type="primary", width="stretch")
    if asked and q.strip():
        with st.spinner("AI is writing the SQL…"):
            sql, notes, who, err = english_to_sql(q.strip()[:500], tables, con)
        if err == "no_key":
            st.warning("Add a free **GROQ_API_KEY** (or an Anthropic key) in Settings → Secrets to use this. "
                       "The examples and the editor below work without one.")
        elif err == "failed":
            st.warning("The AI didn't answer just now. Please try again in a moment.")
        elif err:
            st.warning(err)
        else:
            _set_query(sql, notes, f"Written by {who} for: “{q.strip()}”")
            st.session_state["sql_example"] = None  # the box now holds the AI's query, not an example

    # ---- 2. examples
    if use_sample:
        st.selectbox("📚 Or load an example query (each one teaches a SQL skill interviews ask about)",
                     [t for t, *_ in EXAMPLES], index=None, placeholder="Choose an example…",
                     key="sql_example", on_change=_load_example)

    # ---- 3. editor
    st.session_state.setdefault("sql_query", EXAMPLES[1][2] if use_sample else
                                f"SELECT *\nFROM {next(iter(tables))}\nLIMIT 20")
    st.html("<style>.st-key-sql_query textarea{font-family:ui-monospace,'JetBrains Mono',Menlo,Consolas,monospace;"
            "font-size:.9rem;line-height:1.5}</style>")
    st.text_area("SQL", key="sql_query", height=220, label_visibility="collapsed")
    b1, b2, b3 = st.columns([1, 1, 3])
    run_clicked = b1.button("▶ Run", type="primary", width="stretch")
    explain_clicked = b2.button("🧑‍🏫 Explain", width="stretch", help="AI explains the query in the box, line by line")
    b3.caption("Read-only: SELECT / WITH queries. Up to 5,000 rows are shown.")

    if explain_clicked:
        with st.spinner("AI is explaining the query…"):
            notes, who = explain_sql(st.session_state["sql_query"], tables)
        if notes:
            st.session_state["sql_notes"] = (notes, f"Explained by {who}", _norm(st.session_state["sql_query"]))
        else:
            st.warning("Add a free GROQ_API_KEY in Settings → Secrets to get explanations." if who == "no_key"
                       else "The AI didn't answer just now. Please try again.")

    if run_clicked or st.session_state.pop("sql_run", False):
        sql = st.session_state["sql_query"]
        result, err, ms, cut = run_sql(con, sql)
        st.session_state["sql_result"] = (sql, result, err, ms, cut)
        if not err:
            hist = st.session_state.setdefault("sql_history", [])
            if not hist or hist[0] != sql:
                hist.insert(0, sql)
                del hist[10:]

    # ---- results
    if "sql_result" in st.session_state:
        sql, result, err, ms, cut = st.session_state["sql_result"]
        if err:
            plain, _, technical = err.partition("\n\n")
            st.error(f"**The query didn't run.** {plain}")
            if technical and technical != plain:
                st.caption(f"Database message: {technical}")
        elif result is not None:
            st.success(f"{len(result):,} row(s){' (first 5,000 shown)' if cut else ''} · {ms:,.0f} ms")
            view = st.radio("View", ["Table", "Chart"], horizontal=True, label_visibility="collapsed", key="sql_view")
            if view == "Chart":
                fig = auto_chart(result)
                if fig is not None:
                    st.plotly_chart(fig, width="stretch")
                else:
                    st.info("This result has no number column to chart. Try a query with GROUP BY and SUM or COUNT.")
            else:
                st.dataframe(result, hide_index=True, width="stretch")
            st.download_button("⬇️ Download results (CSV)", result.to_csv(index=False).encode(), "query_results.csv",
                               "text/csv")

    notes, source, for_sql = st.session_state.get("sql_notes", ([], "", ""))
    if notes and for_sql == _norm(st.session_state.get("sql_query", "")):  # only for the query in the box
        with st.container(border=True):
            st.markdown("**How this query works**")
            st.caption(source)
            for n in notes:
                st.markdown(f"- {n}")

    hist = st.session_state.get("sql_history", [])
    if len(hist) > 1:
        with st.expander(f"🕘 Query history ({len(hist)})"):
            for i, h in enumerate(hist):
                c1, c2 = st.columns([6, 1], vertical_alignment="center")
                c1.code(h, language="sql")
                c2.button("Use", key=f"sql_h{i}", on_click=_set_query, args=(h, [], "From your history"))
