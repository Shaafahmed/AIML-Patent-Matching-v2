"""Fast journal scanner: download every journal PDF in parallel, keep MSRIT-applicant patents.

Flow per PDF (worker thread): download -> extract text -> cache gzipped text -> parse.
Only the main thread touches SQLite. Cached text lets `reprocess=True` rebuild the
patents table offline after a parser fix.
"""

import gzip
import hashlib
import os
import queue
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pymupdf

from .patents.journal_client import VIEW_JOURNAL_URL, JournalHttpClient, JournalIssuePart
from .patents.journal_parser import PartIIParser, count_entries
from .patents.journal_source import list_available_journal_parts
from .patents.models import PatentRecord
from .resolution.msrit import is_msrit_candidate
from .storage import db

_CANDIDATE = re.compile(r"RAMAIAH|MSRIT", re.I)
_DOWNLOAD_TIMEOUT_SECONDS = 300.0


@dataclass
class ScanSummary:
    pdfs_done: int = 0
    pdfs_failed: int = 0
    pdfs_skipped: int = 0
    msrit_patents_found: int = 0
    elapsed: float = 0.0


@dataclass
class PartResult:
    """What a worker hands back to the main thread; no DB access in workers."""

    part: JournalIssuePart
    error: str | None = None
    file_hash: str | None = None
    size_bytes: int = 0
    pages: int = 0
    entries_total: int = 0
    records: list[PatentRecord] = field(default_factory=list)
    seconds: float = 0.0


# ---------- shared helpers ----------


def text_cache_path(cache_dir: Path, filename: str) -> Path:
    return cache_dir / "text" / f"{hashlib.sha256(filename.encode()).hexdigest()}.txt.gz"


def journal_sort_key(part: JournalIssuePart) -> tuple[int, int, str]:
    """Newest first: year desc, issue number desc, then Part I before Part II."""

    number, year = part.journal_number.split("/")
    return (-int(year), -int(number), part.part_number)


def parse_text(
    text: str, part: JournalIssuePart, file_hash: str | None
) -> tuple[int, list[PatentRecord]]:
    """Count all entries, fully parse only RAMAIAH/MSRIT ones.

    Keeps MSRIT applicants and entries whose applicant address is MSRIT (faculty filing
    in their own name); the exporter decides which of the latter to include.
    """

    records, _ = PartIIParser().parse(
        text,
        journal_number=part.journal_number,
        publication_date=part.publication_date,
        part_number=part.part_number,
        original_filename=part.original_filename,
        source_url=VIEW_JOURNAL_URL,
        file_hash=file_hash,
        only_matching=_CANDIDATE,
    )
    return count_entries(text), [r for r in records if is_msrit_candidate(r)]


# ---------- worker side ----------


def fetch_part(
    part: JournalIssuePart,
    cache_dir: Path,
    transport: httpx.BaseTransport | None = None,
) -> PartResult:
    """Download one PDF in memory (it never touches disk), cache its text, parse it."""

    started = time.monotonic()
    result = PartResult(part=part)
    try:
        # A fresh client per PDF: the client keeps every PDF it downloaded in memory.
        with JournalHttpClient(
            timeout_seconds=_DOWNLOAD_TIMEOUT_SECONDS,
            crawl_delay_seconds=0,
            transport=transport,
        ) as client:
            content, _, _ = client.post_journal_part(part)
        result.size_bytes = len(content)
        result.file_hash = hashlib.sha256(content).hexdigest()
        with pymupdf.open(stream=content, filetype="pdf") as document:
            result.pages = len(document)
            text = "\n\n".join(page.get_text("text") for page in document)
        cache_file = text_cache_path(cache_dir, part.original_filename)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(cache_file, "wt", encoding="utf-8") as handle:
            handle.write(text)
        result.entries_total, result.records = parse_text(text, part, result.file_hash)
    except Exception as exc:  # recorded in `parts` and reported, never hidden
        result.error = f"{type(exc).__name__}: {exc}"
    result.seconds = time.monotonic() - started
    return result


def _worker(
    todo: "queue.Queue[JournalIssuePart]",
    results: "queue.Queue[PartResult]",
    stop: threading.Event,
    cache_dir: Path,
    transport: httpx.BaseTransport | None,
) -> None:
    while not stop.is_set():
        try:
            part = todo.get_nowait()
        except queue.Empty:
            return
        results.put(fetch_part(part, cache_dir, transport))


