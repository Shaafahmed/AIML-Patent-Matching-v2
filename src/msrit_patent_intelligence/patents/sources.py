"""Public patent source abstractions."""

from typing import Protocol
from urllib.parse import quote_plus

from .http_client import PatentHttpClient
from .models import PatentRecord
from .normalization import normalize_inventor_query
from .parser import PatentResultParser


class PatentSource(Protocol):
    """Minimal interface implemented by each public source."""

    source_name: str

    def search_by_inventor(self, name: str) -> list[PatentRecord]:
        """Search the source by a faculty/inventor name."""


class CaptchaRequired(RuntimeError):
    """The source requires a CAPTCHA before a search can be submitted."""


class SourceUnavailable(RuntimeError):
    """A source cannot be queried under its published access rules."""


class IPIndiaPatentSource:
    """Official InPASS source, stopping at its CAPTCHA boundary."""

    source_name = "ipindia_inpass"
    search_url = "https://iprsearch.ipindia.gov.in/PublicSearch/"

    def __init__(
        self,
        client: PatentHttpClient,
        *,
        parser: PatentResultParser | None = None,
    ) -> None:
        self.client = client
        self.parser = parser or PatentResultParser()

    def search_by_inventor(self, name: str) -> list[PatentRecord]:
        """Inspect InPASS and refuse an automated CAPTCHA-protected search."""

        query = normalize_inventor_query(name)
        if not query:
            return []
        html = self.client.get_text(self.search_url)
        if self.parser.inpass_requires_captcha(html):
            raise CaptchaRequired(
                "IP India InPASS requires CAPTCHA entry; automated search stopped."
            )
        raise CaptchaRequired(
            "IP India search form is not available for compliant automated use."
        )


class GooglePatentsHtmlSource:
    """Compliant HTML source boundary for Google Patents.

    Google Patents robots.txt disallows the normal search path. This class
    therefore constructs the documented URL for diagnostics but never fetches
    the disallowed page.
    """

    source_name = "google_patents"
    search_endpoint = "https://patents.google.com/"

    def __init__(
        self,
        client: PatentHttpClient,
        *,
        parser: PatentResultParser | None = None,
    ) -> None:
        self.client = client
        self.parser = parser or PatentResultParser()

    def search_url(self, name: str) -> str:
        query = quote_plus(f'inventor="{normalize_inventor_query(name)}"')
        return f"{self.search_endpoint}?q={query}&country=IN"

    def search_by_inventor(self, name: str) -> list[PatentRecord]:
        query = normalize_inventor_query(name)
        if not query:
            return []
        raise SourceUnavailable(
            "Google Patents normal search is disallowed by robots.txt; "
            f"no HTML request made for {self.search_url(query)}"
        )
