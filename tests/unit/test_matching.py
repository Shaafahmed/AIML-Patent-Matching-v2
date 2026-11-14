"""Fixture-free tests for journal-only faculty matching."""

import json
from datetime import datetime, timezone

from msrit_patent_intelligence.discovery.models import FacultyRecord
from msrit_patent_intelligence.patents.models import PatentRecord
from msrit_patent_intelligence.resolution.matching import FacultyPatentMatcher
from msrit_patent_intelligence.resolution.repository import (
    FacultyPatentMatchJsonRepository,
)


def faculty(name: str, identifier: str = "faculty-1") -> FacultyRecord:
    return FacultyRecord(
        faculty_id=identifier,
        name=name,
        normalized_name=name.casefold(),
        department="cse",
        source_url="https://www.msrit.edu/faculty",
    )


def patent(
    inventors: list[str],
    *,
    applicants: list[str] | None = None,
    identifier: str = "202699000111",
) -> PatentRecord:
    return PatentRecord(
        patent_id=identifier,
        application_number=identifier,
        title="Journal invention",
        inventors=inventors,
        applicants=applicants or [],
        source="ipindia_patent_journal",
        source_url="https://search.ipindia.gov.in/IPOJournal/Journal/ViewJournal",
        retrieved_at=datetime(2026, 9, 20, tzinfo=timezone.utc),
        journal_number="38/2026",
        journal_publication_date="18/09/2026",
        journal_part="II",
        original_filename="journal-part-ii.pdf",
        journal_page_url="https://search.ipindia.gov.in/IPOJournal/Journal/Patent",
        journal_page_number=None,
    )


def test_exact_and_normalized_name_matches_preserve_provenance() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Dr. Asha Rao")],
        [patent(["Dr. Asha Rao"], applicants=["Ramaiah Institute of Technology"])],
    )

    assert len(matches) == 1
    result = matches[0]
    assert result.confidence == "HIGH"
    assert result.reason_codes == ["EXACT_INVENTOR_NAME", "INSTITUTION_MATCH"]
    assert result.patent.journal_number == "38/2026"
    assert result.patent.journal_page_number is None


def test_case_whitespace_and_punctuation_differences_match() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Asha Rao")],
        [patent(["  ASHA-RAO  "])],
    )

    assert len(matches) == 1
    assert matches[0].reason_codes == ["NORMALIZED_INVENTOR_NAME"]
    assert matches[0].confidence == "MEDIUM"


def test_reordered_initial_and_name_match_when_unique() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Kavitha N")],
        [patent(["N. Kavitha"])],
    )

    assert len(matches) == 1
    assert matches[0].confidence == "MEDIUM"
    assert matches[0].reason_codes == ["NORMALIZED_INVENTOR_NAME"]


def test_reordered_surname_and_first_name_match_when_unique() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Asha Sharma")],
        [patent(["SHARMA, Asha"])],
    )

    assert len(matches) == 1
    assert matches[0].confidence == "MEDIUM"
    assert matches[0].reason_codes == ["NORMALIZED_INVENTOR_NAME"]


def test_reordered_match_is_case_and_punctuation_insensitive() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Kavitha N")],
        [patent(["n-kavitha"])],
    )

    assert len(matches) == 1


def test_partial_token_overlap_does_not_match_as_reordered_name() -> None:
    assert FacultyPatentMatcher().match(
        [faculty("Asha Sharma")],
        [patent(["Asha"])],
    ) == []


def test_different_token_multiset_does_not_match_as_reordered_name() -> None:
    assert FacultyPatentMatcher().match(
        [faculty("Asha Sharma")],
        [patent(["Sharma Asha Rao"])],
    ) == []


