"""
bi_pack.py
----------
Tableau & Power BI pack, inside SQL Lab.

Turns data into a dashboard-ready star schema with SQL:
    fact_sales  (one row per order line: keys + numbers)
    dim_date    (one row per day: year, quarter, month, week, weekday...)
    dim_customer, dim_product  (descriptions)
and packs it as an Excel workbook + CSVs, with ready-made Tableau calculated fields,
Power BI DAX measures, a data dictionary and a step-by-step Tableau Public guide.

Any other table gets the same treatment automatically: a date table from its date column,
and calculations for each of its numbers.
"""

import io
import re
import zipfile
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from dq_checker import is_text, qi

# ------------------------------------------------------------------ the sample shop: a proper star schema
SHOP_SQL = {
    "dim_date": """-- One row per calendar day, from the first to the last order
WITH bounds AS (
    SELECT MIN(order_date)::DATE AS first_day, MAX(order_date)::DATE AS last_day FROM orders
)
SELECT CAST(strftime(d, '%Y%m%d') AS INTEGER) AS date_key,
       d::DATE                 AS date,
       year(d)                 AS year,
       'Q' || quarter(d)       AS quarter,
       month(d)                AS month_number,
       strftime(d, '%B')       AS month_name,
       strftime(d, '%Y-%m')    AS year_month,
       weekofyear(d)           AS week,
       dayname(d)              AS weekday,
       dayofweek(d) IN (0, 6)  AS is_weekend
FROM bounds,
     range(bounds.first_day, bounds.last_day + INTERVAL 1 DAY, INTERVAL 1 DAY) AS days(d)
ORDER BY date""",
    "dim_customer": """-- One row per customer: who they are
SELECT customer_id, customer_name, region, segment, signup_date::DATE AS signup_date
FROM customers
ORDER BY customer_id""",
    "dim_product": """-- One row per product: what it is and what it costs us
SELECT product_id, product_name, category, list_price, unit_cost
FROM products
ORDER BY product_id""",
    "fact_sales": """-- One row per order: keys to the dimensions + the numbers to add up
SELECT o.order_id,
       CAST(strftime(o.order_date, '%Y%m%d') AS INTEGER)              AS date_key,
       o.order_date::DATE                                              AS order_date,
       o.customer_id,
       o.product_id,
       o.status,
       o.quantity,
       o.unit_price,
       o.discount,
       ROUND(o.quantity * o.unit_price * (1 - o.discount), 2)          AS revenue,
       ROUND(o.quantity * p.unit_cost, 2)                              AS cost,
       ROUND(o.quantity * o.unit_price * (1 - o.discount)
             - o.quantity * p.unit_cost, 2)                            AS profit
FROM orders o
JOIN products p ON p.product_id = o.product_id
ORDER BY o.order_date, o.order_id""",
    "sales_flat": """-- Everything in one wide table: the easiest start in Tableau
SELECT f.*, d.year, d.quarter, d.month_name, d.year_month, d.weekday,
       c.customer_name, c.region, c.segment,
       p.product_name, p.category
FROM fact_sales f
JOIN dim_date d     ON d.date_key = f.date_key
JOIN dim_customer c ON c.customer_id = f.customer_id
JOIN dim_product p  ON p.product_id = f.product_id
ORDER BY f.order_date, f.order_id""",
}

