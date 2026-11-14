"""Excel workbook export: Summary, Faculty, Patents and Faculty_Patent sheets."""

import json
import re
import sqlite3
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import BaseModel

from ..discovery.models import FacultyRecord
from ..patents.models import PatentRecord
from ..resolution.matching import FacultyPatentMatch, FacultyPatentMatcher
from ..resolution.msrit import is_msrit_applicant, is_msrit_office_applicant
from ..storage.db import connect, last_processed_at, load_patents

INSTITUTION = "M S Ramaiah Institute of Technology"
OFFICIAL_SOURCE_URL = "https://search.ipindia.gov.in/IPOJournal/Journal/Patent"
JOURNAL_DATE_FORMAT = "%d/%m/%Y"
MAX_COLUMN_WIDTH = 60
ABSTRACT_COLUMN_WIDTH = 80

FACULTY_HEADERS = [
    "Faculty_ID",
    "Faculty_Name",
    "Designation",
    "Department",
    "Institution",
    "Institutional_Email",
    "Faculty_Profile_URL",
    "ORCID_or_Scholar_ID",
    "Employment_Status",
]
PATENT_HEADERS = [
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
]
RELATIONSHIP_HEADERS = [
    "Faculty_ID",
    "Patent_ID",
    "Inventor_Role",
    "Inventor_Order",
    "Contribution_or_Notes",
    "Evidence_URL",
]
COLUMN_NOTES = [
    ("ORCID_or_Scholar_ID", "Blank: the IPO journal does not carry ORCID or Scholar IDs."),
    ("Grant_Date", "Blank: journal lists published applications, so grant dates are not printed."),
    ("Patent_Number", "Blank: assigned at grant and not printed in the journal."),
]

IPC_SECTIONS = {
    "A": "Human Necessities",
    "B": "Performing Operations & Transporting",
    "C": "Chemistry & Metallurgy",
    "D": "Textiles & Paper",
    "E": "Fixed Constructions",
    "F": "Mechanical Engineering, Lighting, Heating, Weapons",
    "G": "Physics",
    "H": "Electricity",
}
IPC_CLASSES = {
    "G06": "Computing",
    "G06N": "AI/ML",
    "G06Q": "Business methods/IT",
    "G06T": "Image processing",
    "G06V": "Image/Video recognition",
    "H04": "Telecommunications",
    "H04L": "Networks",
    "H04W": "Wireless",
    "H01": "Electrical components",
    "H02": "Power systems",
    "A61": "Medical/Health",
    "A61B": "Diagnostics",
    "C12": "Biotechnology",
    "B33": "Additive manufacturing",
    "G01": "Measurement/Sensors",
    "G05": "Control systems",
    "B60": "Vehicles",
    "F24": "Heating/Solar",
    "E04": "Building",
    "C02": "Water treatment",
    "B01": "Chemical processes",
}
_IPC_PATTERN = re.compile(r"([A-H])\s*(\d{2})\s*([A-Z])?")
_JOURNAL_NUMBER_PATTERN = re.compile(r"\s*(\d+)\s*/\s*(\d{4})\s*")

JournalStats = tuple[int, str | None, str | None]


class ExportSummary(BaseModel):
    """Counts and timing reported after a workbook is written."""

    faculty_rows: int
    patent_rows: int
    relationship_rows: int
    unmatched_patents: int
    elapsed_seconds: float


@dataclass
class IncludedData:
    """What the workbook and the search command both show: one source of truth."""

    faculty: list[FacultyRecord]
    patents: list[PatentRecord]
    matches: list[FacultyPatentMatch]
    processed_at: str | None
    journals: JournalStats


def load_included(db_path: Path, faculty_path: Path) -> IncludedData:
    """Apply the inclusion rule to the stored candidates and match faculty."""

    faculty = _load_faculty(faculty_path)
    candidates, processed_at, journals = _read_store(db_path)
    matches = _unique_matches(FacultyPatentMatcher().match(faculty, candidates))
    matched_ids = {_patent_id(match.patent) for match in matches}
    # MSRIT applicant: always in. MSRIT address only (faculty filing in their own name):
    # in only when a current MSRIT faculty member is among the inventors.
    patents = [
        patent
        for patent in candidates
        if is_msrit_applicant(patent) or _patent_id(patent) in matched_ids
    ]
    return IncludedData(faculty, patents, matches, processed_at, journals)


def inclusion_basis(record: PatentRecord) -> str:
    """Why a patent is in the workbook, in words."""

    if is_msrit_office_applicant(record):
        return "MSRIT office-holder (e.g. Principal) named as applicant with MSRIT address"
    if is_msrit_applicant(record):
        return "MSRIT named as applicant"
    return "Faculty-filed: applicant address is MSRIT and an MSRIT faculty member is an inventor"


