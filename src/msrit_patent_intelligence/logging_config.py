"""Logging setup for local development."""

import logging


def configure_logging(level: str = "INFO") -> None:
    """Configure a simple process-wide console logger."""

    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
