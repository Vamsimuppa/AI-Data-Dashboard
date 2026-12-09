"""
Assistant page: the full-screen AI agent for students and professionals
-----------------------------------------------------------------------
Modes      🎓 Student · 💼 Professional · 📈 Markets (each with its own tools and starter cards)
Input      type, attach files (PDF, Word, text, CSV, Excel), or record your voice (free Whisper)
While it   a live checklist of each tool the agent uses
works
Answers    type out live, with result cards: tables, charts, quizzes, feedback, plans, downloads
Trust      "How I got this" drawer (steps, SQL, the passages it read), thumbs up/down, Word download
"""

import re
import time
from datetime import date, timedelta
from pathlib import Path

import streamlit as st

MAX_Q = 15                   # questions per visitor, per visit (keeps the free AI plan free)
MAX_FILES = 6
SAMPLES = Path(__file__).with_name("sample_files") / "assistant"
MODES = ["🎓 Student", "💼 Professional", "📈 Markets"]
MODE_KEY = {"🎓 Student": "student", "💼 Professional": "professional", "📈 Markets": "markets"}
LEVELS = ["Beginner", "Exam prep", "Expert"]
FILE_TYPES = ["pdf", "docx", "txt", "md", "csv", "tsv", "xlsx", "xls", "json"]


def _starters(mode: str) -> list[tuple[str, str, str, list[str]]]:
    """(icon + title, short description, prompt, sample files to attach)."""
    exam = (date.today() + timedelta(days=14)).isoformat()
    return {
        "student": [
            ("🧠 Explain it simply", "Any topic, at your level, with an example",
             "Explain how compound interest works, with a simple example.", []),
            ("📝 Quiz me", "Interactive quiz with explanations",
             "Quiz me on photosynthesis with 5 questions.", []),
            ("📄 Chat with my notes", "Summary + questions answered with page numbers",
             "Summarise statistics_notes.md in 5 bullet points, then quiz me on hypothesis testing.",
             ["statistics_notes.md"]),
            ("📅 Plan my studying", "Day-by-day plan with spaced review + calendar file",
             f"Make a study plan for my Statistics exam on {exam}, covering probability, distributions, "
             "hypothesis tests, regression and ANOVA, 2 hours a day.", []),
            ("✍️ Feedback on my essay", "Rubric scores and specific fixes (it won't write it for you)",
             "Give me feedback on sample_essay.txt.", ["sample_essay.txt"]),
            ("📚 Find real sources", "Published papers with APA citations, no made-up references",
             "Find 5 recent research papers on how social media affects student learning, with APA citations.", []),
        ],
        "professional": [
            ("📊 Analyse data", "SQL + chart, explained like an analyst",
             "Which product category brings in the most revenue, and how has monthly revenue trended? "
             "Show a chart.", []),
            ("✅ Check data quality", "Score, issues, what to fix first",
             "Check the data quality of orders_export and tell me what to fix first.", []),
            ("🎯 Resume vs job", "Match score, missing skills, stronger bullets",
             "Compare sample_resume.txt with job_data_analyst.txt.", ["sample_resume.txt", "job_data_analyst.txt"]),
            ("🗒️ Meeting → actions", "Decisions, owners, due dates, Word + CSV",
             "Turn meeting_transcript.txt into minutes with action items.", ["meeting_transcript.txt"]),
            ("🌐 Research a topic", "Web search with sources + exact maths",
             "What is customer lifetime value? Look it up, then calculate it for an average order of $80, 4 orders "
             "a year, and 3 years.", []),
            ("🧮 Explain a formula", "Excel or SQL in plain English",
             'Explain this Excel formula step by step: =XLOOKUP(A2, Prices!A:A, Prices!C:C, "Not found")', []),
        ],
        "markets": [
            ("🌍 Markets today", "Every major market at a glance", "How are world markets doing today?", []),
            ("🏛️ The Fed", "Rate and next decision", "What is the Fed rate and when is the next decision?", []),
            ("🏦 Indian banks", "Sector news with sources", "What's the big news for Indian banks?", []),
            ("💻 US tech", "Sector news with sources", "What's happening in US tech stocks this week?", []),
            ("📅 Key dates", "What's coming up", "What are the key economic dates in the next two weeks?", []),
            ("🎞️ Market brief deck", "Slides from today's news", "Make 6 slides summarising this week's market news "
                                                                  "for my team.", []),
        ],
    }[mode]