SHOP_DICT = [
    ("fact_sales", "order_id", "Order number (unique)"), ("fact_sales", "date_key", "Day of the order as YYYYMMDD → dim_date"),
    ("fact_sales", "customer_id", "Who ordered → dim_customer"), ("fact_sales", "product_id", "What was ordered → dim_product"),
    ("fact_sales", "status", "Delivered, Returned or Cancelled"), ("fact_sales", "quantity", "Units ordered"),
    ("fact_sales", "unit_price", "List price per unit ($)"), ("fact_sales", "discount", "Discount as a share (0.10 = 10%)"),
    ("fact_sales", "revenue", "quantity × unit_price × (1 − discount)"), ("fact_sales", "cost", "quantity × unit_cost"),
    ("fact_sales", "profit", "revenue − cost"),
    ("dim_date", "date_key", "YYYYMMDD, joins to fact_sales"), ("dim_date", "year / quarter / month_name / week / weekday",
                                                                 "Calendar attributes for grouping and filtering"),
    ("dim_customer", "region / segment", "Where the customer is, and what kind of customer"),
    ("dim_product", "category / unit_cost", "Product group, and what one unit costs us"),
]

TABLEAU_SHOP = [
    ("Revenue", "SUM([revenue])", "Total sales after discounts"),
    ("Profit", "SUM([profit])", "Revenue minus cost"),
    ("Profit Margin", "SUM([profit]) / SUM([revenue])", "Format as percentage"),
    ("Orders", "COUNTD([order_id])", "Number of orders"),
    ("Avg Order Value", "SUM([revenue]) / COUNTD([order_id])", "Average revenue per order"),
    ("Delivered Revenue", 'SUM(IF [status] = "Delivered" THEN [revenue] END)', "Only orders that arrived"),
    ("Return Rate", 'COUNTD(IF [status] = "Returned" THEN [order_id] END) / COUNTD([order_id])', "Format as percentage"),
    ("Revenue MoM %", "(SUM([revenue]) - LOOKUP(SUM([revenue]), -1)) / ABS(LOOKUP(SUM([revenue]), -1))",
     "Table calculation: put MONTH(order_date) on Columns; compute along the date"),
    ("Revenue YoY %", "(SUM([revenue]) - LOOKUP(SUM([revenue]), -12)) / ABS(LOOKUP(SUM([revenue]), -12))",
     "Table calculation on a monthly view: compares with 12 months earlier"),
    ("Running Revenue", "RUNNING_SUM(SUM([revenue]))", "Year-to-date style running total"),
    ("Product Rank", "RANK(SUM([revenue]))", "1 = best-selling; use with product_name"),
    ("Latest Year", "YEAR([order_date]) = { MAX(YEAR([order_date])) }", "TRUE for the newest year: use as a filter"),
]

DAX_SHOP = """// Power BI measures for the shop model (paste each one: Modeling → New measure)
// Relationships: fact_sales[date_key] → dim_date[date_key], fact_sales[customer_id] → dim_customer[customer_id],
//                fact_sales[product_id] → dim_product[product_id]. Mark dim_date as the date table (column: date).

Total Revenue = SUM ( fact_sales[revenue] )
Total Profit = SUM ( fact_sales[profit] )
Profit Margin % = DIVIDE ( [Total Profit], [Total Revenue] )
Orders = DISTINCTCOUNT ( fact_sales[order_id] )
Avg Order Value = DIVIDE ( [Total Revenue], [Orders] )
Delivered Revenue = CALCULATE ( [Total Revenue], fact_sales[status] = "Delivered" )
Return Rate % = DIVIDE ( CALCULATE ( [Orders], fact_sales[status] = "Returned" ), [Orders] )
Revenue Prev Month = CALCULATE ( [Total Revenue], DATEADD ( dim_date[date], -1, MONTH ) )
Revenue MoM % = DIVIDE ( [Total Revenue] - [Revenue Prev Month], [Revenue Prev Month] )
Revenue Prev Year = CALCULATE ( [Total Revenue], SAMEPERIODLASTYEAR ( dim_date[date] ) )
Revenue YoY % = DIVIDE ( [Total Revenue] - [Revenue Prev Year], [Revenue Prev Year] )
Revenue YTD = TOTALYTD ( [Total Revenue], dim_date[date] )
Product Rank = RANKX ( ALL ( dim_product[product_name] ), [Total Revenue] )
"""

