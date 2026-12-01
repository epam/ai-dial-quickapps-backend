from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from quickapp.agent_hooks._agent_hooks_validator import _AgentHooksValidator
from quickapp.agent_hooks._hook_tool_registry import HookToolRegistry
from quickapp.common.initialization_issue import IssueCategory
from quickapp.config.hooks import ToolCallHookConfig
from tests.unit_tests.common.common import make_provider


def _tool(function_name: str) -> MagicMock:
    tool = MagicMock()
    tool.tool_config = SimpleNamespace(
        open_ai_tool=SimpleNamespace(function=SimpleNamespace(name=function_name))
    )
    return tool


def _hook(toolset_name: str, tool_name: str) -> ToolCallHookConfig:
    return ToolCallHookConfig(
        event="on_request_start", toolset_name=toolset_name, tool_name=tool_name
    )


def test_registry_returns_visible_then_model_hidden_tools() -> None:
    visible, hidden = _tool("memory_search"), _tool("memory_save")
    registry = HookToolRegistry(make_provider([visible]), make_provider([hidden]))

    assert registry.tools == [visible, hidden]


@pytest.mark.asyncio
async def test_hook_validation_accepts_model_hidden_tool() -> None:
    registry = HookToolRegistry(make_provider([]), make_provider([_tool("memory_save")]))
    config = SimpleNamespace(hooks=[_hook("memory", "save")])

    issues = await _AgentHooksValidator(make_provider(config), registry).initialize()

    assert issues == []


@pytest.mark.asyncio
async def test_hook_validation_still_reports_missing_tool() -> None:
    registry = HookToolRegistry(make_provider([]), make_provider([_tool("memory_save")]))
    config = SimpleNamespace(hooks=[_hook("memory", "typo")])

    issues = await _AgentHooksValidator(make_provider(config), registry).initialize()

    assert len(issues) == 1
    assert issues[0].category == IssueCategory.HOOKS
    assert "memory_typo" in issues[0].message
