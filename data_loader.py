"""
data_loader.py
--------------
Reads data tables from almost any file type and prepares them for analysis.

Supported: CSV, TSV, TXT, Excel (.xlsx, .xls), Word (.docx), PDF, JSON.

Main functions:
    load_tables(file_bytes, filename) -> list of (table_name, DataFrame)
    prepare_table(df) -> (clean DataFrame, date column or None, numeric columns)
"""

import io
import re
from pathlib import Path

import pandas as pd

SUPPORTED = [".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls", ".docx", ".pdf", ".json",
             ".png", ".jpg", ".jpeg"]
IMAGE_TYPES = (".png", ".jpg", ".jpeg")


# ------------------------------------------------------------------ readers
def _read_text_table(data: bytes) -> list[tuple[str, pd.DataFrame]]:
    text = data.decode("utf-8-sig", errors="replace")
    df = pd.read_csv(io.StringIO(text), sep=None, engine="python")  # auto-detect , ; tab |
    return [("Table", df)]


def _read_excel(data: bytes) -> list[tuple[str, pd.DataFrame]]:
    sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None)
    return [(f"Sheet: {name}", _promote_header(df)) for name, df in sheets.items()]


def _read_docx(data: bytes) -> list[tuple[str, pd.DataFrame]]:
    import docx

    document = docx.Document(io.BytesIO(data))
    tables = []
    for i, table in enumerate(document.tables, start=1):
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        if len(rows) >= 2:
            tables.append((f"Word table {i}", _promote_header(pd.DataFrame(rows))))
    return tables


def _read_pdf(data: bytes) -> list[tuple[str, pd.DataFrame]]:
    import pdfplumber

    tables = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            for j, raw in enumerate(page.extract_tables(), start=1):
                rows = [[(c or "").strip() for c in row] for row in raw if row]
                if len(rows) >= 2:
                    tables.append((f"PDF page {page_no}, table {j}",
                                   _promote_header(pd.DataFrame(rows))))
            if not page.extract_tables():
                # Fallback for tables without lines: line up columns by text position
                text_settings = {"vertical_strategy": "text", "horizontal_strategy": "text"}
                for j, raw in enumerate(page.extract_tables(text_settings), start=1):
                    rows = [[(c or "").strip() for c in row] for row in raw if row]
                    rows = [r for r in rows if any(r)]
                    if len(rows) >= 2 and len(rows[0]) >= 2:
                        tables.append((f"PDF page {page_no}, table {j}",
                                       _promote_header(pd.DataFrame(rows))))
    return tables


def _read_json(data: bytes) -> list[tuple[str, pd.DataFrame]]:
    import json

    obj = json.loads(data.decode("utf-8-sig"))
    if isinstance(obj, dict):
        # Look for the first list of records inside the object
        for key, value in obj.items():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return [(f"JSON: {key}", pd.json_normalize(value))]
        return [("JSON", pd.json_normalize(obj))]
    return [("JSON", pd.json_normalize(obj))]


def load_tables(file_bytes: bytes, filename: str) -> list[tuple[str, pd.DataFrame]]:
    """Return every usable table found in the file."""
    ext = Path(filename).suffix.lower()
    readers = {
        ".csv": _read_text_table, ".tsv": _read_text_table, ".txt": _read_text_table,
        ".xlsx": _read_excel, ".xlsm": _read_excel, ".xls": _read_excel,
        ".docx": _read_docx, ".pdf": _read_pdf, ".json": _read_json,
        ".png": None, ".jpg": None, ".jpeg": None,
    }
    if ext not in readers:
        raise ValueError(
            f"'{ext}' files aren't supported yet. Please upload one of: {', '.join(SUPPORTED)}. "
            "Tip: old .doc files can be saved as .docx in Word."
        )
    tables = [] if ext in IMAGE_TYPES else readers[ext](file_bytes)
    tables = [(name, _drop_empty(df)) for name, df in tables]
    tables = [(name, df) for name, df in tables if df.shape[0] >= 1 and df.shape[1] >= 2]
    if not tables and ext in (".pdf",) + IMAGE_TYPES:
        # Scanned PDF or photo: try reading it with OCR automatically
        from ocr import ocr_available, ocr_tables

        if ocr_available():
            tables = [(n, _drop_empty(df)) for n, df in ocr_tables(file_bytes, filename)]
            tables = [(n, df) for n, df in tables if df.shape[0] >= 1 and df.shape[1] >= 2]
        elif ext in IMAGE_TYPES or ext == ".pdf":
            raise ValueError("This looks like a scanned page or photo. Reading it needs OCR "
                             "(the free Tesseract program), which isn't installed here.")
    if not tables:
        raise ValueError("No data table was found in this file. Make sure the data is in "
                         "rows and columns and the text is clear enough to read.")
    # Biggest tables first: usually the one people care about
    return sorted(tables, key=lambda t: t[1].size, reverse=True)


