"""Decide what (if anything) to put in one application-form field.

Policy:
  * Legal or sensitive questions (work authorisation, sponsorship, citizenship,
    clearance, disability, veteran status, gender, race/ethnicity, ...) are
    answered only from settings the person entered in the UI.
  * Anything not covered by a setting or by the resume is left blank, and the
    application is handed back to the person ("stop").

This module is pure (no browser, no network) so every rule is testable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .fallback_extractor import _calc_years_experience
from .user_details import NOT_SET, PREFER_NOT, UserDetails


@dataclass
class Field:
    kind: str                      # text | textarea | select | radio | checkbox
    label: str
    options: list[str] = field(default_factory=list)
    required: bool = False
    current: str = ""              # value already in the form


@dataclass
class Decision:
    action: str                    # fill | keep | skip | stop
    value: str = ""
    reason: str = ""


def _fill(value: str) -> Decision:
    return Decision("fill", value)


def _stop(reason: str) -> Decision:
    return Decision("stop", reason=reason)


# ── Text helpers ─────────────────────────────────────────────────────────────
def clean_label(label: str) -> str:
    """Single line, no duplicates, no "Required" markers. Keeps the casing."""
    lines: list[str] = []
    for line in (label or "").splitlines():
        line = line.strip()
        if line and line.lower() != "required" and line not in lines:
            lines.append(line)
    text = " ".join(lines).replace("*", " ")
    return re.sub(r"\s+", " ", text).strip(" :")


def _is_placeholder(value: str) -> bool:
    v = (value or "").strip().lower()
    return not v or v.startswith(("select", "choose", "please select", "--"))


_DECLINE_RE = re.compile(
    r"prefer not|do(?: not|n't) (?:wish|want) to|decline|not to (?:answer|disclose|say|self)", re.I)


def _pick(options: list[str], predicate) -> str | None:
    hits = [o for o in options if not _is_placeholder(o) and predicate(o.strip().lower())]
    return hits[0] if len(hits) == 1 else None


def _decline_option(f: Field) -> Decision:
    hit = _pick(f.options, lambda o: bool(_DECLINE_RE.search(o)))
    return _fill(hit) if hit else _stop("no 'prefer not to say' option")


def _yes_no(f: Field, answer: str) -> Decision:
    """answer is 'yes' or 'no'; pick the single matching option."""
    if not f.options:
        if re.match(r"(are|do|does|will|would|have|has|can|is)\b", clean_label(f.label), re.I):
            return _fill(answer.title())
        return _stop("not a yes/no question")

    def matches(option: str) -> bool:
        if _DECLINE_RE.search(option):
            return False
        if answer == "yes":
            return bool(re.match(r"yes\b", option))
        return bool(re.match(r"(no\b|i am not\b|i do not have\b|i don't have\b)", option))

    hit = _pick(f.options, matches)
    return _fill(hit) if hit else _stop("no clear yes/no option")


# ── Countries ────────────────────────────────────────────────────────────────
_COUNTRY_PATTERNS = {
    "United States": r"united states|u\.s\.a?\.?|\busa\b|(?-i:\bUS\b)|\bthe us\b|\bamerica\b",
    "India": r"\bindia\b",
    "Canada": r"\bcanada\b",
    "United Kingdom": r"united kingdom|(?-i:\bUK\b)|\bbritain\b|\bengland\b",
    "Germany": r"\bgermany\b",
    "Ireland": r"\bireland\b",
    "Netherlands": r"\bnetherlands\b",
    "France": r"\bfrance\b",
    "Spain": r"\bspain\b",
    "Italy": r"\bitaly\b",
    "Poland": r"\bpoland\b",
    "Sweden": r"\bsweden\b",
    "Switzerland": r"\bswitzerland\b",
    "Australia": r"\baustralia\b",
    "New Zealand": r"new zealand",
    "Singapore": r"\bsingapore\b",
    "Japan": r"\bjapan\b",
    "United Arab Emirates": r"united arab emirates|(?-i:\bUAE\b)",
    "Brazil": r"\bbrazil\b",
    "Mexico": r"(?<!new )\bmexico\b",
}
# "City, XX" job locations. IN and DE are left out: they also mean India/Germany.
_US_STATES = (
    "AL AK AZ AR CA CO CT FL GA HI ID IL IA KS KY LA ME MD MA MI MN MS MO MT NE NV "
    "NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()


def countries_in(text: str) -> list[str]:
    return [c for c, pat in _COUNTRY_PATTERNS.items() if re.search(pat, text or "", re.I)]


def job_country(location: str) -> str:
    found = countries_in(location)
    if len(found) == 1:
        return found[0]
    m = re.search(r",\s*([A-Z]{2})\b", location or "")
    if not found and m and m.group(1) in _US_STATES:
        return "United States"
    return ""


def _question_country(label: str, job: dict) -> str:
    """The one country a question is about, or '' when that isn't certain."""
    named = countries_in(label)
    if named:
        return named[0] if len(named) == 1 else ""
    # "work in <somewhere we don't recognise>" must not fall back to the job.
    place = re.search(r"\b(?:work|employed) in (?:the )?([\w .'-]+)", label, re.I)
    if place and not re.match(
            r"(this|that|our|a)\b|(country|location|region)\b", place.group(1), re.I):
        return ""
    return job_country(job.get("location", ""))


