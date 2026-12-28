from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from aidial_client.types.chat.request_param import (
    AssistantMessageParam,
    AttachmentParam,
    CustomContentParam,
    UserMessageParam,
)

from quickapp.common.chat_completion_stream.handler import ChatCompletionStreamHandler
from quickapp.common.dial_request_fields import EXTRA_BODY
from quickapp.dial_deployment_tooling._attachment_resolver import AttachmentResolver
from quickapp.dial_deployment_tooling.constants import EXTRA_HEADERS
from quickapp.dial_deployment_tooling.dial_completion_service import DialCompletionService
from tests.unit_tests.common.common import noop_timeout_resolver
from tests.unit_tests.stream_test_doubles import DummyStageWrapper


def _settings(show_usage_statistics: bool = False):
    return SimpleNamespace(show_usage_statistics=show_usage_statistics)


@pytest.fixture
def azure_client():
    client = MagicMock()
    client.chat.completions.create = AsyncMock()

    async def mock_stream():
        chunk = MagicMock()
        chunk.choices = [MagicMock()]
        chunk.choices[0].delta = MagicMock()
        chunk.choices[0].delta.content = "Test response"
        chunk.choices[0].delta.custom_content = None
        chunk.choices[0].delta.custom_fields = None
        chunk.choices[0].delta.tool_calls = None
        chunk.choices[0].finish_reason = None
        chunk.usage = None
        chunk.model_extra = {}
        yield chunk

    client.chat.completions.create.return_value = mock_stream()
    return client


@pytest.fixture
def attachment_resolver():
    resolver = MagicMock(spec=AttachmentResolver)
    resolver.resolve_attachment_urls = AsyncMock(return_value=[])
    return resolver


@pytest.fixture
def completion_service(azure_client, attachment_resolver):
    return DialCompletionService(
        azure_client,
        forwarded_headers=None,
        stream_handler=ChatCompletionStreamHandler.with_default_sinks(),
        timeout_resolver=noop_timeout_resolver(),
        attachment_resolver=attachment_resolver,
        choice=MagicMock(),
        presentation_settings=_settings(),
    )


@pytest.fixture
def mock_stage_wrapper():
    return DummyStageWrapper()


@pytest.mark.asyncio
async def test_history_propagation_enabled(completion_service, azure_client, mock_stage_wrapper):
    # Act — pass pre-built history directly
    history = [
        UserMessageParam(role="user", content="First question"),
        AssistantMessageParam(role="assistant", content="First answer"),
        UserMessageParam(role="user", content="Second question"),
        AssistantMessageParam(role="assistant", content="Second answer"),
    ]
    await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
        history=history,
    )

    # Assert — 4 history messages + current query
    call_args = azure_client.chat.completions.create.call_args[1]
    assert len(call_args["messages"]) == 5
    assert call_args["messages"][0]["content"] == "First question"
    assert call_args["messages"][0]["role"] == "user"
    assert call_args["messages"][1]["content"] == "First answer"
    assert call_args["messages"][1]["role"] == "assistant"
    assert call_args["messages"][2]["content"] == "Second question"
    assert call_args["messages"][2]["role"] == "user"
    assert call_args["messages"][3]["content"] == "Second answer"
    assert call_args["messages"][3]["role"] == "assistant"
    assert call_args["messages"][4]["content"] == "Test query"
    assert call_args["messages"][4]["role"] == "user"


@pytest.mark.asyncio
async def test_system_prompt_is_sent_before_history(
    completion_service, azure_client, mock_stage_wrapper
):
    await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
        history=[UserMessageParam(role="user", content="First question")],
        system_prompt="Be brief",
    )

    messages = azure_client.chat.completions.create.call_args[1]["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "user"]
    assert messages[0]["content"] == "Be brief"


@pytest.mark.asyncio
@pytest.mark.parametrize("system_prompt", [None, ""])
async def test_no_system_message_without_prompt(
    completion_service, azure_client, mock_stage_wrapper, system_prompt
):
    await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
        system_prompt=system_prompt,
    )

    messages = azure_client.chat.completions.create.call_args[1]["messages"]
    assert [m["role"] for m in messages] == ["user"]


@pytest.mark.asyncio
async def test_no_history(completion_service, azure_client, mock_stage_wrapper):
    # Act — no history passed
    await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    # Assert — only current query
    call_args = azure_client.chat.completions.create.call_args[1]
    assert len(call_args["messages"]) == 1
    assert call_args["messages"][0]["content"] == "Test query"


@pytest.mark.asyncio
async def test_empty_history(completion_service, azure_client, mock_stage_wrapper):
    # Act — empty history list
    await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
        history=[],
    )

    # Assert — only current query
    call_args = azure_client.chat.completions.create.call_args[1]
    assert len(call_args["messages"]) == 1
    assert call_args["messages"][0]["content"] == "Test query"


