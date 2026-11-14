"""Grounding and attribution safeguards for the local QA layer."""

from datetime import datetime, timezone

import pytest

from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.resolution.matching import FacultyPatentMatch
from msrit_patent_intelligence.retrieval.qa import (
    DeterministicAnswerGenerator,
    GeneratedAnswer,
    GroundedQuestionAnswering,
    GroundingViolation,
)


def patent(
    application: str,
    title: str = "Solar invention",
    inventor: str = "S. RAJARAJESWARI",
) -> PatentRecord:
    return PatentRecord(
        patent_id=application,
        application_number=application,
        title=title,
        inventors=[inventor],
        applicants=["Ramaiah Institute of Technology"],
        source="ipindia_patent_journal",
        source_url="https://example.test/source",
        retrieved_at=datetime(2026, 9, 20, tzinfo=timezone.utc),
        journal_number="30/2025",
        journal_publication_date="25/07/2025",
        journal_part="II",
        journal_page_url="https://example.test/page",
        original_filename="journal.pdf",
        file_hash="hash",
    )


def match(
    record: PatentRecord,
    *,
    name: str = "Dr. S. Rajarajeswari",
    confidence: str = "HIGH",
) -> FacultyPatentMatch:
    faculty = FacultyRecord(
        faculty_id=name.casefold().replace(" ", "-"),
        name=name,
        normalized_name=name.casefold(),
        department="Computer Science",
        source_url="https://example.test/faculty",
    )
    return FacultyPatentMatch(
        faculty=faculty,
        patent=record,
        inventor_name=record.inventors[0],
        confidence=confidence,  # type: ignore[arg-type]
        reason_codes=["NORMALIZED_INVENTOR_NAME", "INSTITUTION_MATCH"]
        if confidence == "HIGH"
        else ["NORMALIZED_INVENTOR_NAME"],
        reason="grounded test evidence",
    )


def test_high_faculty_answer_preserves_confidence_and_reason_codes() -> None:
    record = patent("APP-HIGH")
    package, answer = GroundedQuestionAnswering().ask(
        "What evidence supports the Dr. S. Rajarajeswari attribution?",
        [record],
        [match(record)],
    )

    assert package.faculty_match_evidence[0].confidence == "HIGH"
    assert "INSTITUTION_MATCH" in package.faculty_match_evidence[0].reason_codes
    assert "APP-HIGH" in answer.citation_ids


def test_medium_faculty_answer_is_not_verified_attribution() -> None:
    record = patent("APP-MEDIUM", inventor="N. Kavitha")
    medium = match(record, name="Dr. Kavitha N", confidence="MEDIUM")
    package, answer = GroundedQuestionAnswering().ask(
        "What patents are associated with Dr. Kavitha N?",
        [record],
        [medium],
    )

    assert package.faculty_match_evidence[0].confidence == "MEDIUM"
    assert "candidate" in answer.text.casefold()
    assert "not verified attribution" in answer.text.casefold()


def test_unattributed_corpus_record_is_not_attributed() -> None:
    record = patent("APP-UNATTRIBUTED")
    package, answer = GroundedQuestionAnswering().ask(
        "What patents were found but could not be attributed to MSRIT faculty?",
        [record],
        [],
    )

    assert package.patent_evidence
    assert package.faculty_match_evidence == []
    assert package.unattributed_corpus_records
    assert "attribution was not established" in answer.text


def test_no_supporting_record_has_bounded_answer() -> None:
    package, answer = GroundedQuestionAnswering().ask(
        "What is the title of application 999999999999?",
        [patent("APP-1")],
        [],
    )

    assert package.patent_evidence == []
    assert "does not establish that no patent exists" in answer.text


def test_publication_number_question_is_explicitly_limited() -> None:
    record = patent("202541066655")
    _, answer = GroundedQuestionAnswering().ask(
        "What is the publication number of application 202541066655?",
        [record],
        [],
    )

    assert "unavailable" in answer.text.casefold()
    assert "publication number" in answer.text.casefold()


