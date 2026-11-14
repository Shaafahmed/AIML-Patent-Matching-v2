"""Deterministic publication and grant extraction models."""

from typing import Literal

from pydantic import BaseModel

PublicationQuality = Literal[
    "structured",
    "semi_structured",
    "narrative",
    "not_found_on_source",
]


class PublicationRecord(BaseModel):
    """A source-backed publication mention associated with a faculty member."""

    faculty: str
    department: str | None = None
    publication_raw_text: str | None = None
    source_url: str
    source_type: str = "faculty_detail_page"
    source_location: str | None = None
    quality: PublicationQuality
    raw_source: str | None = None
    doi: str | None = None
    authors: list[str] | None = None
    journal: str | None = None
    conference: str | None = None
    year: int | None = None


class GrantRecord(BaseModel):
    """A historical grant record preserved with its original source wording."""

    pi: str | None = None
    co_pi: str | None = None
    project_title: str | None = None
    funding_agency: str | None = None
    project_reference_number: str | None = None
    date_text: str | None = None
    year: int | None = None
    sanctioned_amount: str | None = None
    source_url: str
    source_type: str = "central_rnd_page"
    source_location: str | None = None
    raw_source: str | None = None