@pytest.mark.asyncio
async def test_history_none_explicitly(completion_service, azure_client, mock_stage_wrapper):
    # Act — explicitly pass None
    await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
        history=None,
    )

    # Assert — only current query
    call_args = azure_client.chat.completions.create.call_args[1]
    assert len(call_args["messages"]) == 1
    assert call_args["messages"][0]["content"] == "Test query"


@pytest.mark.asyncio
async def test_stage_wrapper_none(completion_service, azure_client):
    result = await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=None,
    )

    # Assert
    assert result.content == "Test response"
    assert result.content_type == "text/markdown"


@pytest.mark.asyncio
async def test_stage_wrapper_content_streaming(
    completion_service, azure_client, mock_stage_wrapper
):
    # Act
    await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    # Assert - Check that both calls were made: first the header, then the content
    expected_calls = [call("> #### Response:\n"), call("Test response")]
    mock_stage_wrapper.stage_mock.append_content.assert_has_calls(expected_calls)


@pytest.mark.asyncio
async def test_nested_propagation_still_streams_response_into_calling_stage(
    azure_client, attachment_resolver, mock_stage_wrapper
):
    """stream_content=False must not empty the Calling stage Response body."""
    from tests.unit_tests.stream_test_doubles import SpyChoice

    choice = SpyChoice()
    calling = choice.create_stage("Calling WeatherApp")
    calling.open()

    service = DialCompletionService(
        azure_client,
        forwarded_headers=None,
        stream_handler=ChatCompletionStreamHandler.with_default_sinks(),
        timeout_resolver=noop_timeout_resolver(),
        attachment_resolver=attachment_resolver,
        choice=choice,
        presentation_settings=_settings(),
    )
    await service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
        parent_stage=calling,
    )

    expected_calls = [call("> #### Response:\n"), call("Test response")]
    mock_stage_wrapper.stage_mock.append_content.assert_has_calls(expected_calls)
    assert choice.append_content_calls == ["\n\r"]


