from types import SimpleNamespace
from unittest.mock import MagicMock

from aidial_sdk.chat_completion import Stage, Status

from quickapp.common.exceptions import ConfigResolutionException, OrchestratorSystemPromptException
from quickapp.common.initialization_issue import (
    InitializationIssue,
    InitializationIssueLevel,
    InitializationReport,
    IssueCategory,
)
from quickapp.core.application import _InitializationErrorHandler


class _Handler:
    def __init__(self, handler: _InitializationErrorHandler, issues: list[InitializationIssue]):
        self._handler = handler
        self._issues = issues

    def handle(self) -> None:
        self._handler.handle(InitializationReport(issues=self._issues))


def _make_handler(
    stage: MagicMock,
    issues: list[InitializationIssue],
    level: InitializationIssueLevel = InitializationIssueLevel.WARNING,
) -> _Handler:
    handler = _InitializationErrorHandler(
        stage_provider=SimpleNamespace(get=lambda: stage),
        level_provider=SimpleNamespace(get=lambda: level),
    )
    return _Handler(handler, issues)


def _stage_content(stage: MagicMock) -> str:
    return "\n\n".join(call.args[0] for call in stage.append_content.call_args_list)


class TestConfigResolutionExceptionRendering:
    def test_renders_initialization_issues_stage_with_template_and_details(self):
        stage = MagicMock(spec=Stage)
        exc = ConfigResolutionException(
            message="value is not a string",
            template_name="dial_rag",
            json_path="/deployment/name",
            details="/deployment/name: must be string",
        )
        handler = _make_handler(stage, [exc.to_issue()])

        handler.handle()

        stage.open.assert_called_once()
        stage.append_name.assert_called_once_with("Initialization issues")
        rendered = _stage_content(stage)
        assert rendered.startswith("#### System prompt\n")
        assert "template 'dial_rag'" in rendered
        assert "value is not a string" in rendered
        assert "/deployment/name: must be string" in rendered
        stage.close.assert_called_once_with(Status.FAILED)

    def test_details_with_embedded_fence_uses_longer_wrapping_fence(self):
        stage = MagicMock(spec=Stage)
        details = "trace:\n```\nboom\n```"
        exc = ConfigResolutionException(
            message="value is not a string",
            template_name="dial_rag",
            json_path="/deployment/name",
            details=details,
        )
        handler = _make_handler(stage, [exc.to_issue(IssueCategory.TOOLS)])

        handler.handle()

        rendered = _stage_content(stage)
        assert f"````\n{details}\n````" in rendered

    def test_no_exceptions_does_not_render_stage(self):
        stage = MagicMock(spec=Stage)
        handler = _make_handler(stage, [])

        handler.handle()

        stage.open.assert_not_called()
        stage.append_name.assert_not_called()


class TestHookIssueRendering:
    def test_hook_error_renders_under_hook_section(self):
        stage = MagicMock(spec=Stage)
        handler = _make_handler(stage, [InitializationIssue.hook_tool_missing("my_tool")])

        handler.handle()

        stage.open.assert_called_once()
        stage.append_name.assert_called_once_with("Initialization issues")
        rendered = _stage_content(stage)
        assert "Hook initialization" in rendered
        assert "- **my_tool**: Initialization Error: tool 'my_tool' not found" in rendered
        assert "Tool initialization" not in rendered
        stage.close.assert_called_once_with(Status.COMPLETED)


class TestSkillInitializationWarningRendering:
    def test_warning_renders_under_warnings_subheader_and_keeps_completed(self):
        stage = MagicMock(spec=Stage)
        warning = InitializationIssue.skill(
            reason="Could not list bundled files",
            url="skills/bucket/no-listing",
            level=InitializationIssueLevel.WARNING,
        )
        handler = _make_handler(stage, [warning])

        handler.handle()

        rendered = _stage_content(stage)
        assert "Warnings:" in rendered
        assert "skills/bucket/no-listing" in rendered
        assert "Could not list bundled files" in rendered
        assert "Errors:" not in rendered
        stage.close.assert_called_once_with(Status.COMPLETED)

    def test_a_url_less_warning_is_rendered_rather_than_leaving_an_empty_stage(self):
        """A skill issue that belongs to the message, not to one URL — e.g. more skills
        invoked than a message may carry — used to fall through to the unhandled branch,
        opening the stage with no content in it."""
        stage = MagicMock(spec=Stage)
        warning = InitializationIssue.skill(
            reason="At most 5 skills can be invoked per message; these were ignored: b, c",
            level=InitializationIssueLevel.WARNING,
        )
        handler = _make_handler(stage, [warning])

        handler.handle()

        rendered = _stage_content(stage)
        assert "Warnings:" in rendered
        assert "At most 5 skills can be invoked per message" in rendered
        assert rendered.strip()
        stage.close.assert_called_once_with(Status.COMPLETED)

    def test_a_url_less_error_is_rendered_under_errors(self):
        stage = MagicMock(spec=Stage)
        handler = _make_handler(stage, [InitializationIssue.skill(reason="boom")])

        handler.handle()

        rendered = _stage_content(stage)
        assert "Errors:" in rendered
        assert "boom" in rendered

    def test_error_and_warning_render_in_separate_subheaders(self):
        stage = MagicMock(spec=Stage)
        error = InitializationIssue.skill(reason="boom", url="prompts/bucket/broken")
        warning = InitializationIssue.skill(
            reason="bad format", url="prompts/bucket/iffy", level=InitializationIssueLevel.WARNING
        )
        handler = _make_handler(stage, [error, warning])

        handler.handle()

        rendered = _stage_content(stage)
        assert "Errors:" in rendered
        assert "Warnings:" in rendered
        assert rendered.index("Errors:") < rendered.index("Warnings:")
        assert "prompts/bucket/broken" in rendered
        assert "prompts/bucket/iffy" in rendered
        # Neither entry is critical — status stays COMPLETED.
        stage.close.assert_called_once_with(Status.COMPLETED)


