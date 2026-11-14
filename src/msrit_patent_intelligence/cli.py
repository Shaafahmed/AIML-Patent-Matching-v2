"""Command-line entry point for the project foundation."""

import argparse
import json
from pathlib import Path
from typing import cast

from msrit_patent_intelligence import __version__
from msrit_patent_intelligence.config import get_settings
from msrit_patent_intelligence.discovery.client import MSRITFacultyPageClient
from msrit_patent_intelligence.discovery.discoverer import FacultyDiscoverer
from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.logging_config import configure_logging
from msrit_patent_intelligence.patents.discoverer import PatentDiscoverer
from msrit_patent_intelligence.patents.http_client import PatentHttpClient
from msrit_patent_intelligence.patents.journal_client import (
    JournalHttpClient,
    JournalIssuePart,
)
from msrit_patent_intelligence.patents.journal_source import (
    JOURNAL_38_2026_PART_II,
    IPIndiaJournalSource,
    resolve_journal_issues,
)
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.patents.repository import PatentJsonRepository
from msrit_patent_intelligence.patents.sources import (
    GooglePatentsHtmlSource,
    IPIndiaPatentSource,
)
from msrit_patent_intelligence.resolution.matching import FacultyPatentMatcher
from msrit_patent_intelligence.resolution.repository import (
    FacultyPatentMatchJsonRepository,
)
from msrit_patent_intelligence.retrieval.qa import (
    DeterministicAnswerGenerator,
    EvidencePackage,
    GeneratedAnswer,
    GroundedQuestionAnswering,
)
from msrit_patent_intelligence.retrieval.search import (
    FacultyPatentMatchSearch,
    MatchQuery,
    PatentCorpusSearch,
    PatentQuery,
)


def _department_file(department: str) -> str:
    return department if department.endswith(".html") else f"{department}.html"


def _print_grounded_answer(
    package: EvidencePackage,
    answer: GeneratedAnswer,
    *,
    max_citations: int = 20,
) -> None:
    """Render a grounded answer and its source-backed evidence."""

    print("Answer:")
    print(answer.text)
    print()
    print(f"Intent: {package.intent}")
    if package.intent == "unattributed":
        citation_ids = list(
            dict.fromkeys(
                citation.evidence_id
                for citation in package.unattributed_corpus_records
            )
        )
    else:
        citation_ids = list(dict.fromkeys(answer.citation_ids))
    print(f"Evidence citations: {len(citation_ids)}")
    if answer.attributed_match_ids:
        print(
            "Persisted attribution evidence: "
            f"{len(answer.attributed_match_ids)}"
        )
    elif package.unattributed_corpus_records:
        print(
            "Attribution: "
            f"{len(package.unattributed_corpus_records)} retrieved patent "
            "records have no persisted faculty match."
        )
        if package.faculty_match_evidence:
            print(
                "Persisted matches among the retrieved corpus: "
                f"{len(package.faculty_match_evidence)}; these are not "
                "reported as unattributed records."
            )
    elif not package.patent_evidence:
        print(
            "Attribution: no supporting record was found in the currently "
            "indexed corpus; this does not establish that no patent exists."
        )
    if "publication number" in package.question.casefold():
        print(
            "Publication number: unavailable in the indexed PatentRecord data."
        )
    print()
    print("Evidence:")
    citations_by_id = {
        citation.evidence_id: citation
        for citation in (
            package.patent_evidence
            + package.faculty_match_evidence
            + package.unattributed_corpus_records
        )
    }
    shown_ids = citation_ids[:max_citations]
    if len(citation_ids) > max_citations:
        print(
            f"Showing {len(shown_ids)} of {len(citation_ids)} citations. "
            "Use narrower questions for a focused result."
        )
    for evidence_id in shown_ids:
        citation = citations_by_id.get(evidence_id)
        if citation is None:
            continue
        patent = citation.patent
        print(f"- [{citation.evidence_id}] {patent.title or '[untitled]'}")
        print(
            "  Application: "
            f"{patent.application_number or '[null]'}; "
            f"Journal: {citation.provenance.journal_number or '[null]'}; "
            f"Part: {citation.provenance.journal_part or '[null]'}"
        )
        print(
            "  Journal publication date: "
            f"{citation.provenance.journal_publication_date or '[null]'}"
        )
        if citation.faculty_name:
            confidence = citation.confidence or "unknown"
            print(
                f"  Faculty evidence: {citation.faculty_name}; "
                f"Confidence: {confidence}; "
                f"reason codes: "
                f"{', '.join(citation.reason_codes) or '[none]'}"
            )
        print(f"  Source URL: {citation.provenance.source_url}")
        print(
            "  Journal page URL: "
            f"{citation.provenance.journal_page_url or '[null]'}"
        )
        print(
            "  Original filename: "
            f"{citation.provenance.original_filename or '[null]'}"
        )
        print(f"  File hash: {citation.provenance.file_hash or '[null]'}")


