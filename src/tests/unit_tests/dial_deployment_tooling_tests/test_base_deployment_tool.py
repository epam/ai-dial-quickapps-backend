import copy
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aidial_client.types.deployment import Features
from aidial_sdk.chat_completion import Message, Role
from aidial_sdk.chat_completion.request import Attachment as SdkAttachment
from aidial_sdk.chat_completion.request import CustomContent, FunctionCall, ToolCall
from pydantic import StrictStr

from quickapp.common.messages_mixin import MessagesMixin
from quickapp.common.tool_call_result import ToolCallResult
from quickapp.config.application import StageDisplayLevel
from quickapp.config.dial_deployment import (
    CustomFieldsConfig,
    DialDeploymentToolConfig,
    DialDeploymentToolParameters,
    StaticFunctionSpec,
    StaticFunctionTool,
)
from quickapp.config.prompt import CustomSystemPromptConfig
from quickapp.config.tools.base import (
    ConfigurableSchemaSimpleType,
    JsonTypeEnum,
    OpenAiToolConfig,
    OpenAiToolFunction,
    OpenAiToolFunctionParameters,
)
from quickapp.config.tools.deployment import (
    ContentPropagation,
    ConversationMode,
    DialDeploymentTool,
)
from quickapp.dial_deployment_tooling.base_deployment_tool import BaseDeploymentTool


def _make_messages_mixin(messages: list[Message]) -> MessagesMixin:
    mixin = MessagesMixin()
    mixin.messages = messages
    return mixin


def _make_tool_call(
    tool_call_id: str,
    name: str,
    query: str,
    attachment_urls: list[str] | None = None,
    session_id: str | None = None,
) -> ToolCall:
    args: dict[str, Any] = {"query": query}
    if attachment_urls is not None:
        args["attachment_urls"] = attachment_urls
    if session_id is not None:
        args["session_id"] = session_id
    return ToolCall(
        id=tool_call_id,
        type="function",
        function=FunctionCall(name=name, arguments=json.dumps(args)),
    )


def _make_assistant_with_tool_calls(tool_calls: list[ToolCall]) -> Message:
    return Message(
        role=Role.ASSISTANT,
        content=StrictStr(" "),
        tool_calls=tool_calls,
    )


def _make_tool_result(
    tool_call_id: str,
    content: str,
    custom_content: CustomContent | None = None,
) -> Message:
    return Message(
        role=Role.TOOL,
        content=StrictStr(content),
        tool_call_id=tool_call_id,
        custom_content=custom_content,
    )


def _build_tool(
    messages: list[Message],
    dial_completion_service: Any = None,
    attachment_resolver: Any = None,
) -> BaseDeploymentTool:
    """Build a BaseDeploymentTool with minimal mocks for testing _extract_tool_history."""
    if dial_completion_service is None:
        dial_completion_service = MagicMock()
    if attachment_resolver is None:
        attachment_resolver = MagicMock()
    tool_config = MagicMock()
    tool_config.display = None
    tool_config.attachment = MagicMock()
    tool_config.attachment.supported_types = []
    tool_config.attachment.propagate_types_to_choice = []
    tool_config.fallback_configuration = None
    return BaseDeploymentTool(
        application_id="test-app",
        application_name="Test App",
        tool_config=tool_config,
        content_propagation=None,
        dial_completion_service=dial_completion_service,
        attachment_resolver=attachment_resolver,
        messages_mixin=_make_messages_mixin(messages),
        perf_timer=MagicMock(),
        stage_wrapper_builder=MagicMock(),
        stage_display_level=StageDisplayLevel.INFO,
    )


@pytest.mark.asyncio
async def test_extract_single_tool_history():
    """Single tool with two prior interactions extracts correctly."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Help me")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "my_tool", "First question"),
            ]
        ),
        _make_tool_result("tc1", "First answer"),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc2", "my_tool", "Second question"),
            ]
        ),
        _make_tool_result("tc2", "Second answer"),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool")

    assert len(history) == 4
    assert history[0]["role"] == "user"
    assert history[0]["content"] == "First question"
    assert history[1]["role"] == "assistant"
    assert history[1]["content"] == "First answer"
    assert history[2]["role"] == "user"
    assert history[2]["content"] == "Second question"
    assert history[3]["role"] == "assistant"
    assert history[3]["content"] == "Second answer"


@pytest.mark.asyncio
async def test_extract_filters_by_tool_name():
    """Only interactions for the target tool are included; other tools are excluded."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Start")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc_a1", "tool_a", "question for A"),
                _make_tool_call("tc_b1", "tool_b", "question for B"),
            ]
        ),
        _make_tool_result("tc_a1", "answer from A"),
        _make_tool_result("tc_b1", "answer from B"),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("tool_a")

    assert len(history) == 2
    assert history[0]["content"] == "question for A"
    assert history[1]["content"] == "answer from A"


