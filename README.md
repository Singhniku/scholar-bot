# 🎓 Scholar-Bot

[![CI](https://github.com/Singhniku/scholar-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/Singhniku/scholar-bot/actions/workflows/ci.yml)

> **AI-powered resume optimizer, LinkedIn job matcher, and auto-apply agent.**
>
> Upload your resume → it extracts your skills → finds and ranks matching jobs → rewrites your resume for each job's ATS (with an AI key) → pre-fills Easy Apply forms → you check each one and approve before anything is sent.

---

## ⚡ Quick Start (3 commands)

```bash
git clone https://github.com/Singhniku/scholar-bot.git
cd scholar-bot
./setup.sh
```

The `setup.sh` script:
- Creates a Python virtual environment (`.venv`)
- Installs all dependencies
- Offers to install Tesseract OCR (macOS via Homebrew) and warns if Poppler or Cairo is missing
- Creates `.env` from `.env.example`
- Prepares `output/` and `uploads/` folders

Then start the app (add a free Gemini API key to `.env` first if you want the AI features):

```bash
source .venv/bin/activate
streamlit run app.py
```

Open **http://localhost:8501** — done.

> 🔑 **Get a free Gemini key** at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) — takes 30 seconds, no credit card.
> The free tier handles ~1500 requests/day which is plenty for personal use.

---

## 🚀 What it does

| Tab | What it does |
|-----|-------------|
| 📄 **Upload Resume** | Parse PDF/JPG/PNG/SVG → extract skills → run ATS audit |
| 💼 **Job Matches** | Browse LinkedIn jobs ranked by match score + recency |
| ✏️ **Optimised Resumes** | Download ATS-tailored PDF / Markdown per job |
| 🚀 **Auto Apply** | Bot fills LinkedIn Easy Apply → you review → approve or skip |
| 📊 **Report** | Full ranked table, score chart, CSV export |

---

## 🔒 Your details and privacy

Open **👤 Your details** on the Upload tab to type your name, email, phone, city, country, LinkedIn URL and, if you use auto-apply, your work-authorisation and self-identification answers.

- They stay in the browser session's memory. The web app writes none of them to disk and logs none of them. Nothing is pre-filled from this repository.
- Uploaded resumes are read from memory. OCR tools (Tesseract, Poppler) make short-lived temporary files and delete them. During an auto-apply run, the PDF to upload exists in a temporary folder until the run ends.
- Downloads (PDF, Markdown) are built in memory.
- With an AI key, your resume text is sent to Google or Anthropic to extract skills and rewrite it. Without a key nothing is sent to an AI service.
- The command line (`main.py`) is different: it writes the files you ask for into `output/`.

---

## 🧪 Demo mode

For a public deployment. Set `SCHOLARBOT_DEMO=1` (or `demo = true` in Streamlit secrets):

```bash
SCHOLARBOT_DEMO=1 streamlit run app.py
```

- **Try the sample resume** loads a fictional resume (`demo/sample_resume.pdf`, built by `scripts/build_sample_resume.py`).
- Jobs come from `demo/sample_jobs.json`, a list of fictional postings. No job site is contacted.
- Auto-apply is off.
- Resume scoring and matching need no API key. Visitors can upload their own resume and paste their own Gemini key (kept for the session only).
- Server-side API keys are ignored, so an owner's key can't leak to visitors.

### Deploying on Streamlit Community Cloud

1. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub and choose **Create app**.
2. Pick this repository, branch `main`, main file `streamlit_app.py`. That file always turns demo mode on, so no secret is needed.
3. Under **Advanced settings** choose Python 3.12.
4. Deploy. `packages.txt` installs Tesseract, Poppler and Cairo; `requirements.txt` installs the Python packages.

---

## 📸 Screenshots

### Upload Resume — drag & drop, configure search in sidebar
![Upload Resume](docs/screenshots/01-upload-resume.png)

### Job Matches — ranked LinkedIn jobs with match score, expandable description, optimise per-job
![Job Matches](docs/screenshots/02-job-matches.png)

### Optimised Resumes — full preview with before/after ATS score, PDF + Markdown download
![Optimised Resumes](docs/screenshots/03-optimized-resumes.png)

### Auto Apply — Selenium fills the form, pauses, you approve before submit
![Auto Apply](docs/screenshots/04-auto-apply.png)

### Report — ranked table, score chart, CSV export
![Report](docs/screenshots/05-report.png)

---

## ✨ Features

- **Multi-format resume parsing** — PDF (native + OCR fallback), JPG, JPEG, PNG, SVG
- **Dual AI provider** — Google Gemini (free, default) or Anthropic Claude (paid)
- **Keyword-only mode** — analysis, ATS score and matching work without any API key; rewriting a resume needs a key
- **Job search** — LinkedIn and Instahyre without an account (Indeed and Glassdoor are included but usually blocked)
- **Job-title search + match-% filter** — only shows jobs ≥ your chosen threshold
- **ATS audit** — 7-rule keyword score + AI-powered bullet rewrites and gap analysis
- **Resume optimisation** — bullets rewritten to mirror each job's exact keywords (no fabrication)
- **Before/after ATS score** — see exactly how much the optimisation improved your score
- **Auto Apply with a human gate** — Selenium fills the form, pauses, and submits only when you press Approve
- **PDF + Markdown output** — single-column ATS-safe formatting, no images, no tables

---

## 📋 Prerequisites

| Requirement | Minimum | Required for |
|-------------|---------|--------------|
| Python | 3.10+ | Everything |
| Google Chrome | Recent | Auto Apply only |
| Tesseract OCR | 4.x+ | Image, SVG and scanned-PDF resumes |
| Poppler | recent | Scanned PDFs (no text layer) |
| Cairo | recent | SVG resumes |

`./setup.sh` offers to install Tesseract on macOS and warns about Poppler and Cairo.

### API keys

- **Google Gemini** (recommended, free) — [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
- **Anthropic Claude** (optional, paid) — [console.anthropic.com](https://console.anthropic.com)

Set in `.env`:

```dotenv
AI_PROVIDER=gemini                    # or "anthropic"
GOOGLE_API_KEY=                       # needed for AI mode
ANTHROPIC_API_KEY=                    # only if AI_PROVIDER=anthropic

# Optional — only needed for Auto Apply
LINKEDIN_EMAIL=you@example.com
LINKEDIN_PASSWORD=yourpassword
```

> Without an AI key the app works in **keyword mode**: skill extraction, ATS score, job search and matching. Optimised resumes need a key.

### Command line

```bash
python main.py --resume resume.pdf --no-linkedin          # analysis only, no network
python main.py --resume resume.pdf --location "Austin, TX" # search and rank; rewrites need a key
```

Exit codes: `0` ok, `1` unreadable resume, `2` missing or unsupported file, `3` network or API unreachable.

---

## 🔧 Manual setup (alternative to `setup.sh`)

```bash
git clone https://github.com/Singhniku/scholar-bot.git
cd scholar-bot
python3 -m venv .venv
source .venv/bin/activate                 # Linux/macOS
# .venv\Scripts\Activate.ps1              # Windows PowerShell
pip install -r requirements.txt            # add -c constraints.txt for the tested versions
cp .env.example .env                       # then edit .env
streamlit run app.py
```

System packages by platform:

```bash
# macOS
brew install tesseract poppler cairo
# Ubuntu / Debian
sudo apt install tesseract-ocr poppler-utils libcairo2
# Windows: download installer from https://github.com/UB-Mannheim/tesseract/wiki
```

---

## 🏗️ Architecture

```
Resume file (PDF/JPG/PNG/SVG)
    │
    ▼
ResumeParser              ← pdfplumber / pytesseract / cairosvg
    │ raw text
    ▼
SkillsExtractor           ← Gemini or Claude  (fallback: regex parser)
    │ structured JSON {skills, experience, education …}
    ▼
Job scrapers              ← LinkedIn, Instahyre, Indeed, Glassdoor (requests + BeautifulSoup)
    │ job dicts {title, company, date, description, url}
    ▼
score_match               ← keyword overlap + ATS keyword scoring
    │ {match_score, matched, missing}
    ▼
ATSOptimizer              ← Gemini or Claude (per job)
    │ rewritten resume JSON
    ▼
ResumeGenerator           ← reportlab PDF + Markdown
    │ files
    ▼
AutoApply                 ← Selenium (Easy Apply forms)
    │ pre-filled form + screenshot
    ▼
Human review (Streamlit)  ─→ Submit / Skip
```

---

## 📁 Project Structure

```
scholar-bot/
├── app.py                    Streamlit web UI — 5 tabs
├── main.py                   CLI entry point
├── setup.sh                  Setup script
├── test_e2e.py               Opt-in live test (real job sites)
├── conftest.py               Blocks network access during tests
├── pyproject.toml            pytest and ruff settings
├── requirements.txt          Python dependencies (constraints.txt: tested versions)
├── packages.txt              System packages for Streamlit Community Cloud
├── .env.example              Config template — copy to .env
│
├── src/
│   ├── pipeline.py           parse → extract → fetch → match → filter → upgrade
│   ├── resume_parser.py      PDF / image / SVG → text
│   ├── fallback_extractor.py Regex-based extraction (no AI)
│   ├── ai_client.py          Gemini / Anthropic client
│   ├── skills_extractor.py   AI: structured extraction + scoring
│   ├── ats_optimizer.py      AI: rewrite resume per job
│   ├── resume_generator.py   reportlab PDF + Markdown
│   ├── linkedin_scraper.py   LinkedIn public-jobs scraper
│   ├── scrapers/             Indeed, Glassdoor, Instahyre, multi-portal merge
│   ├── auto_apply.py         Selenium Easy Apply bot
│   ├── form_answers.py       What may be filled into a form, and when to stop
│   ├── approvals.py          Approve / Skip state shared with the UI
│   ├── apply_panel.py        Approval screen
│   ├── user_details.py       Details typed in the UI
│   ├── keys.py               API-key checks
│   └── demo.py               Demo mode
│
├── demo/                     Fictional sample resume and job postings
├── skills/                   Offline test suite
├── scripts/                  Sample resume, screenshots and slide builders
└── docs/                     Screenshots and slide deck
```

---

## 🧪 Testing

```bash
source .venv/bin/activate
pytest                         # 126 offline tests; network access is blocked
ruff check .                   # pip install ruff
```

There is also a live script that **hits real job sites; you are responsible for their terms**. It never runs as part of `pytest`:

```bash
SCHOLARBOT_LIVE=1 python test_e2e.py
```

---

## 🤖 Auto-Apply Flow

```
You press "Start Auto Apply"
        │
        ▼
A background thread fills the Easy Apply form
        │
        ├── a question it may not answer ──► "Needs you": nothing is sent,
        │                                    you finish that application yourself
        ▼
It pauses and shows a screenshot of the form
        │
        ▼
You press ✅ Approve and submit, or ⏭ Skip   (no answer in 5 minutes = skip)
```

**Nothing is submitted without your Approve.**

How questions are answered:

| Question | Answer comes from |
|---|---|
| Work authorisation, sponsorship, citizenship, clearance, disability, veteran, gender, race/ethnicity | Only your settings under **Your details** |
| Other legal or personal questions (age, salary, convictions, …) | Never answered |
| Name, email, phone, city, LinkedIn | Your details, else the resume |
| Current company and title | Latest role in the resume |
| Years of experience | Total from the resume; for a skill, only the roles that mention it |
| Anything else, including open-ended questions | Left blank for you |

Automating LinkedIn is against its terms of service and can get an account restricted. Use auto-apply at your own risk.

---

## 📊 ATS Optimisation Logic

| ATS factor | How Scholar-Bot handles it |
|-----------|---------------------------|
| Keyword density | AI mirrors exact phrasing from JD into bullets + summary |
| Section headers | Standard ALL-CAPS headers, linear PDF flow |
| Parse-ability | reportlab generates single-column, image-free PDF |
| Ordering | Experience sorted by date, most recent first |
| Missing skills | AI adds keywords only where truthfully applicable |

The before/after ATS score (shown in the Optimised Resumes section) is computed from a 7-rule keyword audit:

| Check | Points |
|-------|--------|
| Contact info (name + email + phone) | 20 |
| Professional summary | 15 |
| Skills section | 15 |
| Work experience with bullets | 20 |
| Education | 10 |
| 10+ technical keywords | 10 |
| Word count 400-1200 | 10 |

---

## 🛠️ Tech Stack

| Layer | Library |
|-------|---------|
| AI / LLM | `google-genai`, `anthropic` |
| Resume parsing | `pdfplumber`, `pytesseract`, `Pillow`, `cairosvg` |
| Scraping | `requests`, `beautifulsoup4`, `lxml`, `python-dateutil` |
| Browser automation | `selenium`, `webdriver-manager` |
| Output | `reportlab` (PDF), `pandas` (CSV) |
| UI | `streamlit` |

---

## ⚠️ Limitations

- **Cautious form filling** — many forms have a question only you can answer, so expect "Needs you" often. The form logic is tested with a fake browser, not against live LinkedIn pages.
- **LinkedIn rate limiting** — too many requests in a short window returns empty results. Wait 5–10 min.
- **Easy Apply only** — Auto Apply works on jobs with LinkedIn's "Easy Apply" button. External application sites are skipped.
- **CAPTCHA / 2FA** — if LinkedIn challenges you, run with `headless=False` and solve manually.
- **OCR quality** — depends on scan quality; use 300 DPI+ for best results on image resumes.
- **HTML changes** — LinkedIn updates its markup occasionally; if scraping breaks, update selectors in `src/linkedin_scraper.py`.

---

## 🗺️ Roadmap

- [ ] Working Indeed / Glassdoor search (the scrapers exist but Cloudflare blocks them), and Naukri
- [ ] AI-generated cover letter per job
- [ ] Application tracking dashboard
- [ ] `.docx` resume input
- [ ] Docker image
- [ ] Multi-language resume support

---

## 📄 License

MIT — see [LICENSE](LICENSE).

---

**Built with Claude AI** · [scholar-bot on GitHub](https://github.com/Singhniku/scholar-bot)
