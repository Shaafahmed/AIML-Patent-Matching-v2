"""SQLite store shared by the journal scanner (writer) and the Excel exporter (reader).

One row per processed journal PDF in `parts` (the resume checkpoint), and one row per
MSRIT-applicant or MSRIT-address patent in `patents`. The full PatentRecord is kept
as JSON so readers get back exactly what the parser produced.
"""

import sqlite3
from pathlib import Path

from ..patents.models import PatentRecord

DEFAULT_DB_PATH = Path("data/patents.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS parts (
    filename        TEXT PRIMARY KEY,   -- IPO original_filename, unique per PDF
    journal_number  TEXT NOT NULL,      -- e.g. '46/2026'
    part            TEXT NOT NULL,      -- 'I' or 'II'
    journal_date    TEXT,               -- dd/mm/yyyy as printed by IPO
    file_hash       TEXT,               -- sha256 of the downloaded PDF
    size_bytes      INTEGER,
    pages           INTEGER,
    entries_total   INTEGER,            -- all patent entries parsed in this PDF
    msrit_entries   INTEGER,            -- entries with MSRIT as applicant or address
    status          TEXT NOT NULL,      -- 'done' or 'error'
    error           TEXT,
    processed_at    TEXT NOT NULL       -- ISO-8601 UTC
);
CREATE TABLE IF NOT EXISTS patents (
    application_number TEXT PRIMARY KEY,
    journal_number     TEXT,
    journal_part       TEXT,
    source_filename    TEXT REFERENCES parts(filename),
    record_json        TEXT NOT NULL,   -- PatentRecord.model_dump_json()
    first_seen_at      TEXT NOT NULL    -- ISO-8601 UTC
);
"""


def connect(path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def done_filenames(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT filename FROM parts WHERE status = 'done'")}


def load_patents(conn: sqlite3.Connection) -> list[PatentRecord]:
    rows = conn.execute("SELECT record_json FROM patents ORDER BY application_number")
    return [PatentRecord.model_validate_json(row[0]) for row in rows]


def last_processed_at(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT MAX(processed_at) FROM parts WHERE status = 'done'").fetchone()
    return row[0] if row else None