def test_reordered_name_collision_is_review_only() -> None:
    matches = FacultyPatentMatcher().match(
        [
            faculty("Asha Sharma", "asha-one"),
            faculty("Sharma Asha", "asha-two"),
        ],
        [patent(["SHARMA, Asha"], applicants=["Ramaiah Institute of Technology"])],
    )

    assert len(matches) == 2
    assert {item.confidence for item in matches} == {"REVIEW"}
    assert all(item.reason_codes == ["POSSIBLE_NAME_MATCH"] for item in matches)


def test_reordered_unique_institution_match_remains_high() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Kavitha N")],
        [patent(["N. Kavitha"], applicants=["MSRIT"])],
    )

    assert len(matches) == 1
    assert matches[0].confidence == "HIGH"
    assert matches[0].reason_codes == [
        "NORMALIZED_INVENTOR_NAME",
        "INSTITUTION_MATCH",
    ]


def test_exact_name_without_institution_is_medium() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Asha Rao")],
        [patent(["Asha Rao"])],
    )

    assert len(matches) == 1
    assert matches[0].confidence == "MEDIUM"
    assert matches[0].reason_codes == ["EXACT_INVENTOR_NAME"]


def test_siemens_name_only_match_is_medium() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Dr. G. M. Madhu")],
        [
            patent(
                ["G M, Madhu"],
                applicants=["SIEMENS AKTIENGESELLSCHAFT"],
            )
        ],
    )

    assert len(matches) == 1
    assert matches[0].confidence == "MEDIUM"
    assert matches[0].reason_codes == ["NORMALIZED_INVENTOR_NAME"]


def test_multiple_inventors_and_multiple_patents_match_independently() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Asha Rao")],
        [
            patent(["Other Inventor", "Asha Rao"], identifier="one"),
            patent(["Asha Rao"], identifier="two"),
        ],
    )

    assert [item.patent.application_number for item in matches] == ["one", "two"]


def test_multiple_faculty_inventors_produce_separate_relationships() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Asha Rao", "asha"), faculty("B Kumar", "b-kumar")],
        [patent(["Asha Rao", "B Kumar"])],
    )

    assert {item.faculty.faculty_id for item in matches} == {"asha", "b-kumar"}


def test_non_match_does_not_fabricate_relationships() -> None:
    assert FacultyPatentMatcher().match(
        [faculty("Asha Rao")],
        [patent(["Completely Different Person"])],
    ) == []


def test_ambiguous_name_is_review_only() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Asha Rao", "one"), faculty("Asha-Rao", "two")],
        [patent(["Asha Rao"])],
    )

    assert len(matches) == 2
    assert {item.confidence for item in matches} == {"REVIEW"}
    assert all(item.reason_codes == ["POSSIBLE_NAME_MATCH"] for item in matches)


def test_duplicate_patent_inputs_are_deduplicated() -> None:
    faculty_record = faculty("Asha Rao")
    record = patent(["Asha Rao"])
    assert len(FacultyPatentMatcher().match([faculty_record], [record, record])) == 1


def test_match_repository_preserves_journal_provenance(tmp_path) -> None:
    result = FacultyPatentMatcher().match(
        [faculty("Asha Rao")],
        [patent(["Asha Rao"])],
    )[0]

    output = FacultyPatentMatchJsonRepository(tmp_path / "matches.json").save(
        [result]
    )
    saved = json.loads(output.read_text(encoding="utf-8"))[0]
    assert saved["patent"]["journal_number"] == "38/2026"
    assert saved["patent"]["journal_part"] == "II"
    assert saved["patent"]["journal_page_number"] is None


def _initials_match(faculty_name: str, inventor: str):
    return FacultyPatentMatcher().match([faculty(faculty_name)], [patent([inventor])])


def test_real_initials_examples_match_at_medium() -> None:
    pairs = [
        ("Dr. Jyothilakshmi R.", "JYOTHILAKSHMI RAMASWAMY"),
        ("Dr. Sunith Babu L.", "SUNITH BABU LOGANATHAN"),
        ("Dr Sridhar B S", "SRIDHAR BANGARPET SHANKAR"),
        ("Vigneswaran CM", "VIGNESWARAN CHANDRA MOHAN"),
    ]
    for faculty_name, inventor in pairs:
        matches = _initials_match(faculty_name, inventor)
        assert len(matches) == 1, faculty_name
        assert matches[0].confidence == "MEDIUM"
        assert matches[0].reason_codes == ["INITIALS_EXPANDED"]