@pytest.mark.asyncio
async def test_extract_excludes_current_call():
    """Tool call without a TOOL result yet is excluded (current invocation)."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "my_tool", "old question"),
            ]
        ),
        _make_tool_result("tc1", "old answer"),
        # Current call — no TOOL result appended yet
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc2", "my_tool", "current question"),
            ]
        ),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool")

    # Only the first completed interaction
    assert len(history) == 2
    assert history[0]["content"] == "old question"
    assert history[1]["content"] == "old answer"


@pytest.mark.asyncio
async def test_extract_live_mutations():
    """Messages appended after list creation are visible (live reference)."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
    ]

    # Simulate orchestrator appending messages after list creation
    messages.append(
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc_late", "my_tool", "late question"),
            ]
        )
    )
    messages.append(_make_tool_result("tc_late", "late answer"))

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool")

    assert len(history) == 2
    assert history[0]["content"] == "late question"
    assert history[1]["content"] == "late answer"


@pytest.mark.asyncio
async def test_extract_empty_when_no_matches():
    """No matching tool calls returns empty list."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "other_tool", "question"),
            ]
        ),
        _make_tool_result("tc1", "answer"),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool")

    assert history == []


@pytest.mark.asyncio
async def test_extract_empty_tool_name():
    """Empty tool name returns empty list."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("")

    assert history == []


@pytest.mark.asyncio
async def test_extract_preserves_response_attachments():
    """TOOL message with custom_content.attachments → AssistantMessageParam has attachments."""
    sdk_attachment = SdkAttachment(
        type="image/png",
        title="screenshot.png",
        url="files/abc/screenshot.png",
        reference_url="https://example.com/screenshot.png",
        reference_type="storage",
    )
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "my_tool", "describe image"),
            ]
        ),
        _make_tool_result(
            "tc1",
            "It shows a chart",
            custom_content=CustomContent(attachments=[sdk_attachment]),
        ),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool")

    assert len(history) == 2
    assistant_msg = history[1]
    assert assistant_msg["role"] == "assistant"
    assert assistant_msg["content"] == "It shows a chart"
    cc = assistant_msg["custom_content"]
    assert len(cc["attachments"]) == 1
    att = cc["attachments"][0]
    assert att["type"] == "image/png"
    assert att["title"] == "screenshot.png"
    assert att["url"] == "files/abc/screenshot.png"
    assert att["reference_url"] == "https://example.com/screenshot.png"
    assert att["reference_type"] == "storage"


@pytest.mark.asyncio
async def test_extract_preserves_response_state():
    """TOOL message with custom_content.state → AssistantMessageParam has state."""
    state_data = {"cursor": 42, "mode": "streaming"}
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "my_tool", "continue"),
            ]
        ),
        _make_tool_result(
            "tc1",
            "partial result",
            custom_content=CustomContent(state=state_data),
        ),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool")

    assert len(history) == 2
    assistant_msg = history[1]
    cc = assistant_msg["custom_content"]
    assert cc["state"] == {"cursor": 42, "mode": "streaming"}


@pytest.mark.asyncio
async def test_extract_resolves_request_attachments():
    """Tool call args with attachment_urls → UserMessageParam has resolved attachments."""
    mock_resolver = MagicMock()
    mock_resolver.resolve_attachment_urls = AsyncMock(
        return_value=[
            {"type": "application/pdf", "title": "doc.pdf", "url": "files/xyz/doc.pdf"},
        ]
    )

    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call(
                    "tc1", "my_tool", "summarize this", attachment_urls=["files/xyz/doc.pdf"]
                ),
            ]
        ),
        _make_tool_result("tc1", "Summary of the doc"),
    ]

    tool = _build_tool(messages, attachment_resolver=mock_resolver)
    history = await tool._extract_tool_history("my_tool")

    assert len(history) == 2
    user_msg = history[0]
    assert user_msg["role"] == "user"
    assert user_msg["content"] == "summarize this"
    cc = user_msg["custom_content"]
    assert len(cc["attachments"]) == 1
    assert cc["attachments"][0]["type"] == "application/pdf"
    assert cc["attachments"][0]["title"] == "doc.pdf"

    mock_resolver.resolve_attachment_urls.assert_awaited_once()
    awaited_args, awaited_kwargs = mock_resolver.resolve_attachment_urls.await_args
    assert awaited_args[0] == ["files/xyz/doc.pdf"]
    assert "supports_url_attachments" in awaited_kwargs


def _make_tool_config(
    parameters: DialDeploymentToolParameters | None = None,
    configuration_param_names: set[str] | None = None,
    conversation_mode: ConversationMode | None = None,
    propagate_annotations_to_choice: bool | None = None,
    features: Features | None = None,
) -> DialDeploymentTool:
    """Build a real DialDeploymentTool for _pre_process_params tests."""
    deployment = DialDeploymentToolConfig(
        deployment_id="test-deployment",
        parameters=parameters or DialDeploymentToolParameters(),
    )
    if configuration_param_names:
        deployment._configuration_param_names = configuration_param_names
    deployment._features = features
    return DialDeploymentTool(
        deployment=deployment,
        conversation_mode=conversation_mode,
        propagate_annotations_to_choice=propagate_annotations_to_choice,
        open_ai_tool=OpenAiToolConfig(
            function=OpenAiToolFunction(
                name="test_tool",
                description="A test tool",
                parameters=OpenAiToolFunctionParameters(
                    type=JsonTypeEnum.object,
                    properties={
                        "query": ConfigurableSchemaSimpleType(
                            type=JsonTypeEnum.string, description="The query"
                        ),
                    },
                    required=["query"],
                ),
            )
        ),
    )