@pytest.mark.asyncio
async def test_extra_params_go_to_extra_body_not_top_level(
    completion_service, azure_client, mock_stage_wrapper
):
    """Params other than query and attachment_urls must be in extra_body, not top-level."""
    await completion_service.complete_request_async(
        params={
            "query": "Test query",
            "attachment_urls": ["file/123"],
            "temperature": 0.7,
            "max_tokens": 100,
            "custom_key": "custom_value",
        },
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    call_args = azure_client.chat.completions.create.call_args[1]
    # Only model, stream, messages (and extra_body) at top level
    assert set(call_args.keys()) == {"model", "stream", "messages", EXTRA_BODY}
    assert call_args["messages"][0]["content"] == "Test query"

    extra_body = call_args[EXTRA_BODY]
    assert extra_body["temperature"] == 0.7
    assert extra_body["max_tokens"] == 100
    assert extra_body["custom_key"] == "custom_value"
    # query and attachment_urls must not be in extra_body
    assert "query" not in extra_body
    assert "attachment_urls" not in extra_body


@pytest.mark.asyncio
async def test_extra_body_from_params_merged_with_other_params(
    completion_service, azure_client, mock_stage_wrapper
):
    """If params already contain extra_body (e.g. from deployment), it is merged with other params."""
    await completion_service.complete_request_async(
        params={
            "query": "Test query",
            EXTRA_BODY: {"custom_fields": {"key": "from_deployment"}},
            "temperature": 0.5,
        },
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    call_args = azure_client.chat.completions.create.call_args[1]
    extra_body = call_args[EXTRA_BODY]
    assert extra_body["custom_fields"] == {"key": "from_deployment"}
    assert extra_body["temperature"] == 0.5
    assert "query" not in extra_body


@pytest.mark.asyncio
async def test_history_with_custom_content_passed_through(
    completion_service, azure_client, mock_stage_wrapper
):
    """History entries with custom_content appear unchanged in messages sent to the API."""
    history = [
        UserMessageParam(
            role="user",
            content="Describe the image",
            custom_content=CustomContentParam(
                attachments=[
                    AttachmentParam(type="image/png", title="img.png", url="files/abc/img.png")
                ]
            ),
        ),
        AssistantMessageParam(
            role="assistant",
            content="It shows a chart",
            custom_content=CustomContentParam(
                attachments=[
                    AttachmentParam(type="image/png", title="annotated.png", url="files/out.png")
                ],
                state={"cursor": 10},
            ),
        ),
    ]
    await completion_service.complete_request_async(
        params={"query": "Follow up question"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
        history=history,
    )

    call_args = azure_client.chat.completions.create.call_args[1]
    msgs = call_args["messages"]
    assert len(msgs) == 3

    # User history message preserves custom_content
    user_msg = msgs[0]
    assert user_msg["content"] == "Describe the image"
    assert user_msg["custom_content"]["attachments"][0]["type"] == "image/png"
    assert user_msg["custom_content"]["attachments"][0]["url"] == "files/abc/img.png"

    # Assistant history message preserves custom_content
    assistant_msg = msgs[1]
    assert assistant_msg["content"] == "It shows a chart"
    assert assistant_msg["custom_content"]["attachments"][0]["title"] == "annotated.png"
    assert assistant_msg["custom_content"]["state"] == {"cursor": 10}

    # Current query is the last message
    assert msgs[2]["content"] == "Follow up question"
    assert msgs[2]["role"] == "user"


@pytest.mark.asyncio
async def test_forwarded_x_headers_passed_to_chat_completion(
    azure_client, mock_stage_wrapper, attachment_resolver
):
    """X-* headers from forwarded_headers (dict) are sent as extra_headers to chat completions."""
    forwarded = {"X-Request-Id": "deploy-req-789", "X-Deployment-Custom": "deploy-val"}
    service = DialCompletionService(
        azure_client,
        forwarded_headers=forwarded,
        stream_handler=ChatCompletionStreamHandler.with_default_sinks(),
        timeout_resolver=noop_timeout_resolver(),
        attachment_resolver=attachment_resolver,
        choice=MagicMock(),
        presentation_settings=_settings(),
    )

    await service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    call_args = azure_client.chat.completions.create.call_args[1]
    assert EXTRA_HEADERS in call_args
    extra_headers = call_args[EXTRA_HEADERS]
    assert extra_headers["X-Request-Id"] == "deploy-req-789"
    assert extra_headers["X-Deployment-Custom"] == "deploy-val"


@pytest.mark.asyncio
async def test_custom_fields_configuration_routed_to_extra_body(
    completion_service, azure_client, mock_stage_wrapper
):
    """Pre-wrapped custom_fields.configuration appears correctly nested in extra_body."""
    await completion_service.complete_request_async(
        params={
            "query": "Test query",
            "temperature": 0.7,
            "custom_fields": {"configuration": {"size": "1024x1024", "quality": "high"}},
        },
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    call_args = azure_client.chat.completions.create.call_args[1]
    extra_body = call_args[EXTRA_BODY]
    assert extra_body["temperature"] == 0.7
    assert extra_body["custom_fields"] == {
        "configuration": {"size": "1024x1024", "quality": "high"}
    }
    assert "query" not in extra_body


@pytest.mark.asyncio
async def test_annotations_from_custom_fields_land_on_tool_call_result(
    attachment_resolver, mock_stage_wrapper
):
    """Citation annotations on the deployment stream reach the ToolCallResult."""
    annotation = {
        "target": {"selector": {"type": "CssSelector", "value": "cit#e37335"}},
        "body": {"title": "Doc", "quote": "q", "source": {"url": "https://example/doc"}},
    }

    async def mock_stream():
        chunk = MagicMock()
        chunk.choices = [MagicMock()]
        chunk.choices[0].delta = MagicMock()
        chunk.choices[0].delta.content = "Answer"
        chunk.choices[0].delta.custom_content = None
        chunk.choices[0].delta.custom_fields = {"annotations": [annotation]}
        chunk.choices[0].delta.tool_calls = None
        chunk.choices[0].finish_reason = None
        chunk.usage = None
        chunk.model_extra = {}
        yield chunk

    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=mock_stream())
    service = DialCompletionService(
        client,
        forwarded_headers=None,
        stream_handler=ChatCompletionStreamHandler.with_default_sinks(),
        timeout_resolver=noop_timeout_resolver(),
        attachment_resolver=attachment_resolver,
        choice=MagicMock(),
        presentation_settings=_settings(),
    )

    result = await service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    assert result.annotations == [annotation]


@pytest.mark.asyncio
async def test_no_annotations_when_stream_carries_none(completion_service, mock_stage_wrapper):
    result = await completion_service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    assert result.annotations == []


@pytest.mark.asyncio
async def test_static_tools_and_reasoning_effort_reach_extra_body(
    completion_service, azure_client, mock_stage_wrapper
):
    """Static tools and reasoning_effort are forwarded to the deployment in extra_body."""
    tools = [{"type": "static_function", "static_function": {"name": "web_search"}}]
    await completion_service.complete_request_async(
        params={"query": "who won?", "tools": tools, "reasoning_effort": "high"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    extra_body = azure_client.chat.completions.create.call_args[1][EXTRA_BODY]
    assert extra_body["tools"] == tools
    assert extra_body["reasoning_effort"] == "high"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("show_usage_statistics", "expected_stream_options"),
    [(True, {"include_usage": True}), (False, None)],
)
async def test_stream_options_requested_only_when_usage_statistics_shown(
    azure_client,
    attachment_resolver,
    mock_stage_wrapper,
    show_usage_statistics,
    expected_stream_options,
):
    service = DialCompletionService(
        azure_client,
        forwarded_headers=None,
        stream_handler=ChatCompletionStreamHandler.with_default_sinks(),
        timeout_resolver=noop_timeout_resolver(),
        attachment_resolver=attachment_resolver,
        choice=MagicMock(),
        presentation_settings=_settings(show_usage_statistics),
    )

    await service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    call_args = azure_client.chat.completions.create.call_args[1]
    assert call_args.get("stream_options") == expected_stream_options


def _stream_chunk(usage=None, extra=None):
    chunk = MagicMock()
    chunk.choices = []
    chunk.usage = usage
    chunk.model_extra = extra or {}
    return chunk


@pytest.mark.asyncio
async def test_per_model_usage_supersedes_the_deployment_total(
    azure_client, attachment_resolver, mock_stage_wrapper
):
    """A nested app reports the models it used: they replace its total so nothing is counted twice."""
    total = MagicMock(prompt_tokens=105, completion_tokens=60)
    breakdown = {
        "statistics": {
            "usage_per_model": [
                {"index": 0, "model": "gpt-5", "prompt_tokens": 100, "completion_tokens": 20},
                {"index": 1, "model": "gpt-image-1", "prompt_tokens": 5, "completion_tokens": 40},
            ]
        }
    }

    async def stream():
        yield _stream_chunk(usage=total)
        yield _stream_chunk(extra=breakdown)

    azure_client.chat.completions.create.return_value = stream()
    service = DialCompletionService(
        azure_client,
        forwarded_headers=None,
        stream_handler=ChatCompletionStreamHandler.with_default_sinks(),
        timeout_resolver=noop_timeout_resolver(),
        attachment_resolver=attachment_resolver,
        choice=MagicMock(),
        presentation_settings=_settings(True),
    )

    result = await service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="nested-app",
        deployment_name="nested_app_tool",
        stage_wrapper=mock_stage_wrapper,
    )

    assert [
        (u.deployment_name, u.deployment_id, u.model_name, u.prompt_tokens, u.completion_tokens)
        for u in result.usage
    ] == [
        ("nested_app_tool", "gpt-5", "gpt-5", 100, 20),
        ("nested_app_tool", "gpt-image-1", "gpt-image-1", 5, 40),
    ]


@pytest.mark.asyncio
async def test_total_usage_is_used_when_there_is_no_breakdown(
    azure_client, attachment_resolver, mock_stage_wrapper
):
    async def stream():
        yield _stream_chunk(usage=MagicMock(prompt_tokens=11, completion_tokens=7))

    azure_client.chat.completions.create.return_value = stream()
    service = DialCompletionService(
        azure_client,
        forwarded_headers=None,
        stream_handler=ChatCompletionStreamHandler.with_default_sinks(),
        timeout_resolver=noop_timeout_resolver(),
        attachment_resolver=attachment_resolver,
        choice=MagicMock(),
        presentation_settings=_settings(True),
    )

    result = await service.complete_request_async(
        params={"query": "Test query"},
        deployment_id="dial-document",
        deployment_name="document_tool",
        stage_wrapper=mock_stage_wrapper,
    )

    assert [(u.deployment_id, u.model_name, u.prompt_tokens) for u in result.usage] == [
        ("dial-document", "dial-document", 11)
    ]


@pytest.mark.asyncio
async def test_form_value_lands_on_final_user_message(
    completion_service, azure_client, mock_stage_wrapper
):
    """form_value passed to complete_request_async is set on the last user message's custom_content."""
    await completion_service.complete_request_async(
        params={"query": "submit"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
        form_value={"field": "val"},
    )

    msgs = azure_client.chat.completions.create.call_args[1]["messages"]
    last = msgs[-1]
    assert last["role"] == "user"
    assert last["content"] == "submit"
    assert last["custom_content"]["form_value"] == {"field": "val"}


@pytest.mark.asyncio
async def test_no_form_value_no_custom_content(
    completion_service, azure_client, mock_stage_wrapper
):
    """Without form_value and without attachments, the final user message has no custom_content."""
    await completion_service.complete_request_async(
        params={"query": "hello"},
        deployment_id="test-deployment",
        deployment_name="Test Deployment",
        stage_wrapper=mock_stage_wrapper,
    )

    msgs = azure_client.chat.completions.create.call_args[1]["messages"]
    assert "custom_content" not in msgs[-1]
