"""Tests for the journal-only CLI orchestration."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from msrit_patent_intelligence import cli
from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.patents.journal_client import JournalIssuePart
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.patents.repository import PatentJsonRepository
from msrit_patent_intelligence.resolution.matching import FacultyPatentMatch
from msrit_patent_intelligence.resolution.repository import (
    FacultyPatentMatchJsonRepository,
)


class FakeJournalSource:
    last_duplicate_count = 1
    last_skipped_count = 0

    def __init__(self, records: list[PatentRecord]) -> None:
        self.records = records

    def download_issue(self, issue, *, output_dir: Path):
        return object()

    def parse_part_ii(self, downloaded) -> list[PatentRecord]:
        return self.records


class MultiIssueSource(FakeJournalSource):
    def __init__(self, records_by_issue: dict[str, list[PatentRecord]]) -> None:
        super().__init__([])
        self.records_by_issue = records_by_issue
        self.current_issue = ""

    def download_issue(self, issue, *, output_dir: Path):
        self.current_issue = issue.journal_number
        return object()

    def parse_part_ii(self, downloaded) -> list[PatentRecord]:
        self.last_duplicate_count = 0
        self.last_skipped_count = 0
        return self.records_by_issue[self.current_issue]


def faculty(name: str, identifier: str) -> FacultyRecord:
    return FacultyRecord(
        faculty_id=identifier,
        name=name,
        normalized_name=name.casefold(),
        department="cse",
        source_url="https://www.msrit.edu/faculty",
    )


def patent(inventors: list[str], identifier: str) -> PatentRecord:
    return PatentRecord(
        patent_id=identifier,
        application_number=identifier,
        title="Journal invention",
        inventors=inventors,
        source="ipindia_patent_journal",
        source_url="https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal",
        retrieved_at=datetime(2026, 9, 20, tzinfo=timezone.utc),
        journal_number="38/2026",
        journal_publication_date="18/09/2026",
        journal_part="II",
        journal_page_number=None,
    )


def match_for_cli(
    record: PatentRecord,
    name: str = "Dr. Asha Rao",
    confidence: str = "HIGH",
) -> FacultyPatentMatch:
    faculty_record = faculty(name, name.casefold().replace(" ", "-"))
    return FacultyPatentMatch(
        faculty=faculty_record,
        patent=record,
        inventor_name=record.inventors[0],
        confidence=confidence,  # type: ignore[arg-type]
        reason_codes=["INSTITUTION_MATCH"]
        if confidence == "HIGH"
        else ["NORMALIZED_INVENTOR_NAME"],
        reason="test evidence",
    )


def test_run_journal_matching_persists_matches_and_summary(tmp_path: Path) -> None:
    faculty_path = tmp_path / "faculty.json"
    faculty_path.write_text(
        json.dumps(
            [
                faculty("Asha Rao", "asha").model_dump(mode="json"),
                faculty("Unmatched Faculty", "unmatched").model_dump(mode="json"),
            ]
        ),
        encoding="utf-8",
    )
    output_path = tmp_path / "faculty_patent_matches.json"
    source = FakeJournalSource(
        [
            patent(["Asha Rao", "B Kumar"], "one"),
            patent(["Asha Rao"], "one"),
        ]
    )

    summary = cli.run_journal_matching(
        faculty_path=faculty_path,
        output_path=output_path,
        journal_pdf_dir=tmp_path / "journal",
        source=source,
    )

    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert summary == {
        "faculty_records_loaded": 2,
        "journal_records_parsed": 2,
        "duplicate_records_removed": 1,
        "matches": 1,
        "high_matches": 0,
        "medium_matches": 1,
        "review_matches": 0,
        "unmatched_faculty_records": 1,
        "skipped_journal_records": 0,
    }
    assert len(saved) == 1
    assert saved[0]["patent"]["journal_number"] == "38/2026"
    assert saved[0]["patent"]["journal_page_number"] is None


def _write_qa_artifacts(
    tmp_path: Path,
    records: list[PatentRecord],
    matches: list[FacultyPatentMatch],
) -> tuple[Path, Path]:
    patent_path = tmp_path / "corpus.json"
    match_path = tmp_path / "matches.json"
    PatentJsonRepository(patent_path).save(records)
    FacultyPatentMatchJsonRepository(match_path).save(matches)
    return patent_path, match_path


def test_ask_cli_renders_grounded_high_citation(
    monkeypatch,
    capsys,
    tmp_path: Path,
) -> None:
    record = patent(["Asha Rao"], "APP-HIGH")
    patent_path, match_path = _write_qa_artifacts(
        tmp_path,
        [record],
        [match_for_cli(record)],
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "msrit-patent-intelligence",
            "--ask",
            "What evidence supports the Dr. Asha Rao attribution?",
            "--patent-data",
            str(patent_path),
            "--matches-data",
            str(match_path),
        ],
    )

    cli.main()

    output = capsys.readouterr().out
    assert "strong journal-supported institutional evidence" in output
    assert "[APP-HIGH]" in output
    assert "Confidence: HIGH" in output
    assert "Source URL:" in output
    assert output.count("[APP-HIGH]") == 1


def test_ask_cli_renders_unattributed_and_empty_cases(
    monkeypatch,
    capsys,
    tmp_path: Path,
) -> None:
    record = patent(["Unattributed Inventor"], "APP-UNATTRIBUTED")
    patent_path, match_path = _write_qa_artifacts(tmp_path, [record], [])
    monkeypatch.setattr(
        "sys.argv",
        [
            "msrit-patent-intelligence",
            "--ask",
            "What patents were found but could not be attributed to MSRIT faculty?",
            "--patent-data",
            str(patent_path),
            "--matches-data",
            str(match_path),
        ],
    )
    cli.main()
    output = capsys.readouterr().out
    assert "faculty attribution was not established" in output
    assert "[APP-UNATTRIBUTED]" in output

    monkeypatch.setattr(
        "sys.argv",
        [
            "msrit-patent-intelligence",
            "--ask",
            "What is the title of application 999999999999?",
            "--patent-data",
            str(patent_path),
            "--matches-data",
            str(match_path),
        ],
    )
    cli.main()
    output = capsys.readouterr().out
    assert "no supporting record was found" in output


def test_ask_cli_rejects_blank_question(
    monkeypatch,
    tmp_path: Path,
) -> None:
    record = patent(["Asha Rao"], "APP-FAIL")
    patent_path, match_path = _write_qa_artifacts(tmp_path, [record], [])
    monkeypatch.setattr(
        "sys.argv",
        [
            "msrit-patent-intelligence",
            "--ask",
            " ",
            "--patent-data",
            str(patent_path),
            "--matches-data",
            str(match_path),
        ],
    )
    with pytest.raises(SystemExit):
        cli.main()


def test_ambiguous_names_are_review_and_non_matches_are_not_created(
    tmp_path: Path,
) -> None:
    faculty_path = tmp_path / "faculty.json"
    faculty_path.write_text(
        json.dumps(
            [
                faculty("Asha Rao", "one").model_dump(mode="json"),
                faculty("Asha-Rao", "two").model_dump(mode="json"),
            ]
        ),
        encoding="utf-8",
    )
    output_path = tmp_path / "matches.json"

    summary = cli.run_journal_matching(
        faculty_path=faculty_path,
        output_path=output_path,
        journal_pdf_dir=tmp_path,
        source=FakeJournalSource(
            [patent(["Asha Rao", "Different Person"], "one")]
        ),
    )

    assert summary["matches"] == 2
    assert summary["high_matches"] == 0
    assert summary["review_matches"] == 2
    assert {
        item["confidence"]
        for item in json.loads(output_path.read_text(encoding="utf-8"))
    } == {"REVIEW"}


def test_match_journal_cli_does_not_invoke_generic_patent_discovery(
    monkeypatch,
    capsys,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        cli,
        "PatentDiscoverer",
        lambda source: (_ for _ in ()).throw(
            AssertionError("generic patent discovery must not be called")
        ),
    )
    monkeypatch.setattr(cli, "IPIndiaJournalSource", lambda client: object())
    monkeypatch.setattr(
        cli,
        "run_journal_matching",
        lambda **kwargs: {
            "faculty_records_loaded": 1,
            "journal_records_parsed": 2,
            "duplicate_records_removed": 1,
            "matches": 1,
            "high_matches": 1,
            "medium_matches": 0,
            "review_matches": 0,
            "unmatched_faculty_records": 0,
            "skipped_journal_records": 0,
        },
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "msrit-patent-intelligence",
            "--match-journal",
            "--journal-output",
            str(tmp_path / "matches.json"),
        ],
    )

    cli.main()

    output = capsys.readouterr().out
    assert "Faculty records loaded: 1" in output
    assert "Journal records parsed: 2" in output
    assert "Duplicate records removed: 1" in output
    assert "HIGH matches: 1" in output
    assert "MEDIUM matches: 0" in output
    assert "REVIEW matches: 0" in output


def test_match_journal_cli_wires_journal_http_client(
    monkeypatch,
    tmp_path: Path,
) -> None:
    captured_clients: list[object] = []
    captured_sources: list[object] = []

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            captured_clients.append(self)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback) -> None:
            pass

    monkeypatch.setattr(cli, "JournalHttpClient", FakeClient)

    def fake_source(client) -> object:
        captured_sources.append(client)
        return object()

    monkeypatch.setattr(cli, "IPIndiaJournalSource", fake_source)

    def fake_run(**kwargs):
        assert kwargs["source"] is not None
        return {
            "faculty_records_loaded": 0,
            "journal_records_parsed": 0,
            "duplicate_records_removed": 0,
            "matches": 0,
            "high_matches": 0,
            "medium_matches": 0,
            "review_matches": 0,
            "unmatched_faculty_records": 0,
            "skipped_journal_records": 0,
        }

    monkeypatch.setattr(cli, "run_journal_matching", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "msrit-patent-intelligence",
            "--match-journal",
            "--journal-output",
            str(tmp_path / "matches.json"),
        ],
    )

    cli.main()

    assert len(captured_clients) == 1
    assert captured_sources == captured_clients


def test_run_journal_matchings_combines_issues_and_deduplicates(
    tmp_path: Path,
) -> None:
    faculty_path = tmp_path / "faculty.json"
    faculty_path.write_text(
        json.dumps([faculty("Asha Rao", "asha").model_dump(mode="json")]),
        encoding="utf-8",
    )
    first = patent(["Asha Rao"], "same")
    second = patent(["Asha Rao"], "different")
    first = first.model_copy(
        update={"journal_number": "38/2026", "original_filename": "38.pdf"}
    )
    second = second.model_copy(
        update={"journal_number": "39/2025", "original_filename": "39.pdf"}
    )
    source = MultiIssueSource(
        {"38/2026": [first], "39/2025": [first, second]}
    )

    summary = cli.run_journal_matchings(
        faculty_path=faculty_path,
        output_path=tmp_path / "matches.json",
        journal_pdf_dir=tmp_path,
        source=source,
        issues=[
            JournalIssuePart("38/2026", "18/09/2026", "II", "38.pdf"),
            JournalIssuePart("39/2025", "26/09/2025", "II", "39.pdf"),
        ],
    )

    assert summary["issues_processed"] == 2
    assert summary["journal_records_parsed"] == 3
    assert summary["cross_issue_duplicates_removed"] == 1
    assert summary["matches"] == 2


def test_run_journal_matchings_preserves_different_records_and_conflicts_fail(
    tmp_path: Path,
) -> None:
    faculty_path = tmp_path / "faculty.json"
    faculty_path.write_text("[]", encoding="utf-8")
    conflicting = patent(["Asha Rao"], "same").model_copy(
        update={"title": "Conflicting title"}
    )
    with pytest.raises(ValueError, match="Conflicting duplicate"):
        cli.run_journal_matchings(
            faculty_path=faculty_path,
            output_path=tmp_path / "matches.json",
            journal_pdf_dir=tmp_path,
            source=MultiIssueSource(
                {"38/2026": [patent(["Asha Rao"], "same"), conflicting]}
            ),
            issues=[
                JournalIssuePart("38/2026", "18/09/2026", "II", "38.pdf")
            ],
        )


def test_match_journals_cli_accepts_multiple_explicit_issues(
    monkeypatch,
    capsys,
    tmp_path: Path,
) -> None:
    captured: list[list[JournalIssuePart]] = []

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback) -> None:
            pass

        def get_journal_page(self):
            return "<html></html>", 200

    issues = [
        JournalIssuePart("38/2026", "18/09/2026", "II", "38.pdf"),
        JournalIssuePart("40/2025", "03/10/2025", "II", "40.pdf"),
    ]
    monkeypatch.setattr(cli, "JournalHttpClient", FakeClient)
    monkeypatch.setattr(cli, "resolve_journal_issues", lambda page, numbers: issues)

    def fake_run(**kwargs):
        captured.append(kwargs["issues"])
        return {
            "issues_requested": 2,
            "issues_processed": 2,
            "issues_failed": 0,
            "per_issue": [],
            "journal_records_parsed": 0,
            "cross_issue_duplicates_removed": 0,
            "matches": 0,
            "high_matches": 0,
            "medium_matches": 0,
            "review_matches": 0,
            "unmatched_faculty_records": 1,
            "skipped_journal_records": 0,
        }

    monkeypatch.setattr(cli, "run_journal_matchings", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "msrit-patent-intelligence",
            "--match-journals",
            "--journal",
            "38/2026",
            "--journal",
            "40/2025",
            "--journal-output",
            str(tmp_path / "matches.json"),
        ],
    )

    cli.main()

    assert captured == [issues]
    assert "Issues requested: 2" in capsys.readouterr().out
