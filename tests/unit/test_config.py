"""Tests for application configuration."""

from msrit_patent_intelligence.config import Settings


def test_settings_use_safe_local_defaults() -> None:
    """Default configuration uses local development values."""

    settings = Settings()

    assert settings.app_env == "development"
    assert settings.database_url.startswith("sqlite:///")
    assert settings.request_timeout_seconds == 30
    assert settings.crawl_delay_seconds == 2.0
