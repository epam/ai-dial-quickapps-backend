from unittest.mock import MagicMock, patch

import pytest
from aidial_sdk.chat_completion.request import Function, StaticFunction, StaticTool, Tool
from aidial_sdk.exceptions import InvalidRequestError
from pydantic import SecretStr

from quickapp.common.tool_allowlist import ToolAllowlist
from quickapp.config.dial_deployment import DialDeploymentToolConfig
from quickapp.config.tools.base import (
    JsonTypeEnum,
    OpenAiToolConfig,
    OpenAiToolFunction,
    OpenAiToolFunctionParameters,
)
from quickapp.config.tools.deployment import DialDeploymentTool
from quickapp.config.tools.internal import InternalTool
from quickapp.core.agent.agent_module import AgentModule
from quickapp.dial_core_services.core_http_pool import CoreHttpPool
from quickapp.dial_files_tooling._tool_configs import COPY_FILE_TOOL_CONFIG


def _core_http_pool() -> MagicMock:
    """A pool that lets the openai client build its own ``http_client``."""
    pool = MagicMock(spec=CoreHttpPool)
    pool.openai_http_client.return_value = None
    return pool


def test_provide_openai_client_forwards_bearer_to_default_headers():
    module = AgentModule()
    dial_settings = MagicMock(url="https://dial.example", api_version="2024-05-01-preview")
    orchestrator_deployment = MagicMock(deployment_id="orchestrator-model")

    with patch("quickapp.core.agent.agent_module.AsyncAzureOpenAI") as openai_client:
        openai_client.return_value = MagicMock()

        module.provide_openai_client(
            dial_settings=dial_settings,
            api_key=SecretStr("test-key"),
            orchestrator_deployment=orchestrator_deployment,
            forwarded_headers={"X-Request-Id": "req-1"},
            bearer=SecretStr("incoming-token"),
            core_http_pool=_core_http_pool(),
        )

    assert openai_client.call_args.kwargs["default_headers"] == {
        "X-Request-Id": "req-1",
        "Authorization": "Bearer incoming-token",
    }


def test_provide_openai_client_sends_through_the_shared_pool():
    pool = _core_http_pool()
    pool.openai_http_client.return_value = shared_client = MagicMock()

    with patch("quickapp.core.agent.agent_module.AsyncAzureOpenAI") as openai_client:
        AgentModule().provide_openai_client(
            dial_settings=MagicMock(url="https://dial.example", api_version="v"),
            api_key=SecretStr("test-key"),
            orchestrator_deployment=MagicMock(deployment_id="orchestrator-model"),
            forwarded_headers={},
            bearer=None,
            core_http_pool=pool,
        )

    assert openai_client.call_args.kwargs["http_client"] is shared_client


def test_provide_openai_client_handles_missing_bearer_without_authorization_header():
    module = AgentModule()
    dial_settings = MagicMock(url="https://dial.example", api_version="2024-05-01-preview")
    orchestrator_deployment = MagicMock(deployment_id="orchestrator-model")

    with patch("quickapp.core.agent.agent_module.AsyncAzureOpenAI") as openai_client:
        openai_client.return_value = MagicMock()

        module.provide_openai_client(
            dial_settings=dial_settings,
            api_key=SecretStr("test-key"),
            orchestrator_deployment=orchestrator_deployment,
            forwarded_headers={"X-Request-Id": "req-1"},
            bearer=None,
            core_http_pool=_core_http_pool(),
        )

    assert openai_client.call_args.kwargs["default_headers"] == {"X-Request-Id": "req-1"}


def _make_context_with_extra_tools(tools: list) -> MagicMock:
    context = MagicMock()
    context.extra_tools = tools
    return context


def test_provide_extra_openai_tools_returns_empty_when_no_extra_tools():
    module = AgentModule()
    context = _make_context_with_extra_tools([])
    result = module.provide_extra_openai_tools(
        context, tools=[], model_hidden_tools=[], static_tools=[]
    )
    assert result == []


def test_provide_extra_openai_tools_serializes_tool_correctly():
    module = AgentModule()
    tool = Tool(type="function", function=Function(name="ext_tool", description="Does something"))
    context = _make_context_with_extra_tools([tool])
    result = module.provide_extra_openai_tools(
        context, tools=[], model_hidden_tools=[], static_tools=[]
    )
    assert len(result) == 1
    assert result[0]["type"] == "function"
    assert result[0]["function"]["name"] == "ext_tool"
    assert result[0]["function"]["description"] == "Does something"


def test_provide_extra_openai_tools_raises_on_name_collision_with_server_tool():
    module = AgentModule()
    extra_tool = Tool(type="function", function=Function(name="my_tool"))

    open_ai_tool_mock = MagicMock()
    open_ai_tool_mock.function.name = "my_tool"
    tool_config = InternalTool.model_construct(open_ai_tool=open_ai_tool_mock)
    server_staged_tool = MagicMock()
    server_staged_tool.tool_config = tool_config

    context = _make_context_with_extra_tools([extra_tool])

    with pytest.raises(InvalidRequestError, match="my_tool"):
        module.provide_extra_openai_tools(
            context, tools=[server_staged_tool], model_hidden_tools=[], static_tools=[]
        )


