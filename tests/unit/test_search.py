"""Tests for local FacultyPatentMatch loading and deterministic search."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from msrit_patent_intelligence.cli import main
from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.patents.repository import PatentJsonRepository
from msrit_patent_intelligence.resolution.matching import (
    FacultyPatentMatch,
    MatchConfidence,
)
from msrit_patent_intelligence.resolution.repository import (
    FacultyPatentMatchJsonRepository,
)
from msrit_patent_intelligence.retrieval.search import (
    FacultyPatentMatchSearch,
    GroundedPatentRetrieval,
    MatchQuery,
    PatentCorpusSearch,
    PatentQuery,
)

# Rebuilt on 2026-11-14 from the compiled copy of the original file (which was
# accidentally overwritten): same tests, same values, same assertions.


def make_match(
    name: str,
    *,
    confidence: MatchConfidence = "MEDIUM",
    title: str | None = "Journal invention",
    application: str = "202600000001",
    publication: str | None = None,
    journal: str | None = "38/2026",
    inventor: str = "Asha Rao",
    applicant: str = "Ramaiah Institute of Technology",
) -> FacultyPatentMatch:
    faculty = FacultyRecord(
        faculty_id=name.casefold().replace(" ", "-"),
        name=name,
        normalized_name=name.casefold(),
        department="Computer Science",
        source_url="https://www.msrit.edu/faculty",
    )
    patent = PatentRecord(
        patent_id=application or "patent-id",
        application_number=application,
        publication_number=publication,
        title=title,
        inventors=[inventor],
        applicants=[applicant],
        source="ipindia_patent_journal",
        source_url="https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal",
        retrieved_at=datetime(2026, 9, 20, tzinfo=timezone.utc),
        journal_number=journal,
        journal_part="II",
        journal_publication_date="18/09/2026",
        journal_page_number=None,
    )
    return FacultyPatentMatch(
        faculty=faculty,
        patent=patent,
        inventor_name=inventor,
        confidence=confidence,
        reason_codes=["NORMALIZED_INVENTOR_NAME"],
        reason="NORMALIZED_INVENTOR_NAME",
    )


def write_matches(path: Path, matches: list[FacultyPatentMatch]) -> None:
    FacultyPatentMatchJsonRepository(path).save(matches)


def test_repository_load_preserves_nested_nullable_and_provenance(tmp_path: Path) -> None:
    original = make_match("Asha Rao")
    path = tmp_path / "matches.json"
    write_matches(path, [original])

    loaded = FacultyPatentMatchJsonRepository(path).load()

    assert loaded == [original]
    assert loaded[0].patent.publication_number is None
    assert loaded[0].patent.journal_number == "38/2026"
    assert loaded[0].patent.journal_page_number is None


def test_repository_load_allows_empty_list(tmp_path: Path) -> None:
    path = tmp_path / "empty.json"
    path.write_text("[]", encoding="utf-8")

    assert FacultyPatentMatchJsonRepository(path).load() == []


def test_repository_load_rejects_malformed_json(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{", encoding="utf-8")

    with pytest.raises(ValueError, match="Invalid JSON"):
        FacultyPatentMatchJsonRepository(path).load()


def test_repository_load_rejects_invalid_record(tmp_path: Path) -> None:
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps([{"confidence": "MEDIUM"}]), encoding="utf-8")

    with pytest.raises(ValueError, match="Invalid faculty patent match"):
        FacultyPatentMatchJsonRepository(path).load()


def test_search_supports_text_fields_and_case_insensitivity() -> None:
    match = make_match("Dr. Asha Rao", title="Solar Battery System")
    search = FacultyPatentMatchSearch()

    assert search.search([match], MatchQuery(faculty="asha rao")) == [match]
    assert search.search([match], MatchQuery(department="computer")) == [match]
    assert search.search([match], MatchQuery(title="BATTERY")) == [match]
    assert search.search([match], MatchQuery(inventor="ASHA")) == [match]
    assert search.search([match], MatchQuery(query="RAMAIAH")) == [match]


def test_search_supports_confidence_identifiers_and_journal_filters() -> None:
    match = make_match(
        "Asha Rao",
        confidence="HIGH",
        application="APP-1",
        publication="PUB-1",
    )
    search = FacultyPatentMatchSearch()

    assert search.search([match], MatchQuery(confidence="HIGH")) == [match]
    assert search.search([match], MatchQuery(application_number="app-1")) == [match]
    assert search.search([match], MatchQuery(publication_number="PUB")) == [match]
    assert search.search([match], MatchQuery(journal_number="38/2026")) == [match]


def test_search_filters_each_confidence_level() -> None:
    matches = [
        make_match("High Faculty", confidence="HIGH", application="high"),
        make_match("Medium Faculty", confidence="MEDIUM", application="medium"),
        make_match("Review Faculty", confidence="REVIEW", application="review"),
    ]
    search = FacultyPatentMatchSearch()

    assert search.search(matches, MatchQuery(confidence="HIGH")) == [matches[0]]
    assert search.search(matches, MatchQuery(confidence="MEDIUM")) == [matches[1]]
    assert search.search(matches, MatchQuery(confidence="REVIEW")) == [matches[2]]


def test_search_combines_filters_with_and_and_preserves_order() -> None:
    first = make_match("First Faculty", application="one")
    second = make_match("Second Faculty", application="two")
    query = MatchQuery(query="invention", department="computer")

    assert FacultyPatentMatchSearch().search([second, first], query) == [second, first]
    assert (
        FacultyPatentMatchSearch().search(
            [first, second],
            MatchQuery(faculty="first", application_number="two"),
        )
        == []
    )


def test_search_does_not_match_null_fields_or_mutate_records() -> None:
    match = make_match("Asha Rao", title=None, publication=None, journal=None)
    before = match.model_dump(mode="json")
    search = FacultyPatentMatchSearch()

    assert search.search([match], MatchQuery(title="null")) == []
    assert search.search([match], MatchQuery(publication_number="none")) == []
    assert search.search([match], MatchQuery(journal_number="none")) == []
    assert match.model_dump(mode="json") == before


def test_search_returns_no_match_and_keeps_provenance() -> None:
    match = make_match("Asha Rao")
    results = FacultyPatentMatchSearch().search(
        [match],
        MatchQuery(query="does-not-exist"),
    )

    assert results == []

    results = FacultyPatentMatchSearch().search(
        [match],
        MatchQuery(faculty="Asha"),
    )

    assert results[0].patent.source == "ipindia_patent_journal"
    assert results[0].patent.journal_part == "II"


def make_patent(
    application: str,
    *,
    inventor: str = "Asha Rao",
    applicant: str = "Ramaiah Institute",
    title: str | None = "Solar Battery System",
    journal: str | None = "38/2026",
    address: str | None = "Bengaluru",
) -> PatentRecord:
    return PatentRecord(
        patent_id=application,
        application_number=application,
        title=title,
        inventors=[inventor],
        applicants=[applicant],
        applicant_address=address,
        source="ipindia_patent_journal",
        source_url="https://example.test/journal",
        retrieved_at=datetime(2026, 9, 20, tzinfo=timezone.utc),
        journal_number=journal,
        journal_part="II" if journal else None,
        journal_publication_date="18/09/2026" if journal else None,
        journal_page_url="https://example.test/page",
        original_filename="journal.pdf",
        file_hash="abc123",
    )


def test_corpus_search_supports_fields_lists_and_and_semantics() -> None:
    first = make_patent("APP-1")
    second = make_patent(
        "APP-2",
        inventor="B Kumar",
        applicant="Other Applicant",
        title="Wind Turbine",
        journal="20/2024",
    )
    search = PatentCorpusSearch()

    assert search.search([first, second], PatentQuery(inventor="ASHA")) == [first]
    assert search.search([first, second], PatentQuery(applicant="OTHER")) == [second]
    assert search.search([first, second], PatentQuery(title="TURBINE")) == [second]
    assert search.search(
        [first, second],
        PatentQuery(application_number="app-2"),
    ) == [second]
    assert search.search([first, second], PatentQuery(journal_number="20/2024")) == [
        second
    ]
    assert search.search(
        [first, second],
        PatentQuery(query="wind", journal_part="II"),
    ) == [second]
    assert search.search(
        [first, second],
        PatentQuery(query="wind", inventor="asha"),
    ) == []


def test_corpus_search_is_null_safe_stable_and_non_mutating() -> None:
    first = make_patent("APP-1", title=None, journal=None, address=None)
    second = make_patent("APP-2", title="Second")
    records = [first, second]
    before = [record.model_dump(mode="json") for record in records]

    assert PatentCorpusSearch().search(records, PatentQuery(title="null")) == []
    assert PatentCorpusSearch().search(records, PatentQuery()) == records
    assert [record.application_number for record in records] == ["APP-1", "APP-2"]
    assert [record.model_dump(mode="json") for record in records] == before


def test_corpus_repository_round_trip_preserves_provenance(tmp_path: Path) -> None:
    path = tmp_path / "corpus.json"
    original = make_patent("APP-1")
    PatentJsonRepository(path).save([original])

    loaded = PatentJsonRepository(path).load()

    assert loaded == [original]
    assert loaded[0].journal_page_url == "https://example.test/page"
    assert loaded[0].file_hash == "abc123"


def test_grounded_retrieval_distinguishes_corpus_hits_from_attribution() -> None:
    matched = make_patent("APP-1")
    unmatched = make_patent("APP-2", inventor="Unknown Inventor")
    relationship = make_match("Asha Rao", application="APP-1", inventor="Asha Rao")

    result = GroundedPatentRetrieval().retrieve_for_faculty(
        [matched, unmatched],
        [relationship],
        patent_query=PatentQuery(applicant="Ramaiah"),
        match_query=MatchQuery(faculty="Asha"),
    )

    assert result.patent_records == [matched, unmatched]
    assert result.faculty_matches == [relationship]
    assert result.unmatched_patent_records == [unmatched]

    unattributed = GroundedPatentRetrieval().retrieve_for_faculty(
        [unmatched],
        [relationship],
    )

    assert unattributed.patent_records == [unmatched]
    assert unattributed.faculty_matches == []
    assert unattributed.unmatched_patent_records == [unmatched]


def test_cli_search_uses_alternate_local_artifact_and_no_network_clients(
    monkeypatch,
    capsys,
    tmp_path: Path,
) -> None:
    path = tmp_path / "matches.json"
    write_matches(path, [make_match("Dr. Asha Rao")])

    def fail(*args, **kwargs):
        raise AssertionError("search must not construct network clients")

    monkeypatch.setattr("msrit_patent_intelligence.cli.PatentHttpClient", fail)
    monkeypatch.setattr("msrit_patent_intelligence.cli.JournalHttpClient", fail)
    monkeypatch.setattr("msrit_patent_intelligence.cli.PatentDiscoverer", fail)
    monkeypatch.setattr(
        "sys.argv",
        [
            "msrit-patent-intelligence",
            "--search-matches",
            "--matches-data",
            str(path),
            "--faculty",
            "asha",
        ],
    )

    main()

    output = capsys.readouterr().out
    assert "Matching records: 1" in output
    assert "MEDIUM" in output
    assert "NORMALIZED_INVENTOR_NAME" in output
    assert "38/2026 (II)" in output