def test_multiple_records_and_provenance_are_cited() -> None:
    first = patent("APP-1", "First invention")
    second = patent("APP-2", "Second invention")
    package, answer = GroundedQuestionAnswering().ask(
        "What patents were published in journal 30/2025?",
        [first, second],
        [],
    )

    assert len(package.patent_evidence) == 2
    assert set(answer.citation_ids) == {"APP-1", "APP-2"}
    assert all(
        citation.provenance.journal_page_url == "https://example.test/page"
        for citation in package.patent_evidence
    )


def test_natural_inventor_question_matches_reordered_journal_name() -> None:
    record = patent("APP-SHILPA", inventor="CHAUDHARI, Shilpa")
    package, answer = GroundedQuestionAnswering().ask(
        "What are the patents done by Dr.Shilpa Chaudhari?",
        [record, patent("APP-OTHER", inventor="Another Inventor")],
        [],
    )

    assert package.intent == "inventor"
    assert [item.evidence_id for item in package.patent_evidence] == [
        "APP-SHILPA"
    ]
    assert "APP-SHILPA" in answer.text
    assert "Another Inventor" not in answer.text


def test_question_asking_patents_listed_for_inventor_filters_by_that_name() -> None:
    matching = patent("APP-SHILPA", inventor="CHAUDHARI, Shilpa")
    unrelated = patent("APP-OTHER", inventor="SHRIDHAR BANGARPET")
    package, _ = GroundedQuestionAnswering().ask(
        "What patents are listed for Dr. Shilpa Chaudhari?",
        [matching, unrelated],
        [],
    )

    assert package.intent == "inventor"
    assert [item.evidence_id for item in package.patent_evidence] == [
        "APP-SHILPA"
    ]


def test_question_interpretation_accepts_shortened_known_names() -> None:
    record = patent("APP-ASHA", inventor="SHARMA, Asha")
    asha = match(record, name="Mrs,Asha Sharma", confidence="MEDIUM")
    package, _ = GroundedQuestionAnswering().ask(
        "Show patents involving Asha Sharma.",
        [record],
        [asha],
    )

    assert package.faculty_match_evidence[0].faculty_name == "Mrs,Asha Sharma"


def test_provider_cannot_invent_attribution() -> None:
    class InventingGenerator:
        def generate(self, evidence) -> GeneratedAnswer:
            return GeneratedAnswer(
                text="This is a faculty relationship.",
                attributed_match_ids=["invented-patent-id"],
            )

    record = patent("APP-UNATTRIBUTED")
    with pytest.raises(GroundingViolation, match="without persisted match"):
        GroundedQuestionAnswering(InventingGenerator()).ask(
            "Show patents involving Ramaiah Institute of Technology",
            [record],
            [],
        )


def test_review_evidence_is_explicitly_represented() -> None:
    record = patent("APP-REVIEW", inventor="Common Name")
    review = match(record, name="Common Name", confidence="REVIEW")
    package, _ = GroundedQuestionAnswering().ask(
        "What patents are associated with Common Name?",
        [record],
        [review],
    )

    evidence = package.faculty_match_evidence[0]
    assert evidence.confidence == "REVIEW"


def test_empty_retrieval_does_not_create_relationships() -> None:
    package, answer = GroundedQuestionAnswering().ask(
        "What patents are associated with Dr. S. Rajarajeswari?",
        [],
        [],
    )

    assert package.faculty_match_evidence == []
    assert package.unattributed_corpus_records == []
    assert answer.attributed_match_ids == []


def test_answer_citations_reference_only_package_evidence() -> None:
    class CitingGenerator(DeterministicAnswerGenerator):
        def generate(self, evidence) -> GeneratedAnswer:
            return GeneratedAnswer(
                text="grounded",
                citation_ids=[evidence.patent_evidence[0].evidence_id],
            )

    record = patent("APP-CITE")
    package, answer = GroundedQuestionAnswering(CitingGenerator()).ask(
        "What patents mention Ramaiah Institute of Technology?",
        [record],
        [],
    )

    assert answer.citation_ids == [package.patent_evidence[0].evidence_id]
