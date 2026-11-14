"""Local tests for patent discovery and public-source boundaries."""

import json
from pathlib import Path

import httpx
import pytest

from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.patents.discoverer import PatentDiscoverer
from msrit_patent_intelligence.patents.http_client import PatentHttpClient
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.patents.parser import PatentResultParser
from msrit_patent_intelligence.patents.repository import PatentJsonRepository
from msrit_patent_intelligence.patents.sources import (
    CaptchaRequired,
    GooglePatentsHtmlSource,
    IPIndiaPatentSource,
    SourceUnavailable,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "google_patents_response.json"
INPASS_FIXTURE = Path(__file__).parents[1] / "fixtures" / "inpass_search.html"


def payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def response_transport(response_text: str, *, content_type: str = "application/json"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=response_text,
            headers={"content-type": content_type},
            request=request,
        )

    return httpx.MockTransport(handler)


def test_google_parser_handles_multiple_results_and_missing_fields() -> None:
    records = PatentResultParser().google_patents(payload())

    assert len(records) == 4
    assert records[0].publication_number == "IN123456A"
    assert records[0].inventors == ["Asha Rao", "B Kumar"]
    assert records[0].applicants == ["M S Ramaiah Institute of Technology"]
    assert records[1].application_number is None
    assert records[2].grant_date == "2024-03-10"
    assert records[3].application_number is None
    assert records[3].publication_number is None
    assert records[0].source_url == (
        "https://patents.google.com/patent/IN123456A/en"
    )


def test_parser_handles_zero_and_malformed_results() -> None:
    parser = PatentResultParser()
    assert parser.google_patents({"results": {"cluster": []}}) == []
    assert parser.google_patents({"unexpected": []}) == []
    assert parser.google_patents({"results": {"cluster": ["bad"]}}) == []


def test_google_html_source_constructs_search_url_without_requesting_it() -> None:
    client = PatentHttpClient(
        crawl_delay_seconds=0,
        transport=response_transport("should not be requested"),
    )
    source = GooglePatentsHtmlSource(client)
    url = source.search_url("Dr. S. Seema")
    assert url == (
        "https://patents.google.com/?q=inventor%3D%22Dr.+S.+Seema%22&country=IN"
    )
    with client:
        with pytest.raises(SourceUnavailable):
            source.search_by_inventor("Dr. S. Seema")


def test_discoverer_deduplicates_and_marks_candidate_faculty() -> None:
    source_records = PatentResultParser().google_patents(payload())

    class FixtureSource:
        source_name = "fixture"

        def search_by_inventor(self, name: str) -> list[PatentRecord]:
            return source_records

    faculty = FacultyRecord(
        faculty_id="faculty-1",
        name="Dr. Asha Rao",
        normalized_name="asha rao",
        source_url="https://www.msrit.edu/department/faculty.html?dept=cse.html",
    )
    discoverer = PatentDiscoverer(FixtureSource())
    records = discoverer.discover_for_faculty(faculty)

    assert len(records) == 3
    assert all(record.candidate_faculty_name == "Dr. Asha Rao" for record in records)
    assert all(
        record.association_status == "candidate_unverified" for record in records
    )
    assert discoverer.last_raw_count == 4
    assert discoverer.last_duplicate_count == 1


def test_json_repository_preserves_raw_result_and_null_fields(tmp_path: Path) -> None:
    record = PatentResultParser().google_patents(payload())[2]
    output = PatentJsonRepository(tmp_path / "patents.json").save([record])
    saved = json.loads(output.read_text(encoding="utf-8"))[0]

    assert saved["raw_result"]["publication_number"] == "IN654321B"
    assert saved["application_number"] == "IN202011000222"
    assert saved["applicants"] == []


def test_inpass_detection_stops_at_captcha() -> None:
    html = INPASS_FIXTURE.read_text(encoding="utf-8")
    parser = PatentResultParser()
    assert parser.inpass_requires_captcha(html)
    assert parser.inpass_search_action(html) == "/PublicSearch/PublicationSearch/Search"

    client = PatentHttpClient(
        crawl_delay_seconds=0,
        transport=response_transport(html, content_type="text/html"),
    )
    with client:
        source = IPIndiaPatentSource(client)
        with pytest.raises(CaptchaRequired):
            source.search_by_inventor("Asha Rao")


def test_http_client_retries_timeout_and_caches_response() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("temporary timeout", request=request)
        return httpx.Response(200, text='{"ok": true}', request=request)

    client = PatentHttpClient(
        crawl_delay_seconds=0,
        max_retries=1,
        transport=httpx.MockTransport(handler),
    )
    with client:
        assert client.get_json("https://example.test/result") == {"ok": True}
        assert client.get_json("https://example.test/result") == {"ok": True}

    assert calls == 2


def test_http_failure_is_raised_after_retries() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, request=request)

    client = PatentHttpClient(
        crawl_delay_seconds=0,
        max_retries=1,
        transport=httpx.MockTransport(handler),
    )
    with client, pytest.raises(httpx.HTTPStatusError):
        client.get_text("https://example.test/failure")

    assert calls == 2
