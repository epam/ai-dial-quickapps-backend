from unittest.mock import MagicMock

import pytest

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
