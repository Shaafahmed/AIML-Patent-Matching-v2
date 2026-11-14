"""HTTP client for public MSRIT faculty pages and feeds."""

import logging
import time
from collections.abc import Iterator, Sequence
from types import TracebackType
from typing import Self

import httpx

from .html_parser import FacultyHtmlParser
from .models import FacultyRecord

logger = logging.getLogger(__name__)

class MSRITFacultyPageClient:
    """Fetch public MSRIT pages with a polite request interval."""

    def __init__(
        self,
        *,
        base_url: str = "https://www.msrit.edu",
        timeout_seconds: float = 30.0,
        crawl_delay_seconds: float = 2.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.crawl_delay_seconds = crawl_delay_seconds
        self._last_request_at: float | None = None
        self._text_cache: dict[str, str] = {}
        self._client = httpx.Client(
            follow_redirects=True,
            timeout=timeout_seconds,
            headers={"User-Agent": "MSRIT-Faculty-Intelligence/0.1"},
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP client."""

        self._client.close()

    def get_text(self, url: str) -> str:
        """Fetch a public text response or raise an HTTP error."""

        if url in self._text_cache:
            return self._text_cache[url]
        self._wait_for_delay()
        response = self._client.get(url)
        response.raise_for_status()
        self._last_request_at = time.monotonic()
        self._text_cache[url] = response.text
        return self._text_cache[url]

    def _wait_for_delay(self) -> None:
        if self._last_request_at is None:
            return
        elapsed = time.monotonic() - self._last_request_at
        remaining = self.crawl_delay_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def discover_department_files(
        self,
        *,
        parser: FacultyHtmlParser | None = None,
    ) -> list[str]:
        """Discover department filenames from MSRIT's official faculty script."""

        page_parser = parser or FacultyHtmlParser()
        script = self.get_text(f"{self.base_url}/js/faculty.js")
        return page_parser.department_files_from_script(script)

    def discover_page(
        self,
        page_url: str,
        *,
        department: str | None = None,
        parser: FacultyHtmlParser | None = None,
    ) -> list[FacultyRecord]:
        """Fetch and parse one MSRIT department faculty page."""

        page_parser = parser or FacultyHtmlParser()
        html = self.get_text(page_url)
        records = page_parser.parse_cards(
            html,
            source_url=page_url,
            department=department,
        )
        if records:
            return records

        department_file = page_parser.department_file_from_url(page_url)
        script_url = page_parser.faculty_script_url(html, source_url=page_url)
        if not department_file or not script_url:
            return []

        script = self.get_text(script_url)
        spreadsheet_url = page_parser.spreadsheet_url(
            script,
            department_file=department_file,
        )
        if not spreadsheet_url:
            return []

        spreadsheet_id = spreadsheet_url.rstrip("/").split("/d/")[-1].split("/")[0]
        csv_url = (
            f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/"
            "gviz/tq?tqx=out:csv"
        )
        csv_text = self.get_text(csv_url)
        return page_parser.parse_public_csv(
            csv_text,
            source_url=page_url,
            department=department or department_file.removesuffix(".html"),
        )


class FacultyDiscoveryError(RuntimeError):
    """Raised for an individual faculty source failure."""


def discover_pages(
    client: MSRITFacultyPageClient,
    page_urls: Sequence[str],
    *,
    departments: Sequence[str | None] | None = None,
) -> Iterator[FacultyRecord]:
    """Yield records while logging and skipping failed public pages."""

    parser = FacultyHtmlParser()
    department_values = list(departments or [None] * len(page_urls))
    for index, page_url in enumerate(page_urls):
        department = (
            department_values[index] if index < len(department_values) else None
        )
        try:
            yield from client.discover_page(
                page_url,
                department=department,
                parser=parser,
            )
        except httpx.HTTPError:
            logger.exception("Faculty discovery request failed: %s", page_url)
        except (ValueError, UnicodeError):
            logger.exception("Faculty discovery parsing failed: %s", page_url)