# ------------------------------------------------------------------ cleaning
def _drop_empty(df: pd.DataFrame) -> pd.DataFrame:
    df = df.replace(r"^\s*$", pd.NA, regex=True)
    return df.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)


def _promote_header(df: pd.DataFrame) -> pd.DataFrame:
    """Use the first mostly-text row as column names (common in Excel/Word/PDF)."""
    df = _drop_empty(df)
    if df.empty:
        return df
    for i in range(min(5, len(df))):
        row = df.iloc[i]
        filled = row.notna().sum()
        texty = sum(isinstance(v, str) and _to_number(v) is None for v in row.dropna())
        if filled >= max(2, 0.6 * df.shape[1]) and texty >= 0.6 * filled:
            header = [str(v).strip() if pd.notna(v) else f"Column {j + 1}"
                      for j, v in enumerate(row)]
            out = df.iloc[i + 1:].reset_index(drop=True)
            out.columns = _unique(header)
            return out
    df.columns = [f"Column {j + 1}" for j in range(df.shape[1])]
    return df


def _unique(names: list[str]) -> list[str]:
    seen, out = {}, []
    for n in names:
        n = n or "Column"
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f"{n} ({seen[n]})")
    return out


def _to_number(value):
    """Turn '$1,234.50', '12%', '(300)', '1.2k' into numbers. None if not a number."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return None
    negative = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[,$€£¥₹%\s()]", "", s)
    mult = 1
    if s[-1:].lower() in ("k", "m", "b") and len(s) > 1:
        mult = {"k": 1e3, "m": 1e6, "b": 1e9}[s[-1].lower()]
        s = s[:-1]
    try:
        n = float(s) * mult
    except ValueError:
        return None
    return -n if negative else n


def prepare_table(df: pd.DataFrame):
    """
    Detect which column holds dates and which hold numbers.
    Returns (clean_df, date_column_or_None, list_of_numeric_columns, label_column_or_None)
    """
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    numeric_cols, date_col, label_col = [], None, None

    for col in df.columns:
        series = df[col]
        # 1. Dates
        if date_col is None:
            if pd.api.types.is_datetime64_any_dtype(series):
                date_col = col
                continue
            if not pd.api.types.is_numeric_dtype(series) or "date" in col.lower() \
                    or "year" in col.lower():
                parsed = pd.to_datetime(series.astype(str), errors="coerce", format="mixed")
                looks_numeric = series.map(_to_number).notna().mean() > 0.8
                year_like = looks_numeric and series.map(_to_number).between(1900, 2100).all()
                if parsed.notna().mean() >= 0.8 and (not looks_numeric or year_like
                                                     or "date" in col.lower()):
                    df[col] = parsed
                    date_col = col
                    continue
        # 2. Numbers
        numbers = series.map(_to_number)
        if numbers.notna().mean() >= 0.7 and numbers.notna().sum() >= 1:
            df[col] = numbers.astype(float)
            numeric_cols.append(col)
        elif label_col is None:
            label_col = col

    if date_col:
        df = df.dropna(subset=[date_col]).sort_values(date_col).reset_index(drop=True)
    return df, date_col, numeric_cols, label_col
