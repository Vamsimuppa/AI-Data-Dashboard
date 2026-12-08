# AI Data Dashboard

**Try it live:** https://ai-data-dashboard-jrzzydtjw84u5qs2i9wfpm.streamlit.app/

A web app that turns **any business file into insight**. Upload an Excel sheet, CSV, Word document, PDF, JSON file, or even a **scanned page or photo**, and the app finds the data, cleans it, and gives you charts, a forecast, alerts for unusual numbers, answers to your questions, and a styled report you can download as Word or PDF. It also compares files, analyzes surveys, and converts or merges files in bulk.

<!-- After your first run, take a screenshot of the app, save it as screenshot.png in this folder, and replace this line with: ![App screenshot](screenshot.png) -->

## Why I built this

Business data arrives in many formats: spreadsheets from finance, tables inside Word reports, PDFs and scans from suppliers, survey exports from research tools. Reading it usually means copying numbers by hand before anyone can analyze them. This project automates the whole path, from **raw file → clean data → analysis → AI insight → finished report**, so a manager without data skills can understand their numbers in minutes.

## Features

The app has a menu at the top: **Home**, **AI Data Dashboard** (Analyze a file, Compare files, Survey analyzer, and Convert & merge), **SQL Lab**, **Markets**, **News** and **Profile**.

### Home
- **Market heartbeat:** a heartbeat line that beats faster and bigger when markets are nervous (based on the VIX)
- **Today in one sentence:** a headline summing up the world's markets, written from the day's numbers
- **Ask Different AI agent:** a chatbot that decides for itself which tools to use, uses several in a row, and answers from what they return. Its tools: live market data, the Fed rate and key dates, sector and company news for the USA and India, **SQL queries on the shop database** (it writes the SQL, fixes it if it fails, and shows the result table and the query), the **data quality checker**, and the **Slide Maker** (it builds a PowerPoint deck in the chat, ready to download). Example: *"Top 3 products by revenue, then make slides about them"* runs SQL, then builds a deck with real charts. It runs on **free open-source AI models through Groq** with tool calling (OpenAI gpt-oss-120b, then Llama 3.3 70B, Qwen and gpt-oss-20b if one is busy), never gives buy or sell advice, falls back to built-in answers when no model is free, and allows 10 questions per visit
- **Living globe:** turns to face the markets open right now, with each market glowing green or red and a shadow where it's night
- **Market weather report:** each city's market as weather, from sunny to stormy, plus a "fear temperature"
- **Countdown** to the next big moment (Fed, inflation, jobs, central bank decisions), ticking live
- **One year ago today:** what 1,000 invested a year ago in each market is worth now
- **World market race:** an animated race of this year's performance, week by week

### Assistant (AI agent for students and professionals)
A full-screen AI agent that picks the right tool for each request, uses several in a row, and shows every step. It runs on free open-source models through Groq.
- **Three modes:** 🎓 Student (a tutor that helps you learn, not cheat), 💼 Professional (an analyst assistant) and 📈 Markets, each with its own tools and starter cards
- **Your files:** attach PDF, Word, text, CSV or Excel files. Documents are searched passage by passage and answers cite the page (BM25 search, no paid AI needed); tables go straight into SQL
- **Voice:** record a question or a whole meeting; Groq's free Whisper model turns it into text
- **Student tools:** explain at your level (Beginner, Exam prep, Expert), interactive quizzes and flashcards (from any topic or your notes), essay feedback with rubric scores (it never writes the essay), and a day-by-day study plan with spaced review and a calendar file (.ics)
- **Professional tools:** SQL and charts on your own data, data quality checks, resume vs job description match (the score is computed by the site, not the AI, and rewrites use only real experience), meeting transcript to minutes with owners and due dates (Word + CSV), Excel formula and SQL explanations, and slide decks with real charts
- **Free research tools:** web search with links (Wikipedia + Google News), real published papers with APA 7 citations (Crossref, so it never invents sources), and an exact calculator for maths, finance and statistics (compound interest, CAGR, loan payments, mean, standard deviation, z-scores). No paid APIs
- **Saves the free AI limit:** the same question asked again within 30 minutes is answered from a shared cache
- **My progress:** quiz scores by topic this visit, with a one-click "explain it again and quiz me" on the weakest topic
- **Trust built in:** a live checklist while it works, a "How I got this" drawer (steps, SQL, the passages it read), thumbs up/down, and "Save as Word" on every answer
- Starter cards load sample files (lecture notes, an essay, a resume, a job ad, a meeting transcript) so anyone can try it in one click

