"""Details the person types into the UI.

They live in memory only (st.session_state). Nothing here is written to disk
or logged, and nothing is pre-filled from the repository or the environment.
"""
from __future__ import annotations

from dataclasses import dataclass

NOT_SET = "not set"
PREFER_NOT = "prefer not to say"

COUNTRIES = [
    "United States", "India", "Canada", "United Kingdom", "Germany", "Ireland",
    "Netherlands", "France", "Spain", "Italy", "Poland", "Sweden", "Switzerland",
    "Australia", "New Zealand", "Singapore", "Japan", "United Arab Emirates",
    "Brazil", "Mexico",
]
YES_NO = [NOT_SET, "yes", "no"]
YES_NO_DECLINE = [NOT_SET, "yes", "no", PREFER_NOT]
CLEARANCE_LEVELS = [NOT_SET, "none", "Public Trust", "Confidential", "Secret",
                    "Top Secret", "TS/SCI"]
GENDERS = [NOT_SET, "Female", "Male", "Non-binary", PREFER_NOT]
ETHNICITIES = [NOT_SET, "American Indian or Alaska Native", "Asian",
               "Black or African American", "Hispanic or Latino",
               "Native Hawaiian or Other Pacific Islander", "White",
               "Two or More Races", PREFER_NOT]


@dataclass(frozen=True, repr=False)
class UserDetails:
    name: str = ""
    email: str = ""
    phone: str = ""
    city: str = ""
    country: str = ""
    linkedin_url: str = ""
    authorized_countries: tuple[str, ...] = ()
    citizenships: tuple[str, ...] = ()
    needs_sponsorship: str = NOT_SET
    clearance: str = NOT_SET
    disability: str = NOT_SET
    veteran: str = NOT_SET
    gender: str = NOT_SET
    ethnicity: str = NOT_SET

    def __repr__(self) -> str:  # never let personal data reach a log line
        return "UserDetails(<hidden>)"

    @property
    def location(self) -> str:
        return ", ".join(p for p in (self.city.strip(), self.country.strip()) if p)

    def apply_to(self, resume_data: dict | None) -> dict:
        """Copy of resume_data with anything typed in the UI taking priority."""
        merged = dict(resume_data or {})
        overrides = {
            "name": self.name, "email": self.email, "phone": self.phone,
            "location": self.location, "linkedin": self.linkedin_url,
            "linkedin_url": self.linkedin_url,
        }
        for key, value in overrides.items():
            if value.strip():
                merged[key] = value.strip()
        if not merged.get("linkedin_url") and merged.get("linkedin"):
            merged["linkedin_url"] = merged["linkedin"]
        return merged
