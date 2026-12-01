from quickapp.common.exceptions.blocking_initialization import BlockingInitializationError
from quickapp.common.initialization_issue import (
    InitializationIssue,
    InitializationIssueLevel,
    IssueCategory,
)


class ConfigResolutionException(BlockingInitializationError):
    """Raised when a predefined template's override patch fails to merge or validate."""

    def __init__(
        self,
        message: str,
        template_name: str,
        json_path: str = "",
        details: str = "",
    ):
        formatted = f"Config Resolution Error: {message} for template '{template_name}'"
        if json_path:
            formatted += f" at '{json_path}'"
        super().__init__(formatted)
        self.message = message
        self.template_name = template_name
        self.json_path = json_path
        self.details = details

    def to_issue(
        self, category: IssueCategory = IssueCategory.SYSTEM_PROMPT
    ) -> InitializationIssue:
        # Raised only for the system prompt; recorded toolset failures pass TOOLS.
        return InitializationIssue(
            category=category,
            level=InitializationIssueLevel.CRITICAL,
            subject=f"template '{self.template_name}'",
            message=str(self),
            details=self.details or None,
        )
