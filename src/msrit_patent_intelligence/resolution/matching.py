"""Deterministic matching of MSRIT faculty to IP India journal records."""

import re
from collections import defaultdict
from collections.abc import Iterable
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field

from ..discovery.models import FacultyRecord
from ..patents.candidate_generation import normalize_candidate_name
from ..patents.models import PatentRecord

MatchConfidence = Literal["HIGH", "MEDIUM", "REVIEW"]


class FacultyPatentMatch(BaseModel):
    """One explainable faculty-to-journal relationship."""

    faculty: FacultyRecord
    patent: PatentRecord
    inventor_name: str
    confidence: MatchConfidence
    reason_codes: list[str] = Field(default_factory=list)
    reason: str


class FacultyPatentMatcher:
    """Match only source-backed journal inventors, never inferred identities."""

    def match(
        self,
        faculty_records: Iterable[FacultyRecord],
        patent_records: Iterable[PatentRecord],
    ) -> list[FacultyPatentMatch]:
        """Return deterministic matches, including ambiguous matches for review."""

        faculty = list(faculty_records)
        patents = self._deduplicate_patents(patent_records)
        by_name: dict[str, list[FacultyRecord]] = defaultdict(list)
        by_token_signature: dict[tuple[str, ...], list[FacultyRecord]] = (
            defaultdict(list)
        )
        for record in faculty:
            normalized = normalize_candidate_name(record.name)
            if normalized:
                by_name[normalized].append(record)
                by_token_signature[self._token_signature(normalized)].append(record)

        matches: list[FacultyPatentMatch] = []
        for patent in patents:
            for inventor in patent.inventors:
                inventor_normalized = normalize_candidate_name(inventor)
                candidates = by_name.get(inventor_normalized, [])
                reordered = False
                signature_candidates = (
                    by_token_signature.get(
                        self._token_signature(inventor_normalized),
                        [],
                    )
                    if inventor_normalized
                    else []
                )
                if signature_candidates and (
                    not candidates
                    or len(signature_candidates) > len(candidates)
                ):
                    candidates = signature_candidates
                    reordered = True
                if not candidates:
                    initials = self._initials_matches(faculty, patent, inventor)
                    matches.extend(
                        initials or self._loose_matches(faculty, patent, inventor)
                    )
                    continue
                institution_match = self._institution_match(patent)
                for faculty_record in candidates:
                    ambiguous = len(candidates) > 1
                    confidence: MatchConfidence
                    if ambiguous:
                        confidence = "REVIEW"
                        reason_codes = ["POSSIBLE_NAME_MATCH"]
                        reason = (
                            "Multiple MSRIT faculty records share the normalized "
                            "inventor name; manual review is required."
                        )
                    else:
                        confidence = "HIGH" if institution_match else "MEDIUM"
                        reason_codes = [
                            (
                                "EXACT_INVENTOR_NAME"
                                if (
                                    not reordered
                                    and faculty_record.name.strip()
                                    == inventor.strip()
                                )
                                else "NORMALIZED_INVENTOR_NAME"
                            )
                        ]
                        if institution_match:
                            reason_codes.append("INSTITUTION_MATCH")
                        reason = " + ".join(reason_codes)
                    matches.append(
                        FacultyPatentMatch(
                            faculty=faculty_record,
                            patent=patent,
                            inventor_name=inventor,
                            confidence=confidence,
                            reason_codes=reason_codes,
                            reason=reason,
                        )
                    )
        return matches

    def _initials_matches(
        self,
        faculty: list[FacultyRecord],
        patent: PatentRecord,
        inventor: str,
    ) -> list[FacultyPatentMatch]:
        """Match initials against expanded names (either side), capped at MEDIUM."""

        inventor_tokens = normalize_candidate_name(inventor).split()
        found = [
            record
            for record in faculty
            if _initials_expand_match(
                normalize_candidate_name(record.name).split(), inventor_tokens
            )
            or _initials_expand_match(
                inventor_tokens, normalize_candidate_name(record.name).split()
            )
        ]
        codes = ["INITIALS_EXPANDED"]
        if len(found) > 1:
            confidence: MatchConfidence = "REVIEW"
            names = ", ".join(record.name for record in found)
            reason = (
                f"Initials/expanded-name match is shared by multiple MSRIT "
                f"faculty records ({names}); manual review is required."
            )
        else:
            confidence = "MEDIUM"
            if self._institution_match(patent):
                codes.append("INSTITUTION_MATCH")
            reason = (
                " + ".join(codes)
                + " (initials are weaker evidence, so confidence is capped at MEDIUM)"
            )
        return [
            FacultyPatentMatch(
                faculty=record,
                patent=patent,
                inventor_name=inventor,
                confidence=confidence,
                reason_codes=codes,
                reason=reason,
            )
            for record in found
        ]

    def _loose_matches(
        self,
        faculty: list[FacultyRecord],
        patent: PatentRecord,
        inventor: str,
    ) -> list[FacultyPatentMatch]:
        """Last-resort tier for real spelling quirks; never HIGH.

        Runs only when exact, reordered and initials matching all found nothing.
        Spelling variants and single-name inventors are REVIEW; the rest MEDIUM.
        """

        inventor_tokens = normalize_candidate_name(inventor).split()
        found: list[tuple[FacultyRecord, list[str]]] = []
        for record in faculty:
            details = _loose_name_match(
                inventor_tokens, normalize_candidate_name(record.name).split()
            )
            if details is not None:
                found.append((record, details))
        institution = self._institution_match(patent)
        results: list[FacultyPatentMatch] = []
        for record, details in found:
            codes = ["LOOSE_NAME_MATCH", *details]
            if institution:
                codes.append("INSTITUTION_MATCH")
            if len(found) > 1:
                confidence: MatchConfidence = "REVIEW"
                names = ", ".join(item.name for item, _ in found)
                reason = (
                    f"Loose name match is shared by multiple MSRIT faculty "
                    f"records ({names}); manual review is required."
                )
            elif _REVIEW_DETAILS & set(details):
                confidence = "REVIEW"
                reason = " + ".join(codes) + " (spelling differs; check manually)"
            else:
                confidence = "MEDIUM"
                reason = " + ".join(codes) + " (loose match, capped at MEDIUM)"
            results.append(
                FacultyPatentMatch(
                    faculty=record,
                    patent=patent,
                    inventor_name=inventor,
                    confidence=confidence,
                    reason_codes=codes,
                    reason=reason,
                )
            )
        return results

    @staticmethod
    def _token_signature(normalized_name: str) -> tuple[str, ...]:
        """Return an order-independent signature without dropping any tokens."""

        return tuple(sorted(normalized_name.split()))

    @staticmethod
    def _institution_match(patent: PatentRecord) -> bool:
        """Recognize explicit MSRIT/Ramaiah applicant or address references."""

        source_text = " ".join(
            [*patent.applicants, patent.applicant_address or ""]
        ).casefold()
        compact = re.sub(r"[^a-z0-9]+", " ", source_text)
        return bool(
            re.search(r"\bmsrit\b", compact)
            or re.search(r"\bramaiah\b", compact)
            or "m s ramaiah institute of technology" in compact
        )

    @staticmethod
    def _deduplicate_patents(
        records: Iterable[PatentRecord],
    ) -> list[PatentRecord]:
        """Deduplicate journal records by stable identifiers without merging facts."""

        unique: dict[str, PatentRecord] = {}
        for record in records:
            identifier = (
                record.application_number
                or record.publication_number
                or record.patent_id
            )
            unique.setdefault(identifier.casefold(), record)
        return list(unique.values())


