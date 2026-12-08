"""
Tools behind the Assistant page (used by agent.py)
--------------------------------------------------
Files      read uploads: tables (CSV/Excel/JSON) go into SQL; documents (PDF/Word/text) are split
           into passages that can be searched, with the page each passage came from.
Students   quiz & flashcards, essay feedback (never writes the essay), a study plan with a calendar file.
Work       resume vs job description match, meeting notes -> decisions and action items.
Voice      speech to text with Groq's free Whisper model.
Export     any answer as a Word file.

Numbers that matter (match scores, dates in a study plan, data facts) are worked out in Python,
not by the AI. The AI writes the words.
"""

import io
import json
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta

import pandas as pd
import requests

TABLE_TYPES = ("csv", "tsv", "xlsx", "xls", "xlsm", "json")
DOC_TYPES = ("pdf", "docx", "txt", "md")
MAX_DOC_CHARS = 400_000          # about 150 pages
STOP = set("""a about above after again against all am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have having he her
here hers herself him himself his how i if in into is it its itself just me more most my myself no nor not now of
off on once only or other our ours ourselves out over own same she should so some such than that the their theirs
them themselves then there these they this those through to too under until up very was we were what when where
which while who whom why will with you your yours yourself yourselves also may might must shall would etc per via
using use used within without across among upon""".split())


# ================================================================== reading files
def _pdf_pages(data: bytes) -> list[str]:
    import pdfplumber
    out = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for p in pdf.pages[:200]:
            out.append(p.extract_text() or "")
    return out


def _docx_pages(data: bytes) -> list[str]:
    from docx import Document
    doc = Document(io.BytesIO(data))
    paras = [p.text for p in doc.paragraphs if p.text.strip()]
    for t in doc.tables:
        for row in t.rows:
            paras.append(" | ".join(c.text.strip() for c in row.cells))
    return _paginate("\n".join(paras))


def _paginate(text: str, size: int = 3000) -> list[str]:
    """Plain text has no pages, so 'page' means a block of about 3,000 characters (about one printed page)."""
    pages, cur = [], ""
    for para in text.split("\n"):
        if len(cur) + len(para) > size and cur:
            pages.append(cur)
            cur = ""
        cur += para + "\n"
    if cur.strip():
        pages.append(cur)
    return pages


def read_file(name: str, data: bytes) -> dict:
    """{"kind": "table"|"doc", "name", ...}. Tables: {"tables": [(sql name, df, mapping)]}. Docs: {"pages": [...]}."""
    ext = name.rsplit(".", 1)[-1].lower()
    if ext in TABLE_TYPES:
        from sql_lab import file_tables
        tables = file_tables(data, name)
        if not tables:
            raise ValueError("No table found in the file.")
        return {"kind": "table", "name": name, "tables": tables}
    if ext == "pdf":
        pages = _pdf_pages(data)
        if not "".join(pages).strip():
            raise ValueError("This PDF has no readable text (it may be a scan).")
    elif ext == "docx":
        pages = _docx_pages(data)
    elif ext in ("txt", "md"):
        pages = _paginate(data.decode("utf-8", errors="replace"))
    else:
        raise ValueError(f"Files of type .{ext} aren't supported here.")
    text_len = 0
    kept = []
    for p in pages:                          # keep within a sensible size
        text_len += len(p)
        if text_len > MAX_DOC_CHARS:
            break
        kept.append(p)
    return {"kind": "doc", "name": name, "pages": kept, "words": sum(len(p.split()) for p in kept)}


def doc_from_text(name: str, text: str) -> dict:
    pages = _paginate(text)
    return {"kind": "doc", "name": name, "pages": pages, "words": len(text.split())}


def doc_text(doc: dict, limit: int = 12000) -> str:
    """The document's text, cut to `limit` characters, with page markers."""
    out, n = [], 0
    for i, p in enumerate(doc["pages"], 1):
        chunk = f"[page {i}]\n{p.strip()}\n"
        if n + len(chunk) > limit:
            out.append(chunk[:max(0, limit - n)] + "\n[... the rest of the document was cut to fit]")
            break
        out.append(chunk)
        n += len(chunk)
    return "".join(out)


