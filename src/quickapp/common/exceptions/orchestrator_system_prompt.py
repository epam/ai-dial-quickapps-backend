from quickapp.common.exceptions.blocking_initialization import BlockingInitializationError
from quickapp.common.initialization_issue import (
    InitializationIssue,
    InitializationIssueLevel,
    IssueCategory,
)


class OrchestratorSystemPromptException(BlockingInitializationError):
    """The orchestrator's `dial` system prompt could not be loaded.
    The request fails rather than run with an empty prompt.
    """

    def __init__(self, message: str, path: str):
        super().__init__(f"System prompt '{path}' could not be loaded: {message}")

    def to_issue(self) -> InitializationIssue:
        return InitializationIssue(
            category=IssueCategory.SYSTEM_PROMPT,
            level=InitializationIssueLevel.CRITICAL,
            message=str(self),
        )