### Analyze
- **Reads almost any file:** CSV, TSV, TXT, Excel (.xlsx, .xls), Word (.docx), PDF, JSON, PNG and JPG
- **Scanned PDFs and photos** are read automatically with OCR (Tesseract)
- **Smart cleaning:** finds tables inside documents, skips title rows, and understands `$1,200`, `15%`, `(300)` and `1.2k`
- **Briefing, key numbers and charts**, generated automatically
- **Forecast:** extends the trend with a likely range and a reliability score
- **Unusual numbers:** flags sudden jumps and drops using a robust statistical score
- **Ask your data:** a chat that answers questions like "Which month had the highest revenue?"
- **AI report writer:** drafts a business report you can edit, with **Word-like styling** (heading and body fonts, size, colors, line spacing, alignment, bold, italic, underline, lists) and charts, then download as **Word or PDF**

### Compare files
- Compare **2 to 12 files** at once, for example 6 monthly sales reports
- Puts the files in month order automatically when the month is in the file name (`sales_2026_07.xlsx`, `October 2026.pdf`), or lets you set the order and names yourself
- Total per period, change vs the period before, and a trend chart
- Item by item across every period, with filters for growing, shrinking, new and dropped items
- A plain-English summary of what changed, and an Excel download

### SQL Lab
- **Its own page** in the top menu, with a 2½-minute demo video (voice and captions) at the top
- **Query your files with SQL:** every uploaded file (Excel, CSV, Word, PDF, JSON…) becomes a SQL table, powered by **DuckDB**
- **Ask in plain English:** AI writes the SQL, runs it, fixes it once if it fails, and explains each part for beginners
- **10 example queries** on a sample shop database (orders, customers, products) covering joins, GROUP BY and HAVING, CTEs, CASE WHEN, and window functions (LAG, ROW_NUMBER, running totals)
- **Explain any query** line by line, results as a table or an automatic chart, CSV download, and query history
- **Data quality checker:** about a dozen SQL checks on any table (missing values, duplicate rows and IDs, impossible negative numbers, unusual values, future or placeholder dates, inconsistent spellings, email format, freshness), a **score out of 100**, the problem rows, how to fix each issue, and the SQL behind every check (open it in the editor with one click)
- **Reconciliation:** compare a source table with a target (for example orders vs the finance ledger): records missing on either side, values that don't match within a tolerance, and totals
- **Practice tables with planted problems** (`orders_export`, `finance_ledger`), an **Excel report**, and a stakeholder summary with an **AI-drafted email**
- **Tableau & Power BI pack:** turns data into a **star schema** with SQL (fact_sales + dim_date, dim_customer, dim_product), shows the model diagram and the SQL behind each table, and downloads a ZIP with an Excel workbook, CSVs, **Tableau calculated fields**, **Power BI DAX measures** (MoM %, YoY %, YTD, rank…), a data dictionary and a step-by-step Tableau Public guide, plus a preview of the finished dashboard
- **Safe by design:** read-only queries in a fresh in-memory database with file and internet access turned off, a 10-second time limit and a 5,000-row cap

### Slides & Tableau
- **Slide Maker:** type a topic, pick the audience, the number of slides and a look, and a free open-source AI model writes the slides and speaker notes. Download a real PowerPoint file (.pptx) that opens in PowerPoint, Keynote and Google Slides
- **Real numbers only:** add a CSV or Excel file and it works out the facts itself (total, biggest group, monthly trend, best month) and adds native, editable PowerPoint charts with "action titles" such as *Electronics leads revenue with 29% of the total*. The AI is told not to invent statistics
- **Edit before you download:** change any slide's words in a simple text format, with a live preview of every slide
- **My Tableau dashboard:** the Shop Performance Dashboard from Tableau Public, live and clickable on the page. Set the link as `tableau_url` in profile.json or `TABLEAU_URL` in Secrets