# ================================================================== searching documents (BM25)
def _stem(w: str) -> str:
    for end in ("ing", "ies", "es", "ed", "s"):
        if len(w) > len(end) + 3 and w.endswith(end) and not w.endswith("ss"):
            return w[:-len(end)] + ("y" if end == "ies" else "")
    return w


def _words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9][a-z0-9+#.\-]*[a-z0-9+#]|[a-z0-9]", text.lower())
            if w not in STOP]


def passages(docs: list[dict], size: int = 900, overlap: int = 150) -> list[dict]:
    out = []
    for d in docs:
        for pno, page in enumerate(d["pages"], 1):
            text = re.sub(r"[ \t]+", " ", page).strip()
            start = 0
            while start < len(text):
                piece = text[start:start + size]
                if piece.strip():
                    out.append({"file": d["name"], "page": pno, "text": piece})
                start += size - overlap
    return out


def search(docs: list[dict], query: str, k: int = 5) -> list[dict]:
    """Best-matching passages for a question (BM25 ranking, no AI needed)."""
    ps = passages(docs)
    if not ps:
        return []
    toks = [_words(p["text"]) for p in ps]
    q = list(dict.fromkeys(_words(query)))
    if not q:
        return ps[:k]
    N, avg = len(ps), sum(map(len, toks)) / max(1, len(ps))
    df = Counter(w for t in toks for w in set(t))
    scored = []
    for p, t in zip(ps, toks):
        tf = Counter(t)
        s = 0.0
        for w in q:
            if tf[w]:
                idf = math.log(1 + (N - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * len(t) / avg))
        if s > 0:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    return [dict(p, score=round(s, 2)) for s, p in scored[:k]]


def key_points(doc: dict, n: int = 10) -> list[tuple[int, str]]:
    """The sentences that carry the document's most frequent ideas, in reading order: (page, sentence)."""
    sents, seen = [], set()
    for pno, page in enumerate(doc["pages"], 1):
        page = "\n".join(ln for ln in page.splitlines() if not ln.lstrip().startswith("#"))
        for s in re.split(r"(?<=[.!?])\s+|\n{2,}", page):
            s = re.sub(r"\s+", " ", s).strip()
            if 40 <= len(s) <= 400 and s.lower() not in seen:
                seen.add(s.lower())
                sents.append((pno, s))
    if not sents:
        return []
    freq = Counter(w for _, s in sents for w in _words(s))
    top = {w for w, _ in freq.most_common(40)}
    scored = [(sum(1 for w in set(_words(s)) if w in top) / (1 + len(_words(s)) ** 0.5), i)
              for i, (_, s) in enumerate(sents)]
    best = sorted(i for _, i in sorted(scored, reverse=True)[:n])
    return [sents[i] for i in best]


def summary_material(doc: dict, limit: int = 3500) -> str:
    """What the AI reads to summarise a long document: the opening, plus the key sentences with page numbers."""
    head = doc_text(doc, 1400)
    pts = "\n".join(f"- (p.{p}) {s}" for p, s in key_points(doc, 12))
    text = (f"FILE {doc['name']}: {len(doc['pages'])} page(s), about {doc['words']:,} words.\n"
            f"OPENING:\n{head}\nKEY SENTENCES FROM THE WHOLE DOCUMENT:\n{pts}")
    return text[:limit]


# ================================================================== AI writers that return JSON
def _ai_json(prompt: str, system: str, max_tokens: int = 2500):
    from market_chat import ask_any
    text, who = ask_any(prompt, system, max_tokens=max_tokens)
    if not text:
        return None, who
    t = re.sub(r"```(?:json)?", "", text)
    a, b = t.find("{"), t.rfind("}")
    try:
        return json.loads(t[a:b + 1]), who
    except Exception:
        return None, "bad_json"


