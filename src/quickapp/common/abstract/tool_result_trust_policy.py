from abc import ABC, abstractmethod


class ToolResultTrustPolicy(ABC):
    """Declares which tools return content the model is meant to follow.

    Results of such tools are not wrapped in the untrusted-content envelope. Each feature module
    owns the policy for its own tools. A tool that no policy trusts is wrapped, so a new tool
    type is protected by default.
    """

    @abstractmethod
    def is_trusted(self, tool_name: str) -> bool:
        """Whether results of the tool with this OpenAI function name are trusted instructions."""
        ...


class TrustedToolNames(ToolResultTrustPolicy):
    """Trusts a fixed set of tool names."""

    def __init__(self, names: frozenset[str]) -> None:
        self.__names = names

    def is_trusted(self, tool_name: str) -> bool:
        return tool_name in self.__names