def run_journal_matching(
    *,
    faculty_path: Path,
    output_path: Path,
    journal_pdf_dir: Path,
    source: IPIndiaJournalSource,
) -> dict[str, int]:
    """Run the local journal-only faculty matching pipeline."""

    faculty_payload = json.loads(faculty_path.read_text(encoding="utf-8"))
    faculty = [FacultyRecord.model_validate(item) for item in faculty_payload]
    downloaded = source.download_issue(
        JOURNAL_38_2026_PART_II,
        output_dir=journal_pdf_dir,
    )
    patents = source.parse_part_ii(downloaded)
    matches = FacultyPatentMatcher().match(faculty, patents)
    FacultyPatentMatchJsonRepository(output_path).save(matches)
    matched_faculty_ids = {match.faculty.faculty_id for match in matches}
    high_matches = sum(match.confidence == "HIGH" for match in matches)
    medium_matches = sum(match.confidence == "MEDIUM" for match in matches)
    review_matches = sum(match.confidence == "REVIEW" for match in matches)
    return {
        "faculty_records_loaded": len(faculty),
        "journal_records_parsed": len(patents),
        "duplicate_records_removed": source.last_duplicate_count,
        "matches": len(matches),
        "high_matches": high_matches,
        "medium_matches": medium_matches,
        "review_matches": review_matches,
        "unmatched_faculty_records": len(faculty) - len(matched_faculty_ids),
        "skipped_journal_records": source.last_skipped_count,
    }


def _merge_journal_records(
    records: list[PatentRecord],
) -> tuple[list[PatentRecord], int]:
    """Deduplicate stable cross-issue identifiers without fabricating data."""

    unique: dict[str, PatentRecord] = {}
    duplicates = 0
    for record in records:
        key = (
            record.application_number
            or record.publication_number
            or record.patent_id
        ).casefold()
        existing = unique.get(key)
        if existing is None:
            unique[key] = record
            continue
        for field in ("title", "inventors", "applicants"):
            current = getattr(existing, field)
            incoming = getattr(record, field)
            if current and incoming and current != incoming:
                raise ValueError(
                    f"Conflicting duplicate journal records for {key}: {field}"
                )
        duplicates += 1
        existing_score = sum(
            getattr(existing, field) is not None
            for field in (
                "journal_number",
                "journal_publication_date",
                "original_filename",
                "file_hash",
                "retrieved_at",
            )
        )
        incoming_score = sum(
            getattr(record, field) is not None
            for field in (
                "journal_number",
                "journal_publication_date",
                "original_filename",
                "file_hash",
                "retrieved_at",
            )
        )
        if incoming_score > existing_score:
            unique[key] = record
    return list(unique.values()), duplicates


def run_journal_matchings(
    *,
    faculty_path: Path,
    output_path: Path,
    journal_pdf_dir: Path,
    source: IPIndiaJournalSource,
    issues: list[JournalIssuePart],
    corpus_output_path: Path | None = None,
) -> dict[str, object]:
    """Process an explicit list of journal issues and persist one complete result."""

    faculty_payload = json.loads(faculty_path.read_text(encoding="utf-8"))
    faculty = [FacultyRecord.model_validate(item) for item in faculty_payload]
    all_records: list[PatentRecord] = []
    per_issue: list[dict[str, int | str]] = []
    total_skipped = 0
    for issue in issues:
        downloaded = source.download_issue(issue, output_dir=journal_pdf_dir)
        records = source.parse_part_ii(downloaded)
        per_issue.append(
            {
                "journal_number": issue.journal_number,
                "publication_date": issue.publication_date,
                "parsed_records": len(records),
                "duplicates_removed": source.last_duplicate_count,
                "skipped_records": source.last_skipped_count,
            }
        )
        total_skipped += source.last_skipped_count
        all_records.extend(records)
    unique_records, cross_duplicates = _merge_journal_records(all_records)
    if corpus_output_path is not None:
        PatentJsonRepository(corpus_output_path).save(unique_records)
    matches = FacultyPatentMatcher().match(faculty, unique_records)
    FacultyPatentMatchJsonRepository(output_path).save(matches)
    matched_faculty_ids = {match.faculty.faculty_id for match in matches}
    return {
        "issues_requested": len(issues),
        "issues_processed": len(per_issue),
        "issues_failed": 0,
        "per_issue": per_issue,
        "journal_records_parsed": len(all_records),
        "cross_issue_duplicates_removed": cross_duplicates,
        "matches": len(matches),
        "high_matches": sum(match.confidence == "HIGH" for match in matches),
        "medium_matches": sum(match.confidence == "MEDIUM" for match in matches),
        "review_matches": sum(match.confidence == "REVIEW" for match in matches),
        "unmatched_faculty_records": len(faculty) - len(matched_faculty_ids),
        "skipped_journal_records": total_skipped,
    }


