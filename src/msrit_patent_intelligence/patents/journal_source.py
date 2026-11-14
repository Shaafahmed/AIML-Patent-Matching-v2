"""IP India Patent Journal patent-part discovery source."""

import html
import logging
import re
from collections.abc import Iterable
from pathlib import Path

from .journal_client import (
    JOURNAL_PAGE_URL,
    DownloadedJournalPart,
    JournalHttpClient,
    JournalIssuePart,
    JournalPdfDownloader,
)
from .journal_parser import PartIIParser
from .models import PatentRecord
from .pdf_extractor import PdfTextExtractor

logger = logging.getLogger(__name__)


class IPIndiaJournalSource:
    """Discover candidate patents from one publicly published journal part."""

    source_name = "ipindia_patent_journal"

    def __init__(
        self,
        client: JournalHttpClient,
        *,
        extractor: PdfTextExtractor | None = None,
        parser: PartIIParser | None = None,
    ) -> None:
        self.client = client
        self.downloader = JournalPdfDownloader(client)
        self.extractor = extractor or PdfTextExtractor()
        self.parser = parser or PartIIParser()
        self.last_download: DownloadedJournalPart | None = None
        self.last_skipped_count = 0
        self.last_duplicate_count = 0

    def download_issue(
        self,
        issue: JournalIssuePart,
        *,
        output_dir: Path = Path("data/raw"),
    ) -> DownloadedJournalPart:
        """Download the specified public journal part and preserve its metadata."""

        downloaded = self.downloader.download_part(issue, output_dir)
        self.last_download = downloaded
        return downloaded

    def parse_part_ii(
        self,
        downloaded: DownloadedJournalPart,
    ) -> list[PatentRecord]:
        """Extract and parse one downloaded Part II PDF."""

        return self._parse_downloaded_part(downloaded)

    def parse_part_i(
        self,
        downloaded: DownloadedJournalPart,
    ) -> list[PatentRecord]:
        """Extract and parse one Part I PDF using the shared IPO entry schema."""

        return self._parse_downloaded_part(downloaded)

    def _parse_downloaded_part(
        self,
        downloaded: DownloadedJournalPart,
    ) -> list[PatentRecord]:

        text = self.extractor.extract(downloaded.path)
        records, skipped = self.parser.parse(
            text,
            journal_number=downloaded.issue.journal_number,
            publication_date=downloaded.issue.publication_date,
            part_number=downloaded.issue.part_number,
            original_filename=downloaded.issue.original_filename,
            source_url=downloaded.source_url,
            retrieved_at=downloaded.retrieved_at,
            file_hash=downloaded.file_hash,
        )
        self.last_skipped_count = skipped
        deduplicated = self._deduplicate(records)
        self.last_duplicate_count = len(records) - len(deduplicated)
        return deduplicated

    def search_inventor(
        self,
        issue: JournalIssuePart,
        inventor_name: str,
        *,
        output_dir: Path = Path("data/raw"),
    ) -> list[PatentRecord]:
        """Download Part II, parse it locally, and search inventor names."""

        downloaded = self.download_issue(issue, output_dir=output_dir)
        records = self.parse_part_ii(downloaded)
        matches = self.parser.search_inventor(records, inventor_name)
        matches = [
            record.model_copy(update={"candidate_faculty_name": inventor_name})
            for record in matches
        ]
        logger.info(
            "Journal %s Part %s: %d inventor matches for %s",
            issue.journal_number,
            issue.part_number,
            len(matches),
            inventor_name,
        )
        return matches

    @staticmethod
    def _deduplicate(records: list[PatentRecord]) -> list[PatentRecord]:
        unique: dict[str, PatentRecord] = {}
        for record in records:
            key = (
                record.application_number
                or record.publication_number
                or record.patent_id
            ).lower()
            unique.setdefault(key, record)
        return list(unique.values())


JOURNAL_38_2026_PART_II = JournalIssuePart(
    journal_number="38/2026",
    publication_date="18/09/2026",
    part_number="II",
    original_filename=(
        "ipo-docs\\IPIndia_Docs\\PAT\\2026\\38_2026\\"
        "Official Journal (38-2026) 18.09.2026) 2nd docx.pdf"
    ),
)


