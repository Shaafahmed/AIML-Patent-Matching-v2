"""Deterministic search over locally persisted faculty-patent matches."""

from collections.abc import Iterable
from dataclasses import dataclass

from ..patents.journal_parser import normalize_person_for_search
from ..patents.models import PatentRecord
from ..resolution.matching import FacultyPatentMatch, MatchConfidence


@dataclass(frozen=True)
class MatchQuery:
    """Supported exact-field and case-insensitive substring filters."""

    query: str | None = None
    faculty: str | None = None
    department: str | None = None
    inventor: str | None = None
    title: str | None = None
    confidence: MatchConfidence | None = None
    application_number: str | None = None
    publication_number: str | None = None
    journal_number: str | None = None


class FacultyPatentMatchSearch:
    """Filter grounded FacultyPatentMatch records without mutation or I/O."""

    def search(
        self,
        matches: Iterable[FacultyPatentMatch],
        query: MatchQuery,
    ) -> list[FacultyPatentMatch]:
        """Return matching records in their original iterable order."""

        return [
            match
            for match in matches
            if self._matches(match, query)
        ]

    @classmethod
    def _matches(
        cls,
        match: FacultyPatentMatch,
        query: MatchQuery,
    ) -> bool:
        conditions = [
            query.query is None
            or cls._contains_any(
                query.query,
                [
                    match.faculty.name,
                    match.faculty.department,
                    match.patent.title,
                    *match.patent.inventors,
                    *match.patent.applicants,
                    match.patent.application_number,
                    match.patent.publication_number,
                    match.patent.patent_number,
                    match.patent.journal_number,
                ],
            ),
            query.faculty is None
            or cls._contains(query.faculty, match.faculty.name),
            query.department is None
            or cls._contains(query.department, match.faculty.department),
            query.inventor is None
            or cls._contains_any(query.inventor, match.patent.inventors),
            query.title is None
            or cls._contains(query.title, match.patent.title),
            query.confidence is None
            or match.confidence == query.confidence,
            query.application_number is None
            or cls._contains(
                query.application_number,
                match.patent.application_number,
            ),
            query.publication_number is None
            or cls._contains(
                query.publication_number,
                match.patent.publication_number,
            ),
            query.journal_number is None
            or cls._contains(
                query.journal_number,
                match.patent.journal_number,
            ),
        ]
        return all(conditions)

    @staticmethod
    def _contains(needle: str, value: str | None) -> bool:
        return value is not None and needle.casefold() in value.casefold()

    @classmethod
    def _contains_any(
        cls,
        needle: str,
        values: Iterable[str | None],
    ) -> bool:
        return any(cls._contains(needle, value) for value in values)


@dataclass(frozen=True)
class PatentQuery:
    """Case-insensitive substring filters over source-backed patent records."""

    query: str | None = None
    inventor: str | None = None
    applicant: str | None = None
    applicant_address: str | None = None
    title: str | None = None
    application_number: str | None = None
    publication_number: str | None = None
    journal_number: str | None = None
    journal_publication_date: str | None = None
    journal_part: str | None = None


class PatentCorpusSearch:
    """Deterministically filter a locally persisted PatentRecord corpus."""

    def search(
        self,
        records: Iterable[PatentRecord],
        query: PatentQuery,
    ) -> list[PatentRecord]:
        """Return records in input order without mutating stored models."""

        return [record for record in records if self._matches(record, query)]

    @classmethod
    def _matches(cls, record: PatentRecord, query: PatentQuery) -> bool:
        conditions = [
            query.query is None
            or cls._contains_any(query.query, cls._all_text(record)),
            query.inventor is None
            or cls._matches_inventor(query.inventor, record.inventors),
            query.applicant is None
            or cls._contains_any(query.applicant, record.applicants),
            query.applicant_address is None
            or cls._contains(query.applicant_address, record.applicant_address),
            query.title is None or cls._contains(query.title, record.title),
            query.application_number is None
            or cls._contains(query.application_number, record.application_number),
            query.publication_number is None
            or cls._contains(query.publication_number, record.publication_number),
            query.journal_number is None
            or cls._contains(query.journal_number, record.journal_number),
            query.journal_publication_date is None
            or cls._contains(
                query.journal_publication_date,
                record.journal_publication_date,
            ),
            query.journal_part is None
            or cls._contains(query.journal_part, record.journal_part),
        ]
        return all(conditions)

    @staticmethod
    def _matches_inventor(needle: str, inventors: Iterable[str]) -> bool:
        query_tokens = set(normalize_person_for_search(needle).split())
        return bool(query_tokens) and any(
            query_tokens.issubset(
                set(normalize_person_for_search(inventor).split())
            )
            for inventor in inventors
        )

    @staticmethod
    def _all_text(record: PatentRecord) -> list[str | None]:
        return [
            record.title,
            *record.inventors,
            *record.applicants,
            record.applicant_address,
            record.application_number,
            record.publication_number,
            record.patent_number,
            record.journal_number,
            record.journal_publication_date,
            record.journal_part,
        ]

    @staticmethod
    def _contains(needle: str, value: str | None) -> bool:
        return value is not None and needle.casefold() in value.casefold()

    @classmethod
    def _contains_any(
        cls,
        needle: str,
        values: Iterable[str | None],
    ) -> bool:
        return any(cls._contains(needle, value) for value in values)


@dataclass(frozen=True)
class FacultyRetrievalResult:
    """Separate corpus discovery from persisted deterministic attribution."""

    patent_records: list[PatentRecord]
    faculty_matches: list[FacultyPatentMatch]
    unmatched_patent_records: list[PatentRecord]


class GroundedPatentRetrieval:
    """Coordinate independent corpus and faculty-evidence retrieval services."""

    def __init__(
        self,
        *,
        patent_search: PatentCorpusSearch | None = None,
        match_search: FacultyPatentMatchSearch | None = None,
    ) -> None:
        self.patent_search = patent_search or PatentCorpusSearch()
        self.match_search = match_search or FacultyPatentMatchSearch()

    def search_patents(
        self,
        records: Iterable[PatentRecord],
        query: PatentQuery,
    ) -> list[PatentRecord]:
        return self.patent_search.search(records, query)

    def search_faculty_matches(
        self,
        matches: Iterable[FacultyPatentMatch],
        query: MatchQuery,
    ) -> list[FacultyPatentMatch]:
        return self.match_search.search(matches, query)

    def retrieve_for_faculty(
        self,
        records: Iterable[PatentRecord],
        matches: Iterable[FacultyPatentMatch],
        *,
        patent_query: PatentQuery | None = None,
        match_query: MatchQuery | None = None,
    ) -> FacultyRetrievalResult:
        """Return corpus hits and separate persisted attribution evidence."""

        patent_records = self.search_patents(
            records,
            patent_query or PatentQuery(),
        )
        faculty_matches = self.search_faculty_matches(
            matches,
            match_query or MatchQuery(),
        )
        corpus_ids = {record.patent_id for record in patent_records}
        faculty_matches = [
            match for match in faculty_matches if match.patent.patent_id in corpus_ids
        ]
        matched_ids = {match.patent.patent_id for match in faculty_matches}
        unmatched = [
            record for record in patent_records if record.patent_id not in matched_ids
        ]
        return FacultyRetrievalResult(
            patent_records=patent_records,
            faculty_matches=faculty_matches,
            unmatched_patent_records=unmatched,
        )