JSON_SYSTEM = "You are a careful teacher and business analyst. You answer with JSON only, no other text."


def make_quiz(topic: str, source_text: str = "", count: int = 5, level: str = "exam") -> dict | None:
    count = max(3, min(10, int(count or 5)))
    src = (f"Base every question ONLY on this material:\n{source_text}\n" if source_text
           else "Use well-established, uncontroversial facts only.")
    d, _ = _ai_json(f"""Write a {count}-question multiple-choice quiz.
TOPIC: {topic}
LEVEL: {level}
{src}
Return JSON: {{"title": "...", "questions": [{{"q": "...", "options": ["A","B","C","D"], "answer": 0,
"why": "one-sentence explanation"{', "page": 1' if source_text else ''}}}]}}
"answer" is the index (0-3) of the correct option. Exactly one option is correct. Make wrong options plausible.
Mix easy and harder questions. Test understanding, not trivia.""", JSON_SYSTEM)
    if not d or not isinstance(d.get("questions"), list):
        return None
    qs = []
    for q in d["questions"]:
        try:
            opts = [str(o)[:200] for o in q["options"]][:4]
            a = int(q["answer"])
            if len(opts) >= 2 and 0 <= a < len(opts) and str(q["q"]).strip():
                qs.append({"q": str(q["q"])[:300], "options": opts, "answer": a, "why": str(q.get("why", ""))[:300],
                           "page": q.get("page")})
        except Exception:
            continue
    return {"title": str(d.get("title") or f"Quiz: {topic}")[:100], "questions": qs[:count]} if qs else None


def essay_feedback(text: str, rubric: str = "", level: str = "undergraduate") -> dict | None:
    rub = rubric or ("Argument and thesis; Structure and flow; Use of evidence and sources; "
                     "Clarity and style; Grammar and referencing")
    d, _ = _ai_json(f"""Give feedback on this student's essay. LEVEL: {level}.
RUBRIC CRITERIA: {rub}
Rules: do NOT rewrite the essay or write new paragraphs for the student. You may quote short phrases from the
essay to show where. Be specific, kind and honest. Scores are 1-5.
Return JSON: {{"overall": "2-3 sentences", "scores": [{{"criterion": "...", "score": 3, "comment": "..."}}],
"strengths": ["..."], "improve": [{{"where": "short quote or section", "suggestion": "..."}}],
"next_step": "the single most useful thing to do next"}}
ESSAY:
{text}""", JSON_SYSTEM)
    if not d or not isinstance(d.get("scores"), list):
        return None
    sc = []
    for s in d["scores"]:
        try:
            sc.append({"criterion": str(s["criterion"])[:60], "score": max(1, min(5, int(s["score"]))),
                       "comment": str(s.get("comment", ""))[:300]})
        except Exception:
            continue
    return {"overall": str(d.get("overall", ""))[:600], "scores": sc,
            "strengths": [str(x)[:250] for x in d.get("strengths", [])][:4],
            "improve": [{"where": str(x.get("where", ""))[:120], "suggestion": str(x.get("suggestion", ""))[:300]}
                        for x in d.get("improve", []) if isinstance(x, dict)][:5],
            "next_step": str(d.get("next_step", ""))[:300]}


def meeting_notes(text: str) -> dict | None:
    d, _ = _ai_json(f"""Turn this meeting transcript or set of notes into clear minutes.
Rules: only use what is in the text. If an owner or due date isn't said, write "Not assigned" / "Not set".
Return JSON: {{"title": "short meeting title", "summary": "3-4 sentences", "decisions": ["..."],
"actions": [{{"task": "...", "owner": "...", "due": "..."}}], "open_questions": ["..."]}}
TEXT:
{text}""", JSON_SYSTEM)
    if not d:
        return None
    return {"title": str(d.get("title") or "Meeting notes")[:100], "summary": str(d.get("summary", ""))[:900],
            "decisions": [str(x)[:300] for x in d.get("decisions", [])][:10],
            "actions": [{"task": str(a.get("task", ""))[:300], "owner": str(a.get("owner") or "Not assigned")[:60],
                         "due": str(a.get("due") or "Not set")[:60]}
                        for a in d.get("actions", []) if isinstance(a, dict) and a.get("task")][:20],
            "open_questions": [str(x)[:300] for x in d.get("open_questions", [])][:8]}


