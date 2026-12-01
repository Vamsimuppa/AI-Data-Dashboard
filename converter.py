"""
converter.py
------------
Converts the tables found in any supported file into another format.

    convert(tables, target) -> (file_bytes, file_extension, mime_type)

tables: list of (table_name, DataFrame), as returned by data_loader.load_tables
target: "Excel", "CSV", "JSON", "Word", "PDF" or "Markdown"
"""

import io
import json
import re
import zipfile

import pandas as pd

TARGETS = {
    "Excel": (".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "CSV": (".csv", "text/csv"),
    "JSON": (".json", "application/json"),
    "Word": (".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "PDF": (".pdf", "application/pdf"),
    "Markdown": (".md", "text/markdown"),
}


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    """Make every cell printable: dates as text, empty cells as blanks."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = out[col].dt.strftime("%Y-%m-%d")
    return out.astype(object).where(out.notna(), "")


def _safe_sheet_name(name: str, used: set) -> str:
    base = re.sub(r"[\[\]\*\?/\\:]", "", name)[:28] or "Table"
    candidate, i = base, 2
    while candidate in used:
        candidate, i = f"{base[:25]} {i}", i + 1
    used.add(candidate)
    return candidate


# ------------------------------------------------------------------ writers
def to_excel(tables) -> bytes:
    buf, used = io.BytesIO(), set()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for name, df in tables:
            sheet = _safe_sheet_name(name.replace("Sheet: ", ""), used)
            _clean(df).to_excel(writer, sheet_name=sheet, index=False)
            ws = writer.sheets[sheet]
            for col_cells in ws.columns:  # simple auto column width
                width = max(len(str(c.value or "")) for c in col_cells)
                ws.column_dimensions[col_cells[0].column_letter].width = min(max(10, width + 2), 50)
            ws.freeze_panes = "A2"
    return buf.getvalue()


def to_csv(tables) -> tuple[bytes, str, str]:
    """One table → one CSV. Several tables → a ZIP with one CSV each."""
    if len(tables) == 1:
        return _clean(tables[0][1]).to_csv(index=False).encode("utf-8-sig"), ".csv", "text/csv"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, (name, df) in enumerate(tables, start=1):
            fname = re.sub(r"[^\w\- ]", "", name).strip().replace(" ", "_") or f"table_{i}"
            z.writestr(f"{i:02d}_{fname}.csv", _clean(df).to_csv(index=False))
    return buf.getvalue(), ".zip", "application/zip"


def to_json(tables) -> bytes:
    payload = {name: _clean(df).to_dict(orient="records") for name, df in tables}
    if len(payload) == 1:
        payload = next(iter(payload.values()))
    return json.dumps(payload, indent=2, ensure_ascii=False, default=str).encode()


def to_word(tables, title: str) -> bytes:
    import docx
    from docx.shared import Pt

    document = docx.Document()
    document.add_heading(title, level=1)
    for name, df in tables:
        df = _clean(df)
        document.add_heading(name, level=2)
        table = document.add_table(rows=1, cols=len(df.columns))
        table.style = "Light Grid Accent 1"
        for cell, col in zip(table.rows[0].cells, df.columns):
            cell.text = str(col)
        for _, row in df.iterrows():
            cells = table.add_row().cells
            for cell, value in zip(cells, row):
                cell.text = str(value)
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(9)
        document.add_paragraph()
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def to_pdf(tables, title: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    cell_style = styles["BodyText"].clone("cell", fontSize=8, leading=10)
    wide = max(len(df.columns) for _, df in tables) > 6
    page = landscape(A4) if wide else A4
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=36, rightMargin=36,
                            topMargin=36, bottomMargin=36, title=title)
    story = [Paragraph(title, styles["Title"])]
    for name, df in tables:
        df = _clean(df)
        story += [Paragraph(name, styles["Heading2"]), Spacer(1, 4)]
        data = [[Paragraph(f"<b>{c}</b>", cell_style) for c in df.columns]]
        data += [[Paragraph(str(v), cell_style) for v in row] for row in df.values.tolist()]
        col_width = (page[0] - 72) / max(1, len(df.columns))
        t = Table(data, colWidths=[col_width] * len(df.columns), repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6ebff")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c7cee0")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f6f7fb")]),
        ]))
        story += [t, Spacer(1, 16)]
    doc.build(story)
    return buf.getvalue()


def to_markdown(tables, title: str) -> bytes:
    parts = [f"# {title}\n"]
    for name, df in tables:
        df = _clean(df)
        header = "| " + " | ".join(map(str, df.columns)) + " |"
        sep = "| " + " | ".join("---" for _ in df.columns) + " |"
        rows = ["| " + " | ".join(str(v).replace("|", "\\|") for v in r) + " |"
                for r in df.values.tolist()]
        parts.append(f"## {name}\n\n" + "\n".join([header, sep, *rows]) + "\n")
    return "\n".join(parts).encode()


def convert(tables, target: str, title: str = "Converted tables"):
    """Return (bytes, extension, mime type) for the chosen target format."""
    if target not in TARGETS:
        raise ValueError(f"Unknown format: {target}")
    ext, mime = TARGETS[target]
    if target == "Excel":
        return to_excel(tables), ext, mime
    if target == "CSV":
        return to_csv(tables)
    if target == "JSON":
        return to_json(tables), ext, mime
    if target == "Word":
        return to_word(tables, title), ext, mime
    if target == "PDF":
        return to_pdf(tables, title), ext, mime
    return to_markdown(tables, title), ext, mime


# ------------------------------------------------------------------ merge
def merge_tables(named_tables, add_source=True) -> pd.DataFrame:
    """
    Stack tables from many files into one. Columns are matched by name
    (ignoring case and extra spaces); missing columns are left blank.
    named_tables: list of (source_name, DataFrame)
    """
    frames, display = [], {}
    for source, df in named_tables:
        df = df.copy()
        renamed = {}
        for col in df.columns:
            key = " ".join(str(col).lower().split())
            display.setdefault(key, str(col).strip())
            renamed[col] = display[key]
        df = df.rename(columns=renamed)
        df = df.loc[:, ~df.columns.duplicated()]
        if add_source:
            df.insert(0, "Source file", source)
        frames.append(df)
    return pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()
