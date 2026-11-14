"""Deterministic publication extraction from official MSRIT faculty sources."""

import re

from bs4 import BeautifulSoup
from bs4.element import PageElement, Tag

from ..discovery.models import FacultyRecord
from ..discovery.normalization import clean_text
from .models import PublicationQuality, PublicationRecord

_PUBLICATION_HINTS = (
    "research publications",
    "publications",
    "journal publications",
    "conference publications",
)


def normalize_publication_text(value: str | None) -> str | None:
    """Clean source text while preserving uncertainty and accidental formatting."""

    cleaned = clean_text(value)
    if not cleaned:
        return None
    text = re.sub(
        r"^(?:research\s+publications|publications)\s*[:\-]?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\s+", " ", text).strip(" -:;\n\r")
    return text or None


class FacultyPublicationExtractor:
    """Capture faculty publication mentions without fabricating missing metadata."""

    def extract_from_page(
        self,
        faculty: FacultyRecord,
        html: str,
        *,
        source_url: str,
    ) -> list[PublicationRecord]:
        """Return one or more publication records associated with faculty."""

        soup = BeautifulSoup(html, "html.parser")
        section = self._find_publication_section(soup)
        if section is None:
            return [
                PublicationRecord(
                    faculty=faculty.name,
                    department=faculty.department,
                    publication_raw_text=None,
                    source_url=source_url,
                    source_type="faculty_detail_page",
                    source_location="research_publications_section",
                    quality="not_found_on_source",
                    raw_source=self._snippet_text(soup),
                )
            ]

        items = self._publication_items(section)
        if not items:
            snippet = self._snippet_text(section)
            return [
                PublicationRecord(
                    faculty=faculty.name,
                    department=faculty.department,
                    publication_raw_text=None,
                    source_url=source_url,
                    source_type="faculty_detail_page",
                    source_location="research_publications_section",
                    quality="not_found_on_source",
                    raw_source=snippet or self._snippet_text(soup),
                )
            ]

        records: list[PublicationRecord] = []
        for item in items:
            text = normalize_publication_text(item)
            if not text:
                continue
            records.append(
                PublicationRecord(
                    faculty=faculty.name,
                    department=faculty.department,
                    publication_raw_text=text,
                    source_url=source_url,
                    source_type="faculty_detail_page",
                    source_location="research_publications_section",
                    quality=self._quality(section),
                    raw_source=self._snippet_text(section),
                )
            )

        if not records:
            return [
                PublicationRecord(
                    faculty=faculty.name,
                    department=faculty.department,
                    publication_raw_text=None,
                    source_url=source_url,
                    source_type="faculty_detail_page",
                    source_location="research_publications_section",
                    quality="not_found_on_source",
                    raw_source=self._snippet_text(section) or self._snippet_text(soup),
                )
            ]
        return records

    @staticmethod
    def _find_publication_section(soup: BeautifulSoup) -> Tag | None:
        for selector in (
            "[class*=publication]",
            "[id*=publication]",
            "[class*=research]",
            "[id*=research]",
        ):
            matches = soup.select(selector)
            for node in matches:
                text = clean_text(node.get_text(" ", strip=True)) or ""
                attributes = FacultyPublicationExtractor._attributes(node)
                if any(hint in text.lower() for hint in _PUBLICATION_HINTS) or (
                    "publication" in attributes or "research" in attributes
                ):
                    return node
        for node in soup.find_all(["section", "div", "article", "table", "ul"]):
            text = clean_text(node.get_text(" ", strip=True)) or ""
            attributes = FacultyPublicationExtractor._attributes(node)
            if any(hint in text.lower() for hint in _PUBLICATION_HINTS) or (
                "publication" in attributes or "research" in attributes
            ):
                return node
        return None

    @staticmethod
    def _publication_items(section: Tag) -> list[str]:
        items: list[str] = []
        for selector in ("li", "p", "tr", ".publication", ".entry"):
            for node in section.select(selector):
                text = clean_text(node.get_text(" ", strip=True))
                if text and not re.fullmatch(
                    r"(?:research\s+publications|publications)",
                    text,
                    flags=re.IGNORECASE,
                ):
                    items.append(text)
        if items:
            return items
        full_text = clean_text(section.get_text(" ", strip=True))
        return [full_text] if full_text else []

    @staticmethod
    def _quality(section: Tag) -> PublicationQuality:
        if section.select("li"):
            return "semi_structured"
        if any(
            getattr(node, "name", None) in {"p", "div"}
            for node in section.children
            if getattr(node, "name", None)
        ):
            return "narrative"
        return "structured"

    @staticmethod
    def _attributes(node: Tag) -> str:
        class_value = node.get("class")
        class_names = (
            [str(value) for value in class_value]
            if isinstance(class_value, list)
            else []
        )
        node_id = node.get("id")
        if isinstance(node_id, str):
            class_names.append(node_id)
        return " ".join(class_names).lower()

    @staticmethod
    def _snippet_text(node: PageElement) -> str | None:
        text = clean_text(node.get_text(" ", strip=True))
        return text or None


def extract_publications(
    faculty: FacultyRecord,
    html: str,
    *,
    source_url: str,
) -> list[PublicationRecord]:
    """Convenience wrapper for faculty publication extraction."""

    return FacultyPublicationExtractor().extract_from_page(
        faculty,
        html,
        source_url=source_url,
    )
