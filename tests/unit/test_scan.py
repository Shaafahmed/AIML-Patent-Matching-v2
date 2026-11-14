"""Scanner tests: ordering, resume, error retry, reprocess. No network (MockTransport)."""

from pathlib import Path

import httpx
import pymupdf

from msrit_patent_intelligence.patents.journal_client import JOURNAL_PAGE_URL, JournalIssuePart
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.scan import (
    _merge,
    run_scan,
    select_parts,
    text_cache_path,
)
from msrit_patent_intelligence.storage import db

ENTRY = """(12) PATENT APPLICATION PUBLICATION
(21) Application No.{number} A
(54) Title of the invention : TEST DEVICE
(71)Name of Applicant :
 1){applicant}
(72)Name of Inventor :
 1)A B
(57) Abstract :
Abstract text.
No. of Pages : 3"""

ROW = (
    "<tr><td>1</td><td>{number}</td><td>01/01/2000</td><td>01/01/2000</td>"
    '<td><input name="FileName" value="dir/{name}"></td></tr>'
)


def _part(number: str, part: str = "II") -> JournalIssuePart:
    return JournalIssuePart(number, "01/01/2000", part, f"{number}_{part}.pdf")


def _pdf(entry: str) -> bytes:
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((40, 60), entry, fontsize=8)
        return document.tobytes()


class FakeSite:
    """Serves a journal list and one PDF per file; counts PDF downloads."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.downloads: list[str] = []
        self.broken: set[str] = set()

    def page_html(self) -> str:
        rows = (
            ROW.format(number=name.split("_")[0].replace("-", "/"), name=name)
            for name in self.files
        )
        return "<table>" + "".join(rows) + "</table>"

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, text=self.page_html(), request=request)
        name = httpx.QueryParams(request.content.decode())["FileName"].split("/")[-1]
        self.downloads.append(name)
        if name in self.broken:
            return httpx.Response(404, request=request)
        return httpx.Response(200, content=self.files[name], request=request)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def _site() -> FakeSite:
    name = "M S RAMAIAH INSTITUTE OF TECHNOLOGY"
    msrit = _pdf(ENTRY.format(number="202699000001", applicant=name))
    other = _pdf(ENTRY.format(number="202699000002", applicant="OTHER CORP"))
    return FakeSite(
        {
            "46-2026_1st.pdf": other,
            "46-2026_2nd.pdf": msrit,
            "45-2026_2nd.pdf": other,
            "12-2005_2nd.pdf": other,
        }
    )


def test_page_html_is_listed(tmp_path: Path) -> None:
    # Guards the fake site itself: the real list parser must see all four PDFs.
    from msrit_patent_intelligence.patents.journal_source import list_available_journal_parts

    parts = list_available_journal_parts(_site().page_html())
    assert len(parts) == 4
    assert JOURNAL_PAGE_URL.startswith("https://")


def test_select_parts_is_newest_first_and_limits_journals() -> None:
    parts = [_part("3/2005"), _part("9/2026", "I"), _part("10/2026", "II"), _part("10/2026", "I"),
             _part("2/2026")]
    ordered = select_parts(parts, None, None)
    assert [(p.journal_number, p.part_number) for p in ordered] == [
        ("10/2026", "I"), ("10/2026", "II"), ("9/2026", "I"), ("2/2026", "II"), ("3/2005", "II"),
    ]
    top = select_parts(parts, None, 2)
    assert {p.journal_number for p in top} == {"10/2026", "9/2026"}
    assert len(top) == 3  # limit counts journals, not PDFs
    assert [p.journal_number for p in select_parts(parts, ["2/2026"], None)] == ["2/2026"]


def test_scan_keeps_msrit_applicant_and_resumes(tmp_path: Path) -> None:
    site = _site()
    db_path, cache = tmp_path / "p.db", tmp_path / "cache"
    lines: list[str] = []

    first = run_scan(db_path, cache, workers=3, progress=lines.append, transport=site.transport)

    assert (first.pdfs_done, first.pdfs_failed, first.pdfs_skipped) == (4, 0, 0)
    assert first.msrit_patents_found == 1
    assert sorted(site.downloads) == sorted(site.files)
    assert any("46/2026 Part II" in line and "msrit=1 " in line for line in lines)
    conn = db.connect(db_path)
    patents = db.load_patents(conn)
    assert [p.application_number for p in patents] == ["202699000001"]
    assert patents[0].abstract == "Abstract text."
    assert patents[0].patent_type == "Ordinary"
    assert text_cache_path(cache, "dir/46-2026_2nd.pdf").exists()
    assert not list(cache.rglob("*.pdf"))  # PDFs are never kept

    site.downloads.clear()
    second = run_scan(db_path, cache, workers=3, progress=lines.append, transport=site.transport)

    assert (second.pdfs_done, second.pdfs_skipped) == (0, 4)
    assert site.downloads == []


def test_failed_pdf_is_recorded_and_retried(tmp_path: Path) -> None:
    site = _site()
    site.broken.add("46-2026_2nd.pdf")
    db_path, cache = tmp_path / "p.db", tmp_path / "cache"

    first = run_scan(db_path, cache, workers=2, journals=["46/2026"], progress=lambda _: None,
                     transport=site.transport)

    assert (first.pdfs_done, first.pdfs_failed) == (1, 1)
    conn = db.connect(db_path)
    status, error = conn.execute(
        "SELECT status, error FROM parts WHERE filename LIKE '%46-2026_2nd%'"
    ).fetchone()
    assert status == "error" and "404" in error

    site.broken.clear()
    second = run_scan(db_path, cache, workers=2, journals=["46/2026"], progress=lambda _: None,
                      transport=site.transport)
    assert (second.pdfs_done, second.pdfs_skipped, second.msrit_patents_found) == (1, 1, 1)


def test_reprocess_rebuilds_patents_offline(tmp_path: Path) -> None:
    site = _site()
    db_path, cache = tmp_path / "p.db", tmp_path / "cache"
    run_scan(db_path, cache, workers=2, progress=lambda _: None, transport=site.transport)
    conn = db.connect(db_path)
    conn.execute("DELETE FROM patents")
    conn.execute("UPDATE parts SET entries_total = 0, msrit_entries = 0")
    conn.commit()
    conn.close()
    site.downloads.clear()

    summary = run_scan(db_path, cache, workers=2, reprocess=True, progress=lambda _: None)

    assert (summary.pdfs_done, summary.pdfs_failed, summary.msrit_patents_found) == (4, 0, 1)
    assert site.downloads == []
    conn = db.connect(db_path)
    assert [p.application_number for p in db.load_patents(conn)] == ["202699000001"]
    totals = conn.execute("SELECT SUM(entries_total), SUM(msrit_entries) FROM parts")
    assert totals.fetchone() == (4, 1)


def test_merge_keeps_earliest_and_fills_null_fields() -> None:
    first = PatentRecord(patent_id="1", application_number="1", source="s", source_url="u",
                         title="Kept", abstract=None)
    later = PatentRecord(patent_id="1", application_number="1", source="s", source_url="u",
                         title="Ignored", abstract="Filled")
    merged = _merge(first, later)
    assert (merged.title, merged.abstract) == ("Kept", "Filled")
