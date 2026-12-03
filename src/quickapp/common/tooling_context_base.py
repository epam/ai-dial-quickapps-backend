import threading

from aidial_sdk.chat_completion.request import StaticTool

from quickapp.common import StagedBaseTool

from .exceptions import ToolInitializationException
from .initialization_issue import InitializationIssue
from .model_hidden_tool import ModelHiddenTool


class ToolingContextBase:
    """Base class for tooling context."""

    def __init__(self):
        self._tools: list[StagedBaseTool] = []
        self._model_hidden_tools: list[ModelHiddenTool] = []
        self._static_tools: list[StaticTool] = []
        self._issues: list[InitializationIssue] = []
        self._lock = threading.Lock()

    def append_tool(self, tool: StagedBaseTool) -> None:
        with self._lock:
            self._tools.append(tool)

    def extend_tools(self, tools: list[StagedBaseTool]) -> None:
        with self._lock:
            self._tools.extend(tools)

    def extend_model_hidden_tools(self, tools: list[ModelHiddenTool]) -> None:
        with self._lock:
            self._model_hidden_tools.extend(tools)

    def extend_static_tools(self, tools: list[StaticTool]) -> None:
        with self._lock:
            self._static_tools.extend(tools)

    @property
    def tools(self) -> list[StagedBaseTool]:
        return self._tools

    @property
    def model_hidden_tools(self) -> list[ModelHiddenTool]:
        return self._model_hidden_tools

    @property
    def static_tools(self) -> list[StaticTool]:
        return self._static_tools

    @property
    def issues(self) -> list[InitializationIssue]:
        return list(self._issues)

    def append_exception(self, exception: ToolInitializationException) -> None:
        with self._lock:
            self._issues.append(exception.to_issue())
