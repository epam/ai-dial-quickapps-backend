from unittest.mock import MagicMock

from quickapp.common.deferred_tools_accumulator import DeferredToolsAccumulator, is_toolset_deferred
from quickapp.config.dial_deployment import DialDeploymentToolConfig
from quickapp.config.tool_discovery import ToolDiscoveryConfig
from quickapp.config.tools.base import (
    JsonTypeEnum,
    OpenAiToolConfig,
    OpenAiToolFunction,
    OpenAiToolFunctionParameters,
)
from quickapp.config.tools.deployment import DialDeploymentTool
from quickapp.config.tools.rest_api import (
    RestApiEndpointConstParam,
    RestApiEndpointHeaderParamInfo,
    RestApiEndpointMethodInfo,
    RestApiEndpointSimpleTypeParam,
    RestApiTool,
    ToolEndpointInfoMethodType,
    ToolEndpointParamType,
)
from quickapp.config.toolsets.rest_api import RestApiToolSet


def _make_toolset(deferred: bool | None = None) -> RestApiToolSet:
    return RestApiToolSet(name="my-toolset", deferred=deferred, tools=[])


def _make_discovery_config(
    enabled: bool = True, min_tools_for_deferral: int = 5
) -> ToolDiscoveryConfig:
    return ToolDiscoveryConfig(
        enabled=enabled, service_model="m", min_tools_for_deferral=min_tools_for_deferral
    )


class TestIsToolsetDeferred:
    def test_deferred_true_above_threshold_is_deferred(self):
        assert (
            is_toolset_deferred(_make_toolset(True), _make_discovery_config(), tool_count=5) is True
        )

    def test_unset_defaults_to_deferred(self):
        """`deferred` unset (None) behaves the same as `deferred: true`."""
        assert (
            is_toolset_deferred(_make_toolset(None), _make_discovery_config(), tool_count=5) is True
        )

    def test_explicit_false_is_never_deferred_even_above_threshold(self):
        assert (
            is_toolset_deferred(_make_toolset(False), _make_discovery_config(), tool_count=50)
            is False
        )

    def test_below_threshold_is_not_deferred(self):
        assert (
            is_toolset_deferred(_make_toolset(True), _make_discovery_config(), tool_count=4)
            is False
        )

    def test_at_threshold_boundary_is_deferred(self):
        cfg = _make_discovery_config(min_tools_for_deferral=5)
        assert is_toolset_deferred(_make_toolset(True), cfg, tool_count=5) is True

    def test_discovery_disabled_is_never_deferred(self):
        cfg = _make_discovery_config(enabled=False)
        assert is_toolset_deferred(_make_toolset(True), cfg, tool_count=50) is False

    def test_discovery_config_none_is_never_deferred(self):
        assert is_toolset_deferred(_make_toolset(True), None, tool_count=50) is False


def _make_rest_api_tool_with_const_param(name: str = "test_tool") -> RestApiTool:
    return RestApiTool(
        rest_api_method_info=RestApiEndpointMethodInfo(
            method_url="https://example.com", method_type=ToolEndpointInfoMethodType.get
        ),
        open_ai_tool=OpenAiToolConfig(
            function=OpenAiToolFunction(
                name=name,
                description="A test tool",
                parameters=OpenAiToolFunctionParameters(
                    type="object",
                    properties={
                        "query": RestApiEndpointSimpleTypeParam(
                            type="string",
                            description="Query param",
                            parameter_info=RestApiEndpointHeaderParamInfo(
                                type=ToolEndpointParamType.query, key="query"
                            ),
                        ),
                        "api_key": RestApiEndpointConstParam(
                            type=None,
                            const="secret-value",
                            parameter_info=RestApiEndpointHeaderParamInfo(
                                type=ToolEndpointParamType.header, key="X-Api-Key"
                            ),
                        ),
                    },
                ),
            )
        ),
    )


def _make_staged_tool(tool_config, enrich_side_effect=None) -> MagicMock:
    staged_tool = MagicMock()
    staged_tool.tool_config = tool_config
    staged_tool.enrich_openai_tool_schema.side_effect = enrich_side_effect or (lambda t: t)
    return staged_tool