GUIDE = """
**Build a "Shop Performance" dashboard in Tableau Public (free, works on Mac, in your browser)**

1. **Sign up and start.** Go to **public.tableau.com**, create a free account, then click **Create → Web Authoring**.
2. **Connect the data.** Choose **Upload from computer** and pick **{xlsx}** from the pack. Drag **fact_sales** onto the
   canvas first, then **dim_date**, **dim_customer** and **dim_product**. Tableau draws a line (a *relationship*)
   between them. Click each line and check it matches **date_key**, **customer_id** and **product_id**.
   *(Easier start: use **sales_flat** alone: it has everything in one table.)*
3. **Add the calculations.** For each line in **tableau_calculated_fields.txt**: **Analysis → Create Calculated Field**,
   paste the name and the formula, click OK. Format Profit Margin and Return Rate as percentages.
4. **Sheet "KPIs":** drag **Revenue** to **Text** on the Marks card. Do the same in new sheets for **Orders**,
   **Avg Order Value** and **Profit Margin** (or put all four on one sheet with **Measure Names / Measure Values**).
5. **Sheet "Trend":** drag **order_date** to **Columns**, right-click it and pick **Month** (the continuous one,
   with a green pill). Drag **Revenue** to **Rows**. Add **Revenue MoM %** to **Tooltip**.
6. **Sheet "By category":** **category** to **Rows**, **Revenue** to **Columns**, **region** to **Color**. Sort descending.
7. **Sheet "Top products":** **product_name** to **Rows**, **Revenue** to **Columns**, sort descending, then drag
   **product_name** to **Filters → Top → By field: Top 10 by Revenue**.
8. **Dashboard:** click **New Dashboard**, size **1200 × 800**. Drag in KPIs on top, Trend in the middle,
   By category and Top products side by side at the bottom. Add filters for **year**, **region** and **segment**,
   and set each to **Apply to Worksheets → All Using This Data Source**.
9. **Finish:** title it **Shop Performance Dashboard**, add a one-line note that the data is a made-up sample,
   then **File → Save to Tableau Public**.
10. **Share it:** copy the link and add it to your **Profile** page (Projects) and your resume.

*Tableau Public is public: only use sample or public data there, never a company's real data.*
"""


@st.cache_data(show_spinner=False)
def shop_model(_tables_key: str, _db: dict) -> tuple[dict, dict]:
    """Build the star schema from the sample shop tables. Returns ({name: data}, {name: sql})."""
    import duckdb
    con = duckdb.connect(config={"enable_external_access": False})
    for k in ("orders", "customers", "products"):
        con.register(k, _db[k])
    out = {}
    for name, sql in SHOP_SQL.items():
        out[name] = con.sql(sql).df()
        con.register(name, out[name])
    out["dim_date"]["date"] = pd.to_datetime(out["dim_date"]["date"])
    return out, SHOP_SQL


# ------------------------------------------------------------------ any table
def generic_model(con, table: str, df: pd.DataFrame, date_col: str | None, measures: list[str]):
    T = qi(table)
    sqls, out = {}, {}
    if date_col:
        D = qi(date_col)
        sqls["dim_date"] = f"""-- One row per calendar day covered by {table}.{date_col}
WITH bounds AS (
    SELECT MIN({D})::DATE AS first_day, MAX({D})::DATE AS last_day FROM {T}
)
SELECT CAST(strftime(d, '%Y%m%d') AS INTEGER) AS date_key, d::DATE AS date, year(d) AS year,
       'Q' || quarter(d) AS quarter, month(d) AS month_number, strftime(d, '%B') AS month_name,
       strftime(d, '%Y-%m') AS year_month, weekofyear(d) AS week, dayname(d) AS weekday
FROM bounds, range(bounds.first_day, bounds.last_day + INTERVAL 1 DAY, INTERVAL 1 DAY) AS days(d)
ORDER BY date"""
        sqls[f"fact_{table}"] = (f"-- Your table, with a date_key that joins to dim_date\n"
                                 f"SELECT CAST(strftime({D}, '%Y%m%d') AS INTEGER) AS date_key, *\nFROM {T}")
    else:
        sqls[f"fact_{table}"] = f"SELECT *\nFROM {T}"
    for name, sql in sqls.items():
        out[name] = con.sql(sql).df()
    return out, sqls


