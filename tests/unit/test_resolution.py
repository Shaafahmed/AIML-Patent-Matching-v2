"""Tests for evidence-based faculty-inventor resolution."""

from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.patents.candidate_generation import (
    FacultyPatentCandidate,
)
from msrit_patent_intelligence.resolution.models import ResolutionEvidence
from msrit_patent_intelligence.resolution.resolver import FacultyPatentResolver

FACULTY = FacultyRecord(
    faculty_id="faculty-1",
    name="Dr. G. M. Madhu",
    normalized_name="g m madhu",
    department="chemical-engineering",
    source_url="https://www.msrit.edu/department/faculty.html?dept=chemical-engineering.html",
    email="madhu@msrit.edu",
)

CANDIDATE = FacultyPatentCandidate(
    faculty_id=FACULTY.faculty_id,
    faculty_name=FACULTY.name,
    faculty_department=FACULTY.department,
    inventor_name="G M, Madhu",
    application_number="202647103414",
    patent_id="202647103414",
    title="SENSOR SYSTEM FOR MEASURING PARTIAL DISCHARGE",
    source="ipindia_patent_journal",
    source_url="https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal",
    journal_number="38/2026",
    journal_publication_date="18/09/2026",
    journal_part="II",
    original_filename="Official Journal (38-2026) 2nd docx.pdf",
    journal_page_url="https://search.ipindia.gov.in/IPOJournal/Journal/Patent",
    file_hash="journal-hash",
)


def test_name_only_remains_candidate_unverified() -> None:
    result = FacultyPatentResolver().resolve(CANDIDATE, FACULTY)

    assert result.resolution_status == "candidate_unverified"
    assert len(result.evidence) == 1
    assert result.evidence[0].evidence_type == "name_match"
    assert "no independent identity evidence" in result.reason
    assert result.journal_number == "38/2026"
    assert result.file_hash == "journal-hash"


def test_strong_specific_independent_evidence_can_verify() -> None:
    evidence = ResolutionEvidence(
        evidence_type="inventor_address",
        value=(
            "Inventor address explicitly lists MSRIT chemical engineering "
            "department."
        ),
        strength="strong",
        source="ipindia_patent_journal",
        source_url=CANDIDATE.source_url,
    )

    result = FacultyPatentResolver().resolve(
        CANDIDATE,
        FACULTY,
        independent_evidence=[evidence],
    )

    assert result.resolution_status == "verified"
    assert result.evidence[-1] == evidence


def test_conflicting_evidence_is_ambiguous() -> None:
    evidence = ResolutionEvidence(
        evidence_type="applicant_information",
        value="Applicant identifies a different person with the same name.",
        strength="conflicting",
        source="ipindia_patent_journal",
        source_url=CANDIDATE.source_url,
    )

    result = FacultyPatentResolver().resolve(
        CANDIDATE,
        FACULTY,
        independent_evidence=[evidence],
    )

    assert result.resolution_status == "ambiguous"


def test_clear_external_different_identity_is_rejected() -> None:
    evidence = ResolutionEvidence(
        evidence_type="external_public_affiliation",
        value=(
            "Public source identifies the inventor as a different institution "
            "member."
        ),
        strength="conflicting",
        source="approved_public_source",
        source_url="https://example.edu/public-profile",
    )

    result = FacultyPatentResolver().resolve(
        CANDIDATE,
        FACULTY,
        independent_evidence=[evidence],
    )

    assert result.resolution_status == "rejected"


def test_resolution_is_deterministic_and_provenance_is_preserved() -> None:
    resolver = FacultyPatentResolver()
    first = resolver.resolve(CANDIDATE, FACULTY)
    second = resolver.resolve(CANDIDATE, FACULTY)

    assert first == second
    assert first.faculty_source_url == FACULTY.source_url
    assert first.patent_source_url == CANDIDATE.source_url
    assert first.journal_page_url == CANDIDATE.journal_page_url
    assert first.resolution_status == "candidate_unverified"
