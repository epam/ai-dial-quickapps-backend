from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from aidial_client.types.deployment import Features
from aidial_sdk.chat_completion import Message, Role

from quickapp.common.abstract.base_transformer import PreInvocationStage, PreInvocationTransformer
from quickapp.config.agent_settings import AgentSettings
from quickapp.config.dial_deployment import DialDeploymentParameters
from quickapp.core.agent._chat_completion_config_builder import _ChatCompletionConfigBuilder
from quickapp.core.agent._prompt_cache_breakpoints import _PromptCacheBreakpoints
from quickapp.core.agent._tool_choice_holder import _ToolChoiceHolder
from quickapp.core.agent.models import STATE_KEY_ORCHESTRATOR as ORCH
from quickapp.core.agent.orchestrator_capabilities import OrchestratorCapabilities


def _make_tool_dict(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "description": "", "parameters": {}}}


def _make_builder(
    tools: list[dict] | None = None,
    parameters: dict | None = None,
    reasoning_efforts: list[str] | None = None,
    cache: bool | None = None,
    breakpoints_enabled: bool = True,
    features: dict | None = None,
    parameters_model: DialDeploymentParameters | None = None,
    request_reasoning_effort: str | None = None,
    pre_invocation_transformers: list[PreInvocationTransformer] | None = None,
) -> _ChatCompletionConfigBuilder:
    deployment = MagicMock()
    if parameters_model is not None:
        deployment.parameters = parameters_model
    else:
        deployment.parameters.model_dump.return_value = parameters or {}
    deployment.deployment_id = "test-model"
    return _ChatCompletionConfigBuilder(
        orchestrator_deployment=deployment,
        tools=tools or [],
        response_format=None,
        tool_choice_holder=_ToolChoiceHolder(tool_choice=None),
        pre_invocation_transformers=pre_invocation_transformers or [],
        forwarded_headers=None,
        capabilities=OrchestratorCapabilities(
            deployment=SimpleNamespace(  # type: ignore[arg-type]
                id="test-model",
                features=Features(
                    reasoning_efforts=reasoning_efforts or [], cache=cache, **(features or {})
                ),
            )
        ),
        agent_settings=AgentSettings(PROMPT_CACHE_BREAKPOINTS_ENABLED=breakpoints_enabled),
        prompt_cache_breakpoints=_PromptCacheBreakpoints(),
        reasoning_effort=request_reasoning_effort,
    )


def _system_and_user() -> list[Message]:
    return [Message(role=Role.SYSTEM, content="prompt"), Message(role=Role.USER, content="hi")]


def test_build_returns_the_configured_tools():
    builder = _make_builder([_make_tool_dict("eager_tool")])

    payload = builder.build([Message(role=Role.USER, content="hi")])

    assert [t["function"]["name"] for t in payload["tools"]] == ["eager_tool"]


@pytest.mark.parametrize("order", [("a", "b", "c"), ("c", "b", "a"), ("b", "c", "a")])
def test_build_tool_order_does_not_depend_on_input_order(order: tuple[str, str, str]):
    """Toolsets publish in completion order; the payload order must not follow it."""
    builder = _make_builder([_make_tool_dict(name) for name in order])

    payload = builder.build([Message(role=Role.USER, content="hi")])

    assert [t["function"]["name"] for t in payload["tools"]] == ["a", "b", "c"]


def test_build_does_not_reorder_injected_tools():
    tools = [_make_tool_dict("b"), _make_tool_dict("a")]

    _make_builder(tools).build([Message(role=Role.USER, content="hi")])

    assert [t["function"]["name"] for t in tools] == ["b", "a"]


def test_static_tools_sort_first_and_breakpoint_lands_on_last_function_tool():
    static = {"type": "static_function", "static_function": {"name": "s"}}
    builder = _make_builder([_make_tool_dict("b"), static, _make_tool_dict("a")], cache=True)

    payload = builder.build(_system_and_user())

    assert payload["tools"][0] == static
    assert payload["tools"][1]["function"]["name"] == "a"
    assert "custom_fields" not in payload["tools"][1]
    assert payload["tools"][2]["function"]["name"] == "b"
    assert payload["tools"][2]["custom_fields"] == {"cache_breakpoint": {}}


def test_build_always_requests_usage():
    builder = _make_builder()

    payload = builder.build([Message(role=Role.USER, content="hi")])

    assert payload["stream_options"] == {"include_usage": True}


def test_promote_orchestrator_state_to_top_level():
    """Before the next orchestrator call, state.orchestrator (response state only) is promoted to top-level."""
    msg = {
        "role": "assistant",
        "content": "ok",
        "custom_content": {
            "state": {
                "tool_execution_history": [{"role": "assistant"}],
                ORCH: {"claude_message_content": "some content"},
            },
        },
    }
    _ChatCompletionConfigBuilder._promote_orchestrator_state_to_top_level(msg)
    state = msg["custom_content"]["state"]
    assert ORCH not in state
    assert state["tool_execution_history"] == [{"role": "assistant"}]
    assert state["claude_message_content"] == "some content"