class TestRegisterDeferredTools:
    def test_catalog_contains_name_and_description(self):
        context = DeferredToolsAccumulator()
        tool_config = _make_rest_api_tool_with_const_param()
        context.register_deferred_tools(_make_toolset(), [_make_staged_tool(tool_config)])

        assert context.catalog == [
            {"name": "test_tool", "description": "A test tool", "toolset": "my-toolset"}
        ]

    def test_deferred_names_reflects_registered_tools(self):
        context = DeferredToolsAccumulator()
        context.register_deferred_tools(
            _make_toolset(), [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_a"))]
        )

        assert context.deferred_names == frozenset({"tool_a"})

    def test_definition_strips_const_params_same_as_eager_path(self):
        """Regression: a discovered tool's schema must match the eager path — const params
        (fixed values hidden from the LLM) must not leak into the schema surfaced via tool_search.
        """
        context = DeferredToolsAccumulator()
        tool_config = _make_rest_api_tool_with_const_param()
        context.register_deferred_tools(_make_toolset(), [_make_staged_tool(tool_config)])

        definition = context.get_definition("test_tool")

        assert definition is not None
        properties = definition["function"]["parameters"]["properties"]
        assert "query" in properties
        assert "api_key" not in properties

    def test_definition_hides_quickapps_param_settings(self):
        """QuickApps-only parameter settings (here the REST `parameter_info`) are not JSON
        Schema, so strict model endpoints reject them; the definition must not carry them.
        """
        context = DeferredToolsAccumulator()
        tool_config = _make_rest_api_tool_with_const_param()
        context.register_deferred_tools(_make_toolset(), [_make_staged_tool(tool_config)])

        definition = context.get_definition("test_tool")

        assert definition is not None
        query = definition["function"]["parameters"]["properties"]["query"]
        assert query == {"type": "string", "description": "Query param"}

    def test_definition_applies_enrich_openai_tool_schema(self):
        """The per-tool enrich_openai_tool_schema hook runs for deferred tools too."""

        def enrich(open_ai_tool: OpenAiToolConfig) -> OpenAiToolConfig:
            enriched = open_ai_tool.model_copy(deep=True)
            enriched.function.description = "enriched"
            return enriched

        context = DeferredToolsAccumulator()
        tool_config = _make_rest_api_tool_with_const_param()
        context.register_deferred_tools(
            _make_toolset(), [_make_staged_tool(tool_config, enrich_side_effect=enrich)]
        )

        definition = context.get_definition("test_tool")
        assert definition is not None
        assert definition["function"]["description"] == "enriched"

    def test_deployment_tool_definition_gets_the_default_params_like_the_eager_path(self):
        context = DeferredToolsAccumulator()
        tool_config = DialDeploymentTool(
            deployment=DialDeploymentToolConfig(deployment_id="my-app"),
            open_ai_tool=OpenAiToolConfig(
                function=OpenAiToolFunction(
                    name="my_app",
                    description="A deployment tool",
                    parameters=OpenAiToolFunctionParameters(
                        type=JsonTypeEnum.object, properties={}
                    ),
                )
            ),
        )
        context.register_deferred_tools(_make_toolset(), [_make_staged_tool(tool_config)])

        definition = context.get_definition("my_app")

        assert definition is not None
        properties = definition["function"]["parameters"]["properties"]
        assert set(properties) == {"query", "attachment_urls"}
        assert all("display" not in param for param in properties.values())

    def test_non_deployment_tool_definition_gets_no_default_params(self):
        context = DeferredToolsAccumulator()
        context.register_deferred_tools(
            _make_toolset(), [_make_staged_tool(_make_rest_api_tool_with_const_param())]
        )

        definition = context.get_definition("test_tool")

        assert definition is not None
        assert "attachment_urls" not in definition["function"]["parameters"]["properties"]

    def test_get_definition_returns_none_for_unknown_name(self):
        context = DeferredToolsAccumulator()
        assert context.get_definition("does_not_exist") is None

    def test_ignores_tools_without_openai_tool_config(self):
        context = DeferredToolsAccumulator()
        non_openai_staged_tool = MagicMock()
        non_openai_staged_tool.tool_config = MagicMock()  # not a BaseOpenAITool instance

        context.register_deferred_tools(_make_toolset(), [non_openai_staged_tool])

        assert context.catalog == []
        assert context.deferred_names == frozenset()


class TestToolsetSummaries:
    def test_summary_includes_name_description_and_tool_count(self):
        context = DeferredToolsAccumulator()
        toolset = RestApiToolSet(
            name="salesforce", description="Query Salesforce records", tools=[]
        )
        context.register_deferred_tools(
            toolset, [_make_staged_tool(_make_rest_api_tool_with_const_param())]
        )

        assert context.toolset_summaries == [
            {"name": "salesforce", "description": "Query Salesforce records", "tool_count": 1}
        ]

    def test_summary_is_name_only_when_description_is_none(self):
        context = DeferredToolsAccumulator()
        toolset = RestApiToolSet(name="salesforce", description=None, tools=[])
        context.register_deferred_tools(
            toolset, [_make_staged_tool(_make_rest_api_tool_with_const_param())]
        )

        assert context.toolset_summaries == [
            {"name": "salesforce", "description": None, "tool_count": 1}
        ]

    def test_tool_count_reflects_number_of_registered_tools(self):
        context = DeferredToolsAccumulator()
        toolset = RestApiToolSet(
            name="salesforce", description="Query Salesforce records", tools=[]
        )
        context.register_deferred_tools(
            toolset,
            [
                _make_staged_tool(_make_rest_api_tool_with_const_param("tool_a")),
                _make_staged_tool(_make_rest_api_tool_with_const_param("tool_b")),
                _make_staged_tool(_make_rest_api_tool_with_const_param("tool_c")),
            ],
        )

        assert context.toolset_summaries[0]["tool_count"] == 3

    def test_summaries_accumulate_across_multiple_toolsets(self):
        context = DeferredToolsAccumulator()
        context.register_deferred_tools(
            RestApiToolSet(name="toolset_a", description="Does A", tools=[]),
            [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_a"))],
        )
        context.register_deferred_tools(
            RestApiToolSet(name="toolset_b", description=None, tools=[]),
            [
                _make_staged_tool(_make_rest_api_tool_with_const_param("tool_b1")),
                _make_staged_tool(_make_rest_api_tool_with_const_param("tool_b2")),
            ],
        )

        assert context.toolset_summaries == [
            {"name": "toolset_a", "description": "Does A", "tool_count": 1},
            {"name": "toolset_b", "description": None, "tool_count": 2},
        ]

    def test_catalog_and_summaries_do_not_follow_registration_order(self):
        """Toolsets may register in parallel, in completion order."""
        context = DeferredToolsAccumulator()
        context.register_deferred_tools(
            RestApiToolSet(name="toolset_b", tools=[]),
            [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_b"))],
        )
        context.register_deferred_tools(
            RestApiToolSet(name="toolset_a", tools=[]),
            [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_a"))],
        )

        assert [e["name"] for e in context.catalog] == ["tool_a", "tool_b"]
        assert [s["name"] for s in context.toolset_summaries] == ["toolset_a", "toolset_b"]


class TestRegistrationIdempotency:
    """Unscoped providers re-register the same toolset several times per request."""

    def test_registering_same_toolset_twice_does_not_duplicate_entries(self):
        context = DeferredToolsAccumulator()
        toolset = RestApiToolSet(name="location", description="Locations", tools=[])
        tools = [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_a"))]

        context.register_deferred_tools(toolset, tools)
        catalog = context.catalog
        summaries = context.toolset_summaries
        names = context.deferred_names

        context.register_deferred_tools(toolset, tools)

        assert context.catalog == catalog
        assert context.toolset_summaries == summaries
        assert context.deferred_names == names

    def test_interleaved_re_registration_keeps_order_and_no_duplicates(self):
        context = DeferredToolsAccumulator()
        toolset_a = RestApiToolSet(name="toolset_a", tools=[])
        toolset_b = RestApiToolSet(name="toolset_b", tools=[])
        tools_a = [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_a"))]
        tools_b = [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_b"))]

        for _ in range(3):
            context.register_deferred_tools(toolset_a, tools_a)
            context.register_deferred_tools(toolset_b, tools_b)

        assert [e["name"] for e in context.catalog] == ["tool_a", "tool_b"]
        assert [s["name"] for s in context.toolset_summaries] == ["toolset_a", "toolset_b"]

    def test_same_name_toolsets_with_different_tools_are_both_registered(self):
        context = DeferredToolsAccumulator()
        first = RestApiToolSet(name="shared", description="First", tools=[])
        second = RestApiToolSet(name="shared", description="Second", tools=[])

        context.register_deferred_tools(
            first, [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_a"))]
        )
        context.register_deferred_tools(
            second, [_make_staged_tool(_make_rest_api_tool_with_const_param("tool_b"))]
        )

        assert [e["name"] for e in context.catalog] == ["tool_a", "tool_b"]
        assert [s["description"] for s in context.toolset_summaries] == ["First", "Second"]
