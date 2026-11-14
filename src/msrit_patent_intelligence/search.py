"""Look up a faculty member by (partial or misspelt) name and list their patents."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from .discovery.models import FacultyRecord
from .export.excel import inclusion_basis, load_included
from .patents.candidate_generation import normalize_candidate_name
from .resolution.matching import FacultyPatentMatch

_CLOSE_ENOUGH = 0.8


@dataclass
class FacultyHit:
    faculty: FacultyRecord
    matches: list[FacultyPatentMatch]


def name_matches(query: str, faculty_name: str) -> bool:
    """Every word of the query (3+ letters) appears in the name, allowing typos.

    "rajarajeshwari" finds "Dr. S. Rajarajeswari"; "shilpa chaudhari" finds
    "Dr. Shilpa Shashikant Chaudhari". Initials and titles in the query are ignored.
    """

    words = [w for w in normalize_candidate_name(query).split() if len(w) >= 3]
    tokens = normalize_candidate_name(faculty_name).split()
    if not words:
        return False
    return all(
        any(w in t or SequenceMatcher(None, w, t).ratio() >= _CLOSE_ENOUGH for t in tokens)
        for w in words
    )


def search(query: str, db_path: Path, faculty_path: Path) -> list[FacultyHit]:
    """Faculty whose name matches `query`, each with their patents, newest first."""

    data = load_included(db_path, faculty_path)
    target = normalize_candidate_name(query)
    hits = sorted(
        (f for f in data.faculty if name_matches(query, f.name)),
        key=lambda f: -SequenceMatcher(None, target, normalize_candidate_name(f.name)).ratio(),
    )
    by_faculty: dict[str, list[FacultyPatentMatch]] = {f.faculty_id: [] for f in hits}
    for match in data.matches:
        if match.faculty.faculty_id in by_faculty:
            by_faculty[match.faculty.faculty_id].append(match)
    return [
        FacultyHit(f, sorted(by_faculty[f.faculty_id], key=_filing_key, reverse=True))
        for f in hits
    ]


def _filing_key(match: FacultyPatentMatch) -> tuple[str, str]:
    parts = (re.findall(r"\d+", match.patent.filing_date or "") + ["0", "0", "0"])[:3]
    day, month, year = (int(x) for x in parts)
    return (f"{year:04d}{month:02d}{day:02d}", match.patent.patent_id)


def format_hits(query: str, hits: list[FacultyHit]) -> str:
    """Plain-text report for the terminal."""

    if not hits:
        return (
            f'No current MSRIT faculty member matches "{query}". '
            "Check the spelling, or try just the first name or surname."
        )
    lines: list[str] = []
    for hit in hits:
        f = hit.faculty
        lines.append("=" * 78)
        lines.append(f"{f.name}  |  {f.designation or '-'}  |  {f.department or '-'}")
        lines.append(f"Email: {f.email or '-'}   Profile: {f.profile_url or '-'}")
        lines.append(f"Patents: {len(hit.matches)}")
        for number, match in enumerate(hit.matches, start=1):
            p = match.patent
            order = p.inventors.index(match.inventor_name) + 1
            lines.append("")
            lines.append(f"  {number}. {p.title or '(no title)'}")
            lines.append(
                f"     Application {p.application_number}  |  filed {p.filing_date or '-'}"
                f"  |  published {p.publication_date or '-'}  |  status Published"
            )
            lines.append(
                f"     Inventor {order} of {len(p.inventors)} as '{match.inventor_name}'"
                f"  |  match {match.confidence}"
            )
            lines.append(f"     Included because: {inclusion_basis(p)}")
            lines.append(f"     Source: IPO Journal {p.journal_number} Part {p.journal_part}")
    lines.append("=" * 78)
    return "\n".join(lines)
