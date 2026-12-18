from typing import Any

from aidial_sdk.chat_completion import Attachment
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall
from pydantic import BaseModel, ConfigDict, Field

from quickapp.common.deployment_usage import ModelUsage

# finish_reason of a reply that hit the max_tokens limit.
FINISH_REASON_LENGTH = "length"


class NormalizedCustomContent(BaseModel):
    """Per-delta custom payload. ``attachments``: ``Attachment``"""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    attachments: list[Attachment]
    stage_entries: list[tuple[int, dict[str, Any]]]
    state: dict[str, Any] | None
    form_schema: dict[str, Any] | None = None


class NormalizedChoiceDelta(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    content: str | None = None
    custom: NormalizedCustomContent | None = None
    tool_calls: tuple[ChoiceDeltaToolCall, ...] = Field(default_factory=tuple)
    annotations: tuple[dict[str, Any], ...] = Field(default_factory=tuple)
    finish_reason: str | None = None


class ChunkUsageFootprint(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    per_model: tuple[ModelUsage, ...] = Field(default_factory=tuple)


ChatStreamEvent = ChunkUsageFootprint | NormalizedChoiceDelta
"""Emitted by ``consume_chat_completion_chunks``: usage footprint or one choice delta."""
