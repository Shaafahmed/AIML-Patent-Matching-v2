"""Data models for publicly discovered MSRIT faculty."""

from datetime import datetime, timezone

from pydantic import BaseModel, Field


class FacultyRecord(BaseModel):
    """A faculty record with source provenance."""

    faculty_id: str
    name: str
    normalized_name: str
    designation: str | None = None
    department: str | None = None
    profile_url: str | None = None
    email: str | None = None
    source_url: str
    discovered_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