def notes_markdown(m: dict) -> str:
    lines = [f"# {m['title']}", "", f"_Prepared {date.today():%B %-d, %Y}_", "", "## Summary", m["summary"], ""]
    if m["decisions"]:
        lines += ["## Decisions"] + [f"- {x}" for x in m["decisions"]] + [""]
    if m["actions"]:
        lines += ["## Action items", "| Task | Owner | Due |", "|---|---|---|"]
        lines += [f"| {a['task']} | {a['owner']} | {a['due']} |" for a in m["actions"]] + [""]
    if m["open_questions"]:
        lines += ["## Open questions"] + [f"- {x}" for x in m["open_questions"]]
    return "\n".join(lines)


# ================================================================== resume vs job description
SKILLS = {
    "SQL": r"\bsql\b", "Python": r"\bpython\b", "R": r"\bR\b(?![&-])", "Excel": r"\bexcel\b",
    "Advanced Excel": r"pivot ?tables?|vlookup|xlookup|power query", "Power BI": r"power ?bi\b|\bdax\b",
    "Tableau": r"\btableau\b", "Looker": r"\blooker\b", "Qlik": r"\bqlik", "SAS": r"\bsas\b", "SPSS": r"\bspss\b",
    "Statistics": r"statistic", "Regression": r"regression", "A/B testing": r"a/b test|ab test|experiment",
    "Forecasting": r"forecast", "Machine learning": r"machine learning|\bml\b", "Data visualization": r"visuali[sz]",
    "Dashboards": r"dashboard", "Data modeling": r"data model|star schema|dimensional model",
    "ETL": r"\betl\b|\belt\b|data pipeline", "Data quality": r"data quality|data validation|data integrity",
    "Data warehouse": r"data warehouse|snowflake|redshift|bigquery|synapse", "Databricks": r"databricks|spark",
    "Cloud": r"\baws\b|azure|\bgcp\b|google cloud", "Requirements gathering": r"requirements? (gathering|elicitation|analysis)|business requirements|\bbrd\b|\bfrd\b",
    "User stories": r"user stor", "Acceptance criteria": r"acceptance criteria", "Process mapping": r"process (map|model|improvement)|bpmn|as-is|to-be|swim ?lane",
    "Stakeholder management": r"stakeholder", "Agile / Scrum": r"agile|scrum|sprint|kanban", "Jira": r"\bjira\b",
    "Confluence": r"confluence", "UAT": r"\buat\b|user acceptance", "Gap analysis": r"gap analysis",
    "KPIs": r"\bkpis?\b|metrics", "Reporting": r"reporting|reports\b", "Communication": r"communicat|present(ation|ing)",
    "Problem solving": r"problem[- ]solving|analytical", "Project management": r"project manage|\bpmp\b",
    "SAP": r"\bsap\b", "Salesforce": r"salesforce", "CRM": r"\bcrm\b", "ERP": r"\berp\b",
    "Financial analysis": r"financial (analysis|model)|budget|variance", "Healthcare": r"healthcare|clinical|\bhipaa\b",
    "Git": r"\bgit\b|github", "APIs": r"\bapis?\b", "Generative AI": r"generative ai|\bllm|genai|prompt",
}


def _found(text: str) -> set[str]:
    return {name for name, pat in SKILLS.items()
            if re.search(pat, text, re.I if name != "R" else 0)}


