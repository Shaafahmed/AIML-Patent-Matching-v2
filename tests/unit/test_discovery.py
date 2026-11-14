"""Fixture-based tests for MSRIT faculty discovery."""

from pathlib import Path

import httpx
import pytest

from msrit_patent_intelligence.discovery.client import (
    FacultyDiscoveryError,
    MSRITFacultyPageClient,
)
from msrit_patent_intelligence.discovery.discoverer import FacultyDiscoverer
from msrit_patent_intelligence.discovery.html_parser import FacultyHtmlParser
from msrit_patent_intelligence.discovery.normalization import (
    clean_text,
    faculty_id,
    normalize_name,
)
from msrit_patent_intelligence.discovery.repository import FacultyJsonRepository

FIXTURE = Path(__file__).parents[1] / "fixtures" / "msrit_faculty.html"
ECE_FIXTURE = Path(__file__).parents[1] / "fixtures" / "msrit_ece_faculty.html"
SOURCE_URL = "https://www.msrit.edu/department/faculty.html?dept=cse.html"
ECE_SOURCE_URL = "https://www.msrit.edu/department/faculty.html?dept=ece.html"


def mock_response(text: str):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=text, request=request)

    return httpx.MockTransport(handler)


def test_successful_extraction_and_duplicate_profile_deduplication() -> None:
    client = MSRITFacultyPageClient(
        crawl_delay_seconds=0,
        transport=mock_response(FIXTURE.read_text(encoding="utf-8")),
    )
    with client:
        records = FacultyDiscoverer(client=client, page_urls=[SOURCE_URL]).discover()

    assert len(records) == 2
    asha = next(record for record in records if "Asha" in record.name)
    assert asha.name == "Dr. Asha Rao"
    assert asha.normalized_name == "asha rao"
    assert asha.profile_url == (
        "https://www.msrit.edu/department/faculty-detail.html?dept=cse.html&ID=17"
    )
    assert asha.source_url == SOURCE_URL


def test_missing_optional_fields_are_none() -> None:
    parser = FacultyHtmlParser()
    records = parser.parse_cards(
        '<article class="faculty-card"><h3>Prof. B. Kumar</h3></article>',
        source_url=SOURCE_URL,
    )

    assert records[0].email is None
    assert records[0].designation is None
    assert records[0].profile_url is None


def test_department_discovery_reads_official_faculty_script() -> None:
    script = """
    switch (DEPT) {
      case "cse.html": mySpreadsheet = "https://docs.google.com/cse"; break;
      case "ece.html": mySpreadsheet = "https://docs.google.com/ece"; break;
      case "cse.html": mySpreadsheet = "https://docs.google.com/duplicate"; break;
    }
    """

    assert FacultyHtmlParser.department_files_from_script(script) == [
        "cse.html",
        "ece.html",
    ]


def test_client_fetches_official_department_script() -> None:
    script = 'case "cse.html": mySpreadsheet = "https://docs.google.com/cse";'

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://www.msrit.edu/js/faculty.js"
        return httpx.Response(200, text=script, request=request)

    client = MSRITFacultyPageClient(
        crawl_delay_seconds=0,
        transport=httpx.MockTransport(handler),
    )
    with client:
        assert client.discover_department_files() == ["cse.html"]


def test_discovery_spans_departments_and_removes_safe_duplicates() -> None:
    cse_html = FIXTURE.read_text(encoding="utf-8")
    ece_html = ECE_FIXTURE.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        html = ece_html if "ece.html" in str(request.url) else cse_html
        return httpx.Response(200, text=html, request=request)

    client = MSRITFacultyPageClient(
        crawl_delay_seconds=0,
        transport=httpx.MockTransport(handler),
    )
    with client:
        discoverer = FacultyDiscoverer(
            client=client,
            page_urls=[SOURCE_URL, ECE_SOURCE_URL],
            departments=["cse", "ece"],
        )
        records = discoverer.discover()

    assert {record.department for record in records} == {
        "Computer Science and Engineering",
        "Electronics and Communication Engineering",
    }
    assert len(records) == 3
    assert discoverer.department_counts == {"cse": 3, "ece": 2}
    assert discoverer.duplicate_count == 2


def test_malformed_department_script_produces_no_departments() -> None:
    assert FacultyHtmlParser.department_files_from_script(
        "switch (DEPT) { case invalid: }"
    ) == []


def test_name_normalization_removes_titles_and_punctuation() -> None:
    assert normalize_name("  Dr.  Asha O'Rao  ") == "asha o rao"
    assert normalize_name("Professor B. Kumar") == "b kumar"
    assert clean_text("none") is None


def test_malformed_html_is_ignored_without_inventing_a_record() -> None:
    parser = FacultyHtmlParser()
    records = parser.parse_cards(
        "<html><body><div class='faculty-card'><span>Not enough data</span>",
        source_url=SOURCE_URL,
    )

    assert records == []


def test_network_failure_is_logged_and_raises(caplog) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    client = MSRITFacultyPageClient(
        crawl_delay_seconds=0,
        transport=httpx.MockTransport(handler),
    )
    with client, pytest.raises(FacultyDiscoveryError):
        FacultyDiscoverer(client=client, page_urls=[SOURCE_URL]).discover()

    assert "Faculty discovery request failed" in caplog.text


def test_json_repository_preserves_structured_record(tmp_path: Path) -> None:
    client = MSRITFacultyPageClient(
        crawl_delay_seconds=0,
        transport=mock_response(FIXTURE.read_text(encoding="utf-8")),
    )
    with client:
        records = FacultyDiscoverer(client=client, page_urls=[SOURCE_URL]).discover()

    output = FacultyJsonRepository(tmp_path / "faculty.json").save(records)
    assert output.exists()
    assert '"normalized_name": "asha rao"' in output.read_text(encoding="utf-8")


def test_public_csv_builds_profile_url_and_keeps_ids_stable() -> None:
    csv_text = (Path(__file__).parents[1] / "fixtures" / "msrit_sheet.csv").read_text(
        encoding="utf-8"
    )
    source = "https://www.msrit.edu/department/faculty.html?dept=cse_cs.html"
    first, second = FacultyHtmlParser().parse_public_csv(
        csv_text, source_url=source, department="cse_cs"
    )

    assert first.profile_url == (
        "https://www.msrit.edu/department/faculty-detail.html?dept=cse_cs&ID=1"
    )
    assert second.profile_url is None
    # Golden value computed before profile_url existed: must never change.
    assert first.faculty_id == faculty_id(
        name="Dr. Siddesh GM",
        department="cse_cs",
        profile_url=None,
        email="hod_cseaiml@msrit.edu",
    )