def test_initials_institution_match_stays_medium() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Dr. Jyothilakshmi R.")],
        [patent(["JYOTHILAKSHMI RAMASWAMY"], applicants=["MSRIT"])],
    )

    assert matches[0].confidence == "MEDIUM"
    assert matches[0].reason_codes == ["INITIALS_EXPANDED", "INSTITUTION_MATCH"]


def test_unexplained_leftover_token_does_not_match() -> None:
    assert _initials_match("Dr. Sridhar. S", "SRIDHAR BANGARPET SHANKAR") == []


def test_inventor_initials_match_expanded_faculty_name() -> None:
    matches = _initials_match("Sridhar Bangarpet Shankar", "DR. B S SRIDHAR")

    assert len(matches) == 1
    assert matches[0].reason_codes == ["INITIALS_EXPANDED"]


def test_initials_only_faculty_never_matches() -> None:
    assert _initials_match("G M", "GOPAL MOHAN") == []
    assert _initials_match("Kumar", "KUMAR SHARMA") == []


def test_duplicate_initials_faculty_are_review_only() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Kumar S", "one"), faculty("Kumar S.", "two")],
        [patent(["KUMAR SURESH"])],
    )

    assert len(matches) == 2
    assert {item.confidence for item in matches} == {"REVIEW"}
    assert all(item.reason_codes == ["INITIALS_EXPANDED"] for item in matches)


def test_exact_match_suppresses_initials_tier() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Sridhar B S", "initials"), faculty("Sridhar Bangarpet Shankar", "full")],
        [patent(["Sridhar Bangarpet Shankar"])],
    )

    assert [item.faculty.faculty_id for item in matches] == ["full"]


# ---------- loose tier: real journal spellings that the strict tiers miss ----------

LOOSE_MEDIUM = [
    ("Dr. Dinesh P. A.", "ASHWATHNARAYANA SETTY, Dinesh Pobbathy", "SUFFIX_IGNORED"),
    ("Dr. Dinesh P. A.", "DINESH POBBATHY ASWATHANARAYANA SHETTY", "SUFFIX_IGNORED"),
    ("Dr. Anilkumar T.", "ANIL KUMAR THYAGARAJU", "JOINED_NAME"),
    ("Dr. R. Hari Krishna", "MR. R. HARIKRISHNA", "JOINED_NAME"),
    ("Dr. Krishna Murthy T P", "Dr. Krishnamurthy T. P.", "JOINED_NAME"),
    ("Dr Basappa Yallur", "Dr. Basappa C Yallur", "EXTRA_INITIAL"),
    ("Mr. Nishanth R. Acharya", "ACHARYA, Nishanth", "EXTRA_INITIAL"),
    ("Rashmi Alva K.G.", "RASHMI ALVA", "EXTRA_INITIAL"),
    ("Dr. Shilpa Shashikant Chaudhari", "CHAUDHARI, Shilpa", "FACULTY_EXTRA_NAME"),
    ("Dr. A. Jagannatha Reddy", "Aswatha Reddy Jagannatha Reddy", "INITIALS_EXPANDED"),
]


def test_loose_tier_real_examples_match_at_medium() -> None:
    for faculty_name, inventor, code in LOOSE_MEDIUM:
        matches = _initials_match(faculty_name, inventor)
        assert len(matches) == 1, inventor
        assert matches[0].confidence == "MEDIUM", inventor
        assert matches[0].reason_codes[0] == "LOOSE_NAME_MATCH"
        assert code in matches[0].reason_codes, inventor


