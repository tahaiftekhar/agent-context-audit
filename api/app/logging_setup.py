"""Logging configuration shared by the API and the worker."""

import logging


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # httpx logs every request URL at INFO. Keep our logs to our own events.
    logging.getLogger("httpx").setLevel(logging.WARNING)
