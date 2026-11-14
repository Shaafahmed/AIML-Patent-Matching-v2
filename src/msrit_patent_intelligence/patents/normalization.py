"""Normalization helpers for patent search input and fields."""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

_WHITESPACE = re.compile(r"\s+")


def clean_text(value: Any) -> str | None:
    """Return normalized text or None for missing source values."""

    if value is None:
        return None
    text = _WHITESPACE.sub(" ", str(value)).strip()
    if not text or text.lower() in {"none", "null", "n/a", "na", "-"}:
        return None
    return text


def normalize_inventor_query(name: str) -> str:
    """Normalize search whitespace while preserving punctuation and initials."""

    return clean_text(name) or ""


def normalize_identifier(value: Any) -> str | None:
    """Normalize an application, publication, or patent identifier."""

    return clean_text(value)


def people_list(value: Any) -> list[str]:
    """Convert a source people field into a conservative list of names."""

    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        values = value
    else:
        values = re.split(r"\s*;\s*", str(value)) if value is not None else []
    return [item for item in (clean_text(entry) for entry in values) if item]


def stable_patent_id(
    *,
    application_number: str | None,
    publication_number: str | None,
    patent_number: str | None,
    raw: Mapping[str, Any],
) -> str:
    """Build a stable identifier without inventing an official number."""

    identifier = application_number or publication_number or patent_number
    if identifier:
        return identifier
    serialized = json.dumps(dict(raw), sort_keys=True, default=str)
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:20]
    return f"candidate-{digest}"