CSS = """<style>
.ad-hero{padding:22px 24px;border-radius:18px;margin:-8px 0 14px;
  background:linear-gradient(120deg,rgba(45,212,191,.16),rgba(99,102,241,.14) 55%,rgba(245,158,11,.12));
  border:1px solid rgba(128,128,128,.22)}
.ad-hero h1{font-size:1.9rem;margin:0 0 4px;padding:0;line-height:1.2}
.ad-hero p{margin:0;opacity:.8;font-size:1rem}
.ad-badges{margin-top:10px;display:flex;flex-wrap:wrap;gap:6px}
.ad-badges span{font-size:.78rem;padding:3px 10px;border-radius:999px;border:1px solid rgba(128,128,128,.3);
  background:rgba(128,128,128,.08)}
[class*="st-key-starter_"] button{min-height:92px;width:100%;justify-content:flex-start;text-align:left;
  border-radius:14px;padding:12px 14px;align-items:flex-start;transition:transform .12s, box-shadow .12s}
[class*="st-key-starter_"] button:hover{transform:translateY(-2px);box-shadow:0 6px 18px rgba(0,0,0,.12)}
[class*="st-key-starter_"] button > div{width:100%;justify-content:flex-start}
[class*="st-key-starter_"] button [data-testid="stMarkdownContainer"]{width:100%;text-align:left}
[class*="st-key-starter_"] button p{text-align:left;font-size:.92rem;line-height:1.35;white-space:normal}
.ad-file{display:inline-block;margin:2px 4px 2px 0;padding:3px 10px;border-radius:999px;font-size:.8rem;
  border:1px solid rgba(45,212,191,.5);background:rgba(45,212,191,.10)}
.ad-chip-ok,.ad-chip-miss{display:inline-block;margin:2px 4px 2px 0;padding:2px 10px;border-radius:999px;font-size:.82rem}
.ad-chip-ok{background:rgba(34,197,94,.15);border:1px solid rgba(34,197,94,.5)}
.ad-chip-miss{background:rgba(239,68,68,.12);border:1px solid rgba(239,68,68,.45)}
</style>"""


# ================================================================== small helpers
def _expander(label, expanded=False, step=False):
    if step:
        try:
            return st.expander(label, expanded=expanded, type="step")
        except TypeError:
            pass
    return st.expander(label, expanded=expanded)


def _esc(s: str) -> str:
    import html
    return html.escape(str(s))


def _add_file(name: str, data: bytes) -> str | None:
    """Read and keep a file for this visit. Returns an error message or None."""
    from assistant_tools import read_file
    fs = st.session_state.setdefault("asst_files", {})
    if name not in fs and len(fs) >= MAX_FILES:
        return f"You can attach up to {MAX_FILES} files. Remove one first."
    try:
        fs[name] = read_file(name, data)
    except Exception as e:
        return f"Couldn't read **{name}**: {e}"
    return None


def _add_text_file(name: str, text: str):
    from assistant_tools import doc_from_text
    st.session_state.setdefault("asst_files", {})[name] = doc_from_text(name, text)


def _attach_samples(names: list[str]):
    here = Path(__file__).parent
    for n in names:
        # sample files may sit in sample_files/assistant/, sample_files/ or next to the app
        p = next((c for c in (SAMPLES / n, here / "sample_files" / n, here / n) if c.exists()), None)
        if p and n not in st.session_state.get("asst_files", {}):
            _add_file(n, p.read_bytes())