def export_workbook(db_path: Path, faculty_path: Path, out_path: Path) -> ExportSummary:
    """Write the MSRIT patent workbook from the SQLite store and the faculty list."""

    started = time.perf_counter()
    data = load_included(db_path, faculty_path)
    faculty, patents, matches = data.faculty, data.patents, data.matches
    processed_at, journals = data.processed_at, data.journals
    matched_ids = {_patent_id(match.patent) for match in matches}
    unmatched = sum(1 for patent in patents if _patent_id(patent) not in matched_ids)
    applicant_count = sum(1 for patent in patents if is_msrit_applicant(patent))
    verified_on = _iso_date(processed_at)

    workbook = Workbook()
    summary_ws = workbook.worksheets[0]
    summary_ws.title = "Summary"
    _write_table(
        workbook.create_sheet("Faculty"),
        FACULTY_HEADERS,
        [_faculty_row(record) for record in faculty],
    )
    _write_table(
        workbook.create_sheet("Patents"),
        PATENT_HEADERS,
        [_patent_row(record, verified_on) for record in patents],
    )
    _write_table(
        workbook.create_sheet("Faculty_Patent"),
        RELATIONSHIP_HEADERS,
        [_relationship_row(match) for match in matches],
    )
    summary_pairs = _summary_pairs(
        journals,
        patent_count=len(patents),
        applicant_count=applicant_count,
        faculty_count=len(faculty),
        faculty_with_patents=len({match.faculty.faculty_id for match in matches}),
        relationship_count=len(matches),
        unmatched=unmatched,
    )
    _write_summary(summary_ws, summary_pairs, _department_counts(matches))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(out_path)
    return ExportSummary(
        faculty_rows=len(faculty),
        patent_rows=len(patents),
        relationship_rows=len(matches),
        unmatched_patents=unmatched,
        elapsed_seconds=round(time.perf_counter() - started, 3),
    )


def technology_area(classification: str | None) -> str:
    """Map the first IPC code to a readable area, most specific class first."""

    if not classification:
        return ""
    found = _IPC_PATTERN.search(classification)
    if not found:
        return ""
    section, digits, subclass = found.group(1), found.group(2), found.group(3) or ""
    group = f"{section}{digits}"
    for code in (f"{group}{subclass}", group):
        if code in IPC_CLASSES:
            return f"{code} ({IPC_CLASSES[code]})"
    return f"{section} ({IPC_SECTIONS[section]})"


