"""High-level faculty discovery workflow."""

import logging
from collections.abc import Sequence
from pathlib import Path

import httpx

from .client import (
    FacultyDiscoveryError,
    MSRITFacultyPageClient,
    discover_pages,
)
from .html_parser import FacultyHtmlParser
from .models import FacultyRecord
from .repository import FacultyJsonRepository

logger = logging.getLogger(__name__)


class FacultyDiscoverer:
    """Discover faculty records from official MSRIT public pages."""

    def __init__(
        self,
        *,
        client: MSRITFacultyPageClient,
        page_urls: Sequence[str] | None = None,
        departments: Sequence[str | None] | None = None,
    ) -> None:
        self.client = client
        self.page_urls = list(page_urls) if page_urls is not None else None
        self.departments = list(departments) if departments is not None else None
        self.department_counts: dict[str, int] = {}
        self.duplicate_count = 0

    def discover(self) -> list[FacultyRecord]:
        """Discover, conservatively deduplicate, and return faculty records."""

        source_pages = self._source_pages()
        records: list[FacultyRecord] = []
        self.department_counts = {}
        for department, page_url in source_pages:
            department_records = list(
                discover_pages(
                    self.client,
                    [page_url],
                    departments=[department],
                )
            )
            self.department_counts[department] = len(department_records)
            records.extend(department_records)

        # A department with zero rows means its page failed; an incomplete list must not ship.
        empty = [dept for dept, count in self.department_counts.items() if count == 0]
        if empty:
            raise FacultyDiscoveryError(f"No faculty found for departments: {empty}")

        unique: dict[str, FacultyRecord] = {}
        without_safe_key: list[FacultyRecord] = []
        for record in records:
            key = self._deduplication_key(record)
            if key is None:
                without_safe_key.append(record)
            else:
                unique.setdefault(key, record)
        discovered = list(unique.values()) + without_safe_key
        self.duplicate_count = len(records) - len(discovered)
        return discovered

    def discover_and_save(self, path: Path) -> list[FacultyRecord]:
        """Discover records and save them as JSON under the requested path."""

        records = self.discover()
        FacultyJsonRepository(path).save(records)
        return records

    @staticmethod
    def _deduplication_key(record: FacultyRecord) -> str | None:
        if record.email:
            return f"email:{record.email.lower()}"
        if record.profile_url:
            return f"profile:{record.profile_url.rstrip('/').lower()}"
        return None

    def _source_pages(self) -> list[tuple[str, str]]:
        if self.page_urls is not None:
            departments = [
                department or self._department_from_url(url)
                for department, url in zip(
                    self.departments or [], self.page_urls, strict=False
                )
            ]
            if len(departments) < len(self.page_urls):
                departments.extend(
                    self._department_from_url(url)
                    for url in self.page_urls[len(departments) :]
                )
            return list(zip(departments, self.page_urls, strict=False))

        try:
            files = self.client.discover_department_files(
                parser=FacultyHtmlParser()
            )
        except httpx.HTTPError:
            logger.exception("Unable to discover MSRIT department files")
            return []

        return [
            (
                department_file.removesuffix(".html"),
                f"{self.client.base_url}/department/faculty.html?dept="
                f"{department_file}",
            )
            for department_file in files
        ]

    @staticmethod
    def _department_from_url(url: str) -> str:
        marker = "dept="
        if marker in url:
            return url.split(marker, 1)[1].split("&", 1)[0].removesuffix(
                ".html"
            )
        return "unknown"
