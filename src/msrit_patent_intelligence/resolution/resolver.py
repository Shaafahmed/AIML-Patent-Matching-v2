"""Conservative, evidence-based faculty-inventor resolution."""

from collections.abc import Iterable

from ..discovery.models import FacultyRecord
from ..patents.candidate_generation import FacultyPatentCandidate
from .models import (
    FacultyPatentResolution,
    ResolutionEvidence,
    ResolutionStatus,
)


class FacultyPatentResolver:
    """Evaluate candidates without using fuzzy, semantic, or LLM judgment."""

    def resolve(
        self,
        candidate: FacultyPatentCandidate,
        faculty: FacultyRecord,
        *,
        independent_evidence: Iterable[ResolutionEvidence] = (),
    ) -> FacultyPatentResolution:
        """Return a deterministic status from supplied concrete evidence."""

        evidence = [
            ResolutionEvidence(
                evidence_type="name_match",
                value=(
                    f"{faculty.name!r} normalized exactly matches "
                    f"{candidate.inventor_name!r}"
                ),
                strength="weak",
                source="candidate_generation",
                source_url=faculty.source_url,
            ),
            *independent_evidence,
        ]
        status, reason = self._evaluate(evidence)
        return FacultyPatentResolution(
            faculty_id=faculty.faculty_id,
            faculty_name=faculty.name,
            candidate_id=self._candidate_id(candidate),
            application_number=candidate.application_number,
            publication_number=candidate.publication_number,
            inventor_name=candidate.inventor_name,
            patent_id=candidate.patent_id,
            resolution_status=status,
            evidence=evidence,
            reason=reason,
            faculty_source_url=faculty.source_url,
            patent_source_url=candidate.source_url,
            journal_number=candidate.journal_number,
            journal_publication_date=candidate.journal_publication_date,
            journal_part=candidate.journal_part,
            original_filename=candidate.original_filename,
            journal_page_url=candidate.journal_page_url,
            file_hash=candidate.file_hash,
        )

    @staticmethod
    def _evaluate(
        evidence: list[ResolutionEvidence],
    ) -> tuple[ResolutionStatus, str]:
        conflicting = [item for item in evidence if item.strength == "conflicting"]
        if conflicting:
            if any(
                item.evidence_type == "external_public_affiliation"
                for item in conflicting
            ):
                return "rejected", "Independent evidence identifies a different person."
            return "ambiguous", "Evidence conflicts with the candidate identity."
        strong_support = [
            item
            for item in evidence
            if item.strength == "strong"
            and item.evidence_type in {
                "inventor_address",
                "applicant_information",
                "external_public_affiliation",
            }
        ]
        if strong_support:
            return "verified", "Name match plus specific independent identity evidence."
        return (
            "candidate_unverified",
            "The normalized names match, but no independent identity evidence "
            "is available.",
        )

    @staticmethod
    def _candidate_id(candidate: FacultyPatentCandidate) -> str:
        return "|".join(
            (
                candidate.faculty_id,
                candidate.inventor_name,
                candidate.patent_id,
            )
        )
