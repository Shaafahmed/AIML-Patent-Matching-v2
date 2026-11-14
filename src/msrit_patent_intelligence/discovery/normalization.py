"""Name and URL normalization helpers for faculty records."""

import hashlib
import re
from urllib.parse import urljoin, urlsplit, urlunsplit

_TITLE_PREFIXES = re.compile(
    r"^(?:dr|prof|professor|assistant professor|associate professor|mr|mrs|ms)\.?\s+",
    re.IGNORECASE,
)
_WHITESPACE = re.compile(r"\s+")
_NON_ALPHANUMERIC = re.compile(r"[^a-z0-9]+")


def clean_text(value: str | None) -> str | None:
    """Collapse whitespace and return None for an empty value."""

    if value is None:
        return None
    cleaned = _WHITESPACE.sub(" ", value).strip()
    if cleaned.lower() in {"none", "n/a", "na", "null", "-"}:
        return None
    return cleaned or None


def normalize_name(name: str) -> str:
    """Normalize a name without changing the original stored value."""

    cleaned = clean_text(name) or ""
    without_title = _TITLE_PREFIXES.sub("", cleaned)
    normalized = _NON_ALPHANUMERIC.sub(" ", without_title.lower())
    return _WHITESPACE.sub(" ", normalized).strip()


def absolute_url(url: str | None, source_url: str) -> str | None:
    """Resolve a public relative URL against its source page."""

    cleaned = clean_text(url)
    if not cleaned:
        return None
    return urlunsplit(urlsplit(urljoin(source_url, cleaned)))


def faculty_id(
    *,
    name: str,
    department: str | None,
    profile_url: str | None,
    email: str | None,
) -> str:
    """Create a stable ID from available identifying evidence."""

    identity = "|".join(
        (
            profile_url or "",
            email.lower() if email else "",
            normalize_name(name),
            clean_text(department) or "",
        )
    )
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return f"faculty-{digest}"
