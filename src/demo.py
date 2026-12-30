"""Demo mode for a public deployment: sample data only, no scraping, no auto-apply."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo"
SAMPLE_RESUME = DEMO_DIR / "sample_resume.pdf"
SAMPLE_JOBS = DEMO_DIR / "sample_jobs.json"

_ON = {"1", "true", "yes", "on"}


def is_demo() -> bool:
    """SCHOLARBOT_DEMO=1, or `demo = true` in Streamlit secrets."""
    if os.getenv("SCHOLARBOT_DEMO", "").strip().lower() in _ON:
        return True
    try:
        import streamlit as st
        return str(st.secrets.get("demo", "")).strip().lower() in _ON
    except Exception:  # no secrets file
        return False


def sample_jobs(job_title: str = "", days: int = 30, limit: int = 100) -> list[dict]:
    """Fictional postings. A title keeps those whose title contains every word."""
    words = job_title.lower().split()
    now = datetime.now()
    jobs = []
    for n, raw in enumerate(json.loads(SAMPLE_JOBS.read_text(encoding="utf-8")), 1):
        if raw["days_ago"] > days or not all(w in raw["title"].lower() for w in words):
            continue
        jobs.append({
            "job_id": f"sample-{n}", "title": raw["title"], "company": raw["company"],
            "location": raw["location"], "description": raw["description"],
            "posted_date": now - timedelta(days=raw["days_ago"]),
            "url": "", "source": "Sample",
        })
    return jobs[:limit]
