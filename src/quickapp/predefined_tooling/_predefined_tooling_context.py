import threading

from quickapp.common.base_initializer import CompletionInitializer
from quickapp.common.exceptions import ConfigResolutionException
from quickapp.common.initialization_issue import InitializationIssue, IssueCategory


class _PredefinedToolingContext(CompletionInitializer):
    """Request-scoped collector for skipped predefined toolsets/tools, populated by
    ``PredefinedConfigResolver`` during ``setup_context`` and reported as an initializer.

    A failed predefined system prompt is raised instead, before any initializer runs.
    """

    order = -300

    def __init__(self) -> None:
        self._issues: list[InitializationIssue] = []
        self._lock = threading.Lock()

    @property
    def issues(self) -> list[InitializationIssue]:
        return list(self._issues)

    async def initialize(self) -> list[InitializationIssue]:
        return self.issues

    def append_exception(self, exception: ConfigResolutionException) -> None:
        with self._lock:
            self._issues.append(exception.to_issue(IssueCategory.TOOLS))
