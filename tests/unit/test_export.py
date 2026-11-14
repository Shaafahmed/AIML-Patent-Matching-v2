"""Tests for the Excel exporter against a temporary SQLite store and faculty file."""

import json
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest
from openpyxl.worksheet.worksheet import Worksheet

from msrit_patent_intelligence.export import export_workbook
from msrit_patent_intelligence.export.excel import technology_area
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.storage.db import connect

SHEET_HEADERS = {
    "Faculty": [
        "Faculty_ID",
        "Faculty_Name",
        "Designation",
        "Department",
        "Institution",
        "Institutional_Email",
        "Faculty_Profile_URL",
        "ORCID_or_Scholar_ID",
        "Employment_Status",
    ],
    "Patents": [
        "Patent_ID",
        "Patent_Title",
        "Abstract",
        "Application_Number",
        "Publication_Number",
        "Patent_Number",
        "Filing_Date",
        "Publication_Date",
        "Grant_Date",
        "Patent_Status",
        "Patent_Type",
        "Jurisdiction",
        "Applicant_or_Assignee",
        "Inventor_Names",
        "Technology_Area",
        "Official_Source_URL",
        "Verification_Status",
        "Last_Verified_Date",
    ],
    "Faculty_Patent": [
        "Faculty_ID",
        "Patent_ID",
        "Inventor_Role",
        "Inventor_Order",
        "Contribution_or_Notes",
        "Evidence_URL",
    ],
}


def _faculty_file(tmp_path: Path) -> Path:
    records = [
        {
            "faculty_id": "faculty-abin",
            "name": "DR. ABIN KRISHNAN",
            "normalized_name": "abin krishnan",
            "designation": "Assistant Professor",
            "department": "aerospace",
            "profile_url": "https://www.msrit.edu/faculty-abin",
            "email": "abin.krishnan@msrit.edu",
            "source_url": "https://www.msrit.edu/faculty",
        },
        {
            "faculty_id": "faculty-priya",
            "name": "Priya Shetty",
            "normalized_name": "priya shetty",
            "department": "cse",
            "source_url": "https://www.msrit.edu/faculty",
        },
    ]
    path = tmp_path / "faculty.json"
    path.write_text(json.dumps(records), encoding="utf-8")
    return path


def _patent(application: str, inventors: list[str], classification: str | None) -> PatentRecord:
    return PatentRecord(
        patent_id=application,
        application_number=application,
        title=f"Invention {application}",
        abstract="An abstract.",
        inventors=inventors,
        applicants=["M S Ramaiah Institute of Technology"],
        source="ipindia_patent_journal",
        source_url="https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal",
        classification=classification,
        filing_date="18/09/2026",
        journal_number="38/2026",
        journal_part="I",
    )


def _seed_db(path: Path, records: list[PatentRecord]) -> Path:
    conn = connect(path)
    conn.execute(
        "INSERT INTO parts (filename, journal_number, part, journal_date, status, "
        "processed_at) VALUES (?, ?, ?, ?, 'done', ?)",
        ("38_2026_I.pdf", "38/2026", "I", "18/09/2026", "2026-09-20T10:00:00+00:00"),
    )
    for record in records:
        conn.execute(
            "INSERT INTO patents (application_number, journal_number, journal_part, "
            "source_filename, record_json, first_seen_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                record.application_number,
                record.journal_number,
                record.journal_part,
                "38_2026_I.pdf",
                record.model_dump_json(),
                "2026-09-20T10:00:00+00:00",
            ),
        )
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def exported(tmp_path: Path) -> openpyxl.Workbook:
    records = [
        _patent("202611000001", ["Ravi Kumar", "Abin Krishnan"], "G06N0020000000"),
        _patent("202611000002", ["Nobody Here"], "A61B0005000000"),
    ]
    out_path = tmp_path / "out" / "msrit.xlsx"
    summary = export_workbook(
        _seed_db(tmp_path / "patents.db", records),
        _faculty_file(tmp_path),
        out_path,
    )
    assert summary.faculty_rows == 2
    assert summary.patent_rows == 2
    assert summary.relationship_rows == 1
    assert summary.unmatched_patents == 1
    return openpyxl.load_workbook(out_path)


def _rows(ws: Worksheet) -> list[list[object]]:
    return [list(row) for row in ws.iter_rows(min_row=2, values_only=True)]


def _column(ws: Worksheet, header: str) -> int:
    return [cell.value for cell in ws[1]].index(header)


