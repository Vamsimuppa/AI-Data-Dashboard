"""
ocr.py
------
Phase 4: reads tables from scanned PDFs and photos (PNG/JPG) with OCR.

Needs the free Tesseract program (and Poppler for PDFs) installed on the
computer or server. On Streamlit Community Cloud, packages.txt installs them.
"""

import io
import shutil
from statistics import median

import pandas as pd


def ocr_available() -> bool:
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return shutil.which("tesseract") is not None


def _images_from_file(data: bytes, filename: str):
    name = filename.lower()
    if name.endswith(".pdf"):
        from pdf2image import convert_from_bytes

        return convert_from_bytes(data, dpi=300)
    from PIL import Image

    return [Image.open(io.BytesIO(data)).convert("RGB")]


def _words_to_rows(words: pd.DataFrame) -> list[list[str]]:
    """Group OCR words into lines, then split each line into cells at wide gaps."""
    words = words[(words.conf.astype(float) > 30) & words.text.astype(str).str.strip().ne("")]
    if words.empty:
        return []
    char_w = median((words.width / words.text.astype(str).str.len().clip(lower=1)).tolist())
    rows = []
    for _, line in words.groupby(["block_num", "par_num", "line_num"], sort=False):
        line = line.sort_values("left")
        cells, current, last_right = [], [], None
        for _, w in line.iterrows():
            gap = w.left - last_right if last_right is not None else 0
            if current and gap > 2.2 * char_w:
                cells.append(" ".join(current))
                current = []
            current.append(str(w.text))
            last_right = w.left + w.width
        if current:
            cells.append(" ".join(current))
        rows.append((line.top.min(), cells))
    rows.sort(key=lambda r: r[0])
    return [cells for _, cells in rows]


def ocr_tables(data: bytes, filename: str) -> list[tuple[str, pd.DataFrame]]:
    """Return tables found by OCR, one per page where the rows line up."""
    import pytesseract

    from data_loader import _promote_header

    tables = []
    for page_no, image in enumerate(_images_from_file(data, filename), start=1):
        words = pytesseract.image_to_data(image, output_type=pytesseract.Output.DATAFRAME,
                                          config="--psm 6")
        rows = _words_to_rows(words)
        if not rows:
            continue
        # Keep rows with the most common number of cells (the table's width)
        widths = pd.Series([len(r) for r in rows if len(r) >= 2])
        if widths.empty:
            continue
        width = int(widths.mode().max())
        table_rows = [r for r in rows if len(r) == width]
        if len(table_rows) >= 2:
            tables.append((f"Scanned page {page_no}", _promote_header(pd.DataFrame(table_rows))))
    return tables