def _typing(text: str):
    parts = re.split(r"(\s+)", text)
    for i in range(0, len(parts), 6):
        yield "".join(parts[i:i + 6])
        time.sleep(0.015)


# ================================================================== result cards
def _quiz_card(card, key):
    with st.container(border=True):
        st.markdown(f"**🧠 {_esc(card['title'])}**")
        done = st.session_state.get(f"{key}_checked", False)
        right = 0
        for j, q in enumerate(card["questions"]):
            pick = st.radio(f"**{j + 1}.** {q['q']}", q["options"], index=None, key=f"{key}_q{j}")
            if done:
                ok = pick == q["options"][q["answer"]]
                right += ok
                where = f" (p.{q['page']})" if q.get("page") else ""
                if pick is None:
                    st.info(f"Not answered. Answer: **{q['options'][q['answer']]}**. {q['why']}{where}")
                elif ok:
                    st.success(f"Correct. {q['why']}{where}")
                else:
                    st.error(f"Answer: **{q['options'][q['answer']]}**. {q['why']}{where}")
        c1, c2 = st.columns([1, 3], vertical_alignment="center")
        if c1.button("Check my answers" if not done else "Try again", key=f"{key}_btn"):
            if not done:      # record the score now so "My progress" is up to date on the next run
                qs = card["questions"]
                got = sum(st.session_state.get(f"{key}_q{j}") == q["options"][q["answer"]] for j, q in enumerate(qs))
                st.session_state.setdefault("quiz_progress", {})[key] = {"topic": card["title"], "right": got,
                                                                         "n": len(qs)}
            if done:
                for j in range(len(card["questions"])):
                    st.session_state.pop(f"{key}_q{j}", None)
            st.session_state[f"{key}_checked"] = not done
            st.rerun()
        if done:
            n = len(card["questions"])
            c2.markdown(f"**Score: {right}/{n}**" + (" 🎉" if right == n else ""))


def _flashcards(card, key):
    with st.container(border=True):
        st.markdown(f"**🃏 {_esc(card['title'])}** · click a card to see the answer")
        for j, q in enumerate(card["questions"]):
            with st.expander(f"{j + 1}. {q['q']}"):
                st.markdown(f"**{q['options'][q['answer']]}**")
                st.caption(q["why"] + (f" (p.{q['page']})" if q.get("page") else ""))


def _essay_card(card):
    with st.container(border=True):
        avg = sum(s["score"] for s in card["scores"]) / max(1, len(card["scores"]))
        st.markdown(f"**📝 Feedback on {_esc(card['file'])}** · average **{avg:.1f} / 5**")
        st.write(card["overall"])
        for s in card["scores"]:
            st.progress(s["score"] / 5, text=f"{s['criterion']}: {s['score']}/5")
            if s["comment"]:
                st.caption(s["comment"])
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**👍 Strengths**")
            for x in card["strengths"]:
                st.markdown(f"- {x}")
        with c2:
            st.markdown("**🔧 Improve**")
            for x in card["improve"]:
                st.markdown(f"- *“{x['where']}”*: {x['suggestion']}" if x["where"] else f"- {x['suggestion']}")
        if card.get("next_step"):
            st.info(f"**Next step:** {card['next_step']}")


def _plan_card(card):
    with st.container(border=True):
        st.markdown(f"**📅 Study plan: {_esc(card['subject'])}** · exam on {card['exam']}")
        st.dataframe(card["table"], hide_index=True, height=min(36 * len(card["table"]) + 40, 420))
        st.caption("Learn → review after 1, 3 and 7 days (spaced repetition) → a full practice test 2 days before.")