### Survey analyzer
- Detects rating questions automatically (1–5, 1–7, "Strongly disagree … Strongly agree", "Never … Always" and more)
- Mean, SD, median, % positive and % negative per question, with an answer-distribution chart
- **Cronbach's alpha** for scale reliability
- **Group comparisons** with a Welch t-test or one-way ANOVA, explained in plain English
- Correlation heatmap and a summary of open-ended answers

### Convert & merge
- **Convert** tables from any supported file into Excel, CSV, JSON, Word, PDF or Markdown
- **Batch convert** many files at once into one ZIP
- **Merge** many files into one table (columns matched by name, with a source column)

### Markets
- **Click any index** (a card, a mood number, a table row, a weather line or a race bar on Home) to open its own chart page: 1 month to its full history, 50- and 200-day averages, key numbers, and shortcuts to "Why did it move?" and the Time machine
- **World markets:** live levels and daily changes for the S&P 500, Dow Jones, Nasdaq, FTSE 100, DAX, Euro Stoxx 50, Nifty 50, Sensex, Shanghai Composite, Hang Seng and Nikkei 225, with open/closed status and mini charts
- **Market mood:** the VIX fear gauge, US 10-year yield, US dollar index, gold and crude oil
- **Compare indexes** over 1 month, 6 months or 1 year, and a full table with each price's date and source
- **Why did it move?** Pick a market and a day (the biggest moves of the last 3 months are suggested) to see how big the move was compared with a normal day, and the news from that day
- **Market time machine:** what an amount invested on any past date would be worth today in each market, per year, and the worst fall along the way