def resolve_journal_issues(
    page_html: str,
    journal_numbers: Iterable[str],
) -> list[JournalIssuePart]:
    """Resolve explicitly requested issues from the official landing page."""

    requested = list(dict.fromkeys(journal_numbers))
    available = {
        issue.journal_number: issue
        for issue in list_available_journal_issues(page_html)
    }
    missing = [number for number in requested if number not in available]
    if missing:
        raise ValueError(
            "Requested journal issues are unavailable as Part II files: "
            + ", ".join(missing)
        )
    return [available[number] for number in requested]


def resolve_journal_parts(
    page_html: str,
    journal_numbers: Iterable[str],
) -> list[JournalIssuePart]:
    """Resolve all downloadable patent parts for each requested issue."""

    requested = list(dict.fromkeys(journal_numbers))
    available = list_available_journal_parts(page_html)
    by_number: dict[str, list[JournalIssuePart]] = {}
    for part in available:
        by_number.setdefault(part.journal_number, []).append(part)
    missing = [number for number in requested if number not in by_number]
    if missing:
        raise ValueError(
            "Requested journal issues are unavailable as patent PDFs: "
            + ", ".join(missing)
        )
    return [part for number in requested for part in by_number[number]]


def list_available_journal_issues(page_html: str) -> list[JournalIssuePart]:
    """Return all downloadable Part II issues listed on the official page."""

    return [
        issue for issue in list_available_journal_parts(page_html)
        if issue.part_number == "II"
    ]


def list_available_journal_parts(page_html: str) -> list[JournalIssuePart]:
    """Return downloadable Part I and Part II patent PDFs from the IPO page."""

    resolved: dict[str, JournalIssuePart] = {}
    for row in re.findall(r"(?is)<tr\b.*?</tr>", page_html):
        number_match = re.search(
            r"(?is)<td>\s*([^<]+?)\s*</td>\s*<td>\s*([^<]+?)\s*</td>",
            row,
        )
        if not number_match:
            continue
        journal_number = number_match.group(2).strip()
        date_match = re.search(
            r"(?is)<td>\s*([^<]+?)\s*</td>\s*<td>\s*([^<]+?)\s*</td>"
            r"\s*<td>\s*([^<]+?)\s*</td>",
            row,
        )
        if not date_match:
            continue
        for input_tag in re.findall(r"(?is)<input\b[^>]*>", row):
            name_match = re.search(
                r"(?is)\bname\s*=\s*([\"'])(.*?)\1", input_tag
            )
            value_match = re.search(
                r"(?is)\bvalue\s*=\s*([\"'])(.*?)\1", input_tag
            )
            if (not name_match or not value_match
                    or name_match.group(2).casefold() != "filename"):
                continue
            filename = html.unescape(value_match.group(2))
            basename = Path(filename.replace("\\", "/")).name
            if "design" in basename.casefold() or not basename.casefold().endswith(".pdf"):
                continue
            part_number = _patent_part_from_filename(basename)
            if part_number is None:
                continue
            issue = JournalIssuePart(
                journal_number=journal_number,
                publication_date=html.unescape(date_match.group(3).strip()),
                part_number=part_number,
                original_filename=filename,
            )
            resolved.setdefault(f"{journal_number}:{part_number}", issue)

    if not resolved:
        raise ValueError(
            "No downloadable Part I or Part II journal PDFs were found on the official page; "
            "the requested issue may be unavailable"
        )
    return list(resolved.values())


def _patent_part_from_filename(filename: str) -> str | None:
    """Identify Part I/II across numeric, Roman, and ordinal IPO filenames."""

    lowered = filename.casefold()
    if re.search(
        r"(?:2nd|second|part[\s_-]*(?:2|ii))[^/\\]*\.pdf$",
        lowered,
    ):
        return "II"
    if re.search(
        r"(?:1st|first|part[\s_-]*(?:1|i)(?!i))[^/\\]*\.pdf$",
        lowered,
    ):
        return "I"
    return None


__all__ = [
    "IPIndiaJournalSource",
    "JOURNAL_38_2026_PART_II",
    "JOURNAL_PAGE_URL",
    "list_available_journal_issues",
    "list_available_journal_parts",
    "resolve_journal_parts",
    "resolve_journal_issues",
]
