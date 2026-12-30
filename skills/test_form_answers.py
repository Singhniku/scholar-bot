"""Form-answer policy: settings or resume only, otherwise stop."""
import pytest

from src.form_answers import Field, decide, job_country
from src.user_details import UserDetails

YN = ["Select an option", "Yes", "No"]
JOB = {"job_id": "1", "location": "Austin, TX"}
RESUME = {
    "name": "Asha Verma", "email": "asha.verma@example.com", "phone": "+1 512 555 0100",
    "location": "Austin, Texas", "experience_years": 5,
    "current_title": "Software Engineer", "summary": "Backend engineer.",
    "technical_skills": ["python", "java", "cobol-free"], "tools": ["kafka", "kubernetes"],
    "experience": [
        {"company": "Contoso", "title": "Software Engineer",
         "duration": "January 2024 - January 2026", "achievements": ["Built Python services"]},
        {"company": "Fabrikam", "title": "Developer",
         "duration": "January 2021 - January 2024", "achievements": ["Java APIs on Kafka"]},
    ],
}
NOTHING = UserDetails()
CITIZEN_OF_INDIA = UserDetails(
    authorized_countries=("India",), citizenships=("India",), needs_sponsorship="yes",
    clearance="none", disability="no",
)


def ask(label, details=NOTHING, kind="radio", options=None, **extra):
    if options is None:
        options = [] if kind in ("text", "textarea", "checkbox") else YN
    return decide(Field(kind, label, options=options, **extra), RESUME, details, JOB)


# ── The cases that used to be answered wrongly ──────────────────────────────
@pytest.mark.parametrize("label", [
    "Are you a U.S. citizen?",
    "Eligible for a security clearance?",
    "Do you require sponsorship to be legally employed?",
    "Require sponsorship?",
    "Will you require visa sponsorship to work in the US?",
    "Does a disability affect your work?",
    "Are you willing to work weekends?",
])
def test_nothing_is_guessed_without_settings(label):
    for kind in ("radio", "select"):
        assert ask(label, kind=kind).action == "stop"


@pytest.mark.parametrize("label,expected", [
    ("Are you a U.S. citizen?", "No"),
    ("Do you require sponsorship to be legally employed?", "Yes"),
    ("Require sponsorship?", "Yes"),
    ("Will you require visa sponsorship to work in the US?", "Yes"),
    ("Do you have a disability?", "No"),
])
def test_settings_drive_the_answer(label, expected):
    d = ask(label, CITIZEN_OF_INDIA, kind="select")
    assert (d.action, d.value) == ("fill", expected)


@pytest.mark.parametrize("label", [
    "Eligible for a security clearance?",
    "Does a disability affect your work?",
    "Are you willing to work weekends?",
])
def test_questions_no_setting_covers_stop_even_with_settings(label):
    assert ask(label, CITIZEN_OF_INDIA).action == "stop"


def test_current_company_is_the_employer_not_the_person():
    d = ask("Current company name", kind="text")
    assert (d.action, d.value) == ("fill", "Contoso")
    no_history = decide(Field("text", "Current company name"), {"name": "Asha Verma"}, NOTHING, JOB)
    assert no_history.action == "stop"


@pytest.mark.parametrize("label", [
    "School name", "Referrer's name", "Company name", "Name of your manager",
])
def test_other_name_fields_do_not_get_the_persons_name(label):
    assert ask(label, kind="text").action == "stop"


def test_years_only_for_skills_in_the_resume():
    assert ask("How many years of experience do you have with COBOL?", kind="text").action == "stop"
    assert ask("Years of experience with Python", kind="text").value == "2"
    assert ask("How many years of work experience do you have with Java?", kind="text").value == "3"
    assert ask("Years of Kafka experience", kind="text").value == "3"
    assert ask("How many years of experience do you have?", kind="text").value == "5"
    # listed in the resume but no role shows when it was used
    assert ask("Years of experience with Kubernetes", kind="text").action == "stop"
    assert ask("Years of software development experience", kind="text").action == "stop"


def test_years_dropdown_picks_the_matching_range():
    options = ["Select an option", "0-2", "3-5", "6+"]
    assert ask("Years of experience", kind="select", options=options).value == "3-5"