def main() -> None:
    """Run the foundation CLI."""

    parser = argparse.ArgumentParser(
        description="MSRIT Faculty Patent Intelligence"
    )
    parser.add_argument(
        "--version",
        action="version",
        version=__version__,
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Load and validate local configuration.",
    )
    parser.add_argument(
        "--discover-faculty",
        action="store_true",
        help="Discover faculty from public MSRIT department pages.",
    )
    parser.add_argument(
        "--department",
        action="append",
        help="Limit discovery to a department filename or stem; may be repeated.",
    )
    parser.add_argument(
        "--page-url",
        action="append",
        help="Discover from an explicit public MSRIT faculty page URL.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="JSON output path (default: data/raw/faculty.json).",
    )
    parser.add_argument(
        "--discover-patents",
        action="store_true",
        help="Search patents for a bounded faculty subset by name.",
    )
    parser.add_argument(
        "--patent-source",
        choices=["ipindia", "google"],
        default="ipindia",
        help="Patent source; Google is an explicit free fallback.",
    )
    parser.add_argument(
        "--faculty-data",
        type=Path,
        default=Path("data/raw/faculty.json"),
        help="Faculty JSON input for patent discovery.",
    )
    parser.add_argument(
        "--faculty-limit",
        type=int,
        default=3,
        help="Maximum faculty names to search (default: 3).",
    )
    parser.add_argument(
        "--patent-output",
        type=Path,
        default=Path("data/raw/patents.json"),
        help="Patent JSON output path.",
    )
    parser.add_argument(
        "--match-journal",
        action="store_true",
        help=(
            "Match faculty records against the official IP India Patent "
            "Journal Part II."
        ),
    )
    parser.add_argument(
        "--journal-output",
        type=Path,
        default=Path("data/raw/faculty_patent_matches.json"),
        help="Journal match JSON output path.",
    )
    parser.add_argument(
        "--patent-corpus-output",
        type=Path,
        default=Path("data/raw/patent_corpus.json"),
        help="Full parsed journal corpus output path.",
    )
    parser.add_argument(
        "--journal-pdf-dir",
        type=Path,
        default=Path("data/raw"),
        help="Directory for the downloaded official journal PDF.",
    )
    parser.add_argument(
        "--match-journals",
        action="store_true",
        help="Match faculty records against explicitly listed journal issues.",
    )
    parser.add_argument(
        "--journal",
        action="append",
        help="Explicit journal number, for example 38/2026; may be repeated.",
    )
    parser.add_argument(
        "--search-matches",
        action="store_true",
        help="Search the local faculty-patent match JSON artifact.",
    )
    parser.add_argument(
        "--matches-data",
        type=Path,
        default=Path("data/raw/faculty_patent_matches.json"),
        help="Local faculty-patent match JSON input for search.",
    )
    parser.add_argument(
        "--search-patents",
        action="store_true",
        help="Search the complete locally persisted PatentRecord corpus.",
    )
    parser.add_argument(
        "--ask",
        help=(
            "Ask a grounded natural-language question over the local corpus."
        ),
    )
    parser.add_argument(
        "--max-citations",
        type=int,
        default=20,
        help="Maximum citations printed for --ask (default: 20).",
    )
    parser.add_argument(
        "--patent-data",
        type=Path,
        default=Path("data/raw/patent_corpus.json"),
        help="Local full patent corpus JSON input for search.",
    )
    parser.add_argument("--query", help="Case-insensitive search across match fields.")
    parser.add_argument("--faculty", help="Faculty-name substring filter.")
    parser.add_argument("--inventor", help="Inventor-name substring filter.")
    parser.add_argument("--title", help="Patent-title substring filter.")
    parser.add_argument(
        "--confidence",
        choices=["HIGH", "MEDIUM", "REVIEW"],
        help="Exact confidence filter.",
    )
    parser.add_argument(
        "--application-number",
        help="Application-number substring filter.",
    )
    parser.add_argument(
        "--publication-number",
        help="Publication-number substring filter.",
    )
    parser.add_argument("--journal-number", help="Journal-number substring filter.")
    parser.add_argument("--applicant", help="Applicant-name substring filter.")
    parser.add_argument(
        "--applicant-address",
        help="Applicant-address substring filter.",
    )
    parser.add_argument(
        "--journal-publication-date",
        help="Journal publication-date substring filter.",
    )
    parser.add_argument("--journal-part", help="Journal-part substring filter.")
    args = parser.parse_args()
    settings = get_settings()

    if args.ask is not None:
        question = args.ask.strip()
        if not question:
            parser.error("--ask requires a non-empty question")
        if args.max_citations < 1:
            parser.error("--max-citations must be positive")
        records = PatentJsonRepository(args.patent_data).load()
        matches = FacultyPatentMatchJsonRepository(args.matches_data).load()
        try:
            package, answer = GroundedQuestionAnswering(
                DeterministicAnswerGenerator()
            ).ask(
                question,
                records,
                matches,
            )
        except ValueError as exc:
            parser.error(f"grounded QA failed: {exc}")
        _print_grounded_answer(
            package,
            answer,
            max_citations=args.max_citations,
        )
        return

    if args.match_journals:
        if not args.journal:
            parser.error("--match-journals requires at least one --journal")
        configure_logging(settings.log_level)
        with JournalHttpClient(
            timeout_seconds=settings.request_timeout_seconds,
            crawl_delay_seconds=settings.crawl_delay_seconds,
        ) as client:
            page_html, _ = client.get_journal_page()
            issues = resolve_journal_issues(page_html, args.journal)
            multi_summary = run_journal_matchings(
                faculty_path=args.faculty_data,
                output_path=args.journal_output,
                journal_pdf_dir=args.journal_pdf_dir,
                source=IPIndiaJournalSource(client),
                issues=issues,
                corpus_output_path=args.patent_corpus_output,
            )
        print(f"Issues requested: {multi_summary['issues_requested']}")
        print(f"Issues successfully processed: {multi_summary['issues_processed']}")
        print(f"Issues failed/skipped: {multi_summary['issues_failed']}")
        per_issue = cast(
            list[dict[str, int | str]], multi_summary["per_issue"]
        )
        for item in per_issue:
            print(
                f"Issue {item['journal_number']}: "
                f"{item['parsed_records']} parsed, "
                f"{item['duplicates_removed']} duplicates removed, "
                f"{item['skipped_records']} skipped"
            )
        print(
            "Total journal records parsed: "
            f"{multi_summary['journal_records_parsed']}"
        )
        print(
            "Cross-issue duplicates removed: "
            f"{multi_summary['cross_issue_duplicates_removed']}"
        )
        print(f"Total FacultyPatentMatch records: {multi_summary['matches']}")
        print(f"HIGH: {multi_summary['high_matches']}")
        print(f"MEDIUM: {multi_summary['medium_matches']}")
        print(f"REVIEW: {multi_summary['review_matches']}")
        print(f"Unmatched faculty: {multi_summary['unmatched_faculty_records']}")
        print(f"Skipped journal records: {multi_summary['skipped_journal_records']}")
        print(f"Output path: {args.journal_output}")
        return

    if args.search_patents:
        patent_records = PatentJsonRepository(args.patent_data).load()
        patent_query = PatentQuery(
            query=args.query,
            inventor=args.inventor,
            applicant=args.applicant,
            applicant_address=args.applicant_address,
            title=args.title,
            application_number=args.application_number,
            publication_number=args.publication_number,
            journal_number=args.journal_number,
            journal_publication_date=args.journal_publication_date,
            journal_part=args.journal_part,
        )
        patent_results = PatentCorpusSearch().search(patent_records, patent_query)
        print(f"Patent records: {len(patent_results)}")
        for index, patent in enumerate(patent_results, start=1):
            print(f"{index}. {patent.title or '[untitled]'}")
            print(f"   Inventors: {', '.join(patent.inventors) or '[none]'}")
            print(f"   Applicants: {', '.join(patent.applicants) or '[none]'}")
            print(
                "   Application/publication: "
                f"{patent.application_number or '[null]'} / "
                f"{patent.publication_number or '[null]'}"
            )
            print(
                "   Journal: "
                f"{patent.journal_number or '[null]'} "
                f"({patent.journal_part or '[null]'})"
            )
            print(f"   Source: {patent.source_url}")
        return

    if args.search_matches:
        matches = FacultyPatentMatchJsonRepository(args.matches_data).load()
        match_query = MatchQuery(
            query=args.query,
            faculty=args.faculty,
            department=args.department[-1] if args.department else None,
            inventor=args.inventor,
            title=args.title,
            confidence=args.confidence,
            application_number=args.application_number,
            publication_number=args.publication_number,
            journal_number=args.journal_number,
        )
        match_results = FacultyPatentMatchSearch().search(matches, match_query)
        print(f"Matching records: {len(match_results)}")
        for index, match in enumerate(match_results, start=1):
            patent = match.patent
            print(f"{index}. {match.faculty.name} - {patent.title or '[untitled]'}")
            print(f"   Department: {match.faculty.department or '[unknown]'}")
            print(f"   Confidence: {match.confidence}")
            print(f"   Reason codes: {', '.join(match.reason_codes)}")
            print(
                "   Application/publication: "
                f"{patent.application_number or '[null]'} / "
                f"{patent.publication_number or '[null]'}"
            )
            print(
                "   Journal: "
                f"{patent.journal_number or '[null]'} "
                f"({patent.journal_part or '[null]'})"
            )
            print(f"   Source: {patent.source}")
        return

    if args.check_config:
        print(f"Configuration loaded for {settings.app_env} environment.")

    if args.discover_faculty:
        configure_logging(settings.log_level)
        page_urls = args.page_url
        if not page_urls and args.department:
            page_urls = [
                f"https://www.msrit.edu/department/faculty.html?dept="
                f"{_department_file(department)}"
                for department in args.department
            ]
        departments = args.department if args.department else None
        with MSRITFacultyPageClient(
            timeout_seconds=settings.request_timeout_seconds,
            crawl_delay_seconds=settings.crawl_delay_seconds,
        ) as client:
            discoverer = FacultyDiscoverer(
                client=client,
                page_urls=page_urls,
                departments=departments,
            )
            faculty_records = discoverer.discover_and_save(
                args.output or settings.raw_data_dir / "faculty.json"
            )
        print(f"Departments discovered: {len(discoverer.department_counts)}")
        for department, count in discoverer.department_counts.items():
            print(f"  {department}: {count}")
        print(f"Discovered {len(faculty_records)} faculty records.")
        print(f"Duplicate records removed: {discoverer.duplicate_count}")

    if args.discover_patents:
        configure_logging(settings.log_level)
        faculty_payload = json.loads(
            args.faculty_data.read_text(encoding="utf-8")
        )
        faculty = [FacultyRecord.model_validate(item) for item in faculty_payload]
        selected_faculty = faculty[: max(args.faculty_limit, 0)]
        with PatentHttpClient(
            timeout_seconds=settings.request_timeout_seconds,
            crawl_delay_seconds=settings.crawl_delay_seconds,
        ) as client:
            source = (
                GooglePatentsHtmlSource(client)
                if args.patent_source == "google"
                else IPIndiaPatentSource(client)
            )
            patent_discoverer = PatentDiscoverer(source)
            candidates = []
            for member in selected_faculty:
                candidates.extend(patent_discoverer.discover_for_faculty(member))
        unique = {
            PatentDiscoverer._deduplication_key(record): record
            for record in candidates
        }
        PatentJsonRepository(args.patent_output).save(list(unique.values()))
        print(f"Faculty names searched: {len(selected_faculty)}")
        print(f"Patent candidates saved: {len(unique)}")
        if patent_discoverer.last_limitation:
            print(f"Source limitation: {patent_discoverer.last_limitation}")

    if args.match_journal:
        configure_logging(settings.log_level)
        with JournalHttpClient(
            timeout_seconds=settings.request_timeout_seconds,
            crawl_delay_seconds=settings.crawl_delay_seconds,
        ) as client:
            summary = run_journal_matching(
                faculty_path=args.faculty_data,
                output_path=args.journal_output,
                journal_pdf_dir=args.journal_pdf_dir,
                source=IPIndiaJournalSource(
                    # The journal source uses only the public journal download.
                    client
                ),
            )
        print(f"Faculty records loaded: {summary['faculty_records_loaded']}")
        print(f"Journal records parsed: {summary['journal_records_parsed']}")
        print(f"Duplicate records removed: {summary['duplicate_records_removed']}")
        print(f"Matches: {summary['matches']}")
        print(f"HIGH matches: {summary['high_matches']}")
        print(f"MEDIUM matches: {summary['medium_matches']}")
        print(f"REVIEW matches: {summary['review_matches']}")
        print(
            "Unmatched faculty records: "
            f"{summary['unmatched_faculty_records']}"
        )
        print(
            "Skipped journal records: "
            f"{summary['skipped_journal_records']}"
        )
        print(f"Match output: {args.journal_output}")


if __name__ == "__main__":
    main()
