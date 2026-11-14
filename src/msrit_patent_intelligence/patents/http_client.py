"""Cached, rate-limited HTTP transport with bounded retries."""

import time
from types import TracebackType
from typing import Any, Self

import httpx


class PatentHttpClient:
    """Fetch public patent responses without credentials or bypasses."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 30.0,
        crawl_delay_seconds: float = 2.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.crawl_delay_seconds = crawl_delay_seconds
        self.max_retries = max_retries
        self._last_request_at: float | None = None
        self._text_cache: dict[str, str] = {}
        self._json_cache: dict[str, Any] = {}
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

    def get_text(self, url: str) -> str:
        if url in self._text_cache:
            return self._text_cache[url]
        response = self._request(url)
        text = response.text
        self._text_cache[url] = text
        return text

    def get_json(self, url: str) -> Any:
        if url in self._json_cache:
            return self._json_cache[url]
        response = self._request(url)
        payload = response.json()
        self._json_cache[url] = payload
        return payload

    def _request(self, url: str) -> httpx.Response:
        last_error: httpx.HTTPError | None = None
        for attempt in range(self.max_retries + 1):
            self._wait_for_delay()
            try:
                response = self._client.get(url)
                if response.status_code >= 500 and attempt < self.max_retries:
                    time.sleep(min(2.0**attempt, 8.0))
                    continue
                response.raise_for_status()
                self._last_request_at = time.monotonic()
                return response
            except (httpx.TimeoutException, httpx.NetworkError) as error:
                last_error = error
                if attempt >= self.max_retries:
                    raise
                time.sleep(min(2.0**attempt, 8.0))
        raise RuntimeError("unreachable") from last_error

    def _wait_for_delay(self) -> None:
        if self._last_request_at is None:
            return
        remaining = self.crawl_delay_seconds - (
            time.monotonic() - self._last_request_at
        )
        if remaining > 0:
            time.sleep(remaining)
