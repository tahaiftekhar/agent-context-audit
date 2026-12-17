"""Keeps a visitor's API key out of the logs.

The first defence is simply not logging it. This module is the second: while a
key is in use, every log record made on that thread is checked, and the key is
replaced before any handler sees the record.

How it works: Python creates each log record through a "record factory". We
install our own factory, which builds the record as usual and then redacts it.
The key to look for is held in a context variable, a value that is private to
the request being handled, so requests running at the same time cannot see each
other's keys.
"""

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

REDACTED = "[redacted]"
# Common key shapes, redacted even when no request has registered a key.
KEY_SHAPE = re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")

_secret: ContextVar[str | None] = ContextVar("secret", default=None)


def redact(text: str) -> str:
    secret = _secret.get()
    if secret and secret in text:
        text = text.replace(secret, REDACTED)
    return KEY_SHAPE.sub(REDACTED, text)


@contextmanager
def secret_in_use(secret: str) -> Iterator[None]:
    """Mark `secret` as in use for the duration of a `with` block."""
    token = _secret.set(secret)
    try:
        yield
    finally:
        _secret.reset(token)


def install() -> None:
    """Install the redacting record factory. Safe to call more than once."""
    current = logging.getLogRecordFactory()
    if getattr(current, "redacts_secrets", False):
        return

    def factory(*args, **kwargs) -> logging.LogRecord:
        record = current(*args, **kwargs)
        try:
            message = record.getMessage()  # the message with its arguments filled in
        except Exception:
            return record
        clean = redact(message)
        if clean != message:
            record.msg, record.args = clean, None
        if record.exc_info:
            # Format the traceback now and store the redacted text. Formatters
            # use `exc_text` when it is set instead of formatting it again.
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return record

    factory.redacts_secrets = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)