def _build_tool_with_config(
    tool_config: DialDeploymentTool,
    messages: list[Message] | None = None,
) -> BaseDeploymentTool:
    """Build a BaseDeploymentTool with a real tool_config for _pre_process_params tests."""
    return BaseDeploymentTool(
        application_id="test-app",
        application_name="Test App",
        tool_config=tool_config,
        content_propagation=None,
        dial_completion_service=MagicMock(),
        attachment_resolver=MagicMock(),
        messages_mixin=_make_messages_mixin(messages or []),
        perf_timer=MagicMock(),
        stage_wrapper_builder=MagicMock(),
        stage_display_level=StageDisplayLevel.INFO,
    )


@pytest.mark.asyncio
async def test_pre_process_params_wraps_config_params():
    """Configuration params are wrapped into custom_fields.configuration."""
    tool_config = _make_tool_config(configuration_param_names={"size", "quality"})
    tool = _build_tool_with_config(tool_config)

    result = await tool._pre_process_params(query="draw a cat", size="1024x1024", quality="high")

    assert result["query"] == "draw a cat"
    assert result["custom_fields"]["configuration"]["size"] == "1024x1024"
    assert result["custom_fields"]["configuration"]["quality"] == "high"
    assert "size" not in {k for k in result if k != "custom_fields"}
    assert "quality" not in {k for k in result if k != "custom_fields"}


@pytest.mark.asyncio
async def test_pre_process_params_merges_defaults_with_llm_config():
    """LLM config params override defaults; unset defaults are preserved."""
    params = DialDeploymentToolParameters(
        custom_fields=CustomFieldsConfig(configuration={"size": "512x512", "style": "natural"})
    )
    tool_config = _make_tool_config(
        parameters=params, configuration_param_names={"size", "quality"}
    )
    tool = _build_tool_with_config(tool_config)

    result = await tool._pre_process_params(query="draw", size="1024x1024")

    config = result["custom_fields"]["configuration"]
    assert config["size"] == "1024x1024"  # LLM overrides default
    assert config["style"] == "natural"  # default preserved


@pytest.mark.asyncio
async def test_pre_process_params_drops_empty_configuration():
    """An empty `configuration` is noise and is not sent."""
    params = DialDeploymentToolParameters(custom_fields=CustomFieldsConfig(configuration={}))
    tool = _build_tool_with_config(_make_tool_config(parameters=params))

    result = await tool._pre_process_params(query="draw")

    assert "custom_fields" not in result


@pytest.mark.asyncio
async def test_pre_process_params_keeps_repeated_values():
    """Equal values in different parameters are all sent (#873)."""
    configured = {
        "top_p": 1,
        "n": 1,
        "max_tokens": 100,
        "seed": 100,
        "custom_fields": {
            "configuration": {"a": "high", "b": "high", "nested": {"x": 1, "y": 1}},
        },
    }
    params = DialDeploymentToolParameters.model_validate(configured)
    tool = _build_tool_with_config(_make_tool_config(parameters=params))

    result = await tool._pre_process_params(query="draw")

    assert result == {"query": "draw", **configured}


@pytest.mark.asyncio
async def test_pre_process_params_no_config_names_stays_flat():
    """With no configuration_param_names, all kwargs remain flat (backward compat)."""
    tool_config = _make_tool_config()
    tool = _build_tool_with_config(tool_config)

    result = await tool._pre_process_params(query="draw", custom_key="value")

    assert result["query"] == "draw"
    assert result["custom_key"] == "value"
    assert "custom_fields" not in result


@pytest.mark.asyncio
async def test_pre_process_params_standard_params_stay_flat():
    """Standard API params like temperature stay flat even when config params exist."""
    tool_config = _make_tool_config(configuration_param_names={"size"})
    tool = _build_tool_with_config(tool_config)

    result = await tool._pre_process_params(query="draw", size="1024x1024", temperature=0.7)

    assert result["temperature"] == 0.7
    assert "temperature" not in result.get("custom_fields", {}).get("configuration", {})
    assert result["custom_fields"]["configuration"]["size"] == "1024x1024"


@pytest.mark.asyncio
async def test_pre_process_params_drops_parameters_the_deployment_does_not_support():
    """Configured and model-passed values alike are filtered by the target's features."""
    tool_config = _make_tool_config(
        parameters=DialDeploymentToolParameters(temperature=0.2, seed=7),
        features=Features(temperature=False, reasoning_efforts=["low"]),
    )
    tool = _build_tool_with_config(tool_config)

    result = await tool._pre_process_params(query="draw", reasoning_effort="high")

    assert "temperature" not in result
    assert "reasoning_effort" not in result
    assert result["seed"] == 7
    # The drop runs on the locally built payload; the shared tool config is untouched.
    assert tool_config.deployment.parameters.temperature == 0.2


