"""The Streamlit app itself, driven headlessly (no network, no browser)."""
import logging
import tempfile
import threading
import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import auto_apply, demo
from src.apply_panel import start_run
from src.approvals import ApprovalBoard, job_key
from src.resume_generator import ResumeGenerator
from src.resume_parser import ResumeParser

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "app.py")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "LINKEDIN_EMAIL",
                 "LINKEDIN_PASSWORD", "SCHOLARBOT_DEMO", "AI_PROVIDER"):
        monkeypatch.setenv(name, "")


def button(at, label):
    return next(b for b in at.button if label in b.label)


def page_text(at):
    parts = [m.value for m in at.markdown] + [t.value for t in at.text]
    parts += [i.value for i in at.info] + [c.value for c in at.caption]
    return "\n".join(str(p) for p in parts)


def run_demo(monkeypatch):
    monkeypatch.setenv("SCHOLARBOT_DEMO", "1")
    at = AppTest.from_file(APP, default_timeout=60).run()
    button(at, "Try the sample resume").click().run()
    assert not at.exception
    return at


def test_demo_runs_the_sample_resume_without_a_key(monkeypatch):
    at = run_demo(monkeypatch)
    assert at.session_state["ats_audit"]["score"] > 50
    ranked = at.session_state["ranked_jobs"]
    assert 5 <= len(ranked) < len(demo.sample_jobs())  # some match, some don't
    assert {r["job"]["source"] for r in ranked} == {"Sample"}
    text = page_text(at)
    assert "Auto-apply is off in this demo" in text and ranked[0]["job"]["title"] in text
    labels = [b.label for b in at.button]
    assert not any("Queue" in label or "Start Auto Apply" in label for label in labels)
    assert not any("LinkedIn" in t.label for t in at.text_input if "URL" not in t.label)


def test_details_form_is_used_and_shown(monkeypatch):
    at = run_demo(monkeypatch)
    at.text_input(key="d_name").set_value("Ravi Rao")
    at.text_input(key="d_email").set_value("ravi.rao@example.com")
    at.selectbox(key="d_sponsorship").set_value("yes")
    at.run()
    assert not at.exception
    text = page_text(at)
    assert "Ravi Rao" in text and "ravi.rao@example.com" in text
    assert at.session_state["d_sponsorship"] == "yes"


def test_details_are_not_prefilled(monkeypatch):
    monkeypatch.setenv("SCHOLARBOT_DEMO", "1")
    monkeypatch.setenv("GOOGLE_API_KEY", "AIzaOwnerKeyMustNotShow")
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert all(not t.value for t in at.text_input)


def test_approval_gate_in_the_app(monkeypatch):
    """Queue a job, start, see it wait, approve it in the UI."""
    submitted = []

    class FakeAutoApply:
        def __init__(self, **kw):
            self.board, self.resume_pdfs = kw["board"], {}

        def apply_to_jobs(self, jobs):
            for job in jobs:
                key = job_key(job)
                if self.board.wait_for_approval(key, "", 20) is True:
                    submitted.append(key)
                    self.board.update(key, "done")
                else:
                    self.board.update(key, "skipped")
            self.board.finish()

    monkeypatch.setattr(auto_apply, "AutoApply", FakeAutoApply)
    at = AppTest.from_file(APP, default_timeout=60)
    jobs = [{"job_id": "1", "title": "Engineer", "company": "Contoso"},
            {"job_id": "2", "title": "Developer", "company": "Fabrikam"}]
    at.session_state["resume_data"] = {"name": "Asha Verma"}
    at.session_state["apply_queue"] = jobs
    at.run()
    next(t for t in at.text_input if t.label == "LinkedIn Email").set_value("a@example.com")
    next(t for t in at.text_input if t.label == "LinkedIn Password").set_value("x")
    at.run()
    button(at, "Start Auto Apply").click().run()
    board = at.session_state["apply_board"]

    def wait_for(index, status):
        deadline = time.monotonic() + 10
        while board.snapshot()[index]["status"] != status:
            assert time.monotonic() < deadline, board.snapshot()
            threading.Event().wait(0.02)

    wait_for(0, "waiting_approval")
    at.run()
    assert "Waiting for your approval" in page_text(at) and submitted == []
    button(at, "Approve and submit").click().run()
    wait_for(1, "waiting_approval")
    at.run()
    button(at, "Skip").click().run()
    wait_for(1, "skipped")
    at.run()
    assert submitted == ["1"]
    assert "Submitted" in page_text(at) and "Skipped" in page_text(at)


def test_needs_you_is_shown():
    def script():
        from src.apply_panel import render_board
        from src.approvals import ApprovalBoard
        board = ApprovalBoard([{"job_id": "1", "title": "Engineer", "company": "Contoso"}])
        board.update("1", "needs_you", questions=["Are you a U.S. citizen?"])
        board.finish()
        render_board(board)

    at = AppTest.from_function(script).run()
    text = page_text(at)
    assert "Needs you" in text and "Are you a U.S. citizen?" in text
    assert not at.button


# ── Personal data never reaches disk or logs ────────────────────────────────
def files_under(*folders):
    skip = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"}
    return {p for f in folders for p in f.rglob("*")
            if p.is_file() and not skip & set(p.parts)}


def test_personal_data_is_never_written_or_logged(monkeypatch, tmp_path, caplog):
    # Built at run time so the values appear in no file of the repo.
    email = "-".join(["privacy", "check"]) + "@example.com"
    phone = "+1 512 555 " + str(100 + 73).zfill(4)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setattr(tempfile, "tempdir", str(work))
    before = files_under(ROOT, work)
    caplog.set_level(logging.DEBUG)

    persona = {
        "name": "Asha Verma", "email": email, "phone": phone,
        "technical_skills": ["python", "kafka"],
        "experience": [{"title": "Engineer", "company": "Contoso",
                        "duration": "January 2022 - January 2025",
                        "achievements": ["Built Python services on Kafka"]}],
    }
    # an upload, parsed from memory
    upload = ResumeGenerator().pdf_bytes(persona)
    assert email in ResumeParser().parse_bytes(upload, ".pdf")

    # the app: run the pipeline, type the details, render the downloads
    at = run_demo(monkeypatch)
    at.text_input(key="d_email").set_value(email)
    at.text_input(key="d_phone").set_value(phone)
    job = at.session_state["ranked_jobs"][0]["job"]
    at.session_state["per_job_opt"] = {job_key(job): persona}
    at.run()
    assert not at.exception and email in page_text(at)

    # auto-apply: the PDF exists only while the run is going
    seen = []

    class Bot:
        def __init__(self):
            self.board, self.resume_pdfs = ApprovalBoard([job]), {}

        def apply_to_jobs(self, jobs):
            seen.extend(Path(p) for p in self.resume_pdfs.values())
            assert all(p.exists() for p in seen)
            self.board.finish()

    start_run(Bot(), [job], {job_key(job): upload}).join(10)
    assert seen and not any(p.exists() for p in seen)

    after = files_under(ROOT, work)
    assert after - before == set()
    for path in after:
        data = path.read_bytes()
        assert email.encode() not in data and phone.encode() not in data, path
    assert email not in caplog.text and phone not in caplog.text