def reprocess_part(args: tuple[JournalIssuePart, str | None, Path]) -> PartResult:
    """Offline re-parse of one cached text file (runs in a worker process)."""

    part, file_hash, cache_file = args
    result = PartResult(part=part, file_hash=file_hash)
    try:
        with gzip.open(cache_file, "rt", encoding="utf-8") as handle:
            text = handle.read()
        result.entries_total, result.records = parse_text(text, part, file_hash)
    except Exception as exc:  # e.g. cache file missing; reported per part
        result.error = f"{type(exc).__name__}: {exc}"
    return result


# ---------- main-thread DB writes ----------


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _merge(existing: PatentRecord, new: PatentRecord) -> PatentRecord:
    """Keep the earliest-seen record; fill only the fields it left empty."""

    data = existing.model_dump()
    for key, value in new.model_dump().items():
        if data[key] in (None, [], {}):
            data[key] = value
    return PatentRecord.model_validate(data)


def _upsert_patent(conn: sqlite3.Connection, record: PatentRecord) -> None:
    key = record.application_number or record.patent_id
    row = conn.execute(
        "SELECT record_json FROM patents WHERE application_number = ?", (key,)
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO patents VALUES (?, ?, ?, ?, ?, ?)",
            (
                key,
                record.journal_number,
                record.journal_part,
                record.original_filename,
                record.model_dump_json(),
                _now(),
            ),
        )
        return
    merged = _merge(PatentRecord.model_validate_json(row[0]), record)
    conn.execute(
        "UPDATE patents SET record_json = ? WHERE application_number = ?",
        (merged.model_dump_json(), key),
    )


def save_result(conn: sqlite3.Connection, result: PartResult) -> None:
    part = result.part
    conn.execute(
        "INSERT OR REPLACE INTO parts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            part.original_filename,
            part.journal_number,
            part.part_number,
            part.publication_date,
            result.file_hash,
            result.size_bytes or None,
            result.pages or None,
            None if result.error else result.entries_total,
            None if result.error else len(result.records),
            "error" if result.error else "done",
            result.error,
            _now(),
        ),
    )
    for record in result.records:
        _upsert_patent(conn, record)
    conn.commit()


# ---------- orchestration ----------


def select_parts(
    all_parts: list[JournalIssuePart], journals: list[str] | None, limit: int | None
) -> list[JournalIssuePart]:
    """Newest-first, optionally restricted to given issues, then the top `limit` journals."""

    parts = sorted(all_parts, key=journal_sort_key)
    if journals:
        wanted = set(journals)
        parts = [p for p in parts if p.journal_number in wanted]
    if limit is not None:
        keep = list(dict.fromkeys(p.journal_number for p in parts))[:limit]
        parts = [p for p in parts if p.journal_number in keep]
    return parts


def _eta(started: float, finished: int, remaining: int) -> str:
    if finished == 0:
        return "?"
    seconds = (time.monotonic() - started) / finished * remaining
    return f"{int(seconds // 3600)}h{int(seconds % 3600 // 60):02d}m"


def _report(
    progress: Callable[[str], None], position: int, total: int, result: PartResult, eta: str
) -> None:
    label = f"[{position}/{total}] {result.part.journal_number} Part {result.part.part_number}"
    if result.error:
        progress(f"{label}  ERROR  {result.error}")
        return
    progress(
        f"{label}  {result.size_bytes / 1e6:.1f} MB  {result.seconds:.0f}s  "
        f"entries={result.entries_total} msrit={len(result.records)}  ETA {eta}"
    )


def run_scan(
    db_path: Path,
    cache_dir: Path,
    *,
    workers: int = 6,
    limit: int | None = None,
    journals: list[str] | None = None,
    reprocess: bool = False,
    progress: Callable[[str], None] = print,
    transport: httpx.BaseTransport | None = None,
) -> ScanSummary:
    started = time.monotonic()
    conn = db.connect(db_path)
    try:
        if reprocess:
            summary = _reprocess(conn, cache_dir, journals, limit, progress)
        else:
            summary = _download_and_scan(
                conn, cache_dir, workers, limit, journals, progress, transport
            )
    finally:
        conn.close()
    summary.elapsed = time.monotonic() - started
    return summary


