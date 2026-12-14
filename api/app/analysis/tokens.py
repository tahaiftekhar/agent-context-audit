"""Token estimates.

Every number produced here is an estimate and the UI labels it as one. Exact
counts are model specific and, for Claude models, need a call to the provider
with an API key. The estimator's name is stored with each report so a reader
can tell which approximation they are looking at.
"""

import math
from typing import Protocol


class Estimator(Protocol):
    name: str

    def count(self, text: str) -> int: ...


class CharEstimator:
    """About four characters per token. No dependencies; used in tests."""

    name = "chars/4"

    def count(self, text: str) -> int:
        return math.ceil(len(text) / 4)


class TiktokenEstimator:
    """OpenAI's `o200k_base` tokenizer.

    Exact for the OpenAI models that use this encoding, and an approximation
    for everything else. It undercounts Claude models, whose current tokenizer
    produces noticeably more tokens for the same text.
    """

    name = "o200k_base"

    def __init__(self) -> None:
        # Imported here so the rest of the app works without the encoding file.
        import tiktoken

        self._encoding = tiktoken.get_encoding("o200k_base")

    def count(self, text: str) -> int:
        # disallowed_special=() treats text like "<|endoftext|>" as ordinary
        # text instead of raising, which is right for files we did not write.
        return len(self._encoding.encode(text, disallowed_special=()))


def get_estimator(name: str) -> Estimator:
    if name == "tiktoken":
        return TiktokenEstimator()
    if name == "chars":
        return CharEstimator()
    raise ValueError(f"unknown token estimator: {name!r}")
