"""JSON persistence for resolution outcomes."""

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .matching import FacultyPatentMatch
from .models import FacultyPatentResolution


class ResolutionJsonRepository:
    """Persist evidence-based outcomes without changing their status."""

    def __init__(
        self,
        path: Path = Path("data/raw/faculty_patent_resolutions.json"),
    ) -> None:
        self.path = path

    def save(self, resolutions: list[FacultyPatentResolution]) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                [resolution.model_dump(mode="json") for resolution in resolutions],
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        return self.path


class FacultyPatentMatchJsonRepository:
    """Persist deterministic journal-to-faculty match outcomes."""

    def __init__(
        self,
        path: Path = Path("data/raw/faculty_patent_matches.json"),
    ) -> None:
        self.path = path

    def save(self, matches: list[FacultyPatentMatch]) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                [match.model_dump(mode="json") for match in matches],
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        return self.path

    def load(self) -> list[FacultyPatentMatch]:
        """Load and validate every persisted match without skipping records."""

        try:
            payload: Any = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid JSON in faculty patent match artifact: {self.path}"
            ) from exc

        if not isinstance(payload, list):
            raise ValueError(
                "Faculty patent match artifact must contain a JSON list: "
                f"{self.path}"
            )

        try:
            return [
                FacultyPatentMatch.model_validate(record)
                for record in payload
            ]
        except ValidationError as exc:
            raise ValueError(
                f"Invalid faculty patent match record in artifact: {self.path}"
            ) from exc
