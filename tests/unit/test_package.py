"""Tests for package initialization."""

from msrit_patent_intelligence import __version__


def test_package_imports() -> None:
    """The project package exposes a version."""

    assert __version__ == "0.1.0"
