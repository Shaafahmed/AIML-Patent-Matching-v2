"""High-level patent discovery workflow."""

import logging
from collections.abc import Iterable
from pathlib import Path

import httpx

from ..discovery.models import FacultyRecord
from .models import PatentRecord
from .repository import PatentJsonRepository
from .sources import CaptchaRequired, PatentSource, SourceUnavailable

logger = logging.getLogger(__name__)


class PatentDiscoverer:
    """Search public sources and retain only source-backed candidates."""

    def __init__(self, source: PatentSource) -> None:
        self.source = source
        self.last_raw_count = 0
        self.last_normalized_count = 0
        self.last_duplicate_count = 0
        self.last_limitation: str | None = None

    def search_by_inventor(self, name: str) -> list[PatentRecord]:
        """Search by name and deduplicate stable patent identifiers."""

        try:
            raw_records = self.source.search_by_inventor(name)
        except CaptchaRequired as error:
            self.last_limitation = str(error)
            logger.warning("Patent source limitation: %s", error)
            return []
        except SourceUnavailable as error:
            self.last_limitation = str(error)
            logger.warning("Patent source unavailable: %s", error)
            return []
        except httpx.HTTPError as error:
            self.last_limitation = f"HTTP failure while searching {name}: {error}"
            logger.error("Patent source request failed for %s: %s", name, error)
            return []
        self.last_raw_count = len(raw_records)
        unique: dict[str, PatentRecord] = {}
        for record in raw_records:
            unique.setdefault(self._deduplication_key(record), record)
        records = list(unique.values())
        self.last_normalized_count = len(records)
        self.last_duplicate_count = len(raw_records) - len(records)
        return records

    def discover_for_faculty(self, faculty: FacultyRecord) -> list[PatentRecord]:
        """Search for a faculty name without asserting identity or affiliation."""

        records = self.search_by_inventor(faculty.name)
        return [
            record.model_copy(update={"candidate_faculty_name": faculty.name})
            for record in records
        ]

    def discover_for_faculty_members(
        self,
        faculty_members: Iterable[FacultyRecord],
        *,
        output_path: Path | None = None,
    ) -> list[PatentRecord]:
        """Search a bounded faculty iterable and optionally persist candidates."""

        records: list[PatentRecord] = []
        for faculty in faculty_members:
            records.extend(self.discover_for_faculty(faculty))
        unique: dict[str, PatentRecord] = {}
        for record in records:
            unique.setdefault(self._deduplication_key(record), record)
        result = list(unique.values())
        if output_path is not None:
            PatentJsonRepository(output_path).save(result)
        return result

    @staticmethod
    def _deduplication_key(record: PatentRecord) -> str:
        return (
            record.application_number
            or record.publication_number
            or record.patent_number
            or record.patent_id
        ).lower()
