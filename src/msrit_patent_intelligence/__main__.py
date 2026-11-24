"""Main workflow: `python -m msrit_patent_intelligence <faculty|scan|export|all>`.

faculty  scrape the live MSRIT faculty list into data/faculty.json
scan     download + parse IPO journals newest-first into data/patents.db (resumable)
export   write the Excel workbook for the other team
all      faculty, then scan, then export
search   list one faculty member's patents, e.g.  search Rajarajeswari
patents  list MSRIT patents with the faculty involved, e.g.  patents --department cse
"""

import argparse
import sys
import time
from pathlib import Path

from .discovery.client import MSRITFacultyPageClient
from .discovery.discoverer import FacultyDiscoverer
from .export import export_workbook
from .listing import UnknownDepartmentError, format_listing, format_unknown_department, list_patents
from .scan import run_scan
from .search import format_hits, search

FACULTY_PATH = Path("data/faculty.json")
DB_PATH = Path("data/patents.db")
CACHE_DIR = Path("data/cache")
EXCEL_PATH = Path("data/processed/msrit_patents.xlsx")


def cmd_faculty(args: argparse.Namespace) -> None:
    with MSRITFacultyPageClient(crawl_delay_seconds=1.0) as client:
        discoverer = FacultyDiscoverer(client=client)
        records = discoverer.discover_and_save(args.faculty)
    print(f"{len(records)} faculty across {len(discoverer.department_counts)} departments "
          f"-> {args.faculty}")


def cmd_scan(args: argparse.Namespace) -> None:
    summary = run_scan(
        args.db,
        args.cache,
        workers=args.workers,
        limit=args.limit,
        journals=args.journal,
        reprocess=args.reprocess,
    )
    print(summary)
    if summary.pdfs_failed:
        print(f"{summary.pdfs_failed} PDF(s) failed; run scan again to retry them.")


def cmd_export(args: argparse.Namespace) -> None:
    summary = export_workbook(args.db, args.faculty, args.out)
    print(f"{summary} -> {args.out}")


def cmd_search(args: argparse.Namespace) -> None:
    query = " ".join(args.query)
    if not query.strip():
        sys.exit('Give a name to search for, e.g.  search Rajarajeswari')
    print(format_hits(query, search(query, args.db, args.faculty)))


def cmd_patents(args: argparse.Namespace) -> None:
    try:
        result = list_patents(args.db, args.faculty, args.department)
    except UnknownDepartmentError as error:
        sys.exit(format_unknown_department(error))
    print(format_listing(result))


def cmd_all(args: argparse.Namespace) -> None:
    cmd_faculty(args)
    cmd_scan(args)
    cmd_export(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="msrit_patent_intelligence", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command",
                        choices=["faculty", "scan", "export", "all", "search", "patents"])
    parser.add_argument("query", nargs="*", help="faculty name for the search command")
    parser.add_argument("--department", "--dept",
                        help="patents command: only patents with faculty from this department, "
                             "e.g. cse, me, ai_ds (part of a code also works: chem)")
    parser.add_argument("--faculty", type=Path, default=FACULTY_PATH)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--cache", type=Path, default=CACHE_DIR)
    parser.add_argument("--out", type=Path, default=EXCEL_PATH)
    parser.add_argument("--workers", type=int, default=6,
                        help="parallel downloads (IPO throttles each to ~0.2 MB/s; max 8)")
    parser.add_argument("--limit", type=int, help="only the N newest journals")
    parser.add_argument("--journal", action="append", help="specific issue, e.g. 46/2026")
    parser.add_argument("--reprocess", action="store_true",
                        help="re-parse cached text offline, no downloads")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if not 1 <= args.workers <= 8:
        sys.exit("--workers must be between 1 and 8 (be polite to the IPO server)")
    started = time.monotonic()
    commands = {
        "faculty": cmd_faculty,
        "scan": cmd_scan,
        "export": cmd_export,
        "all": cmd_all,
        "search": cmd_search,
        "patents": cmd_patents,
    }
    commands[args.command](args)
    print(f"Done in {time.monotonic() - started:.1f}s")


if __name__ == "__main__":
    main()