def _initials_expand_match(short: list[str], long: list[str]) -> bool:
    """True if `short` (with initials) is an abbreviation of `long` (full words).

    Full words in `short` must appear verbatim in `long` (at least one). Every
    other token is a run of initials, and their letters must equal the first
    letters of the leftover `long` tokens exactly (one each, nothing left over).
    """
    remaining = list(long)
    initials: list[str] = []
    full_words = 0
    for token in short:
        if len(token) > 1 and token in remaining:
            remaining.remove(token)
            full_words += 1
        elif len(token) <= 3:
            initials.extend(token)
        else:
            return False
    return (
        full_words > 0
        and bool(initials)
        and sorted(initials) == sorted(token[0] for token in remaining)
    )


# ---------- loose tier ----------

# Community/caste suffixes the journal adds but the faculty site often omits.
_IGNORABLE_SUFFIXES = {"setty", "shetty"}
_MIN_FUZZY_TOKEN = 5
_FUZZY_RATIO = 0.85
_MIN_SINGLE_NAME = 8
_MIN_FUZZY_ONLY_TOKEN = 8
_REVIEW_DETAILS = {"SPELLING_VARIANT", "SINGLE_NAME", "INVENTOR_EXTRA_NAME"}


def _loose_name_match(inventor: list[str], faculty: list[str]) -> list[str] | None:
    """Return detail codes if the two names are plausibly one person, else None.

    Tries every variant with one adjacent token pair joined ("anil kumar" ->
    "anilkumar") on either side, and prefers exact spellings over fuzzy ones.
    A joined word must equal a word on the other side, so joining can never
    swallow an unrelated word ("thyagaraju anil" must not become an initial T).
    """

    best: list[str] | None = None
    for inv_tokens, inv_joined in _variants(inventor):
        for fac_tokens, fac_joined in _variants(faculty):
            if (inv_joined and inv_joined not in fac_tokens) or (
                fac_joined and fac_joined not in inv_tokens
            ):
                continue
            for fuzzy in (False, True):
                details = _compare(inv_tokens, fac_tokens, allow_fuzzy=fuzzy)
                if details is None:
                    continue
                if inv_joined or fac_joined:
                    details = ["JOINED_NAME", *details]
                if best is None or _rank(details) < _rank(best):
                    best = details
                break
    return best


