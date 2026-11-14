"""Tests for the faculty search command."""

from pathlib import Path

from test_export import _faculty_file, _patent, _seed_db

from msrit_patent_intelligence import __main__ as main_module
from msrit_patent_intelligence.search import format_hits, name_matches, search


def test_name_matching_tolerates_titles_initials_and_typos() -> None:
    assert name_matches("Dr. S. Rajarajeshwari", "Dr. S. Rajarajeswari")
    assert name_matches("shilpa chaudhari", "Dr. Shilpa Shashikant Chaudhari")
    assert name_matches("ABIN", "DR. ABIN KRISHNAN")
    assert not name_matches("Asha Sharma", "Dr. Asha M Nair")
    assert not name_matches("S. R.", "Dr. S. Rajarajeswari")  # initials only: no search


def _store(tmp_path: Path) -> tuple[Path, Path]:
    records = [
        _patent("202611000001", ["Ravi Kumar", "Abin Krishnan"], None),
        _patent("202611000002", ["Abin Krishnan"], None),
    ]
    records[1].filing_date = "01/01/2027"
    return _seed_db(tmp_path / "patents.db", records), _faculty_file(tmp_path)


def test_search_lists_patents_newest_first(tmp_path: Path) -> None:
    db, faculty = _store(tmp_path)

    hits = search("abin krishnan", db, faculty)

    assert [hit.faculty.faculty_id for hit in hits] == ["faculty-abin"]
    assert [m.patent.application_number for m in hits[0].matches] == [
        "202611000002",
        "202611000001",
    ]
    text = format_hits("abin krishnan", hits)
    assert "Patents: 2" in text
    assert "Included because: MSRIT named as applicant" in text


def test_search_reports_faculty_with_no_patents_and_unknown_names(tmp_path: Path) -> None:
    db, faculty = _store(tmp_path)

    hits = search("Priya", db, faculty)
    assert len(hits) == 1 and hits[0].matches == []
    assert "Patents: 0" in format_hits("Priya", hits)
    assert "No current MSRIT faculty member" in format_hits("Zed", search("Zed", db, faculty))


def test_search_command_prints_report(tmp_path: Path, capsys) -> None:
    db, faculty = _store(tmp_path)

    main_module.main(["search", "Abin", "--db", str(db), "--faculty", str(faculty)])

    assert "DR. ABIN KRISHNAN" in capsys.readouterr().out