def test_provide_extra_openai_tools_raises_on_name_collision_with_static_tool():
    module = AgentModule()
    extra_tool = Tool(type="function", function=Function(name="my_tool"))
    static_tool = StaticTool(type="static_function", static_function=StaticFunction(name="my_tool"))

    context = _make_context_with_extra_tools([extra_tool])

    with pytest.raises(InvalidRequestError, match="my_tool"):
        module.provide_extra_openai_tools(
            context, tools=[], model_hidden_tools=[], static_tools=[static_tool]
        )


def test_provide_tool_names_returns_frozenset_of_extra_tool_names():
    module = AgentModule()
    context = _make_context_with_extra_tools(
        [
            Tool(type="function", function=Function(name="tool_a")),
            Tool(type="function", function=Function(name="tool_b")),
        ]
    )
    result = module.provide_tool_names(context)
    assert result == frozenset({"tool_a", "tool_b"})


def test_provide_tool_names_returns_empty_frozenset_when_no_extra_tools():
    module = AgentModule()
    context = _make_context_with_extra_tools([])
    result = module.provide_tool_names(context)
    assert result == frozenset()


def test_provide_extra_openai_tools_raises_on_name_collision_with_model_hidden_tool():
    module = AgentModule()
    extra_tool = Tool(type="function", function=Function(name="prime_memories"))

    open_ai_tool_mock = MagicMock()
    open_ai_tool_mock.function.name = "prime_memories"
    hidden_tool = MagicMock()
    hidden_tool.tool_config = InternalTool.model_construct(open_ai_tool=open_ai_tool_mock)

    context = _make_context_with_extra_tools([extra_tool])

    with pytest.raises(InvalidRequestError, match="prime_memories"):
        module.provide_extra_openai_tools(
            context, tools=[], model_hidden_tools=[hidden_tool], static_tools=[]
        )


def test_provide_model_hidden_tools_defaults_to_empty():
    assert AgentModule().provide_model_hidden_tools() == []


def _make_staged_tool(tool_config) -> MagicMock:
    staged_tool = MagicMock()
    staged_tool.tool_config = tool_config
    staged_tool.enrich_openai_tool_schema.side_effect = lambda t: t
    return staged_tool


def test_provide_openai_tools_hides_quickapps_param_settings():
    [tool] = AgentModule().provide_openai_tools(
        tools=[_make_staged_tool(COPY_FILE_TOOL_CONFIG)],
        static_tools=[],
        deferred_tool_names=[],
        allowlist=ToolAllowlist(),
    )

    source = tool["function"]["parameters"]["properties"]["source"]
    assert "display" not in source
    assert source["type"] == "string"


def test_provide_openai_tools_hides_display_on_deployment_tool_default_params():
    tool_config = DialDeploymentTool(
        deployment=DialDeploymentToolConfig(deployment_id="my-app"),
        open_ai_tool=OpenAiToolConfig(
            function=OpenAiToolFunction(
                name="my_app",
                description="A deployment tool",
                parameters=OpenAiToolFunctionParameters(type=JsonTypeEnum.object, properties={}),
            )
        ),
    )

    [tool] = AgentModule().provide_openai_tools(
        tools=[_make_staged_tool(tool_config)],
        static_tools=[],
        deferred_tool_names=[],
        allowlist=ToolAllowlist(),
    )

    properties = tool["function"]["parameters"]["properties"]
    assert set(properties) == {"query", "attachment_urls"}
    assert all("display" not in param for param in properties.values())


def _openai_tool(name: str) -> MagicMock:
    tool = MagicMock()
    tool.tool_config = InternalTool(
        open_ai_tool={
            "function": {
                "name": name,
                "description": "d",
                "parameters": {"type": "object", "properties": {}},
            }
        }
    )
    tool.openai_function_name.return_value = name
    tool.enrich_openai_tool_schema.side_effect = lambda t: t
    return tool


@pytest.mark.parametrize(
    "allowlist, expected",
    [
        (ToolAllowlist(), ["a", "b", "s1", "s2"]),
        (ToolAllowlist(names=frozenset({"a", "s2"})), ["a", "s2"]),
    ],
)
def test_provide_openai_tools_respects_the_allowlist(allowlist, expected):
    statics = [
        StaticTool(type="static_function", static_function=StaticFunction(name=name))
        for name in ("s1", "s2")
    ]

    result = AgentModule().provide_openai_tools(
        tools=[_openai_tool("a"), _openai_tool("b")],
        static_tools=statics,
        deferred_tool_names=[],
        allowlist=allowlist,
    )

    names = [
        t["function"]["name"] if "function" in t else t["static_function"]["name"] for t in result
    ]
    assert names == expected
