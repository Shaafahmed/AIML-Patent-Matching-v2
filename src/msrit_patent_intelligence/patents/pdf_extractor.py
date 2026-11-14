"""Self-contained local PDF text extraction using PyMuPDF."""

from pathlib import Path
from typing import Any, cast

import pymupdf


class PdfTextExtractor:
    """Extract text from a journal PDF without external commands or OCR."""

    def extract(self, path: Path) -> str:
        """Return page text, preserving page boundaries with newlines."""

        open_pdf = cast(Any, pymupdf.open)
        with open_pdf(path) as document:
            return "\n\n".join(page.get_text("text") for page in document)