def test_sheet_names_and_headers(exported: openpyxl.Workbook) -> None:
    assert exported.sheetnames == ["Summary", "Faculty", "Patents", "Faculty_Patent"]
    for sheet, headers in SHEET_HEADERS.items():
        assert [cell.value for cell in exported[sheet][1]] == headers


def test_row_counts(exported: openpyxl.Workbook) -> None:
    assert len(_rows(exported["Faculty"])) == 2
    assert len(_rows(exported["Patents"])) == 2
    assert len(_rows(exported["Faculty_Patent"])) == 1


def test_inventor_order_and_role(exported: openpyxl.Workbook) -> None:
    ws = exported["Faculty_Patent"]
    row = _rows(ws)[0]
    assert row[_column(ws, "Faculty_ID")] == "faculty-abin"
    assert row[_column(ws, "Patent_ID")] == "202611000001"
    assert row[_column(ws, "Inventor_Order")] == 2
    assert row[_column(ws, "Inventor_Role")] == "Co-Inventor"
    assert "Inventor 2 of 2" in row[_column(ws, "Contribution_or_Notes")]


def test_technology_area_mapping(exported: openpyxl.Workbook) -> None:
    assert technology_area("G06N0020000000") == "G06N (AI/ML)"
    assert technology_area("A61B0005000000") == "A61B (Diagnostics)"
    assert technology_area("B65D 5/00").startswith("B (Performing Operations")
    assert technology_area(None) == ""
    ws = exported["Patents"]
    areas = {row[0]: row[_column(ws, "Technology_Area")] for row in _rows(ws)}
    assert areas == {
        "202611000001": "G06N (AI/ML)",
        "202611000002": "A61B (Diagnostics)",
    }


def test_filing_date_is_real_excel_date(exported: openpyxl.Workbook) -> None:
    ws = exported["Patents"]
    cell = ws.cell(row=2, column=_column(ws, "Filing_Date") + 1)
    assert isinstance(cell.value, datetime)
    assert cell.value == datetime(2026, 9, 18)
    assert cell.number_format == "dd/mm/yyyy"


def test_summary_is_first_and_reports_counts(exported: openpyxl.Workbook) -> None:
    ws = exported["Summary"]
    labels = {row[0]: row[1] for row in ws.iter_rows(values_only=True) if row[0]}
    assert labels["Journals / PDFs processed"] == 1
    assert labels["Patents with no faculty match"] == 1
    assert labels["Faculty-patent relationships"] == 1
    assert ("aerospace", 1) in [tuple(row) for row in ws.iter_rows(values_only=True)]


def test_missing_faculty_file_names_the_path(tmp_path: Path) -> None:
    db = _seed_db(tmp_path / "patents.db", [])
    missing = tmp_path / "missing.json"
    with pytest.raises(FileNotFoundError, match="missing.json"):
        export_workbook(db, missing, tmp_path / "out.xlsx")


def test_faculty_filed_patent_needs_a_faculty_inventor(tmp_path: Path) -> None:
    def own_name(application: str, inventors: list[str]) -> PatentRecord:
        record = _patent(application, inventors, None)
        record.applicants = [inventors[0]]
        record.applicant_address = "Dept. of CSE, Ramaiah Institute of Technology, Bangalore"
        return record

    records = [
        _patent("202611000001", ["Nobody Here"], None),  # MSRIT applicant: always kept
        own_name("202611000002", ["Abin Krishnan", "Student One"]),  # faculty inventor: kept
        own_name("202611000003", ["Student Two"]),  # no faculty inventor: dropped
    ]
    out_path = tmp_path / "out.xlsx"
    summary = export_workbook(
        _seed_db(tmp_path / "patents.db", records), _faculty_file(tmp_path), out_path
    )

    assert summary.patent_rows == 2
    assert summary.unmatched_patents == 1
    workbook = openpyxl.load_workbook(out_path)
    ws = workbook["Patents"]
    status = {
        row[0]: row[_column(ws, "Verification_Status")] for row in _rows(ws)
    }
    assert set(status) == {"202611000001", "202611000002"}
    assert status["202611000002"].startswith("Verified: Faculty-filed")
    labels = {r[0]: r[1] for r in workbook["Summary"].iter_rows(values_only=True) if r[0]}
    assert labels["  of which MSRIT is the applicant"] == 1
    assert labels["  of which faculty-filed with an MSRIT address"] == 1
