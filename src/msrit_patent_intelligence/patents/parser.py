"""Parsers for public patent search responses."""

from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup

from .models import PatentRecord
from .normalization import (
    clean_text,
    normalize_identifier,
    people_list,
    stable_patent_id,
)


class PatentResultParser:
    """Parse source-specific patent response payloads."""

    @staticmethod
    def inpass_requires_captcha(html: str) -> bool:
        """Detect the official InPASS CAPTCHA gate without attempting to solve it."""

        soup = BeautifulSoup(html, "html.parser")
        return bool(
            soup.select_one("#CaptchaText")
            or soup.select_one('input[name="CaptchaText"]')
        )

    @staticmethod
    def inpass_search_action(html: str) -> str | None:
        """Read the official search form action for diagnostics only."""

        soup = BeautifulSoup(html, "html.parser")
        form = soup.select_one('form[action*="Search"]')
        return clean_text(form.get("action")) if form else None

    def google_patents(self, payload: Mapping[str, Any]) -> list[PatentRecord]:
        """Parse Google Patents public XHR result clusters."""

        results = payload.get("results")
        if not isinstance(results, Mapping):
            return []
        records: list[PatentRecord] = []
        clusters = results.get("cluster", [])
        if not isinstance(clusters, list):
            return records
        for cluster in clusters:
            if not isinstance(cluster, Mapping):
                continue
            entries = cluster.get("result", [])
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, Mapping):
                    continue
                patent = entry.get("patent")
                if not isinstance(patent, Mapping):
                    continue
                records.append(self._google_record(patent))
        return records

    @staticmethod
    def _google_record(patent: Mapping[str, Any]) -> PatentRecord:
        application_number = normalize_identifier(
            patent.get("application_number") or patent.get("applicationNumber")
        )
        publication_number = normalize_identifier(patent.get("publication_number"))
        patent_number = normalize_identifier(patent.get("patent_number"))
        raw = dict(patent)
        identifier = publication_number or application_number or patent_number
        source_url = (
            f"https://patents.google.com/patent/{identifier}/en"
            if identifier
            else "https://patents.google.com/"
        )
        return PatentRecord(
            patent_id=stable_patent_id(
                application_number=application_number,
                publication_number=publication_number,
                patent_number=patent_number,
                raw=raw,
            ),
            application_number=application_number,
            publication_number=publication_number,
            patent_number=patent_number,
            title=clean_text(patent.get("title")),
            filing_date=clean_text(patent.get("filing_date")),
            publication_date=clean_text(patent.get("publication_date")),
            grant_date=clean_text(patent.get("grant_date")),
            status=None,
            inventors=people_list(patent.get("inventor")),
            applicants=people_list(patent.get("assignee")),
            source="google_patents",
            source_url=source_url,
            raw_result=raw,
        )
