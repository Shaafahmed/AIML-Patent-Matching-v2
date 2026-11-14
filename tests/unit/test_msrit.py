from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.resolution.msrit import (
    MSRIT_APPLICANT_NAMES,
    is_msrit_applicant,
    normalise_applicant,
)


def _record(applicants: list[str]) -> PatentRecord:
    return PatentRecord(
        patent_id="1",
        source="test",
        source_url="https://example.invalid",
        applicants=applicants,
    )


def test_normalise_applicant_strips_punctuation_and_case() -> None:
    assert normalise_applicant("M.S. Ramaiah Institute of Technology, Bangalore") == (
        "m s ramaiah institute of technology bangalore"
    )


def test_spelling_variants_are_recognised_as_msrit() -> None:
    for name in MSRIT_APPLICANT_NAMES:
        assert is_msrit_applicant(_record([name.upper()]))


def test_unrelated_applicant_is_not_msrit() -> None:
    assert not is_msrit_applicant(_record(["Tech Corp"]))


def test_city_suffix_and_spaced_acronym_match_but_sister_entities_do_not() -> None:
    from msrit_patent_intelligence.resolution.msrit import _names_msrit

    assert _names_msrit("M.S. Ramaiah Institute of Technology, Bangalore - 560054")
    assert _names_msrit("M S R I T")
    assert not _names_msrit("M.S. Ramaiah University of Applied Sciences")
    assert not _names_msrit("Ramaiah Medical College")


def test_principal_with_msrit_address_counts_but_principal_elsewhere_does_not() -> None:
    from msrit_patent_intelligence.patents.models import PatentRecord
    from msrit_patent_intelligence.resolution.msrit import is_msrit_applicant

    def record(applicant: str, address: str) -> PatentRecord:
        return PatentRecord(
            patent_id="1", source="t", source_url="u",
            applicants=[applicant], applicant_address=address,
        )

    msrit_address = "M.S. Ramaiah Institute of Technology, MSR Nagar, Bangalore 560054"
    assert is_msrit_applicant(record("PRINCIPAL", msrit_address))
    assert not is_msrit_applicant(record("PRINCIPAL", "XYZ College of Engineering, Pune"))
    assert not is_msrit_applicant(record("JOHN DOE", msrit_address))


def _addressed(applicant: str, address: str) -> PatentRecord:
    return PatentRecord(
        patent_id="1", source="t", source_url="u",
        applicants=[applicant], applicant_address=address,
    )


def test_faculty_filing_in_own_name_with_msrit_address_is_a_candidate() -> None:
    from msrit_patent_intelligence.resolution.msrit import has_msrit_address, is_msrit_candidate

    record = _addressed(
        "RAJARAJESWARI S",
        "DEPT. OF COMPUTER SCIENCE AND ENGINEERING RAMAIAH INSTITUTE OF TECHNOLOGY, BANGALORE-54",
    )
    assert not is_msrit_applicant(record)
    assert has_msrit_address(record)
    assert is_msrit_candidate(record)


def test_sister_institutions_and_campus_post_office_are_not_msrit_addresses() -> None:
    from msrit_patent_intelligence.resolution.msrit import has_msrit_address

    assert not has_msrit_address(
        _addressed("M S Ramaiah College of Arts, Science and Commerce", "MSR Nagar, MSRIT Post")
    )
    assert not has_msrit_address(_addressed("JOHN DOE", "MSR Nagar, MSRIT Post, Bangalore"))
    assert not has_msrit_address(
        _addressed("Ramaiah University of Applied Sciences", "Ramaiah Institute of Technology")
    )
    assert not has_msrit_address(_addressed("JOHN DOE", "XYZ College, Pune"))
