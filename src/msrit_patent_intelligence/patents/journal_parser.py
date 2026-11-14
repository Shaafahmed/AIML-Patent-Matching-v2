"""Structured parser for IP India Patent Journal Part II."""

import re
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from .journal_client import JOURNAL_PAGE_URL
from .models import PatentRecord
from .normalization import clean_text, stable_patent_id

_ENTRY_START = re.compile(r"(?=\(12\)\s*PATENT APPLICATION PUBLICATION)", re.I)
_NUMBERED_PERSON = re.compile(r"(?:^|\s)\d+\)\s*")
_ADDRESS_LABEL = re.compile(r"\bAddress of (?:the )?Applicant\b", re.I)
_PAGE_HEADER = re.compile(r"The Patent Office Journal[^\n]*(?:\n\s*\d{3,}\s*(?=\n))?", re.I)
_ABSTRACT = re.compile(
    r"\(57\)\s*Abstract\s*:?\s*(.*?)(?=No\.?\s*of\s*Pages|\Z)", re.I | re.S
)
_FIELD_LABELS = re.compile(
    r"\b(?:to Application (?:Number|No)|and|Filing Date|Filed on)\b\s*:?", re.I
)
_ABSENT = {"", "na", "nil", "none", "null", "n/a", "-"}


def count_entries(text: str) -> int:
    """Number of patent entries in a journal text, without parsing them."""

    return len(_ENTRY_START.split(text)) - 1


def normalize_person_for_search(value: str) -> str:
    """Normalize a person name only for comparison."""

    value = re.sub(r"\b(?:dr|prof|professor|mr|mrs|ms)\.?\b", " ", value, flags=re.I)
    return re.sub(r"[^\w]+", " ", value.lower(), flags=re.UNICODE).strip(" _")


def _field(block: str, label: str, next_labels: Iterable[str]) -> str | None:
    def label_pattern(value: str) -> str:
        # "(71)Name" and "(71)<newline>Name" both occur, so split after the field number too.
        parts = re.findall(r"\(\d+\)|\S+", value)
        # Old journals say "Name of the Applicant".
        return r"\s*".join(
            r"of(?:\s+the)?" if part == "of" else re.escape(part) for part in parts
        )

    boundaries = "|".join(label_pattern(value) for value in next_labels)
    boundary = rf"(?:{boundaries}|\(\d{{2}}\))" if boundaries else r"\(\d{2}\)"
    pattern = rf"{label_pattern(label)}\s*(?::\s*)*(.*?)(?=\s*{boundary}|\Z)"
    match = re.search(pattern, block, flags=re.I | re.S)
    return clean_text(match.group(1)) if match else None


def _number(block: str, label: str) -> str | None:
    match = re.search(
        rf"{re.escape(label)}\.?\s*:?\s*([^\s]+)",
        block,
        flags=re.I,
    )
    return clean_text(match.group(1)) if match else None


def _real_value(value: str | None) -> str | None:
    """First real value of a (86)/(61)/(62) field, or None when it says NA/NIL.

    The field holds labels ("Filing Date", "Filed on") around ": value : date" pairs.
    """

    if not value:
        return None
    for piece in _FIELD_LABELS.sub(":", value).split(":"):
        piece = (clean_text(piece) or "").strip()
        if piece:
            return None if piece.lower() in _ABSENT else piece
    return None


def patent_type(
    *,
    international: str | None,
    divisional: str | None,
    addition: str | None,
    priority: str | None,
) -> str:
    """Classify an entry from which of its relationship fields carry a real value."""

    if international:
        return "PCT National Phase"
    if divisional:
        return "Divisional"
    if addition:
        return "Patent of Addition"
    if priority and priority.lower() not in _ABSENT:
        return "Convention"
    return "Ordinary"