def _phrases(text: str) -> Counter:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z+#.\-]{2,}", text.lower()) if w not in STOP]
    grams = Counter(" ".join(words[i:i + 2]) for i in range(len(words) - 1))
    return Counter({g: c for g, c in grams.items() if c >= 2 and not any(x in STOP for x in g.split())})


def resume_match(resume: str, job: str) -> dict:
    """Deterministic keyword match: which of the job's skills and repeated phrases the resume shows."""
    need = _found(job)
    have = _found(resume)
    phrases = [g for g, _ in _phrases(job).most_common(12)
               if not any(re.search(SKILLS[s], g, re.I) for s in need) and len(g) > 6][:8]
    low = resume.lower()
    matched = sorted(need & have) + [p for p in phrases if p in low]
    missing = sorted(need - have) + [p for p in phrases if p not in low]
    total = len(matched) + len(missing)
    score = round(100 * len(matched) / total) if total else 0
    return {"score": score, "matched": matched, "missing": missing,
            "extra": sorted(have - need)[:12], "job_skills": len(need)}


def resume_advice(resume: str, job: str, m: dict) -> dict | None:
    d, _ = _ai_json(f"""Help this candidate tailor their resume to the job.
MATCH FOUND BY THE SITE: score {m['score']}%. In the resume: {', '.join(m['matched']) or 'none'}.
Missing from the resume: {', '.join(m['missing']) or 'none'}.
Rules: rewrite bullets using ONLY experience that is really in the resume. Never invent jobs, tools, numbers or
results. If a missing skill isn't backed by the resume, suggest how to gain or show it instead of claiming it.
Return JSON: {{"summary": "2 sentences on fit", "bullets": [{{"before": "a bullet from the resume",
"after": "stronger version aimed at this job"}}], "gaps": [{{"skill": "...", "how": "..."}}],
"interview_points": ["..."]}}
RESUME:
{resume[:6000]}
JOB DESCRIPTION:
{job[:4000]}""", JSON_SYSTEM)
    if not d:
        return None
    return {"summary": str(d.get("summary", ""))[:500],
            "bullets": [{"before": str(b.get("before", ""))[:300], "after": str(b.get("after", ""))[:300]}
                        for b in d.get("bullets", []) if isinstance(b, dict)][:5],
            "gaps": [{"skill": str(g.get("skill", ""))[:60], "how": str(g.get("how", ""))[:250]}
                     for g in d.get("gaps", []) if isinstance(g, dict)][:5],
            "interview_points": [str(x)[:250] for x in d.get("interview_points", [])][:4]}