def _resume_card(card):
    m, adv = card["match"], card.get("advice")
    with st.container(border=True):
        c1, c2 = st.columns([1, 3], vertical_alignment="center")
        c1.metric("Match", f"{m['score']}%")
        c2.progress(m["score"] / 100, text=f"{card['resume']} vs {card['job']}")
        st.markdown("**In your resume:** " + ("".join(f'<span class="ad-chip-ok">✓ {_esc(x)}</span>'
                                                       for x in m["matched"]) or "none"), unsafe_allow_html=True)
        st.markdown("**Missing:** " + ("".join(f'<span class="ad-chip-miss">✗ {_esc(x)}</span>'
                                                for x in m["missing"]) or "nothing 🎉"), unsafe_allow_html=True)
        st.caption("The score is the share of the job's skills and repeated phrases found in your resume, "
                   "worked out by the site, not by the AI.")
        if adv:
            if adv["summary"]:
                st.write(adv["summary"])
            if adv["bullets"]:
                st.markdown("**Stronger bullet points** (only from experience already in your resume)")
                for b in adv["bullets"]:
                    a, z = st.columns(2)
                    a.caption("Before")
                    a.write(b["before"])
                    z.caption("After")
                    z.write(b["after"])
            if adv["gaps"]:
                st.markdown("**How to close the gaps**")
                for g in adv["gaps"]:
                    st.markdown(f"- **{g['skill']}**: {g['how']}")
            if adv["interview_points"]:
                st.markdown("**Talk about these in the interview**")
                for x in adv["interview_points"]:
                    st.markdown(f"- {x}")


def _meeting_card(card):
    import pandas as pd
    with st.container(border=True):
        st.markdown(f"**🗒️ {_esc(card['title'])}**")
        st.write(card["summary"])
        if card["decisions"]:
            st.markdown("**Decisions**")
            for x in card["decisions"]:
                st.markdown(f"- {x}")
        if card["actions"]:
            st.markdown("**Action items**")
            st.dataframe(pd.DataFrame(card["actions"]).rename(columns=str.title), hide_index=True)
        if card["open_questions"]:
            st.markdown("**Open questions**")
            for x in card["open_questions"]:
                st.markdown(f"- {x}")


def _papers_card(card, key):
    with st.container(border=True):
        st.markdown(f"**📚 Real research papers: {_esc(card['topic'])}**")
        st.caption("From Crossref, the free database of published research. Open each link to check the paper "
                   "before you cite it.")
        for p in card["papers"]:
            meta = " · ".join(x for x in (str(p["year"] or ""), p["journal"], f"cited {p['cited']}×") if x)
            st.markdown(f"[{p['title']}]({p['url']})  \n<span style='opacity:.7;font-size:.85rem'>{_esc(meta)}</span>",
                        unsafe_allow_html=True)
            st.code(p["apa"].replace("*", ""), language=None, wrap_lines=True)
        refs = "\n\n".join(p["apa"].replace("*", "") for p in card["papers"])
        st.download_button("⬇️ All references (APA, .txt)", refs.encode(), "references.txt", mime="text/plain",
                           key=f"{key}_refs")


def _card(card, key):
    t = card["type"]
    if t == "papers":
        _papers_card(card, key)
        return
    if t == "quiz":
        _quiz_card(card, key)
    elif t == "flashcards":
        _flashcards(card, key)
    elif t == "essay":
        _essay_card(card)
    elif t == "plan":
        _plan_card(card)
    elif t == "resume":
        _resume_card(card)
    elif t == "meeting":
        _meeting_card(card)


# ================================================================== "How I got this" drawer
def _sources_body(i: int):
    m = st.session_state["asst_msgs"][i]
    st.caption(f"Answered by {m.get('model') or 'the free AI'} via Groq · {len(m.get('steps', []))} step(s)")
    st.markdown("**Steps**")
    for s in m.get("steps", []) or ["No tools needed: answered directly."]:
        st.markdown(f"- {s}")
    for sql in dict.fromkeys(m.get("sql", [])):
        st.code(sql, language=None if sql.startswith("Calculated:") else "sql")
    web = [s for s in m.get("sources", []) if s.get("url")]
    if web:
        st.markdown("**Web sources it used**")
        for s in {s["url"]: s for s in web}.values():
            meta = " · ".join(x for x in (s.get("source", ""), s.get("date", "")) if x)
            st.markdown(f"- [{s['title']}]({s['url']})" + (f"  \n  <span style='opacity:.7'>{_esc(meta)}</span>"
                                                          if meta else ""), unsafe_allow_html=True)
    filesrc = [s for s in m.get("sources", []) if s.get("file")]
    if filesrc:
        st.markdown("**What it read in your files**")
        seen = set()
        for s in filesrc:
            k = (s["file"], s["page"], s["text"][:60])
            if k in seen:
                continue
            seen.add(k)
            with st.container(border=True):
                st.caption(f"{s['file']} · page {s['page']}")
                st.write(s["text"][:600] + ("…" if len(s["text"]) > 600 else ""))
    st.caption("Check important facts yourself: AI can make mistakes.")


