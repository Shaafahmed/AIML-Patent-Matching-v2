"""Recognise MSRIT as a patent applicant (assignee), not as an inventor affiliation."""

from __future__ import annotations

import re

from ..patents.models import PatentRecord

MSRIT_APPLICANT_NAMES = {
    "ms ramaiah institute of technology",
    "m s ramaiah institute of technology",
    "m s ramaiah inst of technology",
    "m s ramaiah institute of technology bangalore",
    "m s ramaiah institute of technology bengaluru",
    "ramaiah institute of technology",
    "msrit",
}


INSTITUTIONAL_ROLES = {
    "principal",
    "the principal",
    "director",
    "the director",
    "registrar",
    "the registrar",
    "dean",
    "head of the department",
}


def normalise_applicant(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def is_msrit_applicant(record: PatentRecord) -> bool:
    """Only the IPO applicant/assignee field counts; inventor affiliation is ignored."""

    if any(_names_msrit(applicant) for applicant in record.applicants):
        return True
    # Office-holder filings: applicant is "PRINCIPAL" (etc.) and the address is MSRIT's.
    return is_msrit_office_applicant(record)


def is_msrit_office_applicant(record: PatentRecord) -> bool:
    has_office = any(
        normalise_applicant(applicant) in INSTITUTIONAL_ROLES for applicant in record.applicants
    )
    return has_office and _names_msrit_in(record.applicant_address or "")


def _names_msrit(applicant: str) -> bool:
    normalised = normalise_applicant(applicant)
    # Containment, not equality: applicants often carry a city suffix ("..., Bengaluru").
    # "Ramaiah University of Applied Sciences" and other Ramaiah entities do not contain this.
    return (
        normalised in MSRIT_APPLICANT_NAMES
        or "ramaiah institute of technology" in normalised
        or normalised.replace(" ", "") == "msrit"
    )


def _names_msrit_in(text: str) -> bool:
    """MSRIT named anywhere in a free-text field such as an address."""

    normalised = normalise_applicant(text)
    return "ramaiah institute of technology" in normalised or " msrit " in f" {normalised} "


# Sister institutions on the same campus share the "MSR Nagar, MSRIT Post" postal address,
# so an address only counts when it names the Institute of Technology itself.
_MSRIT_IN_ADDRESS = re.compile(
    r"ramaiah institute of technology|ramaiah inst of technology|\bmsrit\b(?! post)"
)
_OTHER_RAMAIAH = re.compile(
    r"ramaiah (?:university|medical|college|dental|hospital|institute of management|"
    r"school|polytechnic|institute of nursing|institute of physiotherapy)"
)


def has_msrit_address(record: PatentRecord) -> bool:
    """MSRIT named in the applicant address, e.g. a faculty member filing in their own name.

    Not enough on its own: the exporter keeps such a patent only when at least one
    inventor matches a current MSRIT faculty member.
    """

    if any(_OTHER_RAMAIAH.search(normalise_applicant(a)) for a in record.applicants):
        return False
    return bool(_MSRIT_IN_ADDRESS.search(normalise_applicant(record.applicant_address or "")))


def is_msrit_candidate(record: PatentRecord) -> bool:
    """What the scanner keeps: MSRIT applicant, or an MSRIT applicant address."""

    return is_msrit_applicant(record) or has_msrit_address(record)