# ================================================================== study plan (pure Python)
def study_plan(subject: str, exam: str, topics: list[str], hours: float = 2.0, today: date | None = None) -> dict:
    """Spread topics over the days before the exam: learn, then review after 1, 3 and 7 days, then mock tests."""
    today = today or date.today()
    try:
        exam_day = datetime.strptime(str(exam)[:10], "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("The exam date must look like 2026-12-20.")
    days = (exam_day - today).days
    if days < 2:
        raise ValueError("The exam is less than 2 days away. Focus on reviewing notes and one practice test.")
    topics = [str(t).strip()[:80] for t in topics if str(t).strip()][:20] or [subject]
    study_days = [today + timedelta(d) for d in range(days)]
    final = study_days[-2:] if days >= 6 else study_days[-1:]
    learn_days = [d for d in study_days if d not in final]
    plan = {d: [] for d in study_days}
    for i, t in enumerate(topics):                      # spread first-time learning evenly
        d = learn_days[min(len(learn_days) - 1, int(i * len(learn_days) / len(topics)))]
        plan[d].append(f"Learn: {t}")
        for gap in (1, 3, 7):
            r = d + timedelta(gap)
            if r in plan and r not in final:
                plan[r].append(f"Review: {t}")
    for d in final:
        plan[d].append("Full practice test, then review mistakes" if d == final[0] else
                       "Light review of weak topics; rest well")
    rows = []
    for d in study_days:
        tasks = sorted(plan[d], key=lambda x: not x.startswith("Learn")) or ["Practice questions on topics so far"]
        rows.append({"Date": f"{d:%a %b %-d}", "day": d, "Tasks": " · ".join(tasks), "Hours": hours})
    df = pd.DataFrame(rows)
    return {"subject": subject, "exam": exam_day, "table": df.drop(columns="day"), "days": rows}


def plan_ics(plan: dict) -> bytes:
    """A calendar file (.ics) with one all-day event per study day, for Google, Apple or Outlook calendars."""
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    esc = lambda s: s.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Do Different Things//Study plan//EN"]
    for i, r in enumerate(plan["days"]):
        d = r["day"]
        out += ["BEGIN:VEVENT", f"UID:study-{d:%Y%m%d}-{i}@dodifferentthings", f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + timedelta(1):%Y%m%d}",
                f"SUMMARY:{esc(plan['subject'])} study ({r['Hours']:g}h)", f"DESCRIPTION:{esc(r['Tasks'])}",
                "END:VEVENT"]
    e = plan["exam"]
    out += ["BEGIN:VEVENT", f"UID:exam-{e:%Y%m%d}@dodifferentthings", f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{e:%Y%m%d}", f"DTEND;VALUE=DATE:{e + timedelta(1):%Y%m%d}",
            f"SUMMARY:{esc(plan['subject'])} EXAM", "END:VEVENT", "END:VCALENDAR"]
    return ("\r\n".join(out) + "\r\n").encode("utf-8")


# ================================================================== voice
def transcribe(audio: bytes, filename: str, key: str) -> tuple[str | None, str | None]:
    """Speech to text with Groq's free Whisper models. Returns (text, error)."""
    for model in ("whisper-large-v3-turbo", "whisper-large-v3"):
        try:
            r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=60,
                              headers={"Authorization": f"Bearer {key}"},
                              files={"file": (filename or "voice.wav", audio, "audio/wav")},
                              data={"model": model, "response_format": "json", "temperature": "0"})
            if r.status_code in (400, 404, 429):
                continue
            r.raise_for_status()
            text = (r.json().get("text") or "").strip()
            return (text, None) if text else (None, "I couldn't hear any words in that recording.")
        except Exception as e:
            err = type(e).__name__
    return None, "Voice input isn't available right now. Please type instead."


# ================================================================== export
def to_docx(markdown: str, title: str = "") -> bytes:
    """A simple Word file from an answer: headings, bullet points, bold text and tables."""
    from docx import Document
    from docx.shared import Pt
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    if title:
        doc.add_heading(title, level=1)

    def add_runs(par, text):
        for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
            if part:
                par.add_run(re.sub(r"(?<!\w)[*_](.+?)[*_](?!\w)", r"\1", part)).bold = bool(i % 2)

    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|?\s*:?-{2,}", lines[i + 1]):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                if not re.match(r"^\|?\s*:?-{2,}", lines[i]):
                    rows.append([c.strip() for c in lines[i].strip("|").split("|")])
                i += 1
            t = doc.add_table(rows=len(rows), cols=max(map(len, rows)))
            t.style = "Light Grid Accent 1"
            for r, row in enumerate(rows):
                for c, val in enumerate(row):
                    t.cell(r, c).text = val.replace("**", "")
            continue
        m = re.match(r"^(#{1,3})\s+(.*)", ln)
        if m:
            doc.add_heading(m.group(2), level=min(3, len(m.group(1)) + (1 if title else 0)))
        elif re.match(r"^\s*[-*•]\s+", ln):
            add_runs(doc.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*•]\s+", "", ln))
        elif re.match(r"^\s*\d+[.)]\s+", ln):
            add_runs(doc.add_paragraph(style="List Number"), re.sub(r"^\s*\d+[.)]\s+", "", ln))
        elif ln.strip():
            add_runs(doc.add_paragraph(), ln)
        i += 1
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
