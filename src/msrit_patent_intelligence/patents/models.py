"""Patent discovery models and source outcome types."""

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


class PatentRecord(BaseModel):
    """A source-backed patent candidate; faculty association is unverified."""

    patent_id: str
    application_number: str | None = None
    publication_number: str | None = None
    patent_number: str | None = None
    title: str | None = None
    abstract: str | None = None
    patent_type: str | None = None
    filing_date: str | None = None
    publication_date: str | None = None
    grant_date: str | None = None
    status: str | None = None
    inventors: list[str] = Field(default_factory=list)
    applicants: list[str] = Field(default_factory=list)
    source: str
    source_url: str
    retrieved_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    candidate_faculty_name: str | None = None
    association_status: Literal["candidate_unverified"] = "candidate_unverified"
    raw_result: dict[str, Any] | None = None
    journal_number: str | None = None
    journal_page_url: str | None = None
    journal_page_number: str | None = None
    journal_publication_date: str | None = None
    journal_part: str | None = None
    original_filename: str | None = None
    file_hash: str | None = None
    applicant_address: str | None = None
    classification: str | None = None
    priority_information: str | None = None
    international_application_number: str | None = None
    international_publication_number: str | None = None
    divisional_application_reference: str | None = None
    additional_application_reference: str | None = None
