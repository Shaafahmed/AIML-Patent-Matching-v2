"""Local tests for the IP India Patent Journal Part II source."""

from datetime import datetime, timezone
from pathlib import Path

import httpx
import pymupdf
import pytest

from msrit_patent_intelligence.patents.journal_client import (
    JOURNAL_PAGE_URL,
    DownloadedJournalPart,
    JournalHttpClient,
    JournalIssuePart,
)
from msrit_patent_intelligence.patents.journal_parser import PartIIParser
from msrit_patent_intelligence.patents.journal_source import (
    IPIndiaJournalSource,
    list_available_journal_issues,
    list_available_journal_parts,
    resolve_journal_issues,
)
from msrit_patent_intelligence.patents.pdf_extractor import PdfTextExtractor

FIXTURE = Path(__file__).parents[1] / "fixtures" / "journal_part_ii_synthetic.txt"
REAL_FIXTURE = Path(__file__).parents[1] / "fixtures" / "journal_part_ii.txt"
ISSUE = JournalIssuePart(
    journal_number="38/2026",
    publication_date="18/09/2026",
    part_number="II",
    original_filename="Official Journal (38-2026) 2nd docx.pdf",
)


def test_part_ii_parses_fields_and_multiple_people() -> None:
    records, skipped = PartIIParser().parse(
        FIXTURE.read_text(encoding="utf-8"),
        journal_number="38/2026",
        publication_date="18/09/2026",
        part_number="II",
        original_filename=ISSUE.original_filename,
        source_url=ISSUE.source_url,
        file_hash="abc123",
    )

    assert skipped == 1
    assert len(records) == 3
    first = records[0]
    assert first.application_number == "202699000111"
    assert first.title == "A WRAPPED TITLE FOR A TEST DEVICE"
    assert first.applicants == ["Example Research Labs", "Second Example Labs"]
    assert first.inventors == ["Dr. Asha Rao", "李伟"]
    assert first.filing_date == "01/01/2026"
    assert first.priority_information == "P-123"
    assert first.international_application_number == "PCT/IN2026/000001"
    assert first.journal_number == "38/2026"
    assert first.journal_page_url == JOURNAL_PAGE_URL
    assert first.file_hash == "abc123"
    assert first.applicant_address == (
        "12 Example Road, Bengaluru, Karnataka"
    )
    assert first.international_publication_number == "WO2026/000001"
    assert first.additional_application_reference is None
    assert first.divisional_application_reference is None


def test_real_journal_38_2026_regression() -> None:
    parser = PartIIParser()
    records, skipped = parser.parse(
        REAL_FIXTURE.read_text(encoding="utf-8"),
        journal_number="38/2026",
        publication_date="18/09/2026",
        part_number="II",
        original_filename=(
            "ipo-docs\\IPIndia_Docs\\PAT\\2026\\38_2026\\"
            "Official Journal (38-2026) 18.09.2026) 2nd docx.pdf"
        ),
        source_url="https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal",
        file_hash="79eda0d550cbae7756c72459a7a9f97b66105e3cdc73f9ce379496f4f7f9487f",
    )

    assert len(records) == 1146
    assert skipped == 0
    assert len({record.application_number for record in records}) == 1146
    known = next(
        record
        for record in records
        if record.application_number == "202214021579"
    )
    assert "TRANEUS, Erik" in known.inventors
    assert "RADIOTHERAPY" in (known.title or "")
    assert known.applicants == ["RAYSEARCH LABORATORIES AB"]
    assert known.publication_number == "IN202214021579A"
    assert known.publication_date == "18/09/2026"
    assert known.filing_date == "11/04/2022"
    assert known.association_status == "candidate_unverified"
    assert known.journal_number == "38/2026"
    assert known.journal_part == "II"
    assert known.journal_page_url == JOURNAL_PAGE_URL


def test_real_journal_parse_is_deterministic() -> None:
    parser = PartIIParser()
    kwargs = {
        "journal_number": "38/2026",
        "publication_date": "18/09/2026",
        "part_number": "II",
        "original_filename": "journal-part-ii.pdf",
        "source_url": JOURNAL_PAGE_URL,
        "retrieved_at": datetime(2026, 9, 20, tzinfo=timezone.utc),
        "file_hash": "fixture-hash",
    }
    first, first_skipped = parser.parse(
        REAL_FIXTURE.read_text(encoding="utf-8"), **kwargs
    )
    second, second_skipped = parser.parse(
        REAL_FIXTURE.read_text(encoding="utf-8"), **kwargs
    )

    assert first == second
    assert first_skipped == second_skipped == 0