@pytest.mark.asyncio
async def test_pre_process_params_sends_parameters_unchanged_without_features():
    tool_config = _make_tool_config(parameters=DialDeploymentToolParameters(temperature=0.2))
    tool = _build_tool_with_config(tool_config)

    result = await tool._pre_process_params(query="draw")

    assert result["temperature"] == 0.2


# ---------------------------------------------------------------------------
# _extract_tool_history: empty content with state
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_extract_preserves_state_with_empty_content():
    """TOOL message with state but empty content still produces an AssistantMessageParam with state."""
    state_data = {"tool_execution_history": [{"role": "assistant", "content": "step 1"}]}
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
        _make_assistant_with_tool_calls([_make_tool_call("tc1", "my_tool", "go")]),
        _make_tool_result("tc1", "", custom_content=CustomContent(state=state_data)),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool")

    assert len(history) == 2
    assistant_msg = history[1]
    assert assistant_msg["role"] == "assistant"
    assert assistant_msg["content"] == ""
    assert assistant_msg["custom_content"]["state"] == state_data


# ---------------------------------------------------------------------------
# conversation_mode: _run_in_stage_async history triggering
# ---------------------------------------------------------------------------


def _build_tool_with_propagation(
    messages: list[Message],
    content_propagation: ContentPropagation | None = None,
    dial_completion_service: Any = None,
    conversation_mode: ConversationMode | None = None,
    propagate_sub_stages: bool = True,
) -> BaseDeploymentTool:
    """Build a BaseDeploymentTool with a real tool_config and configurable propagation/mode."""
    if dial_completion_service is None:
        dial_completion_service = AsyncMock()
    return BaseDeploymentTool(
        application_id="test-app",
        application_name="Test App",
        tool_config=_make_tool_config(conversation_mode=conversation_mode),
        content_propagation=content_propagation,
        dial_completion_service=dial_completion_service,
        attachment_resolver=MagicMock(),
        messages_mixin=_make_messages_mixin(messages),
        perf_timer=MagicMock(),
        stage_wrapper_builder=MagicMock(),
        stage_display_level=StageDisplayLevel.INFO,
        propagate_sub_stages=propagate_sub_stages,
    )


def _make_mock_completion_service() -> Any:
    svc = AsyncMock()
    svc.complete_request_async.return_value = ToolCallResult(
        content="ok", content_type="text/plain"
    )
    return svc


@pytest.mark.asyncio
async def test_system_prompt_content_passed_to_service():
    svc = _make_mock_completion_service()
    tool = _build_tool_with_propagation(messages=[], dial_completion_service=svc)
    tool.tool_config.system_prompt = CustomSystemPromptConfig(content="Be brief", variables={})

    await tool._run_in_stage_async(stage_wrapper=None, query="hello")

    _, kwargs = svc.complete_request_async.call_args
    assert kwargs["system_prompt"] == "Be brief"


@pytest.mark.asyncio
async def test_no_system_prompt_passes_none_to_service():
    svc = _make_mock_completion_service()
    tool = _build_tool_with_propagation(messages=[], dial_completion_service=svc)

    await tool._run_in_stage_async(stage_wrapper=None, query="hello")

    _, kwargs = svc.complete_request_async.call_args
    assert kwargs["system_prompt"] is None


@pytest.mark.asyncio
async def test_resumable_triggers_extract():
    """conversation_mode.resumable=True causes history to be built and passed to the service."""
    svc = _make_mock_completion_service()
    tool = _build_tool_with_propagation(
        messages=[],
        conversation_mode=ConversationMode(resumable=True),
        dial_completion_service=svc,
    )

    await tool._run_in_stage_async(stage_wrapper=None, query="hello")

    _, kwargs = svc.complete_request_async.call_args
    assert kwargs["history"] is not None


@pytest.mark.asyncio
async def test_not_resumable_skips_extract():
    """No resumable mode with propagate_history=False passes history=None."""
    svc = _make_mock_completion_service()
    tool = _build_tool_with_propagation(
        messages=[],
        content_propagation=ContentPropagation(propagate_history=False),
        conversation_mode=ConversationMode(resumable=False),
        dial_completion_service=svc,
    )

    await tool._run_in_stage_async(stage_wrapper=None, query="hello")

    _, kwargs = svc.complete_request_async.call_args
    assert kwargs["history"] is None