# ── Sensitive questions ──────────────────────────────────────────────────────
_SENSITIVE = {
    "sponsorship": r"sponsor|\bvisa\b|h-?1b|immigration",
    "citizenship": r"citizen|nationality|permanent residen|green card|export control|\bu\.?s\.? person",
    "authorization": (r"authori[sz]|legally|lawfully|right to work|work permit|permit to work|"
                      r"eligib\w* to (?:work|be employed)|employment eligibility"),
    "clearance": r"clearance",
    "disability": r"disabilit|\bdisabled\b|accommodation",
    "veteran": r"veteran|\bmilitary\b|armed forces",
    "gender": r"\bgender\b|\bsex\b|transgender|pronoun|sexual orientation|lgbt",
    "ethnicity": r"\brace\b|ethnic|hispanic|latin[oax]\b",
    "other": (r"\bage\b|how old|\b18 years|over 18|date of birth|criminal|felony|convict|drug (?:test|screen)|"
              r"background check|salary|compensation|\bctc\b|expected pay|marital|religio|\bhealth\b|"
              r"pregnan|non-?compete|previously (?:been )?employed|relative"),
}


def sensitive_category(f: Field) -> str:
    """Which sensitive topic the question (or its options) touches, or ''."""
    for text in (clean_label(f.label), " ".join(f.options)):
        for name, pattern in _SENSITIVE.items():
            if re.search(pattern, text, re.I):
                return name
    return ""


_NEGATION_RE = re.compile(r"\bnot\b|n't\b|\bunable\b|\bwithout\b", re.I)


def _work_rights(f: Field, label: str, job: dict, d: UserDetails) -> Decision:
    low = label.lower()
    asks_auth = bool(re.search(_SENSITIVE["authorization"], low))
    need = d.needs_sponsorship

    if "sponsor" in low:
        if re.search(r"\bwithout\b[^?]*sponsor", low):
            if need == "yes":
                return _yes_no(f, "no")
            if need == "no" and (not asks_auth
                                 or _question_country(label, job) in d.authorized_countries):
                return _yes_no(f, "yes")
            return _stop("needs your sponsorship and work-authorisation settings")
        requires = re.search(r"(requir|need)\w*\b[^?]{0,80}sponsor|sponsor\w*\b[^?]{0,40}(requir|need)", low)
        compound = re.search(r"(are you|do you have)\b[^?]{0,50}(authori[sz]|right to work|eligib)", low)
        if requires and not compound and not _NEGATION_RE.search(low):
            if need == NOT_SET:
                return _stop("set 'Needs visa sponsorship'")
            return _yes_no(f, need)
        return _stop("sponsorship question worded in a way settings don't cover")

    if not asks_auth:
        return _stop("visa / immigration question")
    if _NEGATION_RE.search(low):
        return _stop("negatively worded work-authorisation question")
    country = _question_country(label, job)
    if country and country in d.authorized_countries:
        return _yes_no(f, "yes")
    return _stop("work authorisation for this country isn't in your settings")


def _citizenship(f: Field, label: str, d: UserDetails) -> Decision:
    low = label.lower()
    if not d.citizenships or _NEGATION_RE.search(low):
        return _stop("citizenship question")
    named = countries_in(label)
    if re.search(r"permanent residen|green card|export control|person\b", low):
        if "United States" in d.citizenships and named in ([], ["United States"]):
            return _yes_no(f, "yes")
        return _stop("residency status isn't in your settings")
    if len(named) != 1 or not re.search(r"citizen", low):
        return _stop("citizenship question")
    return _yes_no(f, "yes" if named[0] in d.citizenships else "no")


