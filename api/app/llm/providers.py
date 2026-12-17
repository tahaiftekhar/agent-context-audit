"""Thin adapters over the two provider SDKs.

Each adapter does one thing: send the prompt with the visitor's key and return a
validated `SplitProposal`. The key is a function argument. It is never put on
`self`, in a setting, in a log line, or in an error message.

SDK details were checked against the installed packages and the docs on
2026-12-13 (anthropic 2.20, openai 3.68).
"""

import logging
from collections.abc import Callable
from typing import Any, Protocol

import anthropic
import openai
import pydantic

from app.config import Settings
from app.llm.schema import SplitProposal

log = logging.getLogger(__name__)


class LLMError(Exception):
    """A failed suggestion, described by our own fixed text.

    The provider's own error message is never passed on: some providers echo
    part of the API key in it.
    """

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class Provider(Protocol):
    name: str
    model: str

    def propose(self, api_key: str, system: str, prompt: str) -> SplitProposal: ...


def _translate(error: Exception, provider: str) -> LLMError:
    """Map an SDK exception to an LLMError.

    Both SDKs come from the same code generator and use the same class names, so
    this looks the class up by name instead of repeating the table per SDK.
    Order matters: specific classes come before the base classes they inherit from.
    """
    table = [
        ("AuthenticationError", 400, "llm_auth_failed", "rejected the API key."),
        ("PermissionDeniedError", 400, "llm_permission_denied", "refused this key for the model."),
        ("RateLimitError", 429, "llm_rate_limited", "is rate limiting this key. Try again later."),
        ("APITimeoutError", 504, "llm_timeout", "took too long to answer."),
        ("APIConnectionError", 502, "llm_unreachable", "could not be reached."),
        ("NotFoundError", 502, "llm_model_unavailable", "does not offer the model to this key."),
        ("BadRequestError", 502, "llm_bad_request", "rejected the request."),
        ("APIStatusError", 502, "llm_error", "returned an error."),
    ]
    names = {cls.__name__ for cls in type(error).__mro__}
    for class_name, status, code, text in table:
        if class_name in names:
            return LLMError(status, code, f"{provider} {text}")
    return LLMError(502, "llm_error", f"{provider} returned an error.")


REFUSED = LLMError(502, "llm_refused", "The model declined to answer for this repository.")
TRUNCATED = LLMError(
    502, "llm_output_truncated", "The proposal was too long and was cut off. Nothing to show."
)
INVALID = LLMError(502, "llm_invalid_output", "The model's answer did not have the expected shape.")


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: Settings, http_client: Any = None):
        self.model = settings.anthropic_model
        self._timeout = settings.llm_timeout_seconds
        self._max_tokens = settings.llm_max_output_tokens
        self._http_client = http_client  # tests pass a client with a fake transport

    def propose(self, api_key: str, system: str, prompt: str) -> SplitProposal:
        # A new client per call: the key lives only as long as this function.
        client = anthropic.Anthropic(
            api_key=api_key, timeout=self._timeout, max_retries=1, http_client=self._http_client
        )
        try:
            response = client.beta.messages.parse(
                model=self.model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                # The SDK turns the Pydantic model into a JSON schema, and the
                # API constrains the answer to it.
                output_format=SplitProposal,
                # If a safety classifier declines the request, let the API retry
                # it on another model instead of returning a refusal.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as error:
            raise _translate(error, "Anthropic") from None
        except pydantic.ValidationError:
            raise INVALID from None

        if response.stop_reason == "refusal":
            raise REFUSED
        if response.stop_reason == "max_tokens":
            raise TRUNCATED
        if response.parsed_output is None:
            raise INVALID
        return response.parsed_output


class OpenAIProvider:
    name = "openai"

    def __init__(self, settings: Settings, http_client: Any = None):
        self.model = settings.openai_model
        self._timeout = settings.llm_timeout_seconds
        self._max_tokens = settings.llm_max_output_tokens
        self._http_client = http_client

    def propose(self, api_key: str, system: str, prompt: str) -> SplitProposal:
        client = openai.OpenAI(
            api_key=api_key, timeout=self._timeout, max_retries=1, http_client=self._http_client
        )
        try:
            response = client.responses.parse(
                model=self.model,
                instructions=system,
                input=[{"role": "user", "content": prompt}],
                text_format=SplitProposal,
                max_output_tokens=self._max_tokens,
                store=False,  # ask the provider not to keep the response
            )
        except openai.APIError as error:
            raise _translate(error, "OpenAI") from None
        except pydantic.ValidationError:
            raise INVALID from None

        if response.status == "incomplete":
            raise TRUNCATED
        for item in response.output:
            for part in getattr(item, "content", None) or []:
                if part.type == "refusal":
                    raise REFUSED
        if response.output_parsed is None:
            raise INVALID
        return response.output_parsed


ProviderLookup = Callable[[str], Provider | None]


def get_provider_lookup(settings: Settings) -> ProviderLookup:
    providers: dict[str, Provider] = {
        "anthropic": AnthropicProvider(settings),
        "openai": OpenAIProvider(settings),
    }
    return providers.get