@pytest.mark.asyncio
async def test_propagate_history_and_resumable_are_independent():
    """propagate_history=True and conversation_mode.resumable=True each independently trigger extraction."""
    for content_propagation, conversation_mode in [
        (ContentPropagation(propagate_history=True), None),
        (ContentPropagation(propagate_history=False), ConversationMode(resumable=True)),
    ]:
        svc = _make_mock_completion_service()
        tool = _build_tool_with_propagation(
            messages=[],
            content_propagation=content_propagation,
            conversation_mode=conversation_mode,
            dial_completion_service=svc,
        )

        await tool._run_in_stage_async(stage_wrapper=None, query="hello")

        _, kwargs = svc.complete_request_async.call_args
        assert (
            kwargs["history"] is not None
        ), f"Expected history for {content_propagation}, {conversation_mode}"


# ---------------------------------------------------------------------------
# _extract_tool_history: session_id filtering
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_extract_session_id_filters_to_matching_thread():
    """Anchor call (tc.id == session_id) and follow-ups (args session_id == session_id) are included; other threads excluded."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Start")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "my_tool", "thread-A step 1"),  # anchor for session tc1
                _make_tool_call("tc2", "my_tool", "thread-B step 1"),  # anchor for session tc2
            ]
        ),
        _make_tool_result("tc1", "A answer 1"),
        _make_tool_result("tc2", "B answer 1"),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call(
                    "tc3", "my_tool", "thread-A step 2", session_id="tc1"
                ),  # follow-up to A
            ]
        ),
        _make_tool_result("tc3", "A answer 2"),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool", session_id="tc1")

    assert len(history) == 4
    assert history[0]["content"] == "thread-A step 1"
    assert history[1]["content"] == "A answer 1"
    assert history[2]["content"] == "thread-A step 2"
    assert history[3]["content"] == "A answer 2"


@pytest.mark.asyncio
async def test_extract_anchor_matches_by_tool_call_id():
    """First call matched by tc.id == session_id (the anchor), even without session_id in its args."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Start")),
        _make_assistant_with_tool_calls([_make_tool_call("call-abc", "my_tool", "first question")]),
        _make_tool_result("call-abc", "first answer"),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool", session_id="call-abc")

    assert len(history) == 2
    assert history[0]["content"] == "first question"
    assert history[1]["content"] == "first answer"


@pytest.mark.asyncio
async def test_extract_session_id_excludes_other_threads():
    """Calls with a different session_id are not included."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Start")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "my_tool", "thread-A step", session_id="session-A"),
            ]
        ),
        _make_tool_result("tc1", "A answer"),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool", session_id="session-B")

    assert history == []


@pytest.mark.asyncio
async def test_extract_session_id_none_falls_back_to_tool_name_only():
    """When session_id is None, falls back to tool_name-only filtering (includes all sessions)."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Start")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "my_tool", "thread-A", session_id="session-A"),
                _make_tool_call("tc2", "my_tool", "thread-B", session_id="session-B"),
            ]
        ),
        _make_tool_result("tc1", "A answer"),
        _make_tool_result("tc2", "B answer"),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool", session_id=None)

    assert len(history) == 4
    assert history[0]["content"] == "thread-A"
    assert history[1]["content"] == "A answer"
    assert history[2]["content"] == "thread-B"
    assert history[3]["content"] == "B answer"


# ---------------------------------------------------------------------------
# _run_in_stage_async: session_id is consumed, not forwarded to subagent
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_in_stage_pops_session_id_before_forwarding():
    """session_id is consumed by _run_in_stage_async and not forwarded to the completion service."""
    svc = _make_mock_completion_service()
    tool = _build_tool_with_propagation(
        messages=[],
        conversation_mode=ConversationMode(resumable=True),
        dial_completion_service=svc,
    )

    await tool._run_in_stage_async(stage_wrapper=None, query="hello", session_id="my-thread")

    forwarded_kwargs, _ = svc.complete_request_async.call_args
    payload = forwarded_kwargs[0]
    assert "session_id" not in payload
    assert payload["query"] == "hello"


@pytest.mark.asyncio
async def test_run_in_stage_injects_session_id_into_first_result():
    """First resumable call (no session_id) appends session_id from tool_call_id to result content."""
    svc = _make_mock_completion_service()
    tool = _build_tool_with_propagation(
        messages=[],
        conversation_mode=ConversationMode(resumable=True),
        dial_completion_service=svc,
    )

    result = await tool._run_in_stage_async(
        stage_wrapper=None, tool_call_id="call-xyz", query="hello"
    )

    assert "[session_id: call-xyz]" in result.content


@pytest.mark.asyncio
async def test_run_in_stage_no_injection_on_follow_up():
    """Follow-up call (session_id already provided) does not modify result content."""
    svc = _make_mock_completion_service()
    tool = _build_tool_with_propagation(
        messages=[],
        conversation_mode=ConversationMode(resumable=True),
        dial_completion_service=svc,
    )

    result = await tool._run_in_stage_async(
        stage_wrapper=None, tool_call_id="call-xyz2", query="hello", session_id="call-xyz"
    )

    assert result.content == "ok"