def test_promote_orchestrator_state_no_op_no_custom_content():
    """Message without custom_content is unchanged."""
    promote = _ChatCompletionConfigBuilder._promote_orchestrator_state_to_top_level
    msg = {"role": "user", "content": "hi"}
    promote(msg)
    assert "custom_content" not in msg


def test_promote_orchestrator_state_no_op_custom_content_not_dict():
    """custom_content that is not a dict is left unchanged (no crash)."""
    promote = _ChatCompletionConfigBuilder._promote_orchestrator_state_to_top_level
    msg = {"role": "assistant", "custom_content": None}
    promote(msg)
    assert msg["custom_content"] is None

    msg2 = {"role": "assistant", "custom_content": "invalid"}
    promote(msg2)
    assert msg2["custom_content"] == "invalid"


def test_promote_orchestrator_state_no_op_no_orchestrator_key():
    """State without 'orchestrator' key is unchanged."""
    promote = _ChatCompletionConfigBuilder._promote_orchestrator_state_to_top_level
    msg = {
        "custom_content": {
            "state": {"tool_execution_history": [], "other": "x"},
        },
    }
    promote(msg)
    assert msg["custom_content"]["state"] == {"tool_execution_history": [], "other": "x"}
    assert ORCH not in msg["custom_content"]["state"]


def test_promote_orchestrator_state_orchestrator_non_dict_removes_key_only():
    """If state.orchestrator is not a dict, key is removed but state is not updated (no crash)."""
    promote = _ChatCompletionConfigBuilder._promote_orchestrator_state_to_top_level
    msg = {
        "custom_content": {
            "state": {"other": "keep", ORCH: [{"stages": "invalid"}]},
        },
    }
    promote(msg)
    state = msg["custom_content"]["state"]
    assert ORCH not in state
    assert state["other"] == "keep"
    assert "stages" not in state


def test_reasoning_effort_reaches_the_completion_config():
    """Orchestrator deployment parameters are sent as top-level completion arguments."""
    builder = _make_builder(
        parameters={"reasoning_effort": "high", "temperature": 0.5},
        reasoning_efforts=["low", "high"],
    )

    result = builder.build([])

    assert result["reasoning_effort"] == "high"
    assert result["temperature"] == 0.5


def test_unadvertised_reasoning_effort_is_dropped():
    """A value the deployment does not advertise never reaches the model call."""
    builder = _make_builder(
        parameters={"reasoning_effort": "high", "temperature": 0.5},
        reasoning_efforts=["low", "medium"],
    )

    result = builder.build([])

    assert "reasoning_effort" not in result
    assert result["temperature"] == 0.5


def test_reasoning_effort_is_dropped_when_deployment_advertises_none():
    """A deployment advertising no reasoning efforts is treated as supporting none."""
    builder = _make_builder(parameters={"reasoning_effort": "low"}, reasoning_efforts=[])

    result = builder.build([])

    assert "reasoning_effort" not in result


@pytest.mark.parametrize(
    ("manifest", "request_value", "expected"),
    [
        ({"reasoning_effort": "high"}, "low", "low"),
        ({}, "low", "low"),
        ({"reasoning_effort": "high"}, None, "high"),
        # The manifest value is unsupported and dropped; the caller's supported value still goes out.
        ({"reasoning_effort": "minimal"}, "low", "low"),
    ],
    ids=[
        "request_overrides_manifest",
        "request_without_manifest",
        "manifest_default",
        "manifest_value_dropped",
    ],
)
def test_request_reasoning_effort_takes_precedence_over_manifest(
    manifest: dict, request_value: str | None, expected: str
):
    builder = _make_builder(
        parameters={**manifest, "temperature": 0.5},
        reasoning_efforts=["low", "high"],
        request_reasoning_effort=request_value,
    )

    result = builder.build([])

    assert result["reasoning_effort"] == expected
    assert result["temperature"] == 0.5


def test_no_reasoning_effort_anywhere_sends_none():
    builder = _make_builder(reasoning_efforts=["low"])

    assert "reasoning_effort" not in builder.build([])


def test_request_reasoning_effort_leaves_the_app_config_untouched():
    parameters = DialDeploymentParameters(reasoning_effort="high")
    builder = _make_builder(
        parameters_model=parameters,
        reasoning_efforts=["low", "high"],
        request_reasoning_effort="low",
    )

    assert builder.build([])["reasoning_effort"] == "low"
    assert parameters.reasoning_effort == "high"


@pytest.mark.parametrize(
    "features",
    [{"temperature": False}, {"custom_temperature_supported": False}],
    ids=["temperature_unsupported", "custom_temperature_unsupported"],
)
def test_unsupported_temperature_is_dropped(features: dict):
    builder = _make_builder(parameters={"temperature": 0.5, "seed": 7}, features=features)

    result = builder.build([])

    assert "temperature" not in result
    # Core defaults `seedSupported` to false, so its flag is not enforced.
    assert result["seed"] == 7


