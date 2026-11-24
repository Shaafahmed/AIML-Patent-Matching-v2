"""List MSRIT patents with the MSRIT faculty involved, optionally for one department."""

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .export.excel import inclusion_basis, load_included
from .patents.models import PatentRecord
from .resolution.matching import FacultyPatentMatch


@dataclass
class PatentListing:
    patent: PatentRecord
    matches: list[FacultyPatentMatch] = field(default_factory=list)


@dataclass
class ListingResult:
    listings: list[PatentListing]
    departments: list[str]  # the department codes the filter resolved to; empty = all
    available: Counter[str]  # department code -> distinct patents, for help messages


class UnknownDepartmentError(ValueError):
    def __init__(self, requested: str, available: Counter[str]) -> None:
        self.requested = requested
        self.available = available
        super().__init__(requested)


def resolve_departments(requested: str, available: list[str]) -> list[str]:
    """Exact department code first (case-insensitive), otherwise every code containing it.

    "cse" means only cse, not cse_ai_ml; "chem" means chemistry and chemical-engineering.
    """

    wanted = requested.strip().casefold()
    if wanted in available:
        return [wanted]
    return [code for code in available if wanted in code]


def list_patents(
    db_path: Path, faculty_path: Path, department: str | None = None
) -> ListingResult:
    """Included patents, newest filing first, with their faculty; optionally one department."""

    data = load_included(db_path, faculty_path)
    by_patent: dict[str, list[FacultyPatentMatch]] = {}
    for match in data.matches:
        by_patent.setdefault(_key(match.patent), []).append(match)

    available: Counter[str] = Counter()
    for matches in by_patent.values():
        for code in {m.faculty.department for m in matches if m.faculty.department}:
            available[code.casefold()] += 1

    departments: list[str] = []
    if department:
        departments = resolve_departments(department, sorted(available))
        if not departments:
            raise UnknownDepartmentError(department, available)

    listings = []
    for patent in data.patents:
        matches = sorted(
            by_patent.get(_key(patent), []),
            key=lambda m: patent.inventors.index(m.inventor_name),
        )
        if departments and not any(
            (m.faculty.department or "").casefold() in departments for m in matches
        ):
            continue
        listings.append(PatentListing(patent, matches))
    listings.sort(key=lambda item: _filing_key(item.patent), reverse=True)
    return ListingResult(listings, departments, available)


def format_listing(result: ListingResult) -> str:
    """Plain-text report: one block per patent, then the MSRIT faculty involved."""

    scope = (
        f"with faculty from {', '.join(result.departments)}"
        if result.departments
        else "(all departments)"
    )
    count = len(result.listings)
    noun = "patent" if count == 1 else "patents"
    lines = [f"{count} MSRIT {noun} {scope}, newest first", "=" * 78]
    for number, item in enumerate(result.listings, start=1):
        p = item.patent
        lines.append(f"[{number}] {p.title or '(no title)'}")
        lines.append(
            f"    Application {p.application_number}  |  filed {p.filing_date or '-'}"
            f"  |  IPO Journal {p.journal_number} Part {p.journal_part}"
        )
        lines.append(f"    Included because: {inclusion_basis(p)}")
        if item.matches:
            lines.append(f"    MSRIT faculty involved ({len(item.matches)}):")
            for m in item.matches:
                order = p.inventors.index(m.inventor_name) + 1
                lines.append(
                    f"      - {m.faculty.name}  ({m.faculty.department or '-'})"
                    f"  inventor {order} of {len(p.inventors)}, {m.confidence}"
                )
        else:
            lines.append(
                "    MSRIT faculty involved: none of the current faculty (students or former staff)"
            )
        lines.append("")
    lines.append("=" * 78)
    return "\n".join(lines)


def format_unknown_department(error: UnknownDepartmentError) -> str:
    codes = ", ".join(f"{code} ({count})" for code, count in sorted(error.available.items()))
    return f'No department matches "{error.requested}". Departments with patents: {codes}'


def _key(patent: PatentRecord) -> str:
    return patent.application_number or patent.patent_id


def _filing_key(patent: PatentRecord) -> tuple[str, str]:
    parts = (re.findall(r"\d+", patent.filing_date or "") + ["0", "0", "0"])[:3]
    day, month, year = (int(x) for x in parts)
    return (f"{year:04d}{month:02d}{day:02d}", patent.patent_id)