def _make_dialog():
    try:
        return st.dialog("How I got this", width="large", position="right")(_sources_body)
    except TypeError:
        return st.dialog("How I got this", width="large")(_sources_body)


sources_dialog = _make_dialog()


# ================================================================== one message
def _render(i: int, m: dict):
    with st.chat_message(m["role"], avatar="🧑" if m["role"] == "user" else "✨"):
        if m["role"] == "user":
            st.markdown(m["content"])
            for f in m.get("attached", []):
                st.markdown(f'<span class="ad-file">📎 {_esc(f)}</span>', unsafe_allow_html=True)
            return
        st.markdown(m["content"])
        for k, fig in enumerate(m.get("charts", [])):
            st.plotly_chart(fig, key=f"asst_c{i}_{k}")
        for k, card in enumerate(m.get("cards", [])):
            _card(card, f"asst_card{i}_{k}")
        for k, (title, df) in enumerate(m.get("tables", [])):
            if title.startswith("Data quality") or len(m["tables"]) == 1 or k == len(m["tables"]) - 1:
                with st.expander("📋 " + (title if title.startswith("Data quality") else "See the data")):
                    st.dataframe(df, hide_index=True, height=min(35 * len(df) + 38, 320))
        if m.get("files"):
            cols = st.columns(min(3, len(m["files"])))
            for k, f in enumerate(m["files"]):
                cols[k % len(cols)].download_button(f["label"], f["data"], f["name"], mime=f["mime"],
                                                    key=f"asst_f{i}_{k}", type="primary")
        if m.get("steps"):
            st.caption("🔧 " + " → ".join(dict.fromkeys(m["steps"])).replace("*", "\\*").replace("_", "\\_"))
        c1, c2, c3, _ = st.columns([1.1, 1.3, 1, 3], vertical_alignment="center")
        if c1.button("🔎 How I got this", key=f"asst_src{i}", type="tertiary"):
            sources_dialog(i)
        if m.get("docx"):
            c2.download_button("📄 Save as Word", m["docx"], "answer.docx", key=f"asst_w{i}", type="tertiary",
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        with c3:
            fb = st.feedback("thumbs", key=f"asst_fb{i}")
            if fb is not None:
                m["feedback"] = fb


# ================================================================== answering
def _answer(question: str, mode: str, level: str):
    import agent
    from assistant_tools import to_docx
    msgs = st.session_state["asst_msgs"]
    with st.chat_message("assistant", avatar="✨"):
        status = st.status("Thinking…", expanded=True)
        marks = {}

        def on_step(label, state):
            if state == "running":
                marks[label] = status.empty()
                marks[label].markdown(f"⏳ {label}…")
                status.update(label=f"{label}…")
            else:
                (marks.get(label) or status.empty()).markdown(("✅ " if state == "done" else "⚠️ ") + label)

        try:
            res = agent.run(question, msgs[:-1], None, mode=mode, level=level, on_step=on_step)
        except Exception as e:
            res = None
            st.caption(f"({type(e).__name__})")
        if not res:
            from market_chat import _secret
            status.update(label="The AI couldn't answer", state="error", expanded=False)
            text = ("The AI isn't set up on this site yet." if not _secret("GROQ_API_KEY") else
                    "The free AI models are busy right now (they have a per-minute and daily limit). "
                    "Please try again in a minute.")
            msgs.append({"role": "assistant", "content": text})
            return
        n = len(res["steps"])
        status.update(label=f"Done · {n} step{'s' if n != 1 else ''}" if n else "Done",
                      state="complete", expanded=False)
        st.write_stream(_typing(res["text"]))
    msgs.append({"role": "assistant", "content": res["text"], "steps": res["steps"], "tables": res["tables"],
                 "charts": res["charts"], "cards": res["cards"], "files": res["files"], "sources": res["sources"],
                 "sql": res["sql"], "model": res.get("model", ""),
                 "docx": to_docx(res["text"], title=question[:80])})


def _take_input(value) -> tuple[str, list[str]] | None:
    """Turn the chat box value (text, files, voice) into (question, attached file names)."""
    text = (getattr(value, "text", value) or "").strip() if value is not None else ""
    attached, notes = [], []
    for f in (getattr(value, "files", None) or []):
        err = _add_file(f.name, f.getvalue())
        if err:
            notes.append(err)
        else:
            attached.append(f.name)
    audio = getattr(value, "audio", None)
    if audio is not None:
        from assistant_tools import transcribe
        from market_chat import _secret
        key = _secret("GROQ_API_KEY")
        said, err = transcribe(audio.getvalue(), "voice.wav", key) if key else (None, "Voice needs the AI key.")
        if err:
            notes.append(err)
        elif len(said) > 700:                  # a long recording: keep it as a file the tools can use
            n = sum(1 for k in st.session_state.get("asst_files", {}) if k.startswith("voice_note")) + 1
            _add_text_file(f"voice_note_{n}.txt", said)
            attached.append(f"voice_note_{n}.txt")
            text = text or f"I recorded voice_note_{n}.txt. Turn it into clear notes with any action items."
        else:
            text = (text + " " + said).strip()
    if len(text) > 1500:                       # long pasted text: keep it as a file, ask about it
        n = sum(1 for k in st.session_state.get("asst_files", {}) if k.startswith("pasted_text")) + 1
        _add_text_file(f"pasted_text_{n}.txt", text)
        attached.append(f"pasted_text_{n}.txt")
        text = (f"I pasted a long text, saved as pasted_text_{n}.txt. It starts: “{text[:160]}…” and ends: "
                f"“…{text[-200:]}”. Please do what it asks, or summarise it if it doesn't ask anything.")
    for n in notes:
        st.toast(n, icon="⚠️")
    if not text and attached:
        text = f"I attached {', '.join(attached)}. What can you help me do with it?"
    return (text, attached) if text else None


# ================================================================== the page
def page_assistant():
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('<div class="ad-hero"><h1>✨ Ask Different</h1><p>An AI agent for studying and work: it reads your '
                'files, runs the numbers, makes quizzes, plans and slides, and shows every step.</p>'
                '<div class="ad-badges"><span>🆓 Free open-source AI</span><span>🔎 Shows how it got the answer'
                '</span><span>📎 PDF · Word · Excel · CSV</span><span>🎤 Voice</span><span>🌐 Web + real sources</span><span>🔒 Files stay in this '
                'visit only</span></div></div>', unsafe_allow_html=True)

    msgs = st.session_state.setdefault("asst_msgs", [])
    used = st.session_state.setdefault("asst_used", 0)
    top = st.columns([3, 2, 1], vertical_alignment="center")
    with top[0]:
        label = st.segmented_control("Mode", MODES, key="asst_mode_pick", label_visibility="collapsed",
                                     default=None if "asst_mode_pick" in st.session_state else MODES[0])
    mode = MODE_KEY.get(label or MODES[0], "student")
    with top[1]:
        level = "Exam prep"
        if mode == "student":
            level = st.select_slider("Level", LEVELS, value=st.session_state.get("asst_level", "Exam prep"),
                                     key="asst_level", label_visibility="collapsed")
    with top[2]:
        if msgs and st.button("🧹 New chat", type="tertiary"):
            st.session_state["asst_msgs"] = []
            st.rerun()

    fs = st.session_state.get("asst_files", {})
    if fs:
        c1, c2 = st.columns([6, 1], vertical_alignment="center")
        c1.markdown("**Your files:** " + "".join(
            f'<span class="ad-file">{"📊" if f["kind"] == "table" else "📄"} {_esc(n)}</span>' for n, f in fs.items()),
            unsafe_allow_html=True)
        if c2.button("Remove all", type="tertiary"):
            st.session_state["asst_files"] = {}
            st.rerun()

    prog = list(st.session_state.get("quiz_progress", {}).values())
    if prog and mode == "student":
        with st.expander(f"📈 My progress this visit · {len(prog)} quiz{'zes' if len(prog) > 1 else ''}"):
            import pandas as pd
            df = pd.DataFrame([{"Quiz": p["topic"], "Score": f"{p['right']}/{p['n']}",
                                "%": round(100 * p["right"] / max(1, p["n"]))} for p in prog])
            st.dataframe(df, hide_index=True, column_config={"%": st.column_config.ProgressColumn(
                "Score %", min_value=0, max_value=100, format="%d%%")})
            weak = min(prog, key=lambda p: p["right"] / max(1, p["n"]))
            if weak["right"] < weak["n"]:
                st.caption(f"Revise next: **{weak['topic']}** ({weak['right']}/{weak['n']}).")
                if st.button(f"Explain it again and quiz me →", key="asst_revise"):
                    st.session_state["asst_pending"] = (
                        f"I scored {weak['right']}/{weak['n']} on '{weak['topic']}'. Explain the key ideas again "
                        "simply, then quiz me with 5 new questions.", [])
                    st.rerun()
            else:
                st.caption("Perfect scores so far. Try a harder level with the slider above. 🎉")

    pending = st.session_state.pop("asst_pending", None)
    if not msgs and not pending:
        st.markdown("##### Try one of these")
        items = _starters(mode)
        for r in range(0, len(items), 3):
            cols = st.columns(3)
            for j, (title, desc, prompt, samples) in enumerate(items[r:r + 3]):
                if cols[j].button(f"**{title}**  \n{desc}", key=f"starter_{mode}_{r + j}", width="stretch"):
                    _attach_samples(samples)
                    st.session_state["asst_pending"] = (prompt, samples)
                    st.rerun()
        st.caption("Sample files (notes, an essay, a resume, a job ad, a meeting transcript) load automatically "
                   "with the starters that need them. Attach your own with 📎 in the box below.")

    for i, m in enumerate(msgs):
        _render(i, m)

    left = MAX_Q - used
    placeholder = {"student": "Ask anything, attach notes, or say: quiz me on…",
                   "professional": "Ask about your data, attach a file, or paste a job ad / meeting notes…",
                   "markets": "Ask about markets, the Fed or the news…"}[mode]
    kwargs = dict(key="asst_in", max_chars=20000, disabled=left <= 0)
    try:
        value = st.chat_input(placeholder if left > 0 else "That's all the questions for this visit. "
                              "Come back later for more.", accept_file="multiple", file_type=FILE_TYPES,
                              accept_audio=True, max_upload_size=15, **kwargs)
    except TypeError:                                 # older Streamlit: text only
        value = st.chat_input(placeholder, **kwargs)

    got = None
    if pending:
        got = pending
    elif value is not None and left > 0:
        got = _take_input(value)
    if got:
        question, attached = got
        msgs.append({"role": "user", "content": question, "attached": attached})
        _render(len(msgs) - 1, msgs[-1])
        _answer(question, mode, level)
        st.session_state["asst_used"] = used + 1
        st.rerun()
    if used:
        st.caption(f"{max(left, 0)} of {MAX_Q} questions left for this visit · answers by free open-source AI "
                   "models via Groq · check important facts.")