def _clearance_level(text: str) -> str:
    for level, pat in (("TS/SCI", r"ts\s*/\s*sci"), ("Top Secret", r"top[ -]secret"),
                       ("Secret", r"\bsecret\b"), ("Confidential", r"confidential\b"),
                       ("Public Trust", r"public trust")):
        if re.search(pat, text, re.I):
            return level
    return ""


def _clearance(f: Field, label: str, d: UserDetails) -> Decision:
    low = label.lower()
    if (d.clearance == NOT_SET or _NEGATION_RE.search(low)
            or re.search(r"eligib|obtain|willing|able to", low)
            or not re.search(r"\b(have|hold|possess|current|active)\b", low)):
        return _stop("security clearance question")
    if d.clearance == "none":
        return _yes_no(f, "no")
    asked = _clearance_level(label)
    if asked and asked != d.clearance:
        return _stop("asks about a different clearance level")
    return _yes_no(f, "yes")


def _self_id(f: Field, label: str, category: str, d: UserDetails) -> Decision:
    """Disability, veteran, gender and race/ethnicity."""
    low = label.lower().rstrip("?")
    value = getattr(d, category)
    if value == NOT_SET:
        return _stop(f"{category} question and no setting chosen")

    direct = {
        "disability": r"do you have .*disabilit|disability status|are you .*(with a disability|disabled)|"
                      r"^disability$|check one of the boxes",
        "veteran": r"veteran status|are you .*veteran|protected veteran|military service|"
                   r"served in the (military|armed)|check one of the boxes",
        "gender": r"^(what is your |please select your )?(gender( identity)?|sex)$",
        "ethnicity": r"\brace\b|ethnic|hispanic|latin",
    }[category]
    if not re.search(direct, low) or re.search(
            r"affect|accommodat|limit|transgender|orientation|pronoun|spouse", low):
        return _stop(f"{category} question the setting doesn't cover")

    if value == PREFER_NOT:
        return _decline_option(f)
    if category in ("disability", "veteran"):
        return _yes_no(f, value)
    if category == "ethnicity" and re.search(r"(are you|do you).*(hispanic|latin)", low):
        return _stop("yes/no ethnicity question")
    wanted = value.lower()
    if not f.options:
        return _fill(value)
    hit = _pick(f.options, lambda o: o == wanted or o.startswith(wanted + " ("))
    return _fill(hit) if hit else _stop(f"your {category} setting isn't one of the options")


def _sensitive(f: Field, label: str, category: str, job: dict, d: UserDetails) -> Decision:
    if category in ("sponsorship", "authorization"):
        return _work_rights(f, label, job, d)
    if category == "citizenship":
        # "authorised to work ... as a citizen or ..." is still about work rights.
        if re.search(_SENSITIVE["authorization"], label, re.I) or "sponsor" in label.lower():
            return _stop("combined citizenship and work-authorisation question")
        return _citizenship(f, label, d)
    if category == "clearance":
        return _clearance(f, label, d)
    if category in ("disability", "veteran", "gender", "ethnicity"):
        return _self_id(f, label, category, d)
    return _stop("personal or legal question only you can answer")


# ── Years of experience ──────────────────────────────────────────────────────
_ALIASES = {"k8s": "kubernetes", "golang": "go", "js": "javascript", "postgres": "postgresql"}
_FILLER = (r"how many|number of|total|overall|years?|yrs?|of|work(ing)?|professional|full[- ]time|"
           r"experience|do you (currently )?have|have you (had|got|been)|currently|used|using|"
           r"with|in|the|a|an")


def _resume_skills(resume: dict) -> set[str]:
    skills: set[str] = set()
    for key in ("technical_skills", "tools", "frameworks", "languages", "all_keywords"):
        skills.update(str(s).strip().lower() for s in resume.get(key, []) or [])
    return {_ALIASES.get(s, s) for s in skills if s}


