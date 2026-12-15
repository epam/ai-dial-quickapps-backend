import logging

from aidial_sdk.chat_completion import Stage, Status
from injector import ProviderOf, inject

from quickapp.common.initialization_issue import InitializationIssue, InitializationIssueLevel
from quickapp.common.utils import fenced_code_block

logger = logging.getLogger(__name__)

_STAGE_NAME = "Initialization issues"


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

    def handle(self, issues: list[InitializationIssue]) -> None:
        visible = self.__visible(issues)
        if not visible:
            return

        status = (
            Status.FAILED
            if any(i.level == InitializationIssueLevel.CRITICAL for i in visible)
            else Status.COMPLETED
        )
        stage = self.__stage_provider.get()
        stage.open()
        try:
            stage.append_name(_STAGE_NAME)
            stage.append_content("\n".join(_line(i) for i in visible))
        finally:
            stage.close(status)

    def __visible(self, issues: list[InitializationIssue]) -> list[InitializationIssue]:
        # Critical issues show at every level; skip the lookup, the app config may not be set yet.
        if all(i.level == InitializationIssueLevel.CRITICAL for i in issues):
            return issues
        level = self.__level_provider.get()
        visible = []
        for issue in issues:
            if issue.is_at_least(level):
                visible.append(issue)
            else:
                logger.info(
                    "Initialization issue hidden below level '%s': %s %s",
                    level.value,
                    issue.level.value,
                    issue.subject or "",
                )
        return visible
