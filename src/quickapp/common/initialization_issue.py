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


class IssueCategory(str, Enum):
    """Where an issue comes from; the renderer owns titles and order."""

    SYSTEM_PROMPT = "system_prompt"
    TOOLS = "tools"
    HOOKS = "hooks"
    SKILLS = "skills"
    OFFLOAD = "offload"
    PROJECT = "project"


class SkillIssueKind(str, Enum):
    CATASTROPHIC = "catastrophic"


class InitializationIssue(BaseModel):
    """A recorded, non-raising initialization problem shown in the Initialization issues stage.

    ``level`` only drives display (threshold filter, stage status). ``subject`` must stay
    log-safe (tool name, template name, sanitized URL); ``message`` and ``details`` are
    plain stage text and never logged.
    """

    model_config = ConfigDict(frozen=True)

    category: IssueCategory
    level: InitializationIssueLevel
    message: str
    subject: str | None = None
    details: str | None = None
    kind: SkillIssueKind | None = None

    def is_at_least(self, level: InitializationIssueLevel) -> bool:
        return _LEVEL_ORDER[self.level] >= _LEVEL_ORDER[level]

    @classmethod
    def tool(
        cls,
        message: str,
        tool_name: str = "",
        toolset_name: str = "",
        details: str = "",
        category: IssueCategory = IssueCategory.TOOLS,
        level: InitializationIssueLevel = InitializationIssueLevel.CRITICAL,
    ) -> "InitializationIssue":
        return cls(
            category=category,
            level=level,
            subject=f"{tool_name}{toolset_name}" or None,
            message=f"Initialization Error: {message}"
            + (f" for Tool: {tool_name}" if tool_name else ""),
            details=details or None,
        )

    @classmethod
    def hook_tool_missing(cls, tool_name: str) -> "InitializationIssue":
        return cls.tool(
            f"tool '{tool_name}' not found in initialized tools",
            tool_name=tool_name,
            category=IssueCategory.HOOKS,
            level=InitializationIssueLevel.ERROR,
        )

    @classmethod
    def offload_tools_missing(cls, missing_tools: list[str]) -> "InitializationIssue":
        return cls(
            category=IssueCategory.OFFLOAD,
            level=InitializationIssueLevel.ERROR,
            message="Large tool-response offload is enabled but the DIAL files read-back tools "
            f"({'/'.join(missing_tools)}) are not exposed; offload has been disabled to "
            "avoid producing responses the LLM cannot read back.",
        )

    @classmethod
    def project_instructions_unavailable(cls, reason: str) -> "InitializationIssue":
        return cls(
            category=IssueCategory.PROJECT,
            level=InitializationIssueLevel.ERROR,
            message=f"PROJECT.md could not be loaded ({reason}); this answer doesn't follow "
            "the project instructions.",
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
            category=IssueCategory.SKILLS,
            level=level,
            subject=None if url is None else sanitize_url(url),
            message=reason,
        )

    @classmethod
    def skill_catastrophic(cls, reason: str) -> "InitializationIssue":
        """Whole-subsystem skill-loading failure (e.g. a resolver raised before any URL ran)."""
        return cls(
            category=IssueCategory.SKILLS,
            level=InitializationIssueLevel.CRITICAL,
            message=reason,
            kind=SkillIssueKind.CATASTROPHIC,
        )


class InitializationReport(BaseModel):
    """Issues collected by one ``invoke_initializers`` run; ``aborted`` means the request stops."""

    model_config = ConfigDict(frozen=True)

    issues: list[InitializationIssue] = []
    aborted: bool = False

    def at_least(self, level: InitializationIssueLevel) -> "InitializationReport":
        return self.model_copy(update={"issues": [i for i in self.issues if i.is_at_least(level)]})

    def select(
        self, category: IssueCategory, *, kind: SkillIssueKind | None = None
    ) -> list[InitializationIssue]:
        return [i for i in self.issues if i.category == category and i.kind == kind]
