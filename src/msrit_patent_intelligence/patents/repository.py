"""JSON persistence for patent discovery results."""

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .models import PatentRecord


class PatentJsonRepository:
    """Persist candidate patent records as structured JSON."""

    def __init__(self, path: Path = Path("data/raw/patents.json")) -> None:
        self.path = path

    def save(self, records: list[PatentRecord]) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload: list[dict[str, Any]] = [
            record.model_dump(mode="json") for record in records
        ]
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return self.path

    def load(self) -> list[PatentRecord]:
        """Load and validate the complete locally persisted patent corpus."""

        try:
            payload: Any = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid JSON in patent corpus artifact: {self.path}"
            ) from exc
        if not isinstance(payload, list):
            raise ValueError(
                f"Patent corpus artifact must contain a JSON list: {self.path}"
            )
        try:
            return [PatentRecord.model_validate(record) for record in payload]
        except ValidationError as exc:
            raise ValueError(
                f"Invalid patent record in corpus artifact: {self.path}"
            ) from exc
