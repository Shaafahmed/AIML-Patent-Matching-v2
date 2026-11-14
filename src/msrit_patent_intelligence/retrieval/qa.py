"""Grounded question answering over the local patent evidence boundary."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from ..patents.models import PatentRecord
from ..resolution.matching import FacultyPatentMatch, MatchConfidence
from .search import (
    FacultyRetrievalResult,
    GroundedPatentRetrieval,
    MatchQuery,
    PatentQuery,
)

QuestionIntent = Literal[
    "faculty",
    "inventor",
    "patent",
    "high_confidence_faculty",
    "attribution_evidence",
    "unattributed",
    "unknown",
]


class JournalProvenance(BaseModel):
    """Source metadata that must accompany every grounded citation."""

    journal_number: str | None
    journal_publication_date: str | None
    journal_part: str | None
    source_url: str
    journal_page_url: str | None
    original_filename: str | None
    file_hash: str | None
    application_number: str | None

    @classmethod
    def from_patent(cls, patent: PatentRecord) -> JournalProvenance:
        return cls(
            journal_number=patent.journal_number,
            journal_publication_date=patent.journal_publication_date,
            journal_part=patent.journal_part,
            source_url=patent.source_url,
            journal_page_url=patent.journal_page_url,
            original_filename=patent.original_filename,
            file_hash=patent.file_hash,
            application_number=patent.application_number,
        )


class EvidenceCitation(BaseModel):
    """A citation to one source-backed patent and optional attribution evidence."""

    evidence_id: str
    patent: PatentRecord
    provenance: JournalProvenance
    faculty_name: str | None = None
    confidence: MatchConfidence | None = None
    reason_codes: list[str] = Field(default_factory=list)

    @classmethod
    def from_patent(
        cls,
        patent: PatentRecord,
        match: FacultyPatentMatch | None = None,
    ) -> EvidenceCitation:
        return cls(
            evidence_id=patent.patent_id,
            patent=patent,
            provenance=JournalProvenance.from_patent(patent),
            faculty_name=match.faculty.name if match else None,
            confidence=match.confidence if match else None,
            reason_codes=list(match.reason_codes) if match else [],
        )


class EvidencePackage(BaseModel):
    """The complete bounded evidence handed to an answer generator."""

    question: str
    intent: QuestionIntent
    patent_evidence: list[EvidenceCitation] = Field(default_factory=list)
    faculty_match_evidence: list[EvidenceCitation] = Field(default_factory=list)
    unattributed_corpus_records: list[EvidenceCitation] = Field(default_factory=list)

    @property
    def citation_ids(self) -> set[str]:
        return {
            citation.evidence_id
            for citation in (
                self.patent_evidence
                + self.faculty_match_evidence
                + self.unattributed_corpus_records
            )
        }


class GeneratedAnswer(BaseModel):
    """Provider output with explicit citation and attribution claims."""

    text: str
    citation_ids: list[str] = Field(default_factory=list)
    attributed_match_ids: list[str] = Field(default_factory=list)


class GroundingViolation(ValueError):
    """Raised when a provider output claims evidence outside its package."""


class AnswerGenerator(Protocol):
    """Provider-neutral answer-generation boundary."""

    def generate(self, evidence: EvidencePackage) -> GeneratedAnswer:
        """Generate only from the supplied evidence package."""


@dataclass(frozen=True)
class InterpretedQuestion:
    """Deterministic query interpretation used by the local QA service."""

    intent: QuestionIntent
    patent_query: PatentQuery
    match_query: MatchQuery


class DeterministicQuestionInterpreter:
    """Interpret supported question forms without semantic or external search."""

    def interpret(
        self,
        question: str,
        matches: Sequence[FacultyPatentMatch],
    ) -> InterpretedQuestion:
        lowered = question.casefold()
        faculty_name = self._known_faculty_name(question, matches)
        named_inventor = (
            None if faculty_name else self._named_inventor(question)
        )
        application = self._search_value(
            r"\b\d{6,}\b",
            question,
        )
        journal = self._search_value(r"\b\d{1,3}/\d{4}\b", question)
        applicant = self._known_applicant(question, matches)
        inventor = self._faculty_search_term(faculty_name) or named_inventor
        if "high" in lowered and "faculty" in lowered:
            return InterpretedQuestion(
                intent="high_confidence_faculty",
                patent_query=PatentQuery(),
                match_query=MatchQuery(confidence="HIGH"),
            )
        if "evidence" in lowered and faculty_name:
            intent: QuestionIntent = "attribution_evidence"
        elif "could not be attributed" in lowered or "unattributed" in lowered:
            intent = "unattributed"
        elif faculty_name:
            intent = "faculty"
        elif named_inventor:
            intent = "inventor"
        elif application or journal or applicant:
            intent = "patent"
        else:
            intent = "unknown"
        return InterpretedQuestion(
            intent=intent,
            patent_query=PatentQuery(
                inventor=inventor,
                applicant=applicant,
                application_number=application,
                journal_number=journal,
            ),
            match_query=MatchQuery(faculty=faculty_name),
        )

    @staticmethod
    def _search_value(pattern: str, question: str) -> str | None:
        match = re.search(pattern, question, flags=re.I)
        return match.group(0) if match else None

    @staticmethod
    def _named_inventor(question: str) -> str | None:
        match = re.search(
            r"\b(?:by|for)\s+((?:(?:dr|prof|professor|mr|mrs|ms)\.?\s*)?"
            r"[\w][\w.'’\-]*(?:\s+(?!(?:in|from|during|journal|issue)\b)"
            r"[\w][\w.'’\-]*){0,3})",
            question,
            flags=re.I,
        )
        if match is None:
            return None
        name = match.group(1).strip(" .,'’")
        return name or None

    @staticmethod
    def _known_faculty_name(
        question: str,
        matches: Sequence[FacultyPatentMatch],
    ) -> str | None:
        candidates = sorted(
            {match.faculty.name for match in matches},
            key=len,
            reverse=True,
        )
        question_tokens = set(re.findall(r"[a-z0-9]+", question.casefold()))
        return next(
            (
                candidate
                for candidate in candidates
                if set(
                    token
                    for token in re.findall(
                        r"[a-z0-9]+",
                        re.sub(
                            r"\b(?:dr|prof|professor|mr|mrs|ms)\b",
                            " ",
                            candidate.casefold(),
                        ),
                    )
                    if len(token) > 2
                ).issubset(question_tokens)
            ),
            None,
        )

    @staticmethod
    def _known_applicant(
        question: str,
        matches: Sequence[FacultyPatentMatch],
    ) -> str | None:
        applicants = sorted(
            {
                applicant
                for match in matches
                for applicant in match.patent.applicants
            },
            key=len,
            reverse=True,
        )
        question_tokens = set(re.findall(r"[a-z0-9]+", question.casefold()))
        return next(
            (
                applicant
                for applicant in applicants
                if len(
                    set(re.findall(r"[a-z0-9]+", applicant.casefold()))
                    & question_tokens
                )
                >= min(2, len(re.findall(r"[a-z0-9]+", applicant.casefold())))
            ),
            None,
        )

    @staticmethod
    def _faculty_search_term(name: str | None) -> str | None:
        if not name:
            return None
        tokens = re.findall(r"[A-Za-z]+", name)
        tokens = [
            token
            for token in tokens
            if token.casefold() not in {"dr", "prof", "professor", "mr", "mrs", "ms"}
        ]
        return max(tokens, key=len) if tokens else None


class DeterministicAnswerGenerator:
    """Safe local generator useful for tests and offline operation."""

    def generate(self, evidence: EvidencePackage) -> GeneratedAnswer:
        citations = [
            citation.evidence_id
            for citation in evidence.patent_evidence
        ]
        attributed = [
            citation.evidence_id
            for citation in evidence.faculty_match_evidence
            if citation.confidence is not None
        ]
        if not evidence.patent_evidence:
            text = (
                "No supporting record was found in the currently indexed corpus. "
                "This does not establish that no patent exists."
            )
        elif evidence.intent == "inventor":
            details = [
                (
                    f"{citation.patent.title or '[untitled]'} "
                    f"(application "
                    f"{citation.patent.application_number or 'unavailable'}) "
                    f"[{citation.evidence_id}]"
                )
                for citation in evidence.patent_evidence[:10]
            ]
            remaining = len(evidence.patent_evidence) - len(details)
            suffix = f" and {remaining} more" if remaining else ""
            text = (
                f"Found {len(evidence.patent_evidence)} journal record(s) "
                "listing a matching inventor: "
                + "; ".join(details)
                + suffix
                + "."
            )
        elif "publication number" in evidence.question.casefold():
            text = (
                "The requested publication number is unavailable in the indexed "
                "PatentRecord data. The application and journal evidence are "
                "available in the cited record."
            )
        elif evidence.intent == "unattributed":
            text = (
                "Patent records were found in the approved corpus, but "
                "faculty attribution was not established by persisted matches."
            )
        elif evidence.intent in {
            "faculty",
            "attribution_evidence",
            "high_confidence_faculty",
        } and evidence.faculty_match_evidence:
            details = []
            for citation in evidence.faculty_match_evidence:
                if citation.confidence == "HIGH":
                    label = "strong journal-supported institutional evidence"
                elif citation.confidence == "MEDIUM":
                    label = (
                        "deterministic candidate relationship, "
                        "not verified attribution"
                    )
                else:
                    label = "ambiguous relationship requiring review"
                details.append(
                    f"{citation.faculty_name}: {label} "
                    f"({', '.join(citation.reason_codes) or 'no reason code'})"
                )
            text = "Retrieved faculty evidence: " + "; ".join(details) + "."
        else:
            text = "Retrieved patent records from the approved local corpus."
        return GeneratedAnswer(
            text=text,
            citation_ids=citations
            + [
                citation.evidence_id
                for citation in evidence.faculty_match_evidence
            ],
            attributed_match_ids=attributed,
        )


class GroundedQuestionAnswering:
    """Retrieve bounded evidence and validate provider output against it."""

    def __init__(
        self,
        generator: AnswerGenerator | None = None,
        *,
        interpreter: DeterministicQuestionInterpreter | None = None,
        retriever: GroundedPatentRetrieval | None = None,
    ) -> None:
        self.generator = generator or DeterministicAnswerGenerator()
        self.interpreter = interpreter or DeterministicQuestionInterpreter()
        self.retriever = retriever or GroundedPatentRetrieval()

    def ask(
        self,
        question: str,
        records: Iterable[PatentRecord],
        matches: Iterable[FacultyPatentMatch],
    ) -> tuple[EvidencePackage, GeneratedAnswer]:
        record_list = list(records)
        match_list = list(matches)
        interpretation = self.interpreter.interpret(question, match_list)
        if interpretation.intent == "high_confidence_faculty":
            interpretation = InterpretedQuestion(
                intent=interpretation.intent,
                patent_query=PatentQuery(),
                match_query=interpretation.match_query,
            )
        result: FacultyRetrievalResult = self.retriever.retrieve_for_faculty(
            record_list,
            match_list,
            patent_query=interpretation.patent_query,
            match_query=interpretation.match_query,
        )
        if interpretation.intent in {
            "faculty",
            "attribution_evidence",
            "high_confidence_faculty",
        }:
            matched_ids = {
                match.patent.patent_id for match in result.faculty_matches
            }
            result = FacultyRetrievalResult(
                patent_records=[
                    record
                    for record in result.patent_records
                    if record.patent_id in matched_ids
                ],
                faculty_matches=result.faculty_matches,
                unmatched_patent_records=[],
            )
        matched_by_id = {
            match.patent.patent_id: match for match in result.faculty_matches
        }
        patent_evidence = [
            EvidenceCitation.from_patent(record, matched_by_id.get(record.patent_id))
            for record in result.patent_records
        ]
        match_ids = set(matched_by_id)
        unattributed = [
            citation
            for citation in patent_evidence
            if citation.evidence_id not in match_ids
        ]
        package = EvidencePackage(
            question=question,
            intent=interpretation.intent,
            patent_evidence=patent_evidence,
            faculty_match_evidence=[
                EvidenceCitation.from_patent(match.patent, match)
                for match in result.faculty_matches
            ],
            unattributed_corpus_records=unattributed,
        )
        answer = self.generator.generate(package)
        self._validate(package, answer)
        return package, answer

    @staticmethod
    def _validate(
        package: EvidencePackage,
        answer: GeneratedAnswer,
    ) -> None:
        unknown_citations = set(answer.citation_ids) - package.citation_ids
        if unknown_citations:
            raise GroundingViolation(
                "Answer cited evidence outside the retrieved package: "
                + ", ".join(sorted(unknown_citations))
            )
        match_ids = {
            citation.evidence_id
            for citation in package.faculty_match_evidence
        }
        unknown_attributions = set(answer.attributed_match_ids) - match_ids
        if unknown_attributions:
            raise GroundingViolation(
                "Answer claimed faculty attribution without persisted match "
                "evidence: "
                + ", ".join(sorted(unknown_attributions))
            )
        if not set(answer.attributed_match_ids).issubset(answer.citation_ids):
            raise GroundingViolation(
                "Faculty attribution evidence must also be cited."
            )
        medium_ids = {
            citation.evidence_id
            for citation in package.faculty_match_evidence
            if citation.confidence == "MEDIUM"
        }
        if medium_ids & set(answer.attributed_match_ids):
            lower_text = answer.text.casefold()
            forbidden = (
                "verified attribution",
                "confirmed attribution",
                "confirmed faculty patent",
                "proven faculty patent",
            )
            if any(phrase in lower_text for phrase in forbidden) and (
                "not verified attribution" not in lower_text
            ):
                raise GroundingViolation(
                    "MEDIUM evidence cannot be presented as verified attribution."
                )
