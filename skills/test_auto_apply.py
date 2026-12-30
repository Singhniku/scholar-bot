"""The approval gate and the form filling, with a fake browser (no network)."""
import threading
import time

import pytest
from selenium.common.exceptions import NoSuchElementException

from src import auto_apply
from src.approvals import ApprovalBoard, job_key
from src.auto_apply import AutoApply
from src.user_details import UserDetails

JOB = {"job_id": "42", "title": "Engineer", "company": "Contoso",
       "location": "Austin, TX", "url": "https://jobs.invalid/42"}


class El:
    def __init__(self, tag="input", text="", attrs=None, children=None):
        self.tag_name, self.text, self.attrs = tag, text, dict(attrs or {})
        self.children = children or {}
        self.clicks, self.typed, self.selected = 0, [], False

    def get_attribute(self, name):
        return self.attrs.get(name)

    def is_displayed(self):
        return True

    def is_enabled(self):
        return True

    def is_selected(self):
        return self.selected

    def click(self):
        self.clicks += 1

    def clear(self):
        self.attrs["value"] = ""

    def send_keys(self, value):
        self.typed.append(value)

    def find_elements(self, by, selector):
        return self.children.get(selector, [])

    def find_element(self, by, selector):
        found = self.find_elements(by, selector)
        if not found:
            raise NoSuchElementException(selector)
        return found[0]


class Driver:
    def __init__(self, fields=None):
        self.submit = El("button")
        self.close = El("button")
        self.modal = El("div", children=fields or {})

    def get(self, url):
        pass

    def quit(self):
        pass

    def get_screenshot_as_png(self):
        return b"png"

    def find_element(self, by, selector):
        if selector == auto_apply._SEL["modal"]:
            return self.modal
        if selector == auto_apply._SEL["submit_btn"]:
            return self.submit
        if selector == auto_apply._SEL["close_btn"]:
            return self.close
        if selector == auto_apply._SEL["easy_apply_btn"]:
            return El("button")
        return self.modal.find_element(by, selector)


def radio_group(question):
    yes, no = El(attrs={"id": "y"}), El(attrs={"id": "n"})
    yes_label, no_label = El("label", "Yes"), El("label", "No")
    group = El("fieldset", children={
        "input[type='radio']": [yes, no], "legend": [El("legend", question)],
        "label[for='y']": [yes_label], "label[for='n']": [no_label],
    })
    return group, yes_label, no_label


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(auto_apply.time, "sleep", lambda s: None)


def start(driver, jobs=(JOB,), details=None, timeout=5.0):
    board = ApprovalBoard(list(jobs))
    bot = AutoApply("asha.verma@example.com", "not-a-real-password",
                    {"name": "Asha Verma"}, board, details=details, approval_timeout=timeout)
    bot._start_driver = lambda: setattr(bot, "_driver", driver)
    bot._login = lambda: None
    out = []
    thread = threading.Thread(target=lambda: out.extend(bot.apply_to_jobs(list(jobs))))
    thread.start()
    return board, thread, out


def wait_status(board, status, key="42"):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        entry = next(e for e in board.snapshot() if e["key"] == key)
        if entry["status"] == status:
            return entry
        threading.Event().wait(0.01)
    raise AssertionError(f"never reached {status}: {board.snapshot()}")


def test_approve_submits():
    driver = Driver()
    board, thread, out = start(driver)
    entry = wait_status(board, "waiting_approval")
    assert entry["screenshot"] and driver.submit.clicks == 0
    assert board.decide("42", True)
    thread.join(5)
    assert driver.submit.clicks == 1
    assert out[0]["status"] == "done"
    assert wait_status(board, "done") and not board.running


def test_skip_does_not_submit():
    driver = Driver()
    board, thread, out = start(driver)
    wait_status(board, "waiting_approval")
    board.decide("42", False)
    thread.join(5)
    assert driver.submit.clicks == 0 and driver.close.clicks == 1
    assert out[0]["status"] == "skipped" and out[0]["error"] == "You skipped it"


def test_no_answer_times_out_without_submitting():
    driver = Driver()
    board, thread, out = start(driver, timeout=0.05)
    thread.join(5)
    assert driver.submit.clicks == 0
    assert out[0]["status"] == "skipped" and out[0]["error"] == "No approval in time"
    assert not board.decide("42", True)  # late click is ignored


def test_cancel_stops_the_run():
    driver = Driver()
    second = dict(JOB, job_id="43")
    board, thread, out = start(driver, jobs=(JOB, second))
    wait_status(board, "waiting_approval")
    board.cancel()
    thread.join(5)
    assert driver.submit.clicks == 0 and len(out) == 1
    assert [e["status"] for e in board.snapshot()] == ["skipped", "skipped"]


def test_approval_applies_only_to_the_job_on_screen():
    driver = Driver()
    second = dict(JOB, job_id="43")
    board, thread, _ = start(driver, jobs=(JOB, second))
    wait_status(board, "waiting_approval")
    assert not board.decide("43", True)
    assert board.decide("42", True)
    wait_status(board, "waiting_approval", "43")
    assert not board.decide("42", True)  # stale click
    assert driver.submit.clicks == 1
    board.decide("43", False)
    thread.join(5)
    assert driver.submit.clicks == 1


def test_unanswerable_question_hands_the_job_back():
    group, yes, no = radio_group("Are you a U.S. citizen?")
    driver = Driver({"fieldset": [group]})
    board, thread, out = start(driver)
    thread.join(5)
    assert out[0]["status"] == "needs_you"
    assert "citizen" in out[0]["questions"][0]
    assert (yes.clicks, no.clicks, driver.submit.clicks) == (0, 0, 0)
    assert board.snapshot()[0]["questions"] == out[0]["questions"]


def test_radio_is_answered_from_settings_then_waits_for_approval():
    group, yes, no = radio_group("Will you require visa sponsorship?")
    driver = Driver({"fieldset": [group]})
    board, thread, out = start(driver, details=UserDetails(needs_sponsorship="yes"))
    wait_status(board, "waiting_approval")
    assert (yes.clicks, no.clicks) == (1, 0)
    board.decide("42", False)
    thread.join(5)


def test_missing_modal_fails_closed():
    driver = Driver()
    original = driver.find_element

    def find(by, selector):
        if selector == auto_apply._SEL["modal"]:
            raise NoSuchElementException(selector)
        return original(by, selector)

    driver.find_element = find
    board, thread, out = start(driver)
    thread.join(5)
    assert out[0]["status"] == "failed" and driver.submit.clicks == 0


def test_job_key_without_ids():
    a = {"title": "A", "company": "X", "url": ""}
    b = {"title": "B", "company": "X", "url": ""}
    assert job_key(a) != job_key(b)
