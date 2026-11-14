"""Tests for deterministic faculty-inventor candidate generation."""

from datetime import datetime, timezone
from pathlib import Path

from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.patents.candidate_generation import (
    FacultyPatentCandidateGenerator,
    normalize_candidate_name,
)
from msrit_patent_intelligence.patents.models import PatentRecord


def faculty(name: str, identifier: str = "faculty-1") -> FacultyRecord:
    return FacultyRecord(
        faculty_id=identifier,
        name=name,
        normalized_name=normalize_candidate_name(name),
        department="aerospace",
        source_url="https://www.msrit.edu/department/faculty.html?dept=aerospace.html",
    )


def patent(inventors: list[str], identifier: str = "202699000111") -> PatentRecord:
    return PatentRecord(
        patent_id=identifier,
        application_number=identifier,
        title="Test invention",
        inventors=inventors,
        source="ipindia_patent_journal",
        source_url="https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal",
        retrieved_at=datetime(2026, 9, 20, tzinfo=timezone.utc),
        journal_number="38/2026",
        journal_publication_date="18/09/2026",
        journal_part="II",
        original_filename="journal-part-ii.pdf",
        journal_page_url="https://search.ipindia.gov.in/IPOJournal/Journal/Patent",
        file_hash="fixture-hash",
    )


def test_name_normalization_preserves_meaningful_initials() -> None:
    assert normalize_candidate_name("Dr. Ahmed Khan") == "ahmed khan"
    assert normalize_candidate_name("AHMED-KHAN") == "ahmed khan"
    assert normalize_candidate_name("J. R. Pothnis") == "j r pothnis"
    assert normalize_candidate_name("Jayaram R. Pothnis") == "jayaram r pothnis"
    assert normalize_candidate_name("李伟") == "李伟"


def test_exact_normalized_match_generates_candidate() -> None:
    candidates = FacultyPatentCandidateGenerator().generate(
        [faculty("DR. JAYARAM R. POTHNIS")],
        [patent(["DR. JAYARAM R. POTHNIS"])],
    )

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.match_method == "normalized_exact"
    assert candidate.match_score == 1.0
    assert candidate.association_status == "candidate_unverified"
    assert candidate.faculty_name == "DR. JAYARAM R. POTHNIS"
    assert candidate.inventor_name == "DR. JAYARAM R. POTHNIS"


def test_punctuation_and_case_match() -> None:
    candidates = FacultyPatentCandidateGenerator().generate(
        [faculty("INAMUL HASAN")],
        [patent(["Inamul-HASAN"])],
    )

    assert len(candidates) == 1


def test_non_match_and_initial_variation_do_not_generate_candidates() -> None:
    candidates = FacultyPatentCandidateGenerator().generate(
        [faculty("Ahmed Khan")],
        [patent(["Completely Different Person"]), patent(["A. Khan"])],
    )

    assert candidates == []


def test_unicode_and_multiple_inventors_match() -> None:
    candidates = FacultyPatentCandidateGenerator().generate(
        [faculty("李伟", "faculty-unicode")],
        [patent(["Other Inventor", "李伟"], "202699000222")],
    )

    assert len(candidates) == 1
    assert candidates[0].inventor_name == "李伟"


def test_provenance_is_copied_without_verification() -> None:
    candidates = FacultyPatentCandidateGenerator().generate(
        [faculty("Ahmed Khan")],
        [patent(["AHMED KHAN"])],
    )

    candidate = candidates[0]
    assert candidate.journal_number == "38/2026"
    assert candidate.journal_part == "II"
    assert candidate.journal_page_url == (
        "https://search.ipindia.gov.in/IPOJournal/Journal/Patent"
    )
    assert candidate.source_url.endswith("ViewJournal")
    assert candidate.file_hash == "fixture-hash"
    assert candidate.association_status == "candidate_unverified"


def test_duplicate_inputs_are_deduplicated() -> None:
    faculty_record = faculty("Ahmed Khan")
    patent_record = patent(["AHMED KHAN"])
    candidates = FacultyPatentCandidateGenerator().generate(
        [faculty_record, faculty_record],
        [patent_record, patent_record],
    )

    assert len(candidates) == 1


def test_real_journal_and_faculty_dataset_counts() -> None:
    import json

    from msrit_patent_intelligence.patents.journal_parser import PartIIParser

    root = Path(__file__).parents[2]
    faculty_records = [
        FacultyRecord.model_validate(item)
        for item in json.loads(
            (root / "data/raw/faculty.json").read_text(encoding="utf-8")
        )
    ]
    patent_text = (root / "tests/fixtures/journal_part_ii.txt").read_text(
        encoding="utf-8"
    )
    patents, skipped = PartIIParser().parse(
        patent_text,
        journal_number="38/2026",
        publication_date="18/09/2026",
        part_number="II",
        original_filename="journal-part-ii.pdf",
        source_url="https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal",
        retrieved_at=datetime(2026, 9, 20, tzinfo=timezone.utc),
        file_hash="fixture-hash",
    )
    candidates = FacultyPatentCandidateGenerator().generate(
        faculty_records,
        patents,
    )

    assert len(faculty_records) == 388
    assert len(patents) == 1146
    assert skipped == 0
    assert len({record.application_number for record in patents}) == 1146
    assert all(
        candidate.association_status == "candidate_unverified"
        for candidate in candidates
    )