def test_parser_deduplicates_application_numbers() -> None:
    source = IPIndiaJournalSource.__new__(IPIndiaJournalSource)
    records, _ = PartIIParser().parse(
        FIXTURE.read_text(encoding="utf-8"),
        journal_number="38/2026",
        publication_date="18/09/2026",
        part_number="II",
        original_filename=ISSUE.original_filename,
        source_url=ISSUE.source_url,
    )

    assert len(source._deduplicate(records)) == 2
    assert len({record.application_number for record in records}) == 2


def test_inventor_search_is_case_punctuation_and_unicode_aware() -> None:
    records, _ = PartIIParser().parse(
        FIXTURE.read_text(encoding="utf-8"),
        journal_number="38/2026",
        publication_date="18/09/2026",
        part_number="II",
        original_filename=ISSUE.original_filename,
        source_url=ISSUE.source_url,
    )
    parser = PartIIParser()

    assert len(parser.search_inventor(records, "dr jayaram r pothnis")) == 1
    assert len(parser.search_inventor(records, "INAMUL-HASAN")) == 1
    assert len(parser.search_inventor(records, "李伟")) == 1
    assert parser.search_inventor(records, "No Such Inventor") == []


def test_source_search_marks_candidate_faculty_without_verification() -> None:
    parser = PartIIParser()
    records, _ = parser.parse(
        FIXTURE.read_text(encoding="utf-8"),
        journal_number="38/2026",
        publication_date="18/09/2026",
        part_number="II",
        original_filename=ISSUE.original_filename,
        source_url=ISSUE.source_url,
    )
    matches = parser.search_inventor(records, "DR. JAYARAM R. POTHNIS")
    candidates = [
        record.model_copy(
            update={"candidate_faculty_name": "DR. JAYARAM R. POTHNIS"}
        )
        for record in matches
    ]

    assert candidates[0].association_status == "candidate_unverified"
    assert candidates[0].candidate_faculty_name == "DR. JAYARAM R. POTHNIS"


def test_pdf_extractor_uses_pymupdf(tmp_path: Path) -> None:
    path = tmp_path / "fixture.pdf"
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "(21) Application No.202699000999 A")
        document.save(path)

    assert "202699000999" in PdfTextExtractor().extract(path)


def test_invalid_pdf_fails_without_fabrication(tmp_path: Path) -> None:
    path = tmp_path / "invalid.pdf"
    path.write_bytes(b"not a pdf")

    with pytest.raises(Exception):
        PdfTextExtractor().extract(path)


def test_download_preserves_pdf_and_provenance(tmp_path: Path) -> None:
    pdf = b"%PDF-1.7 test bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=pdf,
            headers={"content-type": "application/pdf"},
            request=request,
        )

    client = JournalHttpClient(
        crawl_delay_seconds=0,
        transport=httpx.MockTransport(handler),
    )
    source = IPIndiaJournalSource(client)
    with client:
        downloaded = source.download_issue(ISSUE, output_dir=tmp_path)

    assert downloaded.http_status == 200
    assert downloaded.content_type == "application/pdf"
    assert downloaded.size_bytes == len(pdf)
    assert downloaded.path.read_bytes() == pdf
    assert downloaded.source_url == ISSUE.source_url
    assert downloaded.retrieved_at.tzinfo == timezone.utc


