"""Parse OpenAI-compatible streaming ``ChatCompletionChunk`` (orchestrator + deployment)."""

from __future__ import annotations

from typing import Any

from aidial_sdk.chat_completion import Attachment

from quickapp.common._stage_delta_types import attachment_kwargs, normalize_attachment
from quickapp.common.chat_completion_stream.models import (
    ChunkUsageFootprint,
    NormalizedChoiceDelta,
    NormalizedCustomContent,
)
from quickapp.common.deployment_usage import ModelUsage


class NormalizedCustomContentBuilder:
    """Build ``NormalizedCustomContent`` from OpenAI ``custom_content`` dict fields."""

    def __init__(self) -> None:
        self._sdk_attachments: list[Attachment] = []
        self._stage_entries: list[tuple[int, dict[str, Any]]] = []
        self._state: dict[str, Any] | None = None
        self._form_schema: dict[str, Any] | None = None
        self._has_form_schema = False

    def add_attachments(self, raw_attachments: Any) -> NormalizedCustomContentBuilder:
        if not isinstance(raw_attachments, list):
            return self
        for attachment in raw_attachments:
            if isinstance(attachment, dict):
                normalize_attachment(attachment)
                kwargs = attachment_kwargs(attachment)
                self._sdk_attachments.append(Attachment(**kwargs))
        return self

    def add_stages(self, raw_stages: Any) -> NormalizedCustomContentBuilder:
        if not isinstance(raw_stages, list):
            return self
        for position, item in enumerate(raw_stages):
            if isinstance(item, dict):
                self._stage_entries.append((position, item))
        return self

    def set_state(self, raw_state: Any) -> NormalizedCustomContentBuilder:
        # Match orchestrator: empty dict is absent (falsy), same as ``if state := custom_content.get("state")``.
        if raw_state and isinstance(raw_state, dict):
            self._state = raw_state
        return self

    def set_form_schema(self, raw_form_schema: Any) -> NormalizedCustomContentBuilder:
        if isinstance(raw_form_schema, dict):
            self._form_schema = raw_form_schema
            self._has_form_schema = True
        return self

    def build(self) -> NormalizedCustomContent | None:
        if (
            not self._sdk_attachments
            and not self._stage_entries
            and self._state is None
            and not self._has_form_schema
        ):
            return None
        return NormalizedCustomContent(
            attachments=self._sdk_attachments,
            stage_entries=self._stage_entries,
            state=self._state,
            form_schema=self._form_schema if self._has_form_schema else None,
        )


def _custom_content_from_dict(raw: dict[str, Any]) -> NormalizedCustomContent | None:
    if not raw:
        return None
    return (
        NormalizedCustomContentBuilder()
        .add_attachments(raw.get("attachments"))
        .add_stages(raw.get("stages"))
        .set_state(raw.get("state"))
        .set_form_schema(raw.get("form_schema"))
        .build()
    )


def _custom_content_from_delta(custom_raw: Any) -> NormalizedCustomContent | None:
    """Normalize ``delta.custom_content`` (dict shape used by current stream providers)."""
    if custom_raw is None:
        return None
    if isinstance(custom_raw, dict):
        return _custom_content_from_dict(custom_raw)
    return None


def _usage_per_model(chunk: Any) -> tuple[ModelUsage, ...]:
    """Read DIAL ``statistics.usage_per_model``, which the OpenAI client keeps in ``model_extra``."""
    extra = getattr(chunk, "model_extra", None)
    statistics = extra.get("statistics") if isinstance(extra, dict) else None
    entries = statistics.get("usage_per_model") if isinstance(statistics, dict) else None
    if not isinstance(entries, list):
        return ()
    return tuple(
        ModelUsage(
            model=entry["model"],
            prompt_tokens=entry.get("prompt_tokens") or 0,
            completion_tokens=entry.get("completion_tokens") or 0,
        )
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("model"), str)
    )


def _usage_footprint(chunk: Any) -> ChunkUsageFootprint | None:
    u = getattr(chunk, "usage", None)
    per_model = _usage_per_model(chunk)
    if u is None and not per_model:
        return None
    return ChunkUsageFootprint(
        prompt_tokens=getattr(u, "prompt_tokens", None),
        completion_tokens=getattr(u, "completion_tokens", None),
        per_model=per_model,
    )


def _delta_tool_calls_tuple(delta: Any) -> tuple[Any, ...]:
    raw = getattr(delta, "tool_calls", None)
    if not raw:
        return ()
    if isinstance(raw, tuple):
        return raw
    return tuple(raw)


def _delta_annotations(delta: Any) -> tuple[dict[str, Any], ...]:
    """Read ``delta.custom_fields.annotations``."""
    custom_fields = getattr(delta, "custom_fields", None)
    if not isinstance(custom_fields, dict):
        return ()
    raw = custom_fields.get("annotations")
    if not isinstance(raw, list):
        return ()
    return tuple(item for item in raw if isinstance(item, dict))


def _normalized_choice_delta(choice: Any) -> NormalizedChoiceDelta | None:
    delta = getattr(choice, "delta", None)
    finish_reason = getattr(choice, "finish_reason", None)
    # The final chunk often carries finish_reason with an empty delta.
    if not delta and not finish_reason:
        return None
    content = getattr(delta, "content", None)
    custom_raw = getattr(delta, "custom_content", None)
    return NormalizedChoiceDelta(
        content=content,
        custom=_custom_content_from_delta(custom_raw),
        tool_calls=_delta_tool_calls_tuple(delta),
        annotations=_delta_annotations(delta),
        finish_reason=finish_reason,
    )


def parse_chat_completion_chunk(
    chunk: Any,
) -> tuple[ChunkUsageFootprint | None, list[NormalizedChoiceDelta]]:
    usage_footprint = _usage_footprint(chunk)

    choices = getattr(chunk, "choices", None)
    if not choices:
        return usage_footprint, []

    deltas: list[NormalizedChoiceDelta] = []
    for ch in choices:
        d = _normalized_choice_delta(ch)
        if d is not None:
            deltas.append(d)
    return usage_footprint, deltas
