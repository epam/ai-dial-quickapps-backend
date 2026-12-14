from unittest.mock import MagicMock

import pytest

from quickapp.config.tool_discovery import ToolDiscoveryConfig, proxy_execution_enabled
from quickapp.tool_discovery._execute_deferred_tool import _ExecuteDeferredTool
from quickapp.tool_discovery._tool_configs import EXECUTE_DEFERRED_TOOL_CONFIG


def _tool() -> _ExecuteDeferredTool:
    return _ExecuteDeferredTool(
        stage_wrapper_builder=MagicMock(),
        tool_config=EXECUTE_DEFERRED_TOOL_CONFIG,
        perf_timer=MagicMock(),
    )


def test_proxy_tool_gets_no_streaming_stage_so_the_wrapped_tool_opens_its_own():
    assert _tool().should_suppress_info_stage() is True


@pytest.mark.asyncio
async def test_proxy_tool_never_runs_itself():
    with pytest.raises(RuntimeError, match="resolved by ToolExecutor"):
        await _tool()._run_in_stage_async(None, "call-1")


class TestProxyExecutionEnabled:
    @staticmethod
    def _config(*, enabled: bool, proxy_execution: bool) -> ToolDiscoveryConfig:
        return ToolDiscoveryConfig(
            enabled=enabled, service_model="m", proxy_execution=proxy_execution
        )

    def test_on_only_when_discovery_and_proxy_execution_are_both_on(self):
        assert proxy_execution_enabled(self._config(enabled=True, proxy_execution=True)) is True
        assert proxy_execution_enabled(self._config(enabled=True, proxy_execution=False)) is False
        assert proxy_execution_enabled(self._config(enabled=False, proxy_execution=True)) is False

    def test_off_when_tool_discovery_is_not_configured(self):
        assert proxy_execution_enabled(None) is False
