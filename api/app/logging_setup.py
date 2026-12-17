"""Logging configuration shared by the API and the worker."""

import logging

from app import redaction

# Libraries that log request details at DEBUG. They stay at WARNING whatever
# LOG_LEVEL says, so turning on debug logging cannot print a request header.
QUIET_LOGGERS = ("httpx", "httpx2", "httpcore", "anthropic", "openai")


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    redaction.install()