class PartIIParser:
    """Parse one Part II text payload into candidate patent records."""

    def parse(
        self,
        text: str,
        *,
        journal_number: str,
        publication_date: str,
        part_number: str,
        original_filename: str,
        source_url: str,
        retrieved_at: datetime | None = None,
        file_hash: str | None = None,
        only_matching: re.Pattern[str] | None = None,
    ) -> tuple[list[PatentRecord], int]:
        """Parse entries; with `only_matching`, ignore entries whose raw text lacks it."""

        records: list[PatentRecord] = []
        skipped = 0
        blocks = _ENTRY_START.split(text)
        for block in blocks[1:]:
            if only_matching is not None and not only_matching.search(block):
                continue
            if not re.search(r"\(21\).*?Application No", block, flags=re.I | re.S):
                skipped += 1
                continue
            record = self._parse_block(
                block,
                journal_number=journal_number,
                publication_date=publication_date,
                part_number=part_number,
                original_filename=original_filename,
                source_url=source_url,
                retrieved_at=retrieved_at,
                file_hash=file_hash,
            )
            if record is None:
                skipped += 1
            else:
                records.append(record)
        return records, skipped

    def _parse_block(
        self,
        block: str,
        *,
        journal_number: str,
        publication_date: str,
        part_number: str,
        original_filename: str,
        source_url: str,
        retrieved_at: datetime | None,
        file_hash: str | None,
    ) -> PatentRecord | None:
        block = _PAGE_HEADER.sub(" ", block)
        application = _number(block, "Application No")
        if not application:
            return None
        publication = self._publication_number(block, application)
        filing = self._date(block, "Date of filing of Application")
        published = self._date(block, "Publication Date") or publication_date
        title = _field(block, "(54) Title of the invention", ["(51)"])
        applicant_text = _field(
            block,
            "(71)Name of Applicant",
            ["(72)Name of Inventor"],
        )
        inventor_text = _field(
            block,
            "(72)Name of Inventor",
            [
                "(74)Attorney",
                "(86) International Application No",
                "(86)International Application No",
                "(87) International Publication No",
                "(87)International Publication No",
                "(61) Patent of Addition",
                "(61)Patent of Addition",
                "(62) Divisional",
                "(62)Divisional",
            ],
        )
        classification = _field(
            block,
            "(51) International classification",
            ["(54)", "(71)"],
        )
        priority = _real_value(
            _field(block, "(31) Priority Document No", ["(32) Priority Date", "(33)"])
        )
        international_application = _real_value(
            _field(block, "(86) International Application No", ["(87)", "(61)"])
        )
        international_publication = _real_value(
            _field(block, "(87) International Publication No", ["(61)", "(62)"])
        )
        additional = _real_value(_field(block, "(61) Patent of Addition", ["(62)"]))
        divisional = _real_value(_field(block, "(62) Divisional", ["(63)", "(71)"]))
        raw: dict[str, Any] = {
            "journal_number": journal_number,
            "journal_publication_date": publication_date,
            "journal_part": part_number,
            "original_filename": original_filename,
            "file_hash": file_hash,
            "classification": classification,
            "priority_information": priority,
            "international_application_number": international_application,
            "international_publication_number": international_publication,
            "divisional_application_reference": divisional,
            "additional_application_reference": additional,
            "applicant_address": self._address(block),
        }
        applicant_address = self._address(block)
        return PatentRecord(
            patent_id=stable_patent_id(
                application_number=application,
                publication_number=publication,
                patent_number=None,
                raw=raw,
            ),
            application_number=application,
            publication_number=publication,
            title=title,
            filing_date=filing,
            publication_date=published,
            inventors=self._people(inventor_text),
            applicants=self._people(applicant_text),
            source="ipindia_patent_journal",
            source_url=source_url,
            retrieved_at=retrieved_at or datetime.now(timezone.utc),
            association_status="candidate_unverified",
            raw_result=raw,
            journal_number=journal_number,
            journal_page_url=JOURNAL_PAGE_URL,
            journal_publication_date=publication_date,
            journal_part=part_number,
            original_filename=original_filename,
            file_hash=file_hash,
            applicant_address=applicant_address,
            classification=classification,
            priority_information=priority,
            international_application_number=international_application,
            international_publication_number=international_publication,
            divisional_application_reference=divisional,
            additional_application_reference=additional,
            abstract=self._abstract(block, title),
            patent_type=patent_type(
                international=international_application,
                divisional=divisional,
                addition=additional,
                priority=priority,
            ),
        )

    @staticmethod
    def _abstract(block: str, title: str | None) -> str | None:
        match = _ABSTRACT.search(block)
        text = clean_text(match.group(1)) if match else None
        if not text:
            return None
        # Newer journals sometimes print "ABSTRACT <TITLE> <text>" inside the field.
        text = re.sub(r"^ABSTRACT\b\s*", "", text)
        if title and text.upper().startswith(title.upper()):
            text = text[len(title):].lstrip()
        return text or None

    @staticmethod
    def _date(block: str, label: str) -> str | None:
        match = re.search(rf"{re.escape(label)}\s*:?\s*([^\s]+)", block, flags=re.I)
        return clean_text(match.group(1)) if match else None

    @staticmethod
    def _publication_number(block: str, application: str) -> str | None:
        match = re.search(
            r"\bPublication Number\s*:?\s*([^\s]+)",
            block,
            flags=re.I | re.S,
        )
        if match:
            return clean_text(match.group(1))

        country = re.search(r"\(19\)\s*([A-Z]+)\b", block, flags=re.I)
        application_line = re.search(
            r"\(21\)\s*Application\s+No\.?\s*"
            r"([A-Z0-9/.-]+)\s+([A-Z]\d?)\b",
            block,
            flags=re.I,
        )
        if (
            country
            and country.group(1).upper() in {"IN", "INDIA"}
            and application_line
            and application_line.group(1) == application
        ):
            return f"IN{application}{application_line.group(2).upper()}"
        return None

    @staticmethod
    def _address(block: str) -> str | None:
        return _field(block, "Address of Applicant", ["(72)Name of Inventor", "(86)"])

    @staticmethod
    def _people(value: str | None) -> list[str]:
        if not value:
            return []
        value = re.split(r"\s+\(\d{2}\)", value, maxsplit=1)[0]
        value = re.split(r"\bFiled U/S\b", value, maxsplit=1)[0]
        people: list[str] = []
        # Split on "1)", "2)" first: only the first applicant has an address after it.
        for part in _NUMBERED_PERSON.split(value):
            part = _ADDRESS_LABEL.split(part, maxsplit=1)[0]
            cleaned = clean_text(part.strip(" ,;"))
            if cleaned:
                people.append(cleaned)
        return people

    def search_inventor(
        self,
        records: list[PatentRecord],
        inventor_name: str,
    ) -> list[PatentRecord]:
        """Find candidate records by normalized inventor tokens only."""

        query = normalize_person_for_search(inventor_name)
        query_tokens = set(query.split())
        if not query_tokens:
            return []
        return [
            record
            for record in records
            if any(
                query == normalize_person_for_search(inventor)
                or query_tokens.issubset(
                    set(normalize_person_for_search(inventor).split())
                )
                for inventor in record.inventors
            )
        ]
