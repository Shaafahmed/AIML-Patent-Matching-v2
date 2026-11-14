"""Evidence and resolution result models."""

from typing import Literal

from pydantic import BaseModel, Field

EvidenceType = Literal[
    "name_match",
    "faculty_department",
    "inventor_address",
    "applicant_information",
    "faculty_email_domain",
    "external_public_affiliation",
    "temporal_consistency",
]
EvidenceStrength = Literal["weak", "supporting", "strong", "conflicting"]
ResolutionStatus = Literal[
    "candidate_unverified",
    "verified",
    "ambiguous",
    "rejected",
]


class ResolutionEvidence(BaseModel):
    """One concrete, source-backed fact used by resolution evaluation."""

    evidence_type: EvidenceType
    value: str
    strength: EvidenceStrength
    source: str
    source_url: str | None = None


class FacultyPatentResolution(BaseModel):
    """An explainable resolution outcome for one generated candidate."""

    faculty_id: str
    faculty_name: str
    candidate_id: str
    application_number: str | None = None
    publication_number: str | None = None
    inventor_name: str
    patent_id: str
    resolution_status: ResolutionStatus
    evidence: list[ResolutionEvidence] = Field(default_factory=list)
    reason: str
    faculty_source_url: str
    patent_source_url: str
    journal_number: str | None = None
    journal_publication_date: str | None = None
    journal_part: str | None = None
    original_filename: str | None = None
    journal_page_url: str | None = None
    file_hash: str | None = None
