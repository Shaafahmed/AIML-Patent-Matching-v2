"""HTTP access to the public IP India Patent Journal."""

import hashlib
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType
from typing import Self

import httpx

logger = logging.getLogger(__name__)

JOURNAL_PAGE_URL = "https://search.ipindia.gov.in/IPOJournal/Journal/Patent"
VIEW_JOURNAL_URL = "https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal"


@dataclass(frozen=True)
class JournalIssuePart:
    """Public metadata needed to retrieve one journal part."""

    journal_number: str
    publication_date: str
    part_number: str
    original_filename: str

    @property
    def source_url(self) -> str:
        return VIEW_JOURNAL_URL


@dataclass(frozen=True)
class DownloadedJournalPart:
    """Downloaded PDF and its preserved provenance."""

    issue: JournalIssuePart
    path: Path
    source_url: str
    retrieved_at: datetime
    file_hash: str
    http_status: int
    content_type: str | None
    size_bytes: int


class JournalHttpClient:
    """Rate-limited, cached HTTP client for public journal resources."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 120.0,
        crawl_delay_seconds: float = 2.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.crawl_delay_seconds = crawl_delay_seconds
        self.max_retries = max_retries
        self._last_request_at: float | None = None
        self._page_cache: str | None = None
        self._pdf_cache: dict[str, bytes] = {}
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
        self._client.close()

    def get_journal_page(self) -> tuple[str, int]:
        if self._page_cache is not None:
            return self._page_cache, 200
        response = self._request("GET", JOURNAL_PAGE_URL)
        self._page_cache = response.text
        return self._page_cache, response.status_code

    def post_journal_part(
        self,
        issue: JournalIssuePart,
    ) -> tuple[bytes, int, str | None]:
        if issue.original_filename in self._pdf_cache:
            return self._pdf_cache[issue.original_filename], 200, "application/pdf"
        response = self._request(
            "POST",
            VIEW_JOURNAL_URL,
            data={"FileName": issue.original_filename},
        )
        content = response.content
        self._pdf_cache[issue.original_filename] = content
        return content, response.status_code, response.headers.get("content-type")

    def _request(
        self,
        method: str,
        url: str,
        *,
        data: dict[str, str] | None = None,
    ) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            self._wait_for_delay()
            try:
                response = self._client.request(method, url, data=data)
                if response.status_code >= 500 and attempt < self.max_retries:
                    time.sleep(min(2.0**attempt, 8.0))
                    continue
                response.raise_for_status()
                self._last_request_at = time.monotonic()
                return response
            except (httpx.TimeoutException, httpx.NetworkError):
                if attempt >= self.max_retries:
                    raise
                time.sleep(min(2.0**attempt, 8.0))
        raise RuntimeError("unreachable")

    def _wait_for_delay(self) -> None:
        if self._last_request_at is None:
            return
        remaining = self.crawl_delay_seconds - (
            time.monotonic() - self._last_request_at
        )
        if remaining > 0:
            time.sleep(remaining)


class JournalPdfDownloader:
    """Save an official journal part without changing its bytes."""

    def __init__(self, client: JournalHttpClient) -> None:
        self.client = client

    def download_part(
        self,
        issue: JournalIssuePart,
        output_dir: Path = Path("data/raw"),
    ) -> DownloadedJournalPart:
        content, status, content_type = self.client.post_journal_part(issue)
        output_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(issue.original_filename.replace("\\", "/")).name
        path = output_dir / safe_name
        path.write_bytes(content)
        return DownloadedJournalPart(
            issue=issue,
            path=path,
            source_url=issue.source_url,
            retrieved_at=datetime.now(timezone.utc),
            file_hash=hashlib.sha256(content).hexdigest(),
            http_status=status,
            content_type=content_type,
            size_bytes=len(content),
        )
