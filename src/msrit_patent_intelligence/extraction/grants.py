"""Deterministic grant extraction from the official MSRIT central R&D page."""

import re

from bs4 import BeautifulSoup
from bs4.element import Tag

from ..discovery.normalization import clean_text
from .models import GrantRecord

_GRANT_LABELS = {
    "pi": ("pi", "principal investigator"),
    "co_pi": ("co-pi", "co pi", "co-investigator"),
    "project_title": ("title", "project title"),
    "funding_agency": ("funding agency", "funding agency name"),
    "project_reference_number": (
        "project / order / reference no.",
        "project/order/reference no.",
        "project order reference no.",
        "project / order / reference number",
        "reference no.",
        "order/reference no.",
        "project no.",
    ),
    "date_text": ("date", "month", "date/month"),
    "sanctioned_amount": (
        "sanctioned amount",
        "amount",
        "sanctioned amount rs.",
        "amount sanctioned",
    ),
}


def _normalize_label(value: str | None) -> str:
    return clean_text(value) or ""


def _field_value(row: Tag) -> tuple[str, str] | None:
    label_node = row.find("th")
    value_node = row.find("td")
    if label_node is None or value_node is None:
        return None
    label = _normalize_label(label_node.get_text(" ", strip=True))
    value = clean_text(value_node.get_text(" ", strip=True))
    if not label or not value:
        return None
    return label.lower(), value


def _year_from_date(value: str | None) -> int | None:
    if not value:
        return None
    match = re.search(r"\b(19|20)\d{2}\b", value)
    if not match:
        return None
    return int(match.group(0))


def _grant_data_from_table(table: Tag) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for row in table.select("tr"):
        pair = _field_value(row)
        if pair is None:
            continue
        label, value = pair
        for canonical, alternates in _GRANT_LABELS.items():
            if label in alternates or label == canonical.replace("_", " "):
                mapping[canonical] = value
                break
    return mapping


def _record_from_mapping(
    mapping: dict[str, str],
    *,
    source_url: str,
    raw_source: str | None,
) -> GrantRecord:
    date_value = mapping.get("date_text")
    return GrantRecord(
        pi=mapping.get("pi"),
        co_pi=mapping.get("co_pi"),
        project_title=mapping.get("project_title"),
        funding_agency=mapping.get("funding_agency"),
        project_reference_number=mapping.get("project_reference_number"),
        date_text=date_value,
        year=_year_from_date(date_value),
        sanctioned_amount=mapping.get("sanctioned_amount"),
        source_url=source_url,
        source_type="central_rnd_page",
        source_location="research_and_development_table",
        raw_source=raw_source,
    )


class CentralRndGrantExtractor:
    """Extract deterministic grant rows from the official central R&D page."""

    def extract_from_html(
        self,
        html: str,
        *,
        source_url: str,
    ) -> list[GrantRecord]:
        return extract_grant_rows(html, source_url=source_url)


def extract_grant_rows(html: str, *, source_url: str) -> list[GrantRecord]:
    """Return grant records, preserving raw source text and missing values."""

    soup = BeautifulSoup(html, "html.parser")
    records: list[GrantRecord] = []
    for table in soup.select("table"):
        mapping = _grant_data_from_table(table)
        if not mapping:
            continue
        if any(
            key in mapping
            for key in ("pi", "project_title", "project_reference_number")
        ):
            raw_source = clean_text(table.get_text("\n", strip=True))
            records.append(
                _record_from_mapping(
                    mapping,
                    source_url=source_url,
                    raw_source=raw_source,
                )
            )
    if not records:
        text = clean_text(soup.get_text("\n", strip=True))
        if text:
            records.append(
                GrantRecord(
                    source_url=source_url,
                    source_type="central_rnd_page",
                    source_location="research_and_development_page",
                    raw_source=text,
                )
            )
    return records