### News
- **Top news** from free news feeds, tagged by region (US, UK & Europe, India, China & Asia) and ranked by importance (central banks, inflation, jobs, GDP, tariffs, wars, oil, big market moves, big-company earnings)
- **Sector news:** the important company and industry news for the **USA and India** in 9 sectors (Tech & IT, Banking & Finance, Pharma & Healthcare, Consumer & Retail, Energy & Oil, Auto & EV, Industrials & Infra, Telecom & Media, Metals & Real estate). Each sector has a **sector mood** number (the day's move of Nifty IT, Bank Nifty, the US sector funds and so on), a 2–3 line **AI brief**, ranked headlines with **company tags** (stock tips and "stocks to watch" lists are filtered out), and a **My companies** feed for up to 10 companies you follow
- **Fed watch:** the current Fed rate (read from the latest statement), a countdown to the next meeting, the full meeting calendar, and the Fed's latest releases and speeches
- **Fed Decoder:** each Fed statement compared with the one before it, word by word (removed words in red, added words in green), with the decision, the vote, and a plain-English explanation
- **Key dates:** US jobs, inflation, GDP and Fed dates, plus Bank of England, ECB and RBI decisions, each linked to its official source

### Profile
- An **animated profile page** (moving color background, typing job titles, numbers that count up, a timeline that draws itself) built from `profile.json`
- **Download my resume** button for visitors when `resume.pdf` is in the repo
- **Owner-only editor** (password in Secrets): upload a resume (PDF, Word or text) and AI rewrites the whole profile from it, quick edits for links, status and photo, delete the resume, then **Save** straight to GitHub (with `GITHUB_TOKEN`) or download the files to upload

**Free data sources:** Yahoo Finance (prices), FRED from the St. Louis Fed (backup prices), federalreserve.gov (statements and news), GDELT (news search for past days), and public news feeds from CNBC, MarketWatch, Yahoo Finance, BBC, The Economic Times, Livemint and the South China Morning Post.

**Every feature works without an API key.** With an Anthropic API key, the briefing, chat, report and summaries are written by AI; without one, built-in logic produces them.

## Tech stack

Python · SQL (DuckDB) · Tableau / Power BI (star schema, DAX) · Streamlit · python-pptx · Groq (open-source LLMs: gpt-oss, Llama, Qwen) · pandas · NumPy · SciPy · Plotly · Matplotlib · pdfplumber · python-docx · openpyxl · ReportLab · Tesseract OCR · yfinance · Anthropic Claude API

## Run it on your computer

1. Install **Python 3.10+** from [python.org](https://www.python.org/downloads/).
2. Open a terminal in this folder and install the libraries:
   ```bash
   pip install -r requirements.txt
   ```
3. **(Optional, for scanned PDFs and photos)** install Tesseract and Poppler:
   - Windows: install [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) and [Poppler](https://github.com/oschwartz10612/poppler-windows/releases), and add both to your PATH
   - Mac: `brew install tesseract poppler`
   - Linux: `sudo apt install tesseract-ocr poppler-utils`
4. Start the app:
   ```bash
   streamlit run app.py
   ```
5. Your browser opens the app. Try the sample buttons, or the files in `sample_files/`.

**AI features (optional):** paste an Anthropic API key in the app's sidebar, or copy `.env.example` to `.env` and add it there.

## Put it online for free

1. Upload this project to a GitHub repository.
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, and choose this repository and `app.py`. The `packages.txt` file installs OCR on the server automatically.
3. (Optional, free) For the Home chatbot, create a free key at [console.groq.com](https://console.groq.com/keys) and add `GROQ_API_KEY = "your-key"` in the app's **Settings → Secrets**.
4. (Optional, paid) Add `ANTHROPIC_API_KEY = "your-key"` in **Settings → Secrets** too. Every visitor's AI features then use your key and your credits.
5. (Optional) To edit your profile on the site, add `PROFILE_PASSWORD = "a-password-only-you-know"`. To save edits straight to GitHub, also add `GITHUB_TOKEN = "..."`: a fine-grained token for this repository only, with **Contents: Read and write** permission.

## Project structure

```
ai-market-dashboard/
├── app.py            # the web app: Home page, menu and every page
├── .streamlit/       # app colors and settings
├── data_loader.py    # reads tables from any file and detects dates and numbers
├── ocr.py            # reads scanned PDFs and photos
├── ask_data.py       # "Ask your data" chat
├── report.py         # report writer, styling, Word and PDF export
├── analysis.py       # forecast, unusual numbers, comparing many files
├── sql_lab.py        # SQL Lab: DuckDB, plain English to SQL, example queries
├── dq_checker.py     # SQL Lab's data quality checker and reconciliation
├── bi_pack.py        # SQL Lab's Tableau & Power BI pack (star schema, calculations, guide)
├── ppt_maker.py      # Slides page: AI Slide Maker (.pptx) and the live Tableau dashboard
├── sql_lab_demo.mp4  # the SQL Lab demo video
├── survey.py         # survey analysis and statistics
├── converter.py      # converting and merging files
├── home_page.py      # the Home page
├── profile_page.py   # the animated Profile page and its owner-only editor
├── profile.json      # everything shown on the Profile page
├── agent.py          # the AI agent: modes, tool definitions and the tool-calling loop
├── assistant_page.py # the Assistant page: modes, files, voice, live steps, result cards
├── web_tools.py      # free web search, research papers (Crossref + APA), safe calculator
├── assistant_tools.py # file reading, page-cited search, quizzes, essay feedback, study plans,
│                     #   resume match, meeting notes, voice to text, Word export
├── market_chat.py    # the "Ask Different" chatbot (free Groq AI + built-in answers)
├── markets_news.py   # the Markets and News pages
├── market_data.py    # free market prices, time machine, biggest moves
├── news_feeds.py     # news feeds, importance ranking, key dates
├── sector_news.py    # sector news for the USA and India, sector mood, company tags
├── fed_decoder.py    # reads and compares Fed statements
├── ai_helper.py      # all AI calls in one place
├── dashboard.py      # command-line commodity report
├── sample_files/     # example files to try every feature (assistant/ holds the Assistant's samples)
├── requirements.txt  # Python libraries
├── packages.txt      # server programs for OCR (Streamlit Cloud)
└── .env.example      # template for your API key
```

## Command-line version

`dashboard.py` builds a standalone HTML commodity report without the web app:

```bash
python dashboard.py            # real market data
python dashboard.py --sample   # sample data, no internet needed
```

## Limitations

- OCR works best on clear, straight scans; check headings and numbers on scanned results.
- Old Word `.doc` files need to be saved as `.docx` first.
- The forecast is a straight-line trend; it can't anticipate events or seasonality.
- PDF reports use the closest built-in font (Helvetica, Times or Courier); Word reports keep the exact font.

## Disclaimer

For education only. Not investment or financial advice.