@pytest.mark.asyncio
async def test_run_in_stage_no_injection_when_not_resumable():
    """Non-resumable tool calls never inject session_id, even when tool_call_id is present."""
    svc = _make_mock_completion_service()
    tool = _build_tool_with_propagation(
        messages=[],
        conversation_mode=ConversationMode(resumable=False),
        dial_completion_service=svc,
    )

    result = await tool._run_in_stage_async(
        stage_wrapper=None, tool_call_id="call-xyz", query="hello"
    )

    assert result.content == "ok"


# ---------------------------------------------------------------------------
# _run_in_stage_async: nested sub-stage propagation gate
# ---------------------------------------------------------------------------


def _stage_wrapper_with_parent() -> tuple[MagicMock, MagicMock]:
    parent_stage = MagicMock(name="calling_stage")
    stage_wrapper = MagicMock()
    stage_wrapper.stage = parent_stage
    return stage_wrapper, parent_stage


@pytest.mark.asyncio
async def test_parent_stage_passed_when_propagate_sub_stages_enabled():
    svc = _make_mock_completion_service()
    stage_wrapper, parent_stage = _stage_wrapper_with_parent()
    tool = _build_tool_with_propagation(
        messages=[],
        dial_completion_service=svc,
    )

    await tool._run_in_stage_async(stage_wrapper=stage_wrapper, query="hello")

    _, kwargs = svc.complete_request_async.call_args
    assert kwargs["parent_stage"] is parent_stage


@pytest.mark.asyncio
async def test_parent_stage_omitted_when_propagate_sub_stages_disabled():
    svc = _make_mock_completion_service()
    stage_wrapper, _ = _stage_wrapper_with_parent()
    tool = _build_tool_with_propagation(
        messages=[],
        dial_completion_service=svc,
        propagate_sub_stages=False,
    )

    await tool._run_in_stage_async(stage_wrapper=stage_wrapper, query="hello")

    _, kwargs = svc.complete_request_async.call_args
    assert kwargs["parent_stage"] is None


# ---------------------------------------------------------------------------
# enrich_openai_tool_schema
# ---------------------------------------------------------------------------


def _build_tool_with_content_propagation(
    content_propagation: ContentPropagation | None,
    conversation_mode: ConversationMode | None = None,
) -> BaseDeploymentTool:
    return BaseDeploymentTool(
        application_id="test-app",
        application_name="Test App",
        tool_config=_make_tool_config(conversation_mode=conversation_mode),
        content_propagation=content_propagation,
        dial_completion_service=MagicMock(),
        attachment_resolver=MagicMock(),
        messages_mixin=_make_messages_mixin([]),
        perf_timer=MagicMock(),
        stage_wrapper_builder=MagicMock(),
        stage_display_level=StageDisplayLevel.INFO,
    )


def test_enrich_resumable_injects_session_id():
    """For conversation_mode.resumable=True, enrich_openai_tool_schema injects session_id into the schema."""
    tool = _build_tool_with_content_propagation(
        None, conversation_mode=ConversationMode(resumable=True)
    )
    tool_config = _make_tool_config()
    open_ai_tool = copy.deepcopy(tool_config.open_ai_tool)
    enriched = tool.enrich_openai_tool_schema(open_ai_tool)

    assert "session_id" in enriched.function.parameters.properties


def test_enrich_not_resumable_is_noop():
    """For conversation_mode.resumable=False, enrich_openai_tool_schema returns the tool unchanged."""
    tool = _build_tool_with_content_propagation(
        None, conversation_mode=ConversationMode(resumable=False)
    )
    tool_config = _make_tool_config()
    open_ai_tool = copy.deepcopy(tool_config.open_ai_tool)
    original_description = open_ai_tool.function.description
    original_props = set(open_ai_tool.function.parameters.properties.keys())

    enriched = tool.enrich_openai_tool_schema(open_ai_tool)

    assert enriched.function.description == original_description
    assert set(enriched.function.parameters.properties.keys()) == original_props


def test_enrich_no_propagation_is_noop():
    """With no content_propagation, enrich_openai_tool_schema is a no-op."""
    tool = _build_tool_with_content_propagation(None)
    tool_config = _make_tool_config()
    open_ai_tool = copy.deepcopy(tool_config.open_ai_tool)
    original_props = set(open_ai_tool.function.parameters.properties.keys())

    enriched = tool.enrich_openai_tool_schema(open_ai_tool)

    assert set(enriched.function.parameters.properties.keys()) == original_props


def _tool_with_annotating_service(propagate_annotations_to_choice: bool | None):
    """Build a tool whose completion service always returns one annotation."""
    tool_config = _make_tool_config(propagate_annotations_to_choice=propagate_annotations_to_choice)
    tool = _build_tool_with_config(tool_config)
    tool._BaseDeploymentTool__dial_completion_service.complete_request_async = AsyncMock(
        return_value=ToolCallResult(
            content="answer",
            content_type="text/markdown",
            annotations=[{"target": {"selector": {"value": "cit#e37335"}}}],
        )
    )
    return tool


