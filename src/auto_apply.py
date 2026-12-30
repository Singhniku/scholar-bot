"""
LinkedIn Easy Apply automation.

Flow:
  1. Log in to LinkedIn (stores cookies for re-use).
  2. Navigate to a job's Easy Apply page.
  3. Auto-fill every form step using resume_data.
  4. Stop and hand the application to the person ("needs you") if any question
     can't be answered from their settings or resume (see form_answers.py).
  5. Otherwise screenshot the review page and wait for an explicit Approve.
  6. Submit only after Approve; anything else discards the application.

The class runs in a worker thread and talks to the UI only through an
ApprovalBoard (see approvals.py).
"""
import base64
import logging
import time
from pathlib import Path
from typing import Any, Optional

from .approvals import ApprovalBoard, job_key
from .form_answers import Field, clean_label, decide
from .user_details import UserDetails

logger = logging.getLogger(__name__)
# Selenium's debug log records request bodies, i.e. the password and typed values.
logging.getLogger("selenium").setLevel(logging.WARNING)

# -─ Selenium imports (lazy so the rest of the app works without a browser) ───
try:
    from selenium import webdriver
    from selenium.common.exceptions import (
        NoSuchElementException,
        TimeoutException,
    )
    from selenium.webdriver.chrome.options import Options as ChromeOptions
    from selenium.webdriver.chrome.service import Service as ChromeService
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait, Select
    from webdriver_manager.chrome import ChromeDriverManager

    SELENIUM_AVAILABLE = True
except ImportError:
    SELENIUM_AVAILABLE = False


# ─── Selectors (LinkedIn HTML changes periodically — update here if needed) ──
_SEL = {
    "easy_apply_btn": "button.jobs-apply-button, button[aria-label*='Easy Apply']",
    "modal": "div.jobs-easy-apply-modal, div[data-test-modal]",
    "next_btn": "button[aria-label='Continue to next step'], button[aria-label='Review your application']",
    "submit_btn": "button[aria-label='Submit application']",
    "close_btn": "button[aria-label='Dismiss']",
    "resume_upload": "input[type='file']",
    "error_msg": "span[data-test-form-element-validation-error]",
}

# LinkedIn login URLs
_LOGIN_URL = "https://www.linkedin.com/login"
_JOBS_BASE = "https://www.linkedin.com/jobs/view/{job_id}/"


