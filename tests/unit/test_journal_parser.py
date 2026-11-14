"""Parser behaviour across journal layouts: patent_type, abstract, old formats."""

from pathlib import Path

import pytest

from msrit_patent_intelligence.patents.journal_parser import PartIIParser, patent_type
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.resolution.msrit import is_msrit_applicant

FIXTURES = Path(__file__).parents[1] / "fixtures"


def _parse(text: str) -> list[PatentRecord]:
    records, _ = PartIIParser().parse(
        text,
        journal_number="1/2010",
        publication_date="01/01/2010",
        part_number="II",
        original_filename="x.pdf",
        source_url="https://example.test",
    )
    return records


def _entry(extra: str) -> str:
    return (
        "(12) PATENT APPLICATION PUBLICATION\n(21) Application No.1/DEL/2010 A\n"
        "(54) Title of the invention : T\n"
        f"{extra}\n(71)Name of Applicant :\n 1)ACME\n(72)Name of Inventor :\n 1)BOB\n"
        "(57) Abstract :\nAn abstract\nspanning lines (10).\nNo. of Pages : 3\n"
    )


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ("(31) Priority Document No\n:NA\n(86) International Application No\n"
         "        Filing Date\n:PCT/IN2010/000001\n:01/01/2010", "PCT National Phase"),
        ("(62) Divisional to Application Number\n        Filing Date\n:12/DEL/2009\n:01/01/2009",
         "Divisional"),
        ("(61) Patent of Addition to Application Number\n        Filing Date\n"
         ":99/DEL/2009\n:01/01/2009", "Patent of Addition"),
        ("(31) Priority Document No\n:2007-190000", "Convention"),
        ("(31) Priority Document No\n:NA\n(86) International Application No\n"
         "        Filing Date\n:NA\n:NA\n(62) Divisional to Application Number\n"
         "        Filing Date\n:NIL\n:NIL", "Ordinary"),
        ("(31) Priority Document No\n:", "Ordinary"),
    ],
)
def test_patent_type_from_entry(fields: str, expected: str) -> None:
    assert _parse(_entry(fields))[0].patent_type == expected


def test_patent_type_precedence_pct_beats_convention() -> None:
    assert (
        patent_type(international="PCT/X", divisional=None, addition=None, priority="P1")
        == "PCT National Phase"
    )


def test_abstract_is_collapsed_and_stops_at_page_count() -> None:
    record = _parse(_entry(""))[0]
    assert record.abstract == "An abstract spanning lines (10)."


def test_abstract_drops_page_header_between_pages() -> None:
    text = _entry("").replace(
        "spanning lines", "spanning\nThe Patent Office Journal 31/08/2007\n15977\nlines"
    )
    assert _parse(text)[0].abstract == "An abstract spanning lines (10)."


def test_old_and_multi_applicant_layouts() -> None:
    old, multi, address_only = _parse((FIXTURES / "journal_layouts.txt").read_text("utf-8"))

    assert old.applicants == ["M S RAMAIAH INSTITUTE OF TECHNOLOGY"]
    assert old.inventors == ["AMEMIYA SHINICHI"]
    assert old.title == "TIME-GAIN CONTROLLING METHOD AND APPARATUS"
    assert old.patent_type == "Convention"
    assert old.abstract is not None and old.abstract.startswith("In order to perform")
    assert is_msrit_applicant(old)

    # Second applicant sits after the first applicant's address.
    assert multi.applicants == [
        "PANASONIC ELECTRIC WORKS CO. LTD",
        "M.S. RAMAIAH INSTITUTE OF TECHNOLOGY",
    ]
    assert multi.international_application_number == "PCT/JP2008/062000"
    assert multi.patent_type == "PCT National Phase"
    assert is_msrit_applicant(multi)

    # Office-holder filing (applicant "PRINCIPAL", MSRIT address): accepted by owner decision.
    assert address_only.applicants == ["PRINCIPAL"]
    assert is_msrit_applicant(address_only)


def test_abstract_drops_repeated_heading_and_title() -> None:
    text = _entry("").replace("An abstract", "ABSTRACT T An abstract")
    assert _parse(text)[0].abstract == "An abstract spanning lines (10)."
