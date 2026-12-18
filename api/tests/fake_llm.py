"""Pretend LLM providers, for tests.

The real SDKs run unchanged; only their HTTP transport is replaced, so each test
exercises the same code path as production without leaving the process.
"""

import json
import time
from dataclasses import dataclass, field

import httpx2

from app.config import Settings
from app.llm.providers import AnthropicProvider, OpenAIProvider, Provider

PROPOSAL = {
    "summary": "Moves the API testing notes out of the root file.",
    "files": [
        {
            "path": "CLAUDE.md",
            "action": "update",
            "content": "# Shop\n\nRun `make test` before every commit.\n",
            "rationale": "Only repository-wide rules stay in the root file.",
        },
        {
            "path": "api/CLAUDE.md",
            "action": "update",
            "content": "# API package\n\nUse pytest. Fixtures live in tests/fixtures.\n",
            "rationale": "API notes load only for API work.",
        },
    ],
    "notes": ["The web package was left as it is."],
}


@dataclass
class FakeLLM:
    proposal: dict = field(default_factory=lambda: json.loads(json.dumps(PROPOSAL)))
    status: int = 200
    error_message: str = "bad request"
    stop_reason: str = "end_turn"  # Anthropic
    openai_status: str = "completed"
    refusal: bool = False
    delay_seconds: float = 0.0
    requests: list[httpx2.Request] = field(default_factory=list)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        time.sleep(self.delay_seconds)
        if self.status != 200:
            body = {"type": "error", "error": {"type": "error", "message": self.error_message}}
            return httpx2.Response(self.status, json=body)
        text = json.dumps(self.proposal)
        if request.url.host == "api.anthropic.com":
            return httpx2.Response(
                200,
                json={
                    "id": "msg_test",
                    "type": "message",
                    "role": "assistant",
                    "model": "test-model",
                    "content": [{"type": "text", "text": text}],
                    "stop_reason": self.stop_reason,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 10, "output_tokens": 10},
                },
            )
        if request.url.host == "api.openai.com":
            part = {"type": "output_text", "text": text, "annotations": []}
            if self.refusal:
                part = {"type": "refusal", "refusal": "I can't help with that."}
            return httpx2.Response(
                200,
                json={
                    "id": "resp_test",
                    "object": "response",
                    "created_at": 0,
                    "status": self.openai_status,
                    "model": "test-model",
                    "output": [
                        {
                            "id": "msg_test",
                            "type": "message",
                            "status": "completed",
                            "role": "assistant",
                            "content": [part],
                        }
                    ],
                    "parallel_tool_calls": True,
                    "tool_choice": "auto",
                    "tools": [],
                },
            )
        raise AssertionError(f"unexpected host in test: {request.url.host}")

    def lookup(self, settings: Settings):
        client = httpx2.Client(transport=httpx2.MockTransport(self._handle))
        providers: dict[str, Provider] = {
            "anthropic": AnthropicProvider(settings, http_client=client),
            "openai": OpenAIProvider(settings, http_client=client),
        }
        return providers.get
