from typing import Any

from injector import AssistedBuilder, inject

from quickapp.common import StagedBaseTool, ToolCallResult
from quickapp.common.abstract.base_tool_argument_transformer import ToolArgumentTransformer
from quickapp.common.base_stage_wrapper import BaseStageWrapper
from quickapp.common.perf_timer.perf_timer import PerformanceTimer
from quickapp.config.application import StageDisplayLevel
from quickapp.config.tools.internal import InternalTool
from quickapp.tool_discovery._tool_search_stage_wrapper import _ToolSearchStageWrapper


@inject
class _ExecuteDeferredTool(StagedBaseTool):
    """Declares `internal_execute_deferred_tool` to the model.

    The tool never runs: `ToolExecutor` replaces a call to it with the deferred tool call it
    wraps, so the real tool gets its own stage, processors and history. This class only supplies
    the schema the model sees, which keeps the tools list identical on every request.
    """

    def __init__(
        self,
        stage_wrapper_builder: AssistedBuilder[_ToolSearchStageWrapper],
        tool_config: InternalTool,
        perf_timer: PerformanceTimer,
        stage_display_level: StageDisplayLevel = StageDisplayLevel.INFO,
        argument_transformers: list[ToolArgumentTransformer] | None = None,
        **kwargs: Any,
    ):
        super().__init__(
            stage_wrapper_builder=stage_wrapper_builder,  # type: ignore[arg-type]
            tool_config=tool_config,
            perf_timer=perf_timer,
            stage_display_level=stage_display_level,
            argument_transformers=argument_transformers,
            **kwargs,
        )

    def should_suppress_info_stage(self) -> bool:
        # The streaming sink would open a stage named after this tool and the wrapped tool would
        # adopt it under that name. The wrapped tool opens its own stage when it runs instead.
        return True

    async def _run_in_stage_async(
        self,
        stage_wrapper: BaseStageWrapper | None = None,
        tool_call_id: str | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> ToolCallResult:
        raise RuntimeError(
            "internal_execute_deferred_tool is resolved by ToolExecutor and must not run itself"
        )
