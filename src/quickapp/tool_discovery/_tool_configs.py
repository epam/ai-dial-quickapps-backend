from quickapp.common.tool_names import (
    INTERNAL_EXECUTE_DEFERRED_TOOL_NAME,
    INTERNAL_TOOL_SEARCH_TOOL_NAME,
)
from quickapp.config.tools.base import (
    ConfigurableSchemaObject,
    ConfigurableSchemaSimpleType,
    JsonTypeEnum,
    OpenAiToolConfig,
    OpenAiToolFunction,
    OpenAiToolFunctionParameters,
)
from quickapp.config.tools.display.tool import ToolDisplayConfig, ToolStageConfig
from quickapp.config.tools.internal import InternalTool

# Tells the model how to call a discovered tool when `tool_discovery.proxy_execution` is on.
PROXY_CALL_RULE = (
    "Discovered tools are not added to your tool list. Call them only through "
    f"`{INTERNAL_EXECUTE_DEFERRED_TOOL_NAME}`, passing the tool's name and its arguments as the "
    "returned schema defines them."
)

TOOL_SEARCH_TOOL_CONFIG = InternalTool(
    open_ai_tool=OpenAiToolConfig(
        function=OpenAiToolFunction(
            name=INTERNAL_TOOL_SEARCH_TOOL_NAME,
            description=("""
Purpose: Discover additional tools and capabilities.

You MUST call this tool before stating any limitation or saying you cannot fulfill a user request.

In addition, you MUST call this tool whenever:
- The user’s request is open-ended or underspecified.
- The request might involve capabilities beyond your currently listed tools.
- The request could plausibly be served by a specialized tool or by returning a resource, even if you believe you can respond text-only.

If a user request might involve capabilities beyond your current listed tools, you are REQUIRED to:
1) Call internal_tool_search with a brief description of the needed capability.
2) Inspect any returned tools.

You may NOT:
- Assume that the initially listed tools are exhaustive.
- Say "I can't", "I don't have access", or express similar limitations until you have called internal_tool_search in this conversation turn.

Only if internal_tool_search returns no suitable tools, or all relevant tools fail, may you tell the user you cannot do it.

This tool dynamically discovers additional toolsets (including hidden or MCP tools) that may provide additional capabilities:
"""),
            parameters=OpenAiToolFunctionParameters(
                type=JsonTypeEnum.object,
                properties={
                    "query": ConfigurableSchemaSimpleType(
                        type=JsonTypeEnum.string,
                        description="A natural-language description of the capability you need.",
                    )
                },
                required=["query"],
            ),
        )
    ),
    display=ToolDisplayConfig(stage=ToolStageConfig(name="Searching tools")),
)

EXECUTE_DEFERRED_TOOL_CONFIG = InternalTool(
    open_ai_tool=OpenAiToolConfig(
        function=OpenAiToolFunction(
            name=INTERNAL_EXECUTE_DEFERRED_TOOL_NAME,
            description=(
                f"Call a tool found by {INTERNAL_TOOL_SEARCH_TOOL_NAME}. Only tools returned by "
                f"{INTERNAL_TOOL_SEARCH_TOOL_NAME} can be called, and only through this tool: "
                "pass the tool's name and its arguments exactly as its returned schema defines "
                "them. The result is the tool's own result."
            ),
            parameters=OpenAiToolFunctionParameters(
                type=JsonTypeEnum.object,
                properties={
                    "name": ConfigurableSchemaSimpleType(
                        type=JsonTypeEnum.string,
                        description=f"Name of a tool returned by {INTERNAL_TOOL_SEARCH_TOOL_NAME}.",
                    ),
                    "arguments": ConfigurableSchemaObject(
                        type=JsonTypeEnum.object,
                        properties={},
                        description=(
                            "Arguments of the tool as a JSON object that matches the parameters "
                            "schema returned for it."
                        ),
                    ),
                },
                required=["name", "arguments"],
            ),
        )
    ),
    display=ToolDisplayConfig(stage=ToolStageConfig(name="Executing deferred tool")),
)