def _years_for(label: str, resume: dict) -> int:
    """Whole years the resume supports for this question; 0 means don't answer."""
    rest = re.sub(rf"(?<![\w+#.])({_FILLER})(?![\w+#])", " ", label.lower())
    rest = re.sub(r"[?:()]|\.(?=\s|$)", " ", rest)
    skill = " ".join(rest.split())
    if not skill:
        return int(resume.get("experience_years") or 0)
    skill = _ALIASES.get(skill, skill)
    if skill not in _resume_skills(resume):
        return 0
    names = {skill} | {alias for alias, full in _ALIASES.items() if full == skill}
    pattern = "|".join(re.escape(n) for n in names)
    durations = []
    for role in resume.get("experience", []) or []:
        text = " ".join([role.get("title", "")] + list(role.get("achievements", []) or []))
        if re.search(rf"(?<![\w+#])({pattern})(?![\w+#])", text, re.I):
            durations.append(role.get("duration", ""))
    return _calc_years_experience("\n".join(durations))


def _range_option(options: list[str], years: int) -> str | None:
    def contains(option: str) -> bool:
        nums = [int(n) for n in re.findall(r"\d+", option)]
        if len(nums) == 2:
            return nums[0] <= years <= nums[1]
        if len(nums) != 1:
            return False
        n = nums[0]
        if re.search(r"\+|or more", option):
            return years >= n
        if re.search(r"more than|over", option):
            return years > n
        if re.search(r"less than|under", option):
            return years < n
        return years == n

    return _pick(options, contains)


# ── Main entry ───────────────────────────────────────────────────────────────
_OPTIONAL_OK = (r"website|portfolio|cover letter|additional information|middle name|"
                r"address line 2|linkedin|github|twitter|message to|follow ")


def _identity_value(label: str, resume: dict) -> str | None:
    """Value for a plain identity field, or None if the label isn't one."""
    name = (resume.get("name") or "").strip()
    parts = name.split()
    location = (resume.get("location") or "").strip()
    experience = resume.get("experience") or [{}]
    table = [
        (r"(legal )?(first|given) name", parts[0] if parts else ""),
        (r"(legal )?(last|family) name|surname", " ".join(parts[1:])),
        (r"(full |legal |full legal )?name", name),
        (r"e-?mail( address)?", resume.get("email", "")),
        (r"(mobile |cell )?(phone|mobile|cell)( phone)?( number)?", resume.get("phone", "")),
        (r"(current )?city|city of residence|location \(city\)", location.split(",")[0].strip()),
        (r"(current )?location", location),
        (r"linkedin( profile)?( url)?( link)?",
         resume.get("linkedin_url", "") or resume.get("linkedin", "")),
        (r"(current|present|most recent|latest) (company|employer)( name)?",
         experience[0].get("company", "")),
        (r"(current|most recent) (job )?title",
         resume.get("current_title", "") or experience[0].get("title", "")),
        (r"(professional )?summary|about (you|yourself)", resume.get("summary", "")),
    ]
    low = re.sub(r"^(your|what is your|please enter your) ", "", label.lower().rstrip("?. "))
    for pattern, value in table:
        if re.fullmatch(pattern, low):
            return str(value or "").strip()
    return None


def decide(f: Field, resume: dict, details: UserDetails, job: dict) -> Decision:
    label = clean_label(f.label)
    current = "" if _is_placeholder(f.current) else f.current.strip()
    category = sensitive_category(f)

    if f.kind == "checkbox":
        if current:
            return Decision("keep")
        if f.required or category:
            return _stop("a box only you should tick")
        return Decision("skip")

    if category:
        decision = _sensitive(f, label, category, job, details)
        if decision.action == "fill" and decision.value.strip().lower() == current.lower():
            return Decision("keep")
        return decision

    if current:
        return Decision("keep")
    if not label:
        return _stop("field without a readable label")

    value = _identity_value(label, details.apply_to(resume))
    if value:
        if not f.options:
            return _fill(value)
        hit = _pick(f.options, lambda o: o == value.lower())
        return _fill(hit) if hit else _stop("your value isn't one of the options")

    if re.search(r"\byears?\b|\byrs\b", label, re.I) and re.search(
            r"experience|how many years", label, re.I):
        years = _years_for(label, resume)
        if years <= 0:
            return _stop("the resume doesn't show how many years")
        if not f.options:
            return _fill(str(years))
        hit = _range_option(f.options, years)
        return _fill(hit) if hit else _stop("no option matches your experience")

    if not f.required and re.search(_OPTIONAL_OK, label, re.I):
        return Decision("skip")
    return _stop("no setting or resume detail answers this")
