"""Tests for the `patents` command: listing patents with the MSRIT faculty involved."""

from pathlib import Path

import pytest
from test_export import _faculty_file, _patent, _seed_db

from msrit_patent_intelligence import __main__ as main_module
from msrit_patent_intelligence.listing import (
    UnknownDepartmentError,
    format_listing,
    list_patents,
    resolve_departments,
)


def _store(tmp_path: Path) -> tuple[Path, Path]:
    # Faculty fixture: DR. ABIN KRISHNAN (aerospace) and Priya Shetty (cse).
    records = [
        _patent("202611000001", ["Priya Shetty", "Student One", "Abin Krishnan"], None),
        _patent("202611000002", ["Abin Krishnan"], None),
        _patent("202611000003", ["Nobody Here"], None),
    ]
    records[1].filing_date = "01/01/2027"
    return _seed_db(tmp_path / "patents.db", records), _faculty_file(tmp_path)


def test_all_patents_newest_first_including_unmatched(tmp_path: Path) -> None:
    db, faculty = _store(tmp_path)

    result = list_patents(db, faculty)

    assert [item.patent.application_number for item in result.listings][0] == "202611000002"
    assert len(result.listings) == 3
    text = format_listing(result)
    assert "3 MSRIT patents (all departments)" in text
    assert "none of the current faculty" in text


def test_department_filter_keeps_patents_and_shows_every_msrit_inventor(tmp_path: Path) -> None:
    db, faculty = _store(tmp_path)

    result = list_patents(db, faculty, "CSE")

    assert result.departments == ["cse"]
    assert [item.patent.application_number for item in result.listings] == ["202611000001"]
    # Both MSRIT faculty on the patent are listed, in inventor order, not only the cse one.
    names = [m.faculty.name for m in result.listings[0].matches]
    assert names == ["Priya Shetty", "DR. ABIN KRISHNAN"]
    text = format_listing(result)
    assert "inventor 1 of 3" in text and "inventor 3 of 3" in text


def test_exact_code_beats_partial_and_partial_matches_several() -> None:
    available = ["chemical-engineering", "chemistry", "cse", "cse_ai_ml"]

    assert resolve_departments("cse", available) == ["cse"]
    assert resolve_departments("chem", available) == ["chemical-engineering", "chemistry"]
    assert resolve_departments("xyz", available) == []


def test_unknown_department_lists_available_ones(tmp_path: Path) -> None:
    db, faculty = _store(tmp_path)

    with pytest.raises(UnknownDepartmentError) as error:
        list_patents(db, faculty, "xyz")
    assert set(error.value.available) == {"aerospace", "cse"}


def test_patents_command_prints_listing_and_rejects_unknown_department(
    tmp_path: Path, capsys
) -> None:
    db, faculty = _store(tmp_path)
    paths = ["--db", str(db), "--faculty", str(faculty)]

    main_module.main(["patents", "--department", "aerospace", *paths])
    out = capsys.readouterr().out
    assert "2 MSRIT patents with faculty from aerospace" in out
    assert "DR. ABIN KRISHNAN" in out

    with pytest.raises(SystemExit, match="Departments with patents"):
        main_module.main(["patents", "--dept", "xyz", *paths])
