from enum import Enum

from pydantic import BaseModel, ConfigDict

from quickapp.common.url_sanitization import sanitize_url


class InitializationIssueLevel(str, Enum):
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


_LEVEL_ORDER = {
    InitializationIssueLevel.WARNING: 0,
    InitializationIssueLevel.ERROR: 1,
    InitializationIssueLevel.CRITICAL: 2,
}


class InitializationIssue(BaseModel):
    """A recorded, non-raising initialization problem shown in the Initialization issues stage.

    ``level`` only drives display (threshold filter, stage status). ``subject`` must stay
    log-safe (tool name, template name, sanitized URL); ``message`` and ``details`` are
    plain stage text and never logged.
    """

    model_config = ConfigDict(frozen=True)

    level: InitializationIssueLevel
    message: str
    subject: str | None = None
    details: str | None = None

    def is_at_least(self, level: InitializationIssueLevel) -> bool:
        return _LEVEL_ORDER[self.level] >= _LEVEL_ORDER[level]

    @classmethod
    def tool(
        cls,
        message: str,
        tool_name: str = "",
        toolset_name: str = "",
        details: str = "",
    ) -> "InitializationIssue":
        return cls(
            level=InitializationIssueLevel.CRITICAL,
            subject=f"{tool_name}{toolset_name}" or None,
            message=f"Initialization Error: {message}"
            + (f" for Tool: {tool_name}" if tool_name else ""),
            details=details or None,
        )

    @classmethod
    def skill(
        cls,
        reason: str,
        url: str | None = None,
        level: InitializationIssueLevel = InitializationIssueLevel.ERROR,
    ) -> "InitializationIssue":
        """Per-URL skill-loading issue; the request proceeds with the skills that resolved."""
        return cls(
            level=level,
            subject=None if url is None else sanitize_url(url),
            message=reason,
        )

    @classmethod
    def skill_catastrophic(cls, reason: str) -> "InitializationIssue":
        """Whole-subsystem skill-loading failure (e.g. a resolver raised before any URL ran)."""
        return cls(
            level=InitializationIssueLevel.CRITICAL,
            message=reason,
        )