def tableau_generic(measures: list[str], date_col: str | None, key: str | None):
    rows = []
    for m in measures:
        f = f"[{m}]"
        rows.append((f"Total {m}", f"SUM({f})", ""))
        rows.append((f"Average {m}", f"AVG({f})", ""))
        if date_col:
            rows.append((f"{m} MoM %", f"(SUM({f}) - LOOKUP(SUM({f}), -1)) / ABS(LOOKUP(SUM({f}), -1))",
                         f"Table calculation: put MONTH({date_col}) on Columns"))
            rows.append((f"{m} YoY %", f"(SUM({f}) - LOOKUP(SUM({f}), -12)) / ABS(LOOKUP(SUM({f}), -12))",
                         "Table calculation on a monthly view"))
            rows.append((f"Running {m}", f"RUNNING_SUM(SUM({f}))", ""))
    if key:
        rows.append(("Records", f"COUNTD([{key}])", "Number of distinct records"))
    return rows


def dax_generic(table: str, measures: list[str], date_col: str | None, key: str | None) -> str:
    t = re.sub(r"\W", "_", f"fact_{table}")
    lines = [f"// Power BI measures for {t}. Relationship: {t}[date_key] → dim_date[date_key]; mark dim_date as the date table."]
    for m in measures:
        n = m.replace("_", " ").title()
        lines += [f"Total {n} = SUM ( {t}[{m}] )",
                  f"Average {n} = AVERAGE ( {t}[{m}] )"]
        if date_col:
            lines += [f"{n} Prev Month = CALCULATE ( [Total {n}], DATEADD ( dim_date[date], -1, MONTH ) )",
                      f"{n} MoM % = DIVIDE ( [Total {n}] - [{n} Prev Month], [{n} Prev Month] )",
                      f"{n} Prev Year = CALCULATE ( [Total {n}], SAMEPERIODLASTYEAR ( dim_date[date] ) )",
                      f"{n} YoY % = DIVIDE ( [Total {n}] - [{n} Prev Year], [{n} Prev Year] )",
                      f"{n} YTD = TOTALYTD ( [Total {n}], dim_date[date] )"]
    if key:
        lines.append(f"Records = DISTINCTCOUNT ( {t}[{key}] )")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ packing
