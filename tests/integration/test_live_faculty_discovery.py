"""Optional live-source smoke test for the official MSRIT site."""

import os

import pytest

from msrit_patent_intelligence.discovery.client import MSRITFacultyPageClient
from msrit_patent_intelligence.discovery.discoverer import FacultyDiscoverer


@pytest.mark.network
@pytest.mark.skipif(
    os.getenv("RUN_NETWORK_TESTS") != "1",
    reason="Set RUN_NETWORK_TESTS=1 to access the live MSRIT website.",
)
def test_live_cse_faculty_discovery() -> None:
    url = "https://www.msrit.edu/department/faculty.html?dept=cse.html"
    with MSRITFacultyPageClient(crawl_delay_seconds=2) as client:
        records = FacultyDiscoverer(client=client, page_urls=[url]).discover()

    assert records