@pytest.mark.asyncio
async def test_annotations_kept_when_flag_enabled():
    tool = _tool_with_annotating_service(True)

    result = await tool._run_in_stage_async(None, "tc-1", query="q")

    assert result.annotations == [{"target": {"selector": {"value": "cit#e37335"}}}]


@pytest.mark.parametrize("flag", [None, False])
@pytest.mark.asyncio
async def test_annotations_cleared_when_flag_disabled(flag):
    tool = _tool_with_annotating_service(flag)

    result = await tool._run_in_stage_async(None, "tc-1", query="q")

    assert result.annotations == []


@pytest.mark.asyncio
async def test_pre_process_params_forwards_static_tools_verbatim():
    """Static tools are forwarded as-is, including an empty `configuration` object."""
    params = DialDeploymentToolParameters(
        tools=[
            StaticFunctionTool(
                static_function=StaticFunctionSpec(name="web_search", configuration={})
            )
        ]
    )
    tool = _build_tool_with_config(_make_tool_config(parameters=params))

    result = await tool._pre_process_params(query="who won?")

    assert result["tools"] == [
        {"type": "static_function", "static_function": {"name": "web_search", "configuration": {}}}
    ]


@pytest.mark.asyncio
async def test_pre_process_params_forwards_reasoning_effort():
    """reasoning_effort is merged into the params sent to the deployment."""
    params = DialDeploymentToolParameters(reasoning_effort="high")
    tool = _build_tool_with_config(_make_tool_config(parameters=params))

    result = await tool._pre_process_params(query="think")

    assert result["reasoning_effort"] == "high"


@pytest.mark.asyncio
async def test_pre_process_params_llm_kwargs_do_not_replace_static_tools():
    """A `tools` kwarg from the model cannot override the configured static tools."""
    params = DialDeploymentToolParameters(
        tools=[StaticFunctionTool(static_function=StaticFunctionSpec(name="web_search"))]
    )
    tool = _build_tool_with_config(_make_tool_config(parameters=params))

    result = await tool._pre_process_params(query="draw", tools=[{"type": "function"}])

    assert result["tools"] == [
        {"type": "static_function", "static_function": {"name": "web_search"}}
    ]