def _download_and_scan(
    conn: sqlite3.Connection,
    cache_dir: Path,
    workers: int,
    limit: int | None,
    journals: list[str] | None,
    progress: Callable[[str], None],
    transport: httpx.BaseTransport | None,
) -> ScanSummary:
    summary = ScanSummary()
    with JournalHttpClient(crawl_delay_seconds=0, transport=transport) as client:
        page_html, _ = client.get_journal_page()
    selected = select_parts(list_available_journal_parts(page_html), journals, limit)
    done = db.done_filenames(conn)
    todo_parts = [p for p in selected if p.original_filename not in done]
    summary.pdfs_skipped = len(selected) - len(todo_parts)
    progress(f"{len(selected)} PDFs selected, {summary.pdfs_skipped} already done")

    todo: queue.Queue[JournalIssuePart] = queue.Queue()
    for part in todo_parts:
        todo.put(part)
    results: queue.Queue[PartResult] = queue.Queue()
    stop = threading.Event()
    for _ in range(min(workers, len(todo_parts))):
        # Daemon threads: Ctrl+C must not wait for in-flight downloads.
        threading.Thread(
            target=_worker, args=(todo, results, stop, cache_dir, transport), daemon=True
        ).start()

    started = time.monotonic()
    try:
        for finished in range(1, len(todo_parts) + 1):
            result = _next_result(results)
            save_result(conn, result)
            if result.error:
                summary.pdfs_failed += 1
            else:
                summary.pdfs_done += 1
                summary.msrit_patents_found += len(result.records)
            position = summary.pdfs_skipped + finished
            eta = _eta(started, finished, len(todo_parts) - finished)
            _report(progress, position, len(selected), result, eta)
    except KeyboardInterrupt:
        stop.set()
        progress("Interrupted: committed PDFs are kept, in-flight downloads dropped")
    return summary


def _next_result(results: "queue.Queue[PartResult]") -> PartResult:
    # A timeout loop keeps Ctrl+C responsive on Windows.
    while True:
        try:
            return results.get(timeout=1)
        except queue.Empty:
            continue


def _reprocess(
    conn: sqlite3.Connection,
    cache_dir: Path,
    journals: list[str] | None,
    limit: int | None,
    progress: Callable[[str], None],
) -> ScanSummary:
    """Re-parse all cached text offline and rebuild the patents table from scratch."""

    summary = ScanSummary()
    rows = conn.execute(
        "SELECT journal_number, part, journal_date, filename, file_hash FROM parts "
        "WHERE status = 'done'"
    ).fetchall()
    parts = select_parts(
        [JournalIssuePart(r[0], r[2] or "", r[1], r[3]) for r in rows], journals, limit
    )
    hashes = {r[3]: r[4] for r in rows}
    jobs = [
        (p, hashes[p.original_filename], text_cache_path(cache_dir, p.original_filename))
        for p in parts
    ]
    progress(f"Reprocessing {len(jobs)} cached journal texts offline")
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        results = list(pool.map(reprocess_part, jobs, chunksize=4))

    conn.executemany(
        "DELETE FROM patents WHERE source_filename = ?",
        [(job[0].original_filename,) for job in jobs],
    )
    for position, result in enumerate(results, start=1):
        if result.error:
            summary.pdfs_failed += 1
        else:
            summary.pdfs_done += 1
            summary.msrit_patents_found += len(result.records)
            _update_part_counts(conn, result)
            for record in result.records:
                _upsert_patent(conn, record)
        if result.error:
            _report(progress, position, len(results), result, "-")
        elif result.records:
            progress(
                f"[{position}/{len(results)}] {result.part.journal_number} Part "
                f"{result.part.part_number}  entries={result.entries_total} "
                f"msrit={len(result.records)}"
            )
    conn.commit()
    return summary


def _update_part_counts(conn: sqlite3.Connection, result: PartResult) -> None:
    conn.execute(
        "UPDATE parts SET entries_total = ?, msrit_entries = ? WHERE filename = ?",
        (result.entries_total, len(result.records), result.part.original_filename),
    )
