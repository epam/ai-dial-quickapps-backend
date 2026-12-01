from quickapp.common.initialization_issue import InitializationIssue


class ToolInitializationException(Exception):
    """Raised when a tool or toolset fails to initialize properly; callers record it via
    ``to_issue()``."""

    def __init__(
        self, message: str, tool_name: str = "", toolset_name: str = "", details: str = ""
    ):
        super().__init__(
            f"Initialization Error: {message}" + (f" for Tool: {tool_name}" if tool_name else "")
        )
        self.message = message
        self.tool_name = tool_name
        self.toolset_name = toolset_name
        self.details = details

    def to_issue(self) -> InitializationIssue:
        return InitializationIssue.tool(
            self.message, self.tool_name, self.toolset_name, self.details
        )