@pytest.mark.parametrize("label", [
    "Why do you want this job? Describe your experience",
    "Describe a challenge you solved",
])
def test_open_ended_questions_stop(label):
    assert ask(label, CITIZEN_OF_INDIA, kind="textarea").action == "stop"


# ── Work rights ─────────────────────────────────────────────────────────────
def test_authorisation_only_for_listed_countries():
    d = UserDetails(authorized_countries=("India",))
    assert ask("Are you legally authorized to work in India?", d).value == "Yes"
    assert ask("Are you legally authorized to work in the United States?", d).action == "stop"
    assert ask("Are you authorized to work in Atlantis?", d).action == "stop"
    # no country named: use the job's location (Austin, TX)
    us = UserDetails(authorized_countries=("United States",))
    assert ask("Are you legally authorized to work in this country?", us).value == "Yes"
    assert ask("Are you legally authorized to work in this country?", d).action == "stop"


def test_without_sponsorship_needs_both_settings():
    label = "Are you authorized to work in the US without sponsorship?"
    assert ask(label, UserDetails(needs_sponsorship="yes")).value == "No"
    assert ask(label, UserDetails(needs_sponsorship="no")).action == "stop"
    both = UserDetails(needs_sponsorship="no", authorized_countries=("United States",))
    assert ask(label, both).value == "Yes"
    assert ask("Are you authorized to work in the US and will you require sponsorship?",
               both).action == "stop"


@pytest.mark.parametrize("label", [
    "We cannot offer visas. You do not require sponsorship, correct?",
    "What is your current visa status?",
    "Are you a U.S. citizen or permanent resident?",
    "Expected salary",
    "Have you ever been convicted of a felony?",
])
def test_uncovered_sensitive_questions_stop(label):
    assert ask(label, CITIZEN_OF_INDIA).action == "stop"


def test_job_country():
    assert job_country("Austin, TX") == "United States"
    assert job_country("Toronto, Ontario, Canada") == "Canada"
    assert job_country("Pune, IN") == ""
    assert job_country("Remote") == ""


# ── Self-identification ─────────────────────────────────────────────────────
def test_clearance_level_must_match():
    secret = UserDetails(clearance="Secret")
    assert ask("Do you hold an active security clearance?", secret).value == "Yes"
    assert ask("Do you hold an active Top Secret clearance?", secret).action == "stop"


def test_prefer_not_to_say_and_option_only_questions():
    options = ["Yes, I have a disability", "No, I do not have a disability",
               "I do not want to answer"]
    d = UserDetails(disability="prefer not to say")
    got = ask("Please check one of the boxes below", d, options=options)
    assert got.value == "I do not want to answer"
    assert ask("Please check one of the boxes below", NOTHING, options=options).action == "stop"
    gender = ["Select an option", "Male", "Female", "Decline To Self Identify"]
    assert ask("Gender", UserDetails(gender="Female"), "select", gender).value == "Female"
    assert ask("Gender", NOTHING, "select", gender).action == "stop"


def test_prefilled_sensitive_answer_is_checked_against_settings():
    assert ask("Require sponsorship?", NOTHING, current="No").action == "stop"
    d = ask("Require sponsorship?", CITIZEN_OF_INDIA, current="No")
    assert (d.action, d.value) == ("fill", "Yes")


# ── Plain fields ────────────────────────────────────────────────────────────
def test_typed_details_win_over_the_resume():
    typed = UserDetails(name="Ravi Rao", phone="+1 512 555 0142", city="Denver")
    assert ask("First name", typed, kind="text").value == "Ravi"
    assert ask("Mobile phone number", typed, kind="text").value == "+1 512 555 0142"
    assert ask("City", typed, kind="text").value == "Denver"


def test_optional_extras_are_skipped_required_ones_stop():
    assert ask("Website", kind="text").action == "skip"
    assert ask("Website", kind="text", required=True).action == "stop"
    assert ask("Cover letter", kind="textarea").action == "skip"
    assert ask("I agree to the terms", kind="checkbox", required=True).action == "stop"
    assert ask("Follow Contoso", kind="checkbox", current="checked").action == "keep"


def test_details_repr_hides_personal_data():
    assert "555" not in repr(UserDetails(phone="+1 512 555 0100"))
