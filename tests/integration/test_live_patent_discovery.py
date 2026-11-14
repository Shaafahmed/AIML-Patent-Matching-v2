"""Optional live patent fallback smoke test; skipped by default."""

import os
from pathlib import Path

import pytest

from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.patents.discoverer import PatentDiscoverer
from msrit_patent_intelligence.patents.http_client import PatentHttpClient
from msrit_patent_intelligence.patents.sources import GooglePatentsHtmlSource


@pytest.mark.network
@pytest.mark.skipif(
    os.getenv("RUN_NETWORK_TESTS") != "1",
    reason="Set RUN_NETWORK_TESTS=1 to query the public fallback source.",
)
def test_live_google_patents_bounded_name_search() -> None:
    faculty_payload = __import__("json").loads(
        Path("data/raw/faculty.json").read_text(encoding="utf-8")
    )[:2]
    faculty = [FacultyRecord.model_validate(item) for item in faculty_payload]
    with PatentHttpClient(crawl_delay_seconds=2) as client:
        discoverer = PatentDiscoverer(GooglePatentsHtmlSource(client))
        records = discoverer.discover_for_faculty_members(faculty)

    assert records == []
    assert discoverer.last_limitation is not None
