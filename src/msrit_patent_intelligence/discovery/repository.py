"""JSON output for faculty discovery results."""

import json
from pathlib import Path
from typing import Any

from .models import FacultyRecord


class FacultyJsonRepository:
    """Persist faculty records as readable structured JSON."""

    def __init__(self, path: Path = Path("data/raw/faculty.json")) -> None:
        self.path = path

    def save(self, records: list[FacultyRecord]) -> Path:
        """Write records to the configured JSON path."""

        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload: list[dict[str, Any]] = [
            record.model_dump(mode="json") for record in records
        ]
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return self.path