def test_loose_tier_spelling_variants_and_single_names_are_review() -> None:
    for faculty_name, inventor, code in [
        ("Dr. Jaya Christiyan K. G.", "GRACEJESYBAI, JAYA CHRISTIYIAN KUMARAVELU",
         "SPELLING_VARIANT"),
        ("Bijaylakhsmi Das", "BIJAYALAKSHMI DAS", "SPELLING_VARIANT"),
        ("Dr. Meeradevi A. K.", "Meeradevi", "SINGLE_NAME"),
        ("Dr. M. Nagabhushanam", "Dr. M. NAGABUSHANAM", "SPELLING_VARIANT"),
        ("Dr Basappa Yallur", "Dr. Basappa Chanabasappa Yallur", "INVENTOR_EXTRA_NAME"),
    ]:
        matches = _initials_match(faculty_name, inventor)
        assert len(matches) == 1, inventor
        assert matches[0].confidence == "REVIEW"
        assert code in matches[0].reason_codes


def test_loose_tier_rejects_different_people() -> None:
    for faculty_name, inventor in [
        ("Dr.T.Mrunalini", "M Mrunalini"),  # conflicting initials
        ("Rajesh M", "RAJESH K"),
        ("Dr. Anitha P", "Anitha"),  # single name too common
        ("Dr. Sujatha B.", "SUJATHA"),
        ("Dr. Gururaj", "GURURAJ LALAGI"),  # unexplained word in journal name
        ("Dr. Shilpa Chaudhari", "CHAUDHARI, Shilpa Rani"),
    ]:
        assert _initials_match(faculty_name, inventor) == [], inventor


def test_loose_tier_only_runs_when_strict_tiers_find_nothing() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Sudheer Kulkarni", "exact"), faculty("Dr. Sudheer D. Kulkarni", "loose")],
        [patent(["KULKARNI, SUDHEER"])],
    )

    assert [item.faculty.faculty_id for item in matches] == ["exact"]


def test_loose_tier_shared_by_two_faculty_is_review() -> None:
    matches = FacultyPatentMatcher().match(
        [faculty("Sudheer D. Kulkarni", "one"), faculty("Sudheer K. Kulkarni", "two")],
        [patent(["KULKARNI, SUDHEER"])],
    )

    assert {item.confidence for item in matches} == {"REVIEW"}
    assert len(matches) == 2


def test_loose_tier_rejects_false_positives_seen_in_real_data() -> None:
    for faculty_name, inventor in [
        ("Dr. T.N.R.Kumar", "THYAGARAJU, Anil Kumar"),  # join must not swallow "anil"
        ("Dr. Asha M Nair", "NAIR, Mydhili Krishnan"),  # different first name
        ("Dr. B.Suguna.Rao", "RAO, Bheemsain"),
        ("Pavan Kumar N", "NANDA KUMAR B S"),
        ("Nagabhushan A. M", "PROF. B.M. NAGABHUSHANA"),  # B vs A
        ("Dr. M.Shilpa", "SHILPA MANJUNATHA RAJAMMA"),
        ("Dr. Deepak R", "MR.DEEPAK V.R."),
        ("Asha Sharma", "Asha Sharma Rao"),  # extra word not between two matches
        ("Dr. M. Nagabhushanam", "Dr. K. NAGABUSHANAM"),  # fuzzy-only, initials differ
        ("Nagabhushan A. M", "B.M. NAGABHUSHANA"),
    ]:
        assert _initials_match(faculty_name, inventor) == [], inventor


def test_loose_tier_joined_names_match_exactly() -> None:
    for faculty_name, inventor in [
        ("Dr. B. P. Hari Chandra", "HARICHANDRA BOODHGIRI PRAHLAD"),
        ("Dr. Chandra Prabha M N", "Dr. Chandraprabha M. N."),
    ]:
        matches = _initials_match(faculty_name, inventor)
        assert len(matches) == 1, inventor
        assert "JOINED_NAME" in matches[0].reason_codes
