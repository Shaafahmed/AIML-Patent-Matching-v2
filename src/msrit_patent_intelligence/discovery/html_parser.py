"""Parsers for MSRIT faculty HTML and its public data feed reference."""

import csv
import io
import re
from collections.abc import Iterator
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .models import FacultyRecord
from .normalization import (
    absolute_url,
    clean_text,
    faculty_id,
    normalize_name,
)


class FacultyHtmlParser:
    """Parse faculty cards and MSRIT's public spreadsheet-backed template."""

    def parse_cards(
        self,
        html: str,
        *,
        source_url: str,
        department: str | None = None,
    ) -> list[FacultyRecord]:
        """Parse explicit faculty cards from HTML fixtures or static pages."""

        soup = BeautifulSoup(html, "html.parser")
        cards = soup.select(
            "[data-faculty], .faculty-card, article.faculty, li.faculty"
        )
        records: list[FacultyRecord] = []
        for card in cards:
            name_node = card.select_one(
                "[data-name], .faculty-name, .name, h2, h3, h4"
            )
            if name_node is None:
                name_link = card.select_one(
                    'a[href*="faculty-detail"], a[href*="profile"]'
                )
                name_node = name_link
            name = (
                clean_text(name_node.get_text(" ", strip=True))
                if name_node
                else None
            )
            if not name:
                continue

            designation_node = card.select_one(
                "[data-designation], .designation, .faculty-designation, .title"
            )
            email_node = card.select_one('a[href^="mailto:"]')
            profile_node = card.select_one(
                'a[href*="faculty-detail"], a[href*="profile"]'
            )
            card_department = card.get("data-department")
            email_href = email_node.get("href") if email_node else None
            email = (
                clean_text(str(email_href).removeprefix("mailto:"))
                if email_href
                else None
            )
            profile_href = profile_node.get("href") if profile_node else None
            profile_url = str(profile_href) if profile_href else None
            record_department = clean_text(str(card_department)) or department
            records.append(
                self._record(
                    name=name,
                    designation=(
                        clean_text(designation_node.get_text(" ", strip=True))
                        if designation_node
                        else None
                    ),
                    department=record_department,
                    profile_url=absolute_url(profile_url, source_url),
                    email=clean_text(email),
                    source_url=source_url,
                )
            )
        return records

    @staticmethod
    def faculty_script_url(html: str, *, source_url: str) -> str | None:
        """Find the public JavaScript feed reference in a faculty page."""

        soup = BeautifulSoup(html, "html.parser")
        for script in soup.select("script[src]"):
            script_src = script.get("src")
            script_url = absolute_url(
                str(script_src) if script_src else None,
                source_url,
            )
            if script_url and script_url.rstrip("/").endswith("/faculty.js"):
                return script_url
        return None

    @staticmethod
    def spreadsheet_url(script: str, *, department_file: str) -> str | None:
        """Extract the public Google Sheet assigned to a department."""

        pattern = (
            r"case\s*[\"']"
            + re.escape(department_file)
            + r"[\"']\s*:\s*mySpreadsheet\s*=\s*[\"']([^\"']+)"
        )
        match = re.search(pattern, script, flags=re.DOTALL)
        return match.group(1) if match else None

    @staticmethod
    def department_files_from_script(script: str) -> list[str]:
        """Extract all department filenames from the official faculty script."""

        files = re.findall(r"case\s*[\"']([^\"']+\.html)[\"']\s*:", script)
        return list(dict.fromkeys(files))

    def parse_public_csv(
        self,
        csv_text: str,
        *,
        source_url: str,
        department: str | None,
    ) -> list[FacultyRecord]:
        """Parse the public CSV representation used by the MSRIT faculty sheet."""

        rows = csv.DictReader(io.StringIO(csv_text))
        records: list[FacultyRecord] = []
        for row in rows:
            name = clean_text(row.get("Faculty_Full_Name"))
            if not name:
                continue
            email = clean_text(row.get("Email_Address"))
            profile_url = self._profile_url(row, department, source_url)
            records.append(
                self._record(
                    name=name,
                    designation=clean_text(row.get("Current_designation")),
                    department=department,
                    profile_url=profile_url,
                    email=email,
                    source_url=source_url,
                )
            )
        return records

    @staticmethod
    def _profile_url(
        row: dict[str, str], department: str | None, source_url: str
    ) -> str | None:
        """Build the site's own faculty-detail link (same as its page template)."""

        faculty_row_id = clean_text(row.get("ID"))
        row_department = clean_text(row.get("DEPT")) or department
        if not faculty_row_id or not row_department:
            return None
        return absolute_url(
            f"faculty-detail.html?dept={row_department}&ID={faculty_row_id}",
            source_url,
        )

    @staticmethod
    def department_file_from_url(url: str) -> str | None:
        """Read the department filename from a faculty page query string."""

        query = urlsplit(url).query
        match = re.search(r"(?:^|&)dept=([^&]+)", query)
        return match.group(1) if match else None

    @staticmethod
    def _record(
        *,
        name: str,
        designation: str | None,
        department: str | None,
        profile_url: str | None,
        email: str | None,
        source_url: str,
    ) -> FacultyRecord:
        return FacultyRecord(
            # profile_url is excluded so IDs stay identical to earlier runs.
            faculty_id=faculty_id(
                name=name,
                department=department,
                profile_url=None,
                email=email,
            ),
            name=name,
            normalized_name=normalize_name(name),
            designation=designation,
            department=department,
            profile_url=profile_url,
            email=email,
            source_url=source_url,
        )


def iter_rows(records: list[FacultyRecord]) -> Iterator[FacultyRecord]:
    """Expose records as an iterator for callers that stream results."""

    yield from records
