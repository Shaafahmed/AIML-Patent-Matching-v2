"""Deterministic faculty-to-inventor candidate generation."""

import re
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel

from ..discovery.models import FacultyRecord
from .models import PatentRecord

_ASSOCIATION_STATUS = "candidate_unverified"
_PREFIXES = re.compile(
    r"\b(?:dr|prof|professor|mr|mrs|ms)\.?\b",
    flags=re.IGNORECASE,
)
_NON_WORD = re.compile(r"[^\w]+", flags=re.UNICODE)
_WHITESPACE = re.compile(r"\s+")


class FacultyPatentCandidate(BaseModel):
    """An explainable, unverified faculty/inventor candidate match."""

    faculty_id: str
    faculty_name: str
    faculty_department: str | None = None
    inventor_name: str
    application_number: str | None = None
    publication_number: str | None = None
    patent_id: str
    title: str | None = None
    match_method: Literal["normalized_exact"] = "normalized_exact"
    match_score: float = 1.0
    source: str
    source_url: str
    association_status: Literal["candidate_unverified"] = (
        "candidate_unverified"
    )
    journal_number: str | None = None
    journal_publication_date: str | None = None
    journal_part: str | None = None
    original_filename: str | None = None
    journal_page_url: str | None = None
    file_hash: str | None = None


def normalize_candidate_name(name: str) -> str:
    """Normalize case, titles, punctuation, and whitespace for comparison only."""

    without_prefix = _PREFIXES.sub(" ", name)
    normalized = _NON_WORD.sub(" ", without_prefix.casefold())
    return _WHITESPACE.sub(" ", normalized).strip()


class FacultyPatentCandidateGenerator:
    """Generate conservative candidates without resolving identity."""

    def generate(
        self,
        faculty_records: Iterable[FacultyRecord],
        patent_records: Iterable[PatentRecord],
    ) -> list[FacultyPatentCandidate]:
        """Return candidates for exact normalized faculty/inventor matches."""

        faculty = list(faculty_records)
        patents = list(patent_records)
        candidates: dict[tuple[str, str, str], FacultyPatentCandidate] = {}
        for faculty_record in faculty:
            faculty_name = normalize_candidate_name(faculty_record.name)
            if not faculty_name:
                continue
            for patent in patents:
                for inventor in patent.inventors:
                    if faculty_name != normalize_candidate_name(inventor):
                        continue
                    candidate = self._candidate(
                        faculty_record,
                        patent,
                        inventor,
                    )
                    key = (
                        candidate.faculty_id,
                        candidate.inventor_name,
                        candidate.patent_id,
                    )
                    candidates.setdefault(key, candidate)
        return list(candidates.values())

    @staticmethod
    def _candidate(
        faculty: FacultyRecord,
        patent: PatentRecord,
        inventor: str,
    ) -> FacultyPatentCandidate:
        return FacultyPatentCandidate(
            faculty_id=faculty.faculty_id,
            faculty_name=faculty.name,
            faculty_department=faculty.department,
            inventor_name=inventor,
            application_number=patent.application_number,
            publication_number=patent.publication_number,
            patent_id=patent.patent_id,
            title=patent.title,
            source=patent.source,
            source_url=patent.source_url,
            journal_number=patent.journal_number,
            journal_publication_date=patent.journal_publication_date,
            journal_part=patent.journal_part,
            original_filename=patent.original_filename,
            journal_page_url=patent.journal_page_url,
            file_hash=patent.file_hash,
        )
