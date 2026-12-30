"""API-key helpers."""
import re

_PLACEHOLDER = re.compile(r"your[_-]|_here$|^<.*>$|^(x+|\.+|changeme|none|null)$|\.\.\.", re.I)


def clean_key(value) -> str:
    """The key, or "" when it is blank or an obvious placeholder."""
    value = (value or "").strip().strip("\"'")
    return "" if not value or _PLACEHOLDER.search(value) else value
