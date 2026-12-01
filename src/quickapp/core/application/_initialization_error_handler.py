import logging

from aidial_sdk.chat_completion import Stage, Status
from injector import ProviderOf, inject

from quickapp.common.initialization_issue import (
    InitializationIssue,
    InitializationIssueLevel,
    InitializationReport,
    IssueCategory,
    SkillIssueKind,
)
from quickapp.common.utils import fenced_code_block

logger = logging.getLogger(__name__)

_STAGE_NAME = "Initialization issues"
_SYSTEM_PROMPT_SECTION = "#### System prompt"
_TOOL_SECTION = "#### Tool initialization"
_HOOK_SECTION = "#### Hook initialization"
_SKILL_SECTION = "#### Skill loading"
_OFFLOAD_SECTION = "#### Large tool-response offload"
_PROJECT_SECTION = "#### Project instructions"
_CATASTROPHIC_HEADER = (
    "> DIAL prompts as a whole could not be loaded — falling back to predefined skills only."
)
_PER_URL_ERRORS_HEADER = "> Errors:"
_PER_URL_WARNINGS_HEADER = "> Warnings:"


class _MarkdownSections:
    """Collects stage sections; empty groups are skipped."""

    def __init__(self) -> None:
        self.__sections: list[list[str]] = []

    def add(self, header: str, *groups: tuple[str | None, list[InitializationIssue]]) -> None:
        lines: list[str] = []
        for sub_header, issues in groups:
            if issues:
                lines += ([sub_header] if sub_header else []) + [_line(i) for i in issues]
        if lines:
            self.__sections.append([header, *lines])

    def build(self) -> str:
        return "\n\n".join("\n".join(section) for section in self.__sections)


def _line(issue: InitializationIssue) -> str:
    line = f"- **{issue.subject}**: {issue.message}" if issue.subject else f"- {issue.message}"
    return f"{line}\n{fenced_code_block(issue.details)}" if issue.details else line


@inject
class _InitializationErrorHandler:
    def __init__(
        self,
        stage_provider: ProviderOf[Stage],
        level_provider: ProviderOf[InitializationIssueLevel],
    ):
        self.__stage_provider = stage_provider
        self.__level_provider = level_provider

    def handle(self, report: InitializationReport) -> None:
        if not report.issues:
            return
        visible = self.__visible(report)
        if not visible.issues:
            return

        skills = visible.select(IssueCategory.SKILLS)
        sections = _MarkdownSections()
        sections.add(_SYSTEM_PROMPT_SECTION, (None, visible.select(IssueCategory.SYSTEM_PROMPT)))
        sections.add(_TOOL_SECTION, (None, visible.select(IssueCategory.TOOLS)))
        sections.add(_HOOK_SECTION, (None, visible.select(IssueCategory.HOOKS)))
        sections.add(
            _SKILL_SECTION,
            (
                _CATASTROPHIC_HEADER,
                visible.select(IssueCategory.SKILLS, kind=SkillIssueKind.CATASTROPHIC),
            ),
            (
                _PER_URL_ERRORS_HEADER,
                [i for i in skills if i.level != InitializationIssueLevel.WARNING],
            ),
            (
                _PER_URL_WARNINGS_HEADER,
                [i for i in skills if i.level == InitializationIssueLevel.WARNING],
            ),
        )
        sections.add(_OFFLOAD_SECTION, (None, visible.select(IssueCategory.OFFLOAD)))
        sections.add(_PROJECT_SECTION, (None, visible.select(IssueCategory.PROJECT)))

        status = (
            Status.FAILED
            if any(i.level == InitializationIssueLevel.CRITICAL for i in visible.issues)
            else Status.COMPLETED
        )
        stage = self.__stage_provider.get()
        stage.open()
        try:
            stage.append_name(_STAGE_NAME)
            stage.append_content(sections.build())
        finally:
            stage.close(status)

    def __visible(self, report: InitializationReport) -> InitializationReport:
        level = self.__level_provider.get()
        for issue in report.issues:
            if not issue.is_at_least(level):
                logger.info(
                    "Initialization issue hidden below level '%s': %s (%s) %s",
                    level.value,
                    issue.category.value,
                    issue.level.value,
                    issue.subject or "",
                )
        return report.at_least(level)