def test_download_failure_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, request=request)

    client = JournalHttpClient(
        crawl_delay_seconds=0,
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    with client, pytest.raises(httpx.HTTPStatusError):
        IPIndiaJournalSource(client).download_issue(ISSUE)


def test_resolve_explicit_issues_from_official_page_html() -> None:
    html = """
    <tr><td>1</td><td>38/2026</td><td>18/09/2026</td><td>18/09/2026</td>
      <td><input name="FileName" value="path\\38-2026 2nd docx.pdf"></td>
    </tr>
    """

    issues = resolve_journal_issues(html, ["38/2026"])

    assert issues == [
        JournalIssuePart(
            journal_number="38/2026",
            publication_date="18/09/2026",
            part_number="II",
            original_filename="path\\38-2026 2nd docx.pdf",
        )
    ]


def test_resolve_explicit_issue_accepts_official_part_2_filename() -> None:
    html = """
    <tr><td>1</td><td>20/2022</td><td>20/05/2022</td><td>20/05/2022</td>
      <td><input name="FileName" value="path\\20_2022\\Part-2.pdf"></td>
    </tr>
    """

    issues = resolve_journal_issues(html, ["20/2022"])

    assert issues[0].original_filename == "path\\20_2022\\Part-2.pdf"


def test_list_available_issues_includes_only_part_ii_files() -> None:
    html = """
    <tr><td>1</td><td>38/2026</td><td>18/09/2026</td><td>18/09/2026</td>
      <td><input name="FileName" value="path\\38-2026 2nd docx.pdf"></td>
    </tr>
    <tr><td>2</td><td>38/2026</td><td>18/09/2026</td><td>18/09/2026</td>
      <td><input name="FileName" value="path\\38-2026 part-1.pdf"></td>
    </tr>
    <tr><td>3</td><td>39/2026</td><td>25/09/2026</td><td>25/09/2026</td>
      <td><input name="FileName" value="path\\39-2026 Part-2.pdf"></td>
    </tr>
    """

    issues = list_available_journal_issues(html)

    assert [issue.journal_number for issue in issues] == ["38/2026", "39/2026"]
    assert all(issue.part_number == "II" for issue in issues)


def test_list_available_issues_accepts_roman_part_two_but_skips_designs() -> None:
    html = """
    <tr><td>1</td><td>18/2009</td><td>01/05/2009</td><td>01/05/2009</td>
      <td><input name="FileName" value="path\\18-2009 Part-II.pdf"></td>
    </tr>
    <tr><td>2</td><td>17/2009</td><td>24/04/2009</td><td>24/04/2009</td>
      <td><input name="FileName" value="path\\17-2009 Part-II (Design).pdf"></td>
    </tr>
    """

    issues = list_available_journal_issues(html)

    assert [issue.journal_number for issue in issues] == ["18/2009"]
    assert issues[0].original_filename.endswith("Part-II.pdf")


def test_list_available_journal_parts_includes_part_i_and_part_ii() -> None:
    html = """
    <tr><td>1</td><td>18/2009</td><td>01/05/2009</td><td>01/05/2009</td>
      <td><input value="path\\18-2009 Part-I.pdf" name="FileName"></td>
      <td><input name="FileName" value="path\\18-2009 Part-II.pdf"></td>
    </tr>
    """

    issues = list_available_journal_parts(html)

    assert [(issue.journal_number, issue.part_number) for issue in issues] == [
        ("18/2009", "I"),
        ("18/2009", "II"),
    ]


def test_list_available_journal_parts_recognizes_ordinal_pdf_names() -> None:
    html = """
    <tr><td>1</td><td>16/2024</td><td>19/04/2024</td><td>19/04/2024</td>
      <td><input name="FileName" value="path\\Official Journal 16-2024 1st docx.pdf"></td>
      <td><input name="FileName" value="path\\Official Journal 16-2024 2nd docx.pdf"></td>
    </tr>
    """

    parts = list_available_journal_parts(html)

    assert [(part.journal_number, part.part_number) for part in parts] == [
        ("16/2024", "I"),
        ("16/2024", "II"),
    ]


def test_part_i_pdf_uses_existing_patent_publication_parser(tmp_path: Path) -> None:
    class FakeExtractor:
        def extract(self, _path: Path) -> str:
            return FIXTURE.read_text(encoding="utf-8")

    issue = JournalIssuePart(
        journal_number="18/2009",
        publication_date="01/05/2009",
        part_number="I",
        original_filename="18-2009 Part-I.pdf",
    )
    downloaded = DownloadedJournalPart(
        issue=issue,
        path=tmp_path / "part-i.pdf",
        source_url=issue.source_url,
        retrieved_at=datetime(2026, 10, 27, tzinfo=timezone.utc),
        file_hash="part-i-hash",
        http_status=200,
        content_type="application/pdf",
        size_bytes=1,
    )
    source = IPIndiaJournalSource(
        JournalHttpClient(crawl_delay_seconds=0), extractor=FakeExtractor()
    )
    records = source.parse_part_i(downloaded)

    assert records
    assert records[0].journal_part == "I"
    assert records[0].application_number == "202699000111"


def test_resolve_explicit_issue_rejects_unavailable_part() -> None:
    with pytest.raises(ValueError, match="unavailable"):
        resolve_journal_issues("<html></html>", ["39/2026"])