def _excel(tables: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, d in tables.items():
            d2 = d.copy()
            for c in d2.columns:
                if isinstance(d2[c].dtype, pd.DatetimeTZDtype):
                    d2[c] = d2[c].dt.tz_localize(None)
            d2.to_excel(xw, sheet_name=name[:31], index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2"
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in list(col)[:300])
                ws.column_dimensions[col[0].column_letter].width = min(40, max(10, width + 2))
    return buf.getvalue()


def build_zip(name: str, tables: dict, sqls: dict, calcs: list, dax: str, dictionary: list, guide: str) -> bytes:
    buf = io.BytesIO()
    xlsx = f"{name}_model.xlsx"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(xlsx, _excel(tables))
        for t, d in tables.items():
            z.writestr(f"csv/{t}.csv", d.to_csv(index=False))
        z.writestr("tableau_calculated_fields.txt", "\n".join(
            f"{n}\n    {f}" + (f"\n    // {note}" if note else "") + "\n" for n, f, note in calcs))
        z.writestr("powerbi_measures.dax", dax)
        z.writestr("model_sql.sql", "\n\n".join(f"-- ===== {t} =====\n{s};" for t, s in sqls.items()))
        z.writestr("data_dictionary.csv", pd.DataFrame(dictionary, columns=["table", "column", "meaning"]).to_csv(index=False))
        z.writestr("README.md", f"# {name} – Tableau & Power BI pack\n\nMade {date.today():%B %-d, %Y} by SQL Lab "
                   f"(Do Different Things · AI Data Dashboard).\n\n## Files\n- **{xlsx}**: every table as a sheet "
                   "(connect this in Tableau or Power BI)\n- **csv/**: the same tables as CSV files\n"
                   "- **tableau_calculated_fields.txt**: name + formula for each calculated field\n"
                   "- **powerbi_measures.dax**: the same calculations as Power BI measures\n"
                   "- **model_sql.sql**: the SQL that built each table\n- **data_dictionary.csv**: what each column means\n\n"
                   "## How to build the dashboard\n" + guide.replace("{xlsx}", xlsx))
    return buf.getvalue()


def diagram(fact: str, dims: list[tuple[str, str]]) -> str:
    """Graphviz DOT for a star schema: dims around the fact table."""
    lines = ['digraph G {', 'rankdir=LR; bgcolor="transparent";',
             'node [shape=box style="rounded,filled" fontname="Helvetica" fontsize=11 color="#2f54eb" fillcolor="#eef1fb" fontcolor="#141a2e"];',
             'edge [color="#7d8ab8" fontname="Helvetica" fontsize=9 fontcolor="#5b6380" arrowhead=none];',
             f'"{fact}" [fillcolor="#2f54eb" fontcolor="white" label="{fact}\\n(fact: one row per order)"];']
    for d, k in dims:
        lines.append(f'"{d}" -> "{fact}" [label="{k}"];')
    lines.append("}")
    return "\n".join(lines)


# ------------------------------------------------------------------ preview of the dashboard
def preview(flat: pd.DataFrame):
    rev = flat["revenue"].sum()
    orders = flat["order_id"].nunique()
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Revenue", f"${rev:,.0f}")
    k2.metric("Orders", f"{orders:,}")
    k3.metric("Avg order value", f"${rev / orders:,.2f}")
    k4.metric("Profit margin", f"{flat['profit'].sum() / rev * 100:.1f}%")
    by_month = flat.groupby("year_month", as_index=False)["revenue"].sum()
    fig = px.line(by_month, x="year_month", y="revenue", markers=True, title="Revenue by month")
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=40, b=10), xaxis_title=None, yaxis_title=None)
    st.plotly_chart(fig, width="stretch")
    a, b = st.columns(2)
    cat = flat.groupby(["category", "region"], as_index=False)["revenue"].sum()
    f2 = px.bar(cat, y="category", x="revenue", color="region", orientation="h", title="Revenue by category and region")
    f2.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10), yaxis_title=None, xaxis_title=None,
                     legend_title_text="", yaxis={"categoryorder": "total ascending"})
    a.plotly_chart(f2, width="stretch")
    top = flat.groupby("product_name", as_index=False)["revenue"].sum().nlargest(10, "revenue")
    f3 = px.bar(top, y="product_name", x="revenue", orientation="h", title="Top 10 products")
    f3.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10), yaxis_title=None, xaxis_title=None,
                     yaxis={"categoryorder": "total ascending"})
    b.plotly_chart(f3, width="stretch")