def _rank(details: list[str]) -> tuple[bool, int]:
    return (bool(_REVIEW_DETAILS & set(details)), len(details))


def _between(tokens: list[str], word: str, anchors: list[str]) -> bool:
    """True if `word` sits after one anchor and before another in `tokens`."""

    position = tokens.index(word)
    spots = [tokens.index(anchor) for anchor in anchors]
    return any(s < position for s in spots) and any(s > position for s in spots)


def _variants(tokens: list[str]) -> list[tuple[list[str], str | None]]:
    """The name itself, plus each version with one adjacent pair joined."""

    unique = list(dict.fromkeys(tokens))  # "Reddy ... Reddy" counts once
    variants: list[tuple[list[str], str | None]] = [(unique, None)]
    for index in range(len(unique) - 1):
        word = unique[index] + unique[index + 1]
        variants.append((unique[:index] + [word] + unique[index + 2 :], word))
    return variants


def _is_initials(token: str) -> bool:
    return len(token) <= 2


def _compare(
    inventor: list[str], faculty: list[str], *, allow_fuzzy: bool
) -> list[str] | None:
    details: list[str] = []
    inv_left = list(inventor)
    fac_left = list(faculty)

    exact_words: list[str] = []
    for token in list(inv_left):
        if not _is_initials(token) and token in fac_left:
            inv_left.remove(token)
            fac_left.remove(token)
            exact_words.append(token)
    exact = len(exact_words)
    if exact == 0 and not allow_fuzzy:
        return None

    fuzzy = 0
    if allow_fuzzy:
        # With no exact word in common, only a long name may be fuzzy ("Nagabushanam").
        min_len = _MIN_FUZZY_TOKEN if exact else _MIN_FUZZY_ONLY_TOKEN
        for token in [t for t in inv_left if len(t) >= min_len]:
            close = [
                other
                for other in fac_left
                if len(other) >= min_len
                and SequenceMatcher(None, token, other).ratio() >= _FUZZY_RATIO
            ]
            if close:
                inv_left.remove(token)
                fac_left.remove(close[0])
                fuzzy += 1
        if fuzzy == 0:
            return None
        details.append("SPELLING_VARIANT")

    dropped = [t for t in inv_left if t in _IGNORABLE_SUFFIXES]
    if dropped:
        inv_left = [t for t in inv_left if t not in _IGNORABLE_SUFFIXES]
        details.append("SUFFIX_IGNORED")

    inv_initials = [c for t in inv_left if _is_initials(t) for c in t]
    fac_initials = [c for t in fac_left if _is_initials(t) for c in t]
    inv_words = [t for t in inv_left if not _is_initials(t)]
    fac_words = [t for t in fac_left if not _is_initials(t)]

    shared = 0
    for letter in list(inv_initials):  # "R" on both sides
        if letter in fac_initials:
            inv_initials.remove(letter)
            fac_initials.remove(letter)
            shared += 1
    expanded = 0
    for letters, words in ((fac_initials, inv_words), (inv_initials, fac_words)):
        for letter in list(letters):
            word = next((w for w in words if w[0] == letter), None)
            if word is not None:
                letters.remove(letter)
                words.remove(word)
                expanded += 1

    if inv_words:
        # One extra middle name between two matching words ("Basappa Chanabasappa
        # Yallur" vs "Basappa Yallur") is allowed for review; any other unexplained
        # word in the journal name means a different person.
        if not (
            len(inv_words) == 1
            and exact >= 2
            and not allow_fuzzy
            and _between(inventor, inv_words[0], exact_words)
        ):
            return None
        details.append("INVENTOR_EXTRA_NAME")
    if exact == 0 and (shared == 0 or inv_initials or fac_initials or fac_words):
        return None  # a fuzzy-only match needs a shared initial and nothing left over
    if inv_initials and fac_initials:  # conflicting initials
        return None
    if (inv_initials or fac_initials) and exact < 2 and len(inventor) > 1:
        return None  # "B M Nagabhushana" vs "Nagabhushan A M"
    if fac_words and (exact < 2 or expanded or inv_initials or fac_initials):
        return None  # a different first name ("Asha M Nair" vs "Mydhili K Nair")
    if inv_initials or fac_initials:
        details.append("EXTRA_INITIAL")
    if fac_words:
        details.append("FACULTY_EXTRA_NAME")
    if expanded:
        details.append("INITIALS_EXPANDED")

    strength = exact + fuzzy + shared + expanded
    if strength >= 2:
        return details
    single = (
        len(inventor) == 1
        and len(inventor[0]) >= _MIN_SINGLE_NAME
        and not fac_words
        and not allow_fuzzy
    )
    return [*details, "SINGLE_NAME"] if single else None
