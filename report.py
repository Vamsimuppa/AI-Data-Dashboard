"""
report.py
---------
AI report writer with Word-like styling.

1. draft_report() writes a business report in simple Markdown
   (# headings, **bold**, *italic*, __underline__, - bullets, 1. numbered lists).
2. The person edits the text in the app and picks fonts, sizes and colors.
3. to_docx() / to_pdf() turn it into a styled Word or PDF file, with charts.
"""

import html
import io
import re

import pandas as pd

from ai_helper import ask_ai, table_for_prompt

FONTS = ["Calibri", "Arial", "Georgia", "Times New Roman", "Garamond", "Courier New"]
# PDF files can only use a few built-in fonts without extra font files,
# so each choice maps to the closest one.
PDF_FONT = {"Calibri": "Helvetica", "Arial": "Helvetica", "Georgia": "Times-Roman",
            "Times New Roman": "Times-Roman", "Garamond": "Times-Roman",
            "Courier New": "Courier"}
CSS_FONT = {"Calibri": "Calibri, Carlito, Arial, sans-serif", "Arial": "Arial, Helvetica, sans-serif",
            "Georgia": "Georgia, serif", "Times New Roman": "'Times New Roman', Times, serif",
            "Garamond": "Garamond, 'EB Garamond', Georgia, serif",
            "Courier New": "'Courier New', Courier, monospace"}
DEFAULT_STYLE = {"title_font": "Georgia", "body_font": "Calibri", "body_size": 11,
                 "heading_color": "#1F3A93", "text_color": "#222222", "line_spacing": 1.15,
                 "align": "Left", "include_charts": True}


# ------------------------------------------------------------------ drafting
def draft_report(title, context, stats: pd.DataFrame, df, briefing, extras, api_key):
    """Return (markdown, source). extras: optional dict of forecast/alert notes."""
    extra_text = "\n".join(f"{k}: {v}" for k, v in (extras or {}).items() if v)
    prompt = (
        "Write a short business report (350-550 words) for managers who are not data "
        "experts, using ONLY the data below. Format it with this simple markdown only: "
        "'# ' for the title, '## ' for section headings, **bold** for key numbers, "
        "'- ' for bullets and '1. ' for numbered steps. Sections: Executive summary, "
        "Key findings, What this could mean, Recommended next steps. Don't invent causes "
        "you cannot see in the data; say 'possibly' when speculating. No investment advice.\n\n"
        f"Title: {title}\nContext: {context}\n\nSUMMARY STATISTICS:\n"
        f"{stats.round(2).to_string(index=False)}\n\n{extra_text}\n\n"
        f"DATA SAMPLE (CSV):\n{table_for_prompt(df, max_rows=120, max_chars=12000)}"
    )
    answer, error = ask_ai(prompt, api_key, max_tokens=1500)
    if answer:
        if not answer.lstrip().startswith("# "):
            answer = f"# {title}\n\n{answer}"
        return answer, "Drafted by AI"
    return template_report(title, context, stats, briefing, extras), \
        "Drafted from a template" + (f" (AI unavailable: {error})" if error else "")