class ApplicationStatus:
    IDLE = "idle"
    LOGGING_IN = "logging_in"
    NAVIGATING = "navigating"
    FILLING = "filling"
    REVIEWING = "reviewing"
    WAITING_APPROVAL = "waiting_approval"
    SUBMITTING = "submitting"
    NEEDS_YOU = "needs_you"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class AutoApply:
    """
    Drives LinkedIn Easy Apply for a list of jobs.
    Designed to run in a background thread while the UI polls the board.
    """

    def __init__(
        self,
        email: str,
        password: str,
        resume_data: dict[str, Any],
        board: ApprovalBoard,
        details: Optional[UserDetails] = None,
        resume_pdfs: Optional[dict[str, str]] = None,
        headless: bool = False,
        approval_timeout: float = 300,
    ):
        """
        Parameters
        ----------
        email, password  : LinkedIn credentials (kept in memory only)
        resume_data      : structured resume dict
        board            : shared state used for status and approval
        details          : what the person typed in "Your details"
        resume_pdfs      : job_key -> path of the PDF to upload for that job
        headless         : run Chrome in background (screenshot-only review)
        approval_timeout : seconds to wait for Approve before skipping
        """
        if not SELENIUM_AVAILABLE:
            raise RuntimeError(
                "selenium and webdriver-manager are required: "
                "pip install selenium webdriver-manager"
            )

        self.email = email
        self.password = password
        self.details = details or UserDetails()
        self.resume_data = resume_data
        self.resume_pdfs = resume_pdfs or {}
        self.board = board
        self.headless = headless
        self.approval_timeout = approval_timeout

        self._driver: Optional[webdriver.Chrome] = None

    # ── Public API ──────────────────────────────────────────────────────────

    def apply_to_jobs(self, jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Apply to a list of jobs.  Each job dict must have at least `job_id` or `url`.
        Returns list of result dicts: {job_id, title, company, status, error}.
        """
        results = []
        fatal = ""
        try:
            self._start_driver()
            self._login()

            for job in jobs:
                if self.board.cancelled:
                    break
                result = self._apply_single(job)
                self.board.update(job_key(job), result["status"],
                                  error=result.get("error", ""),
                                  questions=result.get("questions", []))
                results.append(result)

        except Exception as e:
            # Log the type only: browser errors can echo typed values.
            logger.error(f"Fatal error in auto-apply: {type(e).__name__}")
            fatal = str(e) if isinstance(e, RuntimeError) else type(e).__name__
        finally:
            self._quit_driver()
            self.board.finish(fatal)

        return results

    # ── Driver setup ────────────────────────────────────────────────────────

    def _start_driver(self):
        opts = ChromeOptions()
        if self.headless:
            opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1400,900")
        opts.add_argument("--disable-blink-features=AutomationControlled")
        opts.add_experimental_option("excludeSwitches", ["enable-automation"])
        opts.add_experimental_option("useAutomationExtension", False)
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")

        service = ChromeService(ChromeDriverManager().install())
        self._driver = webdriver.Chrome(service=service, options=opts)
        self._driver.execute_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        logger.info("Chrome started")

    def _quit_driver(self):
        if self._driver:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None

    def _wait(self, timeout: int = 10) -> WebDriverWait:
        return WebDriverWait(self._driver, timeout)

    def _screenshot_b64(self) -> str:
        try:
            return base64.b64encode(self._driver.get_screenshot_as_png()).decode()
        except Exception:
            return ""

    # ── Login ────────────────────────────────────────────────────────────────

    def _login(self):
        self._driver.get(_LOGIN_URL)
        time.sleep(2)

        try:
            email_el = self._wait(10).until(
                EC.presence_of_element_located((By.ID, "username"))
            )
            email_el.clear()
            email_el.send_keys(self.email)

            pwd_el = self._driver.find_element(By.ID, "password")
            pwd_el.clear()
            pwd_el.send_keys(self.password)
            pwd_el.send_keys(Keys.RETURN)

            # Wait for redirect away from login page
            self._wait(20).until(EC.url_changes(_LOGIN_URL))
            time.sleep(2)
            logger.info("Logged in to LinkedIn")
        except TimeoutException:
            raise RuntimeError(
                "LinkedIn login failed — check credentials or solve CAPTCHA manually."
            )

    # ── Single job application ───────────────────────────────────────────────

    def _apply_single(self, job: dict[str, Any]) -> dict[str, Any]:
        job_id = job.get("job_id") or ""
        url = job.get("url") or (
            _JOBS_BASE.format(job_id=job_id) if job_id else None
        )
        title = job.get("title", "Unknown")
        company = job.get("company", "Unknown")
        result_base = {"job_id": job_id, "title": title, "company": company}

        if not url:
            return {**result_base, "status": ApplicationStatus.SKIPPED, "error": "No URL"}

        key = job_key(job)
        self.board.update(key, ApplicationStatus.NAVIGATING)
        try:
            self._driver.get(url)
            time.sleep(3)

            # Click Easy Apply
            try:
                easy_apply = self._wait(8).until(
                    EC.element_to_be_clickable(
                        (By.CSS_SELECTOR, _SEL["easy_apply_btn"])
                    )
                )
                easy_apply.click()
                time.sleep(2)
            except TimeoutException:
                return {
                    **result_base,
                    "status": ApplicationStatus.SKIPPED,
                    "error": "No Easy Apply button",
                }

            # Fill multi-step form
            self.board.update(key, ApplicationStatus.FILLING)
            reached_review, questions = self._fill_application_form(job)
            if questions or not reached_review:
                self._dismiss()
                return {
                    **result_base,
                    "status": ApplicationStatus.NEEDS_YOU,
                    "error": "Not submitted. Open the job and finish it yourself.",
                    "questions": questions or ["The final review step was not reached."],
                }

            # Show review screenshot and wait for human approval
            approved = self.board.wait_for_approval(
                key, self._screenshot_b64(), self.approval_timeout)

            if approved is not True:
                self._dismiss()
                return {
                    **result_base,
                    "status": ApplicationStatus.SKIPPED,
                    "error": "You skipped it" if approved is False
                             else "No approval in time",
                }

            # Submit
            self.board.update(key, ApplicationStatus.SUBMITTING)
            try:
                submit_btn = self._wait(10).until(
                    EC.element_to_be_clickable(
                        (By.CSS_SELECTOR, _SEL["submit_btn"])
                    )
                )
                submit_btn.click()
                time.sleep(3)
                logger.info(f"Applied to {title} @ {company}")
                return {**result_base, "status": ApplicationStatus.DONE}
            except TimeoutException:
                return {
                    **result_base,
                    "status": ApplicationStatus.FAILED,
                    "error": "Submit button disappeared; nothing was submitted.",
                }

        except Exception as e:
            logger.error(f"Error applying to {title}: {type(e).__name__}")
            return {**result_base, "status": ApplicationStatus.FAILED,
                    "error": type(e).__name__}

    def _dismiss(self):
        try:
            self._driver.find_element(By.CSS_SELECTOR, _SEL["close_btn"]).click()
        except Exception:
            pass

    # ── Form filling ─────────────────────────────────────────────────────────

    def _fill_application_form(self, job: dict[str, Any]) -> tuple[bool, list[str]]:
        """
        Walk the Easy Apply steps. Returns (reached_submit_step, open_questions).
        Stops at the first step holding a question it must not answer.
        """
        max_steps = 10
        for _ in range(max_steps):
            questions = self._fill_current_step(job)
            if questions:
                return False, questions
            time.sleep(1)

            # Check for submit button (last step)
            try:
                self._driver.find_element(By.CSS_SELECTOR, _SEL["submit_btn"])
                return True, []
            except NoSuchElementException:
                pass

            # Try clicking "Next" or "Review"
            if not self._click_next():
                break

            time.sleep(2)
        return False, []

    def _fill_current_step(self, job: dict[str, Any]) -> list[str]:
        """Fill the visible modal step; return the questions left for the person."""
        modal = self._driver.find_element(By.CSS_SELECTOR, _SEL["modal"])
        self._upload_resume(modal, job)

        open_questions: list[str] = []
        for field, apply in self._collect_fields(modal):
            decision = decide(field, self.resume_data, self.details, job)
            label = clean_label(field.label) or "Unlabelled field"
            if decision.action == "stop":
                open_questions.append(f"{label} ({decision.reason})")
            elif decision.action == "fill":
                try:
                    apply(decision.value)
                except Exception:
                    open_questions.append(f"{label} (could not fill it in)")
        return open_questions

    def _upload_resume(self, modal, job: dict[str, Any]):
        pdf = self.resume_pdfs.get(job_key(job))
        if not pdf:
            return
        for fi in modal.find_elements(By.CSS_SELECTOR, _SEL["resume_upload"]):
            if fi.is_displayed():
                fi.send_keys(str(Path(pdf).resolve()))
                time.sleep(2)
                break

    def _collect_fields(self, modal):
        """Yield (Field, apply_function) for every control in the modal step."""
        fields = []

        for el in modal.find_elements(By.CSS_SELECTOR, "input, textarea"):
            kind = (el.get_attribute("type") or "text").lower()
            if kind in ("hidden", "file", "radio", "checkbox", "submit", "button"):
                continue
            if not el.is_displayed() or not el.is_enabled():
                continue
            fields.append((Field(
                "textarea" if el.tag_name == "textarea" else "text",
                self._get_label(el), required=self._is_required(el),
                current=el.get_attribute("value") or "",
            ), lambda value, el=el: self._fill_text(el, value)))

        for el in modal.find_elements(By.CSS_SELECTOR, "select"):
            if not el.is_displayed() or not el.is_enabled():
                continue
            select = Select(el)
            chosen = select.all_selected_options
            fields.append((Field(
                "select", self._get_label(el),
                options=[o.text.strip() for o in select.options],
                required=self._is_required(el),
                current=chosen[0].text.strip() if chosen else "",
            ), lambda value, select=select: select.select_by_visible_text(value)))

        for group in modal.find_elements(By.CSS_SELECTOR, "fieldset"):
            radios = group.find_elements(By.CSS_SELECTOR, "input[type='radio']")
            if not radios or not group.is_displayed():
                continue
            labels = [self._option_label(group, r) for r in radios]
            options = [(lab.text.strip() if lab else r.get_attribute("value") or "")
                       for r, lab in zip(radios, labels)]
            question = self._group_question(group, options)
            current = next((o for r, o in zip(radios, options) if r.is_selected()), "")

            def click(value, radios=radios, labels=labels, options=options):
                i = options.index(value)
                (labels[i] or radios[i]).click()

            fields.append((Field(
                "radio", question, options=options, current=current,
                required=any(self._is_required(r) for r in radios),
            ), click))

        for box in modal.find_elements(By.CSS_SELECTOR, "input[type='checkbox']"):
            label = self._get_label(box)
            fields.append((Field(
                "checkbox", label, required=self._is_required(box),
                current="checked" if box.is_selected() else "",
            ), lambda value: None))

        return fields

    def _option_label(self, group, radio):
        rid = radio.get_attribute("id")
        if not rid:
            return None
        try:
            return group.find_element(By.CSS_SELECTOR, f"label[for='{rid}']")
        except NoSuchElementException:
            return None

    def _group_question(self, group, options: list[str]) -> str:
        try:
            return group.find_element(By.CSS_SELECTOR, "legend").text
        except NoSuchElementException:
            return "\n".join(line for line in group.text.splitlines()
                             if line.strip() not in options)

    @staticmethod
    def _is_required(el) -> bool:
        return bool(el.get_attribute("required")) or el.get_attribute("aria-required") == "true"

    def _fill_text(self, el, value: str):
        el.click()
        el.clear()
        el.send_keys(str(value))

    def _click_next(self) -> bool:
        for selector in (
            "button[aria-label='Continue to next step']",
            "button[aria-label='Review your application']",
            "button[aria-label='Next']",
        ):
            try:
                btn = self._driver.find_element(By.CSS_SELECTOR, selector)
                if btn.is_displayed() and btn.is_enabled():
                    btn.click()
                    return True
            except NoSuchElementException:
                pass
        return False

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _get_label(self, el) -> str:
        """Return the associated label text for a form element."""
        try:
            el_id = el.get_attribute("id")
            if el_id:
                label = self._driver.find_element(By.CSS_SELECTOR, f"label[for='{el_id}']")
                return label.text
        except Exception:
            pass
        try:
            return el.find_element(By.XPATH, "./ancestor::div[1]/label").text
        except Exception:
            pass
        return el.get_attribute("placeholder") or el.get_attribute("aria-label") or ""
