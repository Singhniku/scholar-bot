"""Command-line behaviour without a key and without a network."""
from datetime import datetime

import pytest
import requests

import main
from src.demo import SAMPLE_RESUME
from src.linkedin_scraper import LinkedInScraper


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for name in ("GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "AI_PROVIDER", "LINKEDIN_PROFILE_URL"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("GOOGLE_API_KEY", "your_google_api_key_here")


def test_missing_file(tmp_path, caplog):
    assert main.main(["--resume", str(tmp_path / "nope.pdf")]) == 2
    assert "not found" in caplog.text


def test_damaged_file(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    assert main.main(["--resume", str(bad)]) == 1


def test_analysis_without_a_key(capsys):
    assert main.main(["--resume", str(SAMPLE_RESUME), "--no-linkedin"]) == 0
    assert "Asha Verma".upper() in capsys.readouterr().out.upper()


def test_network_failure_is_explained(monkeypatch, caplog, tmp_path):
    def fail(self, url, **kwargs):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(requests.Session, "get", fail)
    code = main.main(["--resume", str(SAMPLE_RESUME), "--output-dir", str(tmp_path)])
    assert code == 3 and "Could not reach LinkedIn" in caplog.text


def test_keyword_matching_without_a_key_writes_a_report(monkeypatch, tmp_path):
    monkeypatch.setattr(LinkedInScraper, "_init_session", lambda self: None)
    monkeypatch.setattr(LinkedInScraper, "search_jobs", lambda self, **kw: [{
        "job_id": "1", "title": "Java Developer", "company": "Contoso",
        "description": "Java and Kafka", "posted_date": datetime(2026, 1, 1)}])
    assert main.main(["--resume", str(SAMPLE_RESUME), "--output-dir", str(tmp_path)]) == 0
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".json", ".md"]