def template_report(title, context, stats, briefing, extras) -> str:
    lines = [f"# {title}", "", f"*{context}*", "", "## Executive summary", ""]
    lines += [l for l in (briefing or "").splitlines() if l.strip()] or ["No summary available."]
    lines += ["", "## Key numbers", ""]
    for _, r in stats.iterrows():
        parts = []
        for k, v in r.items():
            if k == "Measure" or pd.isna(v):
                continue
            parts.append(f"{k.lower()} **{v:,.2f}**" if isinstance(v, (int, float)) else f"{k.lower()} {v}")
        lines.append(f"- **{r['Measure']}**: " + ", ".join(parts))
    for k, v in (extras or {}).items():
        if v:
            lines += ["", f"## {k}", "", v]
    lines += ["", "## Recommended next steps", "",
              "1. Check the biggest changes above with the teams responsible.",
              "2. Watch the measures that are close to their highest or lowest values.",
              "3. Repeat this report next period to track progress.", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ parsing
def parse_blocks(md: str) -> list[tuple[str, str]]:
    """Split markdown into (kind, text): h1, h2, h3, bullet, number, para, blank."""
    blocks = []
    for raw in md.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s:
            blocks.append(("blank", ""))
        elif s.startswith("### "):
            blocks.append(("h3", s[4:]))
        elif s.startswith("## "):
            blocks.append(("h2", s[3:]))
        elif s.startswith("# "):
            blocks.append(("h1", s[2:]))
        elif re.match(r"^[-*•]\s+", s):
            blocks.append(("bullet", re.sub(r"^[-*•]\s+", "", s)))
        elif re.match(r"^\d+[.)]\s+", s):
            blocks.append(("number", re.sub(r"^\d+[.)]\s+", "", s)))
        else:
            blocks.append(("para", s))
    return blocks


INLINE = re.compile(r"(\*\*.+?\*\*|__.+?__|\*[^*]+?\*)")


def inline_runs(text: str) -> list[tuple[str, dict]]:
    """Split text into runs with bold / italic / underline flags."""
    runs = []
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            runs.append((part[2:-2], {"bold": True}))
        elif part.startswith("__") and part.endswith("__") and len(part) > 4:
            runs.append((part[2:-2], {"underline": True}))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            runs.append((part[1:-1], {"italic": True}))
        else:
            runs.append((part, {}))
    return runs


def _inline_html(text: str) -> str:
    out = []
    for t, f in inline_runs(text):
        t = html.escape(t)
        if f.get("bold"):
            t = f"<b>{t}</b>"
        if f.get("italic"):
            t = f"<i>{t}</i>"
        if f.get("underline"):
            t = f"<u>{t}</u>"
        out.append(t)
    return "".join(out)


# ------------------------------------------------------------------ preview
def to_preview_html(md: str, style: dict) -> str:
    st_ = {**DEFAULT_STYLE, **style}
    align = {"Left": "left", "Justified": "justify", "Center": "center"}[st_["align"]]
    body = []
    list_tag = None
    for kind, text in parse_blocks(md):
        if kind in ("bullet", "number"):
            tag = "ul" if kind == "bullet" else "ol"
            if list_tag != tag:
                if list_tag:
                    body.append(f"</{list_tag}>")
                body.append(f"<{tag}>")
                list_tag = tag
            body.append(f"<li>{_inline_html(text)}</li>")
            continue
        if list_tag:
            body.append(f"</{list_tag}>")
            list_tag = None
        if kind in ("h1", "h2", "h3"):
            size = {"h1": 2.0, "h2": 1.4, "h3": 1.15}[kind]
            body.append(f'<{kind} style="font-family:{CSS_FONT[st_["title_font"]]};'
                        f'color:{st_["heading_color"]};font-size:{size}em;margin:.8em 0 .3em">'
                        f"{_inline_html(text)}</{kind}>")
        elif kind == "para":
            body.append(f"<p>{_inline_html(text)}</p>")
    if list_tag:
        body.append(f"</{list_tag}>")
    return (f'<div style="background:#ffffff;color:{st_["text_color"]};padding:32px 40px;'
            f'border:1px solid #dde2ee;border-radius:8px;font-family:{CSS_FONT[st_["body_font"]]};'
            f'font-size:{st_["body_size"] + 3}px;line-height:{st_["line_spacing"] + 0.25};'
            f'text-align:{align};max-width:780px">' + "\n".join(body) + "</div>")


# ------------------------------------------------------------------ charts
def make_chart_images(df, date_col, num_cols, label_col, limit=4) -> list[tuple[str, bytes]]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    images = []
    for col in num_cols[:limit]:
        fig, ax = plt.subplots(figsize=(6.4, 2.8), dpi=150)
        if date_col:
            d = df[[date_col, col]].dropna()
            ax.plot(d[date_col], d[col], color="#2f54eb", linewidth=2)
            ax.fill_between(d[date_col], d[col], d[col].min(), color="#2f54eb", alpha=0.08)
            fig.autofmt_xdate()
        elif label_col:
            d = df[[label_col, col]].dropna().head(15)
            ax.bar(d[label_col].astype(str), d[col], color="#2f54eb")
            plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
        else:
            ax.hist(df[col].dropna(), bins=15, color="#2f54eb")
        ax.set_title(col, fontsize=11, loc="left")
        ax.grid(axis="y", color="#e6e9f2")
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        plt.close(fig)
        images.append((col, buf.getvalue()))
    return images


# ------------------------------------------------------------------ Word
def to_docx(md: str, style: dict, charts=None) -> bytes:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    st_ = {**DEFAULT_STYLE, **style}
    hex_to_rgb = lambda h: RGBColor.from_string(h.lstrip("#").upper())
    align = {"Left": WD_ALIGN_PARAGRAPH.LEFT, "Justified": WD_ALIGN_PARAGRAPH.JUSTIFY,
             "Center": WD_ALIGN_PARAGRAPH.CENTER}[st_["align"]]

    document = docx.Document()
    normal = document.styles["Normal"]
    normal.font.name = st_["body_font"]
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), st_["body_font"])
    normal.font.size = Pt(st_["body_size"])
    normal.font.color.rgb = hex_to_rgb(st_["text_color"])
    normal.paragraph_format.line_spacing = st_["line_spacing"]

    def add_runs(paragraph, text, size=None, color=None, font=None, bold=None):
        for t, f in inline_runs(text):
            run = paragraph.add_run(t)
            run.bold = f.get("bold") or bold
            run.italic = f.get("italic")
            run.underline = f.get("underline")
            if size:
                run.font.size = Pt(size)
            if color:
                run.font.color.rgb = hex_to_rgb(color)
            if font:
                run.font.name = font
                run._element.rPr.rFonts.set(qn("w:eastAsia"), font)

    sizes = {"h1": st_["body_size"] + 11, "h2": st_["body_size"] + 5, "h3": st_["body_size"] + 2}
    for kind, text in parse_blocks(md):
        if kind == "blank":
            continue
        if kind in sizes:
            p = document.add_paragraph()
            p.paragraph_format.space_before = Pt(14 if kind != "h1" else 0)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.keep_with_next = True
            add_runs(p, text, size=sizes[kind], color=st_["heading_color"],
                     font=st_["title_font"], bold=True)
        elif kind == "bullet":
            add_runs(document.add_paragraph(style="List Bullet"), text)
        elif kind == "number":
            add_runs(document.add_paragraph(style="List Number"), text)
        else:
            p = document.add_paragraph()
            p.alignment = align
            add_runs(p, text)

    if charts and st_["include_charts"]:
        p = document.add_paragraph()
        add_runs(p, "Charts", size=sizes["h2"], color=st_["heading_color"],
                 font=st_["title_font"], bold=True)
        for _, png in charts:
            document.add_picture(io.BytesIO(png), width=Inches(6.2))

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ PDF
def to_pdf(md: str, style: dict, charts=None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (Image, ListFlowable, ListItem, Paragraph,
                                    SimpleDocTemplate, Spacer)

    st_ = {**DEFAULT_STYLE, **style}
    body_font, title_font = PDF_FONT[st_["body_font"]], PDF_FONT[st_["title_font"]]
    bold_of = {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold", "Courier": "Courier-Bold"}
    size = st_["body_size"]
    align = {"Left": TA_LEFT, "Justified": TA_JUSTIFY, "Center": TA_CENTER}[st_["align"]]
    text_color = colors.HexColor(st_["text_color"])
    head_color = colors.HexColor(st_["heading_color"])

    body = ParagraphStyle("body", fontName=body_font, fontSize=size, textColor=text_color,
                          leading=size * st_["line_spacing"] * 1.25, alignment=align, spaceAfter=6)
    heads = {k: ParagraphStyle(k, fontName=bold_of[title_font], fontSize=size + inc,
                               textColor=head_color, leading=(size + inc) * 1.25,
                               spaceBefore=0 if k == "h1" else 12, spaceAfter=6)
             for k, inc in (("h1", 11), ("h2", 5), ("h3", 2))}

    story, items, list_kind = [], [], None

    def flush():
        nonlocal items, list_kind
        if items:
            numbered = list_kind == "number"
            story.append(ListFlowable(items, bulletType="1" if numbered else "bullet",
                                      bulletFormat="%s." if numbered else None,
                                      leftIndent=16, bulletFontName=body_font,
                                      bulletFontSize=size))
        items, list_kind = [], None

    for kind, text in parse_blocks(md):
        if kind in ("bullet", "number"):
            if list_kind != kind:
                flush()
                list_kind = kind
            items.append(ListItem(Paragraph(_inline_html(text), body)))
            continue
        flush()
        if kind in heads:
            story.append(Paragraph(_inline_html(text), heads[kind]))
        elif kind == "para":
            story.append(Paragraph(_inline_html(text), body))
    flush()

    if charts and st_["include_charts"]:
        story.append(Paragraph("Charts", heads["h2"]))
        for _, png in charts:
            story += [Image(io.BytesIO(png), width=460, height=201), Spacer(1, 8)]

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=60, rightMargin=60,
                      topMargin=56, bottomMargin=56).build(story)
    return buf.getvalue()