@pytest.mark.asyncio
async def test_extract_preserves_response_form_value():
    """TOOL message with custom_content.form_value → AssistantMessageParam carries form_value."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Hello")),
        _make_assistant_with_tool_calls(
            [
                _make_tool_call("tc1", "my_tool", "continue"),
            ]
        ),
        _make_tool_result(
            "tc1",
            "partial result",
            custom_content=CustomContent.model_validate(
                {"state": {"k": 1}, "form_value": {"field": "val"}}
            ),
        ),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool")

    assert len(history) == 2
    cc = history[1]["custom_content"]
    assert cc["form_value"] == {"field": "val"}
    assert cc["state"] == {"k": 1}


def _history_with_form_schema(tool_name="test_tool", tool_call_id="tc-1", schema=None):
    """assistant(tool_call) + tool(result with form_schema) pair."""
    assistant = Message.model_validate(
        {
            "role": "assistant",
            "content": "calling",
            "tool_calls": [
                {
                    "id": tool_call_id,
                    "type": "function",
                    "function": {"name": tool_name, "arguments": "{}"},
                }
            ],
        }
    )
    tool_msg = Message.model_validate(
        {
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": "result",
            "custom_content": {"form_schema": schema or {"type": "object"}},
        }
    )
    return [assistant, tool_msg]


def _user_msg_with_form_value(form_value) -> Message:
    return Message.model_validate(
        {"role": "user", "content": "submitted", "custom_content": {"form_value": form_value}}
    )


class TestFormValueForThisTool:
    def test_returns_form_value_when_this_tool_is_form_source(self):
        messages = [*_history_with_form_schema(), _user_msg_with_form_value({"a": 1})]
        tool = _build_tool_with_propagation(messages, conversation_mode=None)

        assert tool._form_value_for_this_tool(tool.tool_config) == {"a": 1}

    def test_returns_form_value_even_when_resumable(self):
        messages = [*_history_with_form_schema(), _user_msg_with_form_value({"a": 1})]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) == {"a": 1}

    def test_none_when_form_source_is_another_tool(self):
        messages = [
            *_history_with_form_schema(tool_name="other_tool"),
            _user_msg_with_form_value({"a": 1}),
        ]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) is None

    def test_none_when_no_form_schema_in_history(self):
        messages = [_user_msg_with_form_value({"a": 1})]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) is None

    def test_none_when_user_message_has_no_form_value(self):
        messages = [*_history_with_form_schema(), Message(role=Role.USER, content="hi")]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) is None

    def test_uses_first_form_schema_tool_call_in_turn(self):
        # orchestrator sends only the FIRST form of a turn to the client (SDK: one per
        # choice), so the form the user fills is the first one — not the last
        messages = [
            *_history_with_form_schema(tool_name="test_tool", tool_call_id="tc-1"),
            *_history_with_form_schema(tool_name="other_tool", tool_call_id="tc-2"),
            _user_msg_with_form_value({"a": 1}),
        ]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) == {"a": 1}

    def test_no_form_value_when_first_form_in_turn_is_other_tool(self):
        messages = [
            *_history_with_form_schema(tool_name="other_tool", tool_call_id="tc-1"),
            *_history_with_form_schema(tool_name="test_tool", tool_call_id="tc-2"),
            _user_msg_with_form_value({"a": 1}),
        ]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) is None


class TestFormValueSentOncePerRequest:
    def test_second_call_in_same_request_gets_no_form_value(self):
        """form_value is forwarded to at most one call of the source tool per request."""
        messages = [*_history_with_form_schema(), _user_msg_with_form_value({"a": 1})]
        tool = _build_tool_with_propagation(messages)

        first = tool._form_value_for_this_tool(tool.tool_config)
        second = tool._form_value_for_this_tool(tool.tool_config)

        assert first == {"a": 1}
        assert second is None

    def test_no_form_value_in_user_message_does_not_set_flag(self):
        messages = [*_history_with_form_schema(), Message(role=Role.USER, content="hi")]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) is None
        # flag not set → a later call with form_value would still get it
        assert tool._form_value_for_this_tool(tool.tool_config) is None


class TestFormValueSourceCutoff:
    def test_source_resolved_before_current_request_tool_results(self):
        """tool_C returned a new form_schema earlier in THIS request; the user submitted
        tool_B's form. tool_B must still be recognized as the source (cutoff = last user
        message with form_value, not len(messages))."""
        messages = [
            *_history_with_form_schema(tool_name="test_tool", tool_call_id="tc-1"),
            _user_msg_with_form_value({"a": 1}),
            # same-request iteration: orchestrator called another tool which returned a form
            *_history_with_form_schema(tool_name="other_tool", tool_call_id="tc-2"),
        ]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) == {"a": 1}


class TestFormValueFromWorkingMessages:
    def test_reads_form_value_from_messages_mixin_not_raw(self):
        """After dropping request_messages, form_value is read from the working message
        list (messages_mixin.messages) — last USER with form_value is not None."""
        messages = [
            *_history_with_form_schema(),
            Message.model_validate(
                {"role": "user", "content": "no value", "custom_content": {"state": {"k": 1}}}
            ),
            _user_msg_with_form_value({"a": 1}),
        ]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) == {"a": 1}

    def test_trailing_user_without_form_value_means_no_current_value(self):
        """Last USER message has no form_value → nothing to forward (current value only)."""
        messages = [
            *_history_with_form_schema(),
            _user_msg_with_form_value({"a": 1}),
            Message.model_validate(
                {"role": "user", "content": "later", "custom_content": {"state": {"k": 1}}}
            ),
        ]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) is None


class TestFormValueFromCurrentMessageOnly:
    def test_resumable_source_still_gets_form_value(self):
        """Current form_value is forwarded to the final request message even when the
        tool is resumable (reconstructed history has no current tool call)."""
        messages = [*_history_with_form_schema(), _user_msg_with_form_value({"a": 1})]
        tool = _build_tool_with_propagation(
            messages, conversation_mode=ConversationMode(resumable=True)
        )

        assert tool._form_value_for_this_tool(tool.tool_config) == {"a": 1}

    def test_no_form_value_when_last_user_message_lacks_it(self):
        messages = [
            *_history_with_form_schema(),
            _user_msg_with_form_value({"a": 1}),
            Message(role=Role.USER, content="later, no value"),
        ]
        tool = _build_tool_with_propagation(messages)

        assert tool._form_value_for_this_tool(tool.tool_config) is None


def _make_proxied_tool_call(
    tool_call_id: str, name: str, query: str, session_id: str | None = None
) -> ToolCall:
    inner: dict[str, Any] = {"query": query}
    if session_id is not None:
        inner["session_id"] = session_id
    return ToolCall(
        id=tool_call_id,
        type="function",
        function=FunctionCall(
            name="internal_execute_deferred_tool",
            arguments=json.dumps({"name": name, "arguments": inner}),
        ),
    )


@pytest.mark.asyncio
async def test_extract_finds_calls_made_through_the_deferred_tool_proxy():
    """A proxied first call (anchor) and follow-up (session_id nested in the arguments) form one session."""
    messages: list[Message] = [
        Message(role=Role.USER, content=StrictStr("Start")),
        _make_assistant_with_tool_calls([_make_proxied_tool_call("tc1", "my_tool", "step 1")]),
        _make_tool_result("tc1", "answer 1"),
        _make_assistant_with_tool_calls(
            [
                _make_proxied_tool_call("tc2", "my_tool", "step 2", session_id="tc1"),
                _make_proxied_tool_call("tc3", "other_tool", "unrelated"),
            ]
        ),
        _make_tool_result("tc2", "answer 2"),
        _make_tool_result("tc3", "other"),
    ]

    tool = _build_tool(messages)
    history = await tool._extract_tool_history("my_tool", session_id="tc1")

    assert [m["content"] for m in history] == ["step 1", "answer 1", "step 2", "answer 2"]
