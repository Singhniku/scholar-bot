"""Search URLs (built offline), parser errors, key placeholders, log hygiene."""
import io
import logging
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from src import pipeline
from src.keys import clean_key
from src.resume_generator import ResumeGenerator
from src.resume_parser import ResumeParseError, ResumeParser
from src.skills_extractor import _parse_json


@pytest.fixture
def requested(monkeypatch):
    urls = []

    def fake_get(self, url, **kwargs):
        urls.append(url)
        raise requests.ConnectionError("offline test")

    monkeypatch.setattr(requests.Session, "get", fake_get)
    return urls


def queries(urls, host):
    return [parse_qs(urlparse(u).query) for u in urls
            if host in u and parse_qs(urlparse(u).query)]


@pytest.mark.parametrize("sources", [["LinkedIn"], ["LinkedIn", "Instahyre"]])
def test_blank_title_uses_keywords_not_one_quoted_phrase(requested, sources):
    pipeline.fetch_jobs(job_title="", fallback_keywords=["python", "kafka", "aws", "sql"],
                        sources=sources)
    linkedin = queries(requested, "linkedin.com")[0]["keywords"][0]
    assert linkedin == "python kafka aws sql"
    if "Instahyre" in sources:
        assert queries(requested, "/api/v1/job_search")[0]["search_keyword"] == ["python kafka aws"]


def test_title_is_a_quoted_phrase_on_linkedin_only(requested):
    pipeline.fetch_jobs(job_title="Data Engineer", fallback_keywords=["python"],
                        sources=["LinkedIn", "Instahyre"])
    assert queries(requested, "linkedin.com")[0]["keywords"] == ['"Data Engineer"']
    assert queries(requested, "/api/v1/job_search")[0]["search_keyword"] == ["Data Engineer"]


def test_no_title_and_no_skills_searches_nothing(requested):
    assert pipeline.fetch_jobs(job_title="", fallback_keywords=[], sources=["LinkedIn"]) == []
    assert not queries(requested, "linkedin.com")


@pytest.mark.parametrize("value", ["", "your_google_api_key_here", "AIza...", "<key>", "changeme"])
def test_placeholder_keys_count_as_missing(value):
    assert clean_key(value) == ""


def test_real_looking_key_is_kept():
    assert clean_key(" AIzaSyExample123 ") == "AIzaSyExample123"


def test_generated_pdf_reads_back_with_bullets():
    data = ResumeGenerator().pdf_bytes({
        "name": "Asha Verma", "summary": "R&D <platform> work",
        "experience": [{"title": "Engineer", "company": "Contoso",
                        "duration": "2021 - 2024", "achievements": ["Built APIs"]}],
    })
    text = ResumeParser().parse_bytes(data, ".pdf")
    assert "• Built APIs" in text and "cid:" not in text and "<platform>" in text


def test_scanned_pdf_failure_is_reported(monkeypatch):
    import pdf2image
    from PIL import Image

    def boom(*a, **k):
        raise OSError("no poppler")

    blank = io.BytesIO()
    Image.new("RGB", (50, 50), "white").save(blank, "PDF")
    monkeypatch.setattr(pdf2image, "convert_from_bytes", boom)
    with pytest.raises(ResumeParseError, match="poppler"):
        ResumeParser().parse_bytes(blank.getvalue(), ".pdf")


def test_bad_ai_reply_is_not_logged(caplog):
    with caplog.at_level(logging.DEBUG):
        assert _parse_json('{"email": "asha.verma@example.com", ') == {}
    assert "asha" not in caplog.text