# ------------------------------------------------------------------ page
def bi_view(tables: dict[str, pd.DataFrame], con):
    st.caption("Turns data into a **star schema** (one fact table + dimension tables), the shape Tableau and "
               "Power BI work best with, and packs it with ready-made calculations and a step-by-step guide.")
    has_shop = all(k in tables for k in ("orders", "customers", "products"))
    choices = (["🛒 Sample shop (full star schema)"] if has_shop else []) + [f"📄 {t}" for t in tables
                                                                              if t not in ("orders", "customers", "products")]
    if not choices:
        st.info("Add a file in **📂 Data** above, or turn on the sample database.")
        return
    pick = st.selectbox("Data to model", choices, key="bi_pick")

    if pick.startswith("🛒"):
        model, sqls = shop_model("shop", {k: tables[k] for k in ("orders", "customers", "products")})
        name, calcs, dax, dictionary = "shop", TABLEAU_SHOP, DAX_SHOP, SHOP_DICT
        dot = diagram("fact_sales", [("dim_date", "date_key"), ("dim_customer", "customer_id"), ("dim_product", "product_id")])
        flat = model["sales_flat"]
    else:
        table = pick[2:]
        df = tables[table]
        dates = [c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])]
        nums = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])
                and not re.search(r"(^|_)(id|code|key|zip)$", str(c), re.I)]
        ids = [c for c in df.columns if re.search(r"(^|_)(id|no|number|code|key)$", str(c), re.I)]
        c1, c2 = st.columns(2)
        date_col = c1.selectbox("Date column (builds the date table)", ["(none)"] + dates,
                                index=1 if dates else 0, key=f"bi_date_{table}")
        date_col = None if date_col == "(none)" else date_col
        measures = c2.multiselect("Numbers to calculate with", nums, default=nums[:4], key=f"bi_meas_{table}")
        model, sqls = generic_model(con, table, df, date_col, measures)
        key = ids[0] if ids else None
        name, calcs, dax = table, tableau_generic(measures, date_col, key), dax_generic(table, measures, date_col, key)
        dictionary = [(f"fact_{table}", c, "your column") for c in df.columns]
        if date_col:
            dictionary.insert(0, (f"fact_{table}", "date_key", f"{date_col} as YYYYMMDD → dim_date"))
        dot = diagram(f"fact_{table}", [("dim_date", "date_key")] if date_col else [])
        flat = None

    st.markdown("##### 1 · The data model")
    a, b = st.columns([2, 3], vertical_alignment="center")
    a.graphviz_chart(dot, width="stretch")
    b.markdown("**Why this shape?** The **fact table** holds the events and the numbers (one row per order). "
               "The **dimension tables** describe them: *when* (date), *who* (customer), *what* (product). "
               "BI tools filter and group by the dimensions and add up the facts, which keeps dashboards fast "
               "and every number consistent.")
    b.caption(" · ".join(f"**{t}** {len(d):,} rows" for t, d in model.items()))

    st.markdown("##### 2 · The SQL that builds each table")
    tabs = st.tabs(list(model))
    for tab, (t, d) in zip(tabs, model.items()):
        with tab:
            st.code(sqls[t], language="sql")
            st.dataframe(d.head(200), hide_index=True, width="stretch", height=240)

    st.markdown("##### 3 · Calculations, ready to paste")
    ta, tb = st.tabs(["Tableau calculated fields", "Power BI DAX measures"])
    with ta:
        st.dataframe(pd.DataFrame(calcs, columns=["Name", "Formula", "Note"]), hide_index=True, width="stretch")
    with tb:
        st.code(dax, language=None)

    st.markdown("##### 4 · Download the pack")
    st.download_button("📦 Download the Tableau & Power BI pack (ZIP)",
                       build_zip(name, model, sqls, calcs, dax, dictionary, GUIDE), f"{name}_tableau_powerbi_pack.zip",
                       "application/zip", type="primary")
    st.caption("Inside: an Excel workbook with every table, the same tables as CSV, the calculated fields, the DAX "
               "measures, the SQL, a data dictionary and the guide below.")

    if flat is not None:
        st.markdown("##### 5 · What you'll build: a preview")
        st.caption("The same numbers your Tableau dashboard will show, so you can check your work.")
        preview(flat)

    with st.expander("🧭 Step by step: build the dashboard in Tableau Public", expanded=flat is not None):
        st.markdown(GUIDE.replace("{xlsx}", f"{name}_model.xlsx"))