class TestOffloadConfigurationRendering:
    def test_renders_offload_section_as_completed_warning(self):
        stage = MagicMock(spec=Stage)
        handler = _make_handler(
            stage, [InitializationIssue.offload_tools_missing(["read_lines", "search"])]
        )

        handler.handle()

        rendered = _stage_content(stage)
        assert "Large tool-response offload" in rendered
        assert "read_lines/search" in rendered
        # Not critical — a lone offload issue keeps the stage COMPLETED.
        stage.close.assert_called_once_with(Status.COMPLETED)


class TestOrchestratorSystemPromptRendering:
    def test_renders_under_system_prompt_section_as_a_failure(self):
        stage = MagicMock(spec=Stage)
        exc = OrchestratorSystemPromptException(
            message="DIAL prompt has no content", path="prompts/b/p"
        )
        handler = _make_handler(stage, [exc.to_issue()])

        handler.handle()

        rendered = _stage_content(stage)
        assert rendered == (
            "#### System prompt\n"
            "- System prompt 'prompts/b/p' could not be loaded: DIAL prompt has no content"
        )
        stage.close.assert_called_once_with(Status.FAILED)


class TestProjectInstructionsRendering:
    def test_renders_under_project_instructions_as_a_warning(self):
        stage = MagicMock(spec=Stage)
        handler = _make_handler(
            stage, [InitializationIssue.project_instructions_unavailable("DIAL Core returned 500")]
        )

        handler.handle()

        rendered = _stage_content(stage)
        assert "#### Project instructions" in rendered
        assert "PROJECT.md could not be loaded (DIAL Core returned 500)" in rendered
        stage.close.assert_called_once_with(Status.COMPLETED)


def _mixed_issues() -> list[InitializationIssue]:
    return [
        InitializationIssue.skill(
            url="prompts/b/w", reason="a warning", level=InitializationIssueLevel.WARNING
        ),
        InitializationIssue.skill(url="prompts/b/e", reason="an error"),
        InitializationIssue.tool("connection refused", tool_name="mcp"),
    ]


class TestLevelThreshold:
    def test_default_warning_level_shows_everything(self):
        stage = MagicMock(spec=Stage)

        _make_handler(stage, _mixed_issues()).handle()

        rendered = _stage_content(stage)
        assert "a warning" in rendered
        assert "an error" in rendered
        assert "connection refused" in rendered

    def test_error_level_hides_warnings(self):
        stage = MagicMock(spec=Stage)

        _make_handler(stage, _mixed_issues(), InitializationIssueLevel.ERROR).handle()

        rendered = _stage_content(stage)
        assert "a warning" not in rendered
        assert "an error" in rendered
        assert "connection refused" in rendered

    def test_critical_level_shows_only_hard_issues(self):
        stage = MagicMock(spec=Stage)

        _make_handler(stage, _mixed_issues(), InitializationIssueLevel.CRITICAL).handle()

        rendered = _stage_content(stage)
        assert "a warning" not in rendered
        assert "an error" not in rendered
        assert "connection refused" in rendered
        stage.close.assert_called_once_with(Status.FAILED)

    def test_stage_not_rendered_when_every_issue_is_hidden(self):
        stage = MagicMock(spec=Stage)
        warning = InitializationIssue.skill(
            url="prompts/b/w", reason="w", level=InitializationIssueLevel.WARNING
        )

        _make_handler(stage, [warning], InitializationIssueLevel.ERROR).handle()

        stage.open.assert_not_called()

    def test_hidden_issues_are_logged(self, caplog):
        stage = MagicMock(spec=Stage)

        with caplog.at_level("INFO"):
            _make_handler(stage, _mixed_issues(), InitializationIssueLevel.CRITICAL).handle()

        assert "skills (warning)" in caplog.text
        assert "prompts/b/w" in caplog.text
        assert "prompts/b/e" in caplog.text
        # Reasons are free text and stay out of the logs.
        assert "a warning" not in caplog.text
        assert "an error" not in caplog.text

    def test_url_query_is_sanitized_in_log_and_stage(self, caplog):
        url = "https://host/prompts/b/s?sig=secret"
        warning = InitializationIssue.skill(
            url=url, reason="w", level=InitializationIssueLevel.WARNING
        )
        error = InitializationIssue.skill(url=url, reason="e")
        stage = MagicMock(spec=Stage)

        with caplog.at_level("INFO"):
            _make_handler(stage, [warning, error], InitializationIssueLevel.ERROR).handle()

        rendered = _stage_content(stage)
        assert "https://host/prompts/b/s" in caplog.text
        assert "https://host/prompts/b/s" in rendered
        assert "secret" not in caplog.text
        assert "secret" not in rendered