def test_dropping_leaves_the_app_config_untouched():
    """The drop runs on a fresh dump, so the shared config keeps the value across builds."""
    parameters = DialDeploymentParameters(temperature=0.5)
    builder = _make_builder(parameters_model=parameters, features={"temperature": False})

    first = builder.build([])
    second = builder.build([])

    assert "temperature" not in first
    assert "temperature" not in second
    assert parameters.temperature == 0.5


def test_custom_fields_are_sent_in_extra_body():
    """`custom_fields` reaches DIAL Core via `extra_body`, not as an openai client kwarg."""
    custom_fields = {"configuration": {"betas": ["b1"]}}
    builder = _make_builder(parameters={"temperature": 0.5, "custom_fields": custom_fields})

    result = builder.build([])

    assert "custom_fields" not in result
    assert result["extra_body"] == {"custom_fields": custom_fields}
    assert result["temperature"] == 0.5


def test_empty_custom_fields_add_no_extra_body():
    builder = _make_builder(parameters={"custom_fields": {}})

    result = builder.build([])

    assert "custom_fields" not in result
    assert "extra_body" not in result


def test_no_extra_body_without_custom_fields():
    builder = _make_builder(parameters={"temperature": 0.5})

    result = builder.build([])

    assert "extra_body" not in result


def test_unknown_custom_fields_keys_are_not_sent():
    builder = _make_builder(
        parameters={"custom_fields": {"configuration": {"a": 1}, "cache_breakpoint": {}}}
    )

    result = builder.build([])

    assert result["extra_body"] == {"custom_fields": {"configuration": {"a": 1}}}


def test_only_empty_configuration_adds_no_extra_body():
    builder = _make_builder(parameters={"custom_fields": {"configuration": {}}})

    result = builder.build([])

    assert "extra_body" not in result


def test_cache_breakpoints_mark_system_last_message_and_last_tool_when_deployment_supports_cache():
    builder = _make_builder([_make_tool_dict("eager_tool")], cache=True)

    payload = builder.build(_system_and_user())

    assert payload["messages"][0]["custom_fields"] == {"cache_breakpoint": {}}
    assert payload["messages"][1]["custom_fields"] == {"cache_breakpoint": {}}
    assert payload["tools"][0]["custom_fields"] == {"cache_breakpoint": {}}


@pytest.mark.parametrize(
    "cache, breakpoints_enabled",
    [(None, True), (True, False)],
    ids=["without_cache_feature", "setting_disabled"],
)
def test_no_cache_breakpoint(cache: bool | None, breakpoints_enabled: bool):
    builder = _make_builder(
        [_make_tool_dict("eager_tool")], cache=cache, breakpoints_enabled=breakpoints_enabled
    )

    payload = builder.build(_system_and_user())

    assert all("custom_fields" not in m for m in payload["messages"])
    assert "custom_fields" not in payload["tools"][0]


def test_cache_breakpoint_does_not_mutate_injected_tools_or_messages():
    """The breakpoints land on the per-call payload; nothing shared across builds changes."""
    tools = [_make_tool_dict("eager_tool")]
    messages = _system_and_user()
    builder = _make_builder(tools, cache=True)

    builder.build(messages)
    second = builder.build(messages)

    assert tools == [_make_tool_dict("eager_tool")]
    assert messages[0].custom_fields is None
    assert messages[1].custom_fields is None
    assert second["messages"][0]["custom_fields"] == {"cache_breakpoint": {}}
    assert second["tools"][0]["custom_fields"] == {"cache_breakpoint": {}}


class _AppendTransformer(PreInvocationTransformer):
    def __init__(self, suffix: str, stage: PreInvocationStage | None = None) -> None:
        self.__suffix = suffix
        if stage is not None:
            self.stage = stage  # type: ignore[misc]

    def transform(self, messages: list[Message]) -> list[Message]:
        return [
            (
                m.model_copy(update={"content": f"{m.content}{self.__suffix}"})
                if m.role == Role.USER
                else m
            )
            for m in messages
        ]


def test_pre_invocation_transformers_run_ordered_by_stage():
    builder = _make_builder(
        pre_invocation_transformers=[
            _AppendTransformer("[annotation]", PreInvocationStage.ANNOTATION),
            _AppendTransformer("[envelope]", PreInvocationStage.ENVELOPE),
            _AppendTransformer("[content]"),
        ]
    )

    config = builder.build(_system_and_user())

    assert config["messages"][1]["content"] == "hi[content][envelope][annotation]"


def test_pre_invocation_transformers_of_one_stage_keep_registration_order():
    builder = _make_builder(
        pre_invocation_transformers=[_AppendTransformer("[a]"), _AppendTransformer("[b]")]
    )

    config = builder.build(_system_and_user())

    assert config["messages"][1]["content"] == "hi[a][b]"