def _require_file(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Required input file not found: {path}")


def _load_faculty(path: Path) -> list[FacultyRecord]:
    _require_file(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [FacultyRecord.model_validate(item) for item in raw]


def _read_store(db_path: Path) -> tuple[list[PatentRecord], str | None, JournalStats]:
    _require_file(db_path)
    conn = connect(db_path)
    try:
        return load_patents(conn), last_processed_at(conn), _journal_stats(conn)
    finally:
        conn.close()


def _journal_stats(conn: sqlite3.Connection) -> JournalStats:
    rows = conn.execute("SELECT journal_number FROM parts WHERE status = 'done'")
    numbers = [row[0] for row in rows]
    if not numbers:
        return 0, None, None
    ordered = sorted(numbers, key=_journal_sort_key)
    return len(numbers), ordered[0], ordered[-1]


def _journal_sort_key(journal_number: str) -> tuple[int, int]:
    """Sort 'issue/year' journal numbers by year, then issue."""

    found = _JOURNAL_NUMBER_PATTERN.fullmatch(journal_number)
    if not found:
        return (0, 0)
    return (int(found.group(2)), int(found.group(1)))


def _patent_id(record: PatentRecord) -> str:
    return record.application_number or record.patent_id


def _unique_matches(matches: list[FacultyPatentMatch]) -> list[FacultyPatentMatch]:
    """Keep one relationship per (faculty, patent), first inventor position wins."""

    seen: set[tuple[str, str]] = set()
    unique: list[FacultyPatentMatch] = []
    for match in matches:
        key = (match.faculty.faculty_id, _patent_id(match.patent))
        if key not in seen:
            seen.add(key)
            unique.append(match)
    return unique


def _faculty_row(record: FacultyRecord) -> list[Any]:
    return [
        record.faculty_id,
        record.name,
        record.designation,
        record.department,
        INSTITUTION,
        record.email,
        record.profile_url,
        None,
        "Current",
    ]


def _patent_row(record: PatentRecord, verified_on: date | None) -> list[Any]:
    how = inclusion_basis(record)

    where = (
        f"IPO Journal {record.journal_number} Part {record.journal_part}"
        if record.journal_number
        else "IPO Journal"
    )
    verification = f"Verified: {how} in {where}"
    return [
        _patent_id(record),
        record.title,
        record.abstract,
        record.application_number,
        record.publication_number,
        record.patent_number,
        _excel_date(record.filing_date),
        _excel_date(record.publication_date),
        _excel_date(record.grant_date),
        record.status or "Published",
        record.patent_type,
        "IN",
        "; ".join(record.applicants),
        "; ".join(record.inventors),
        technology_area(record.classification),
        OFFICIAL_SOURCE_URL,
        verification,
        verified_on,
    ]


def _relationship_row(match: FacultyPatentMatch) -> list[Any]:
    inventors = match.patent.inventors
    order = inventors.index(match.inventor_name) + 1
    notes = (
        f"Inventor {order} of {len(inventors)}; matched name '{match.inventor_name}'; "
        f"confidence {match.confidence}"
    )
    if match.confidence == "REVIEW" or {"INITIALS_EXPANDED", "LOOSE_NAME_MATCH"} & set(
        match.reason_codes
    ):
        notes += f"; {match.reason}"
    role = "First Inventor" if order == 1 else "Co-Inventor"
    return [
        match.faculty.faculty_id,
        _patent_id(match.patent),
        role,
        order,
        notes,
        OFFICIAL_SOURCE_URL,
    ]


def _excel_date(text: str | None) -> date | str | None:
    """Return a real date when the journal date parses, otherwise the original text."""

    if not text:
        return None
    try:
        return datetime.strptime(text.strip(), JOURNAL_DATE_FORMAT).date()
    except ValueError:
        return text


def _iso_date(processed_at: str | None) -> date | None:
    return date.fromisoformat(processed_at[:10]) if processed_at else None


def _department_counts(matches: list[FacultyPatentMatch]) -> list[tuple[str, int]]:
    patents_by_department: dict[str, set[str]] = defaultdict(set)
    for match in matches:
        department = match.faculty.department or "Unknown"
        patents_by_department[department].add(_patent_id(match.patent))
    counts = [(name, len(ids)) for name, ids in patents_by_department.items()]
    return sorted(counts, key=lambda item: (-item[1], item[0]))


def _summary_pairs(
    journals: JournalStats,
    *,
    patent_count: int,
    applicant_count: int,
    faculty_count: int,
    faculty_with_patents: int,
    relationship_count: int,
    unmatched: int,
) -> list[tuple[str, object]]:
    journal_count, oldest, newest = journals
    return [
        ("Generated (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
        ("Journals / PDFs processed", journal_count),
        ("Oldest journal covered", oldest or "n/a"),
        ("Newest journal covered", newest or "n/a"),
        ("Patents", patent_count),
        ("  of which MSRIT is the applicant", applicant_count),
        ("  of which faculty-filed with an MSRIT address", patent_count - applicant_count),
        ("Faculty", faculty_count),
        ("Faculty with at least one patent", faculty_with_patents),
        ("Faculty-patent relationships", relationship_count),
        ("Patents with no faculty match", unmatched),
    ]


def _write_summary(
    ws: Worksheet,
    pairs: list[tuple[str, object]],
    departments: list[tuple[str, int]],
) -> None:
    _append_bold(ws, ["MSRIT Patent Intelligence export"])
    ws.append([])
    for label, value in pairs:
        ws.append([label, value])
    ws.append([])
    _append_bold(ws, ["Department", "Distinct patents"])
    for name, count in departments:
        ws.append([name, count])
    ws.append([])
    _append_bold(ws, ["Column notes"])
    for column, note in COLUMN_NOTES:
        ws.append([column, note])
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 60


def _append_bold(ws: Worksheet, values: list[object]) -> None:
    ws.append(values)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)


def _write_table(ws: Worksheet, headers: list[str], rows: list[list[Any]]) -> None:
    ws.append(headers)
    for row in rows:
        ws.append(row)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"
    for col_index, header in enumerate(headers, start=1):
        values = [row[col_index - 1] for row in rows]
        _format_column(ws, col_index, header, values)


def _format_column(ws: Worksheet, col_index: int, header: str, values: list[Any]) -> None:
    for row_index, value in enumerate(values, start=2):
        cell = ws.cell(row=row_index, column=col_index)
        if isinstance(value, date):
            cell.number_format = "yyyy-mm-dd" if header == "Last_Verified_Date" else "dd/mm/yyyy"
        if header == "Abstract":
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    letter = get_column_letter(col_index)
    if header == "Abstract":
        ws.column_dimensions[letter].width = ABSTRACT_COLUMN_WIDTH
        return
    longest = max([len(header)] + [len(str(value)) for value in values if value is not None])
    ws.column_dimensions[letter].width = min(longest + 2, MAX_COLUMN_WIDTH)
