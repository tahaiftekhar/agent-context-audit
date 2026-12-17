"""The shape an LLM must return: a proposed set of instruction files.

Both providers accept a Pydantic model and constrain the model's output to it.
Their strict modes share some limits, checked in the docs on 2026-12-13: every
field is required, no defaults, and no length or range constraints. Sizes are
checked afterwards in `app/llm/checks.py` instead.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ProposedFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str  # repository-relative, for example "api/CLAUDE.md"
    action: Literal["create", "update", "delete"]
    content: str  # the complete new file; empty for "delete"
    rationale: str  # one or two sentences: why this file changes


class SplitProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str
    files: list[ProposedFile]
    notes: list[str]  # caveats for the reader, for example things it was unsure about
