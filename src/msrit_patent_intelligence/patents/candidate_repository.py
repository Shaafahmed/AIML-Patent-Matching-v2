"""JSON persistence for faculty-inventor candidates."""

import json
from pathlib import Path

from .candidate_generation import FacultyPatentCandidate


class CandidateJsonRepository:
    """Persist unverified candidate matches as structured JSON."""

    def __init__(
        self,
        path: Path = Path("data/raw/faculty_patent_candidates.json"),
    ) -> None:
        self.path = path

    def save(self, candidates: list[FacultyPatentCandidate]) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                [candidate.model_dump(mode="json") for candidate in candidates],
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        return self.path
