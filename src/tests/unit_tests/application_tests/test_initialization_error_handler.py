from types import SimpleNamespace
from unittest.mock import MagicMock

from aidial_sdk.chat_completion import Stage, Status

from quickapp.common.exceptions import ConfigResolutionException, OrchestratorSystemPromptException
from quickapp.common.initialization_issue import InitializationIssue, InitializationIssueLevel
from quickapp.core.application import _InitializationErrorHandler


def _unresolved_level() -> InitializationIssueLevel:
    raise RuntimeError("Application config is not set")


def _handle(
    stage: MagicMock,
    issues: list[InitializationIssue],
    level: InitializationIssueLevel | None = InitializationIssueLevel.WARNING,
) -> None:
    """``level=None``: the level can't be resolved, as when setup fails before the app config is set."""
    _InitializationErrorHandler(
        stage_provider=SimpleNamespace(get=lambda: stage),
        level_provider=SimpleNamespace(get=_unresolved_level if level is None else lambda: level),
    ).handle(issues)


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
        _handle(stage, [exc.to_issue()], level=None)

        stage.open.assert_called_once()
        stage.append_name.assert_called_once_with("Initialization issues")
        rendered = _stage_content(stage)
        assert rendered.startswith("- **template 'dial_rag'**: ")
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
        _handle(stage, [exc.to_issue()])

        rendered = _stage_content(stage)
        assert f"````\n{details}\n````" in rendered

    def test_no_exceptions_does_not_render_stage(self):
        stage = MagicMock(spec=Stage)
        _handle(stage, [], level=None)

        stage.open.assert_not_called()
        stage.append_name.assert_not_called()


class TestSkillInitializationWarningRendering:
    def test_warning_keeps_completed(self):
        stage = MagicMock(spec=Stage)
        warning = InitializationIssue.skill(
            reason="Could not list bundled files",
            url="skills/bucket/no-listing",
            level=InitializationIssueLevel.WARNING,
        )
        _handle(stage, [warning])

        rendered = _stage_content(stage)
        assert rendered == ("- **skills/bucket/no-listing**: Could not list bundled files")
        stage.close.assert_called_once_with(Status.COMPLETED)

    def test_a_url_less_warning_is_rendered_rather_than_leaving_an_empty_stage(self):
        stage = MagicMock(spec=Stage)
        warning = InitializationIssue.skill(
            reason="At most 5 skills can be invoked per message; these were ignored: b, c",
            level=InitializationIssueLevel.WARNING,
        )
        _handle(stage, [warning])

        rendered = _stage_content(stage)
        assert rendered.startswith("- At most 5 skills can be invoked per message")
        stage.close.assert_called_once_with(Status.COMPLETED)

    def test_issues_render_as_one_list_in_input_order(self):
        stage = MagicMock(spec=Stage)
        error = InitializationIssue.skill(reason="boom", url="prompts/bucket/broken")
        warning = InitializationIssue.skill(
            reason="bad format", url="prompts/bucket/iffy", level=InitializationIssueLevel.WARNING
        )
        _handle(stage, [error, warning])

        rendered = _stage_content(stage)
        assert rendered == (
            "- **prompts/bucket/broken**: boom\n" "- **prompts/bucket/iffy**: bad format"
        )
        # Neither entry is critical — status stays COMPLETED.
        stage.close.assert_called_once_with(Status.COMPLETED)


class TestOrchestratorSystemPromptRendering:
    def test_renders_as_a_failure(self):
        stage = MagicMock(spec=Stage)
        exc = OrchestratorSystemPromptException(
            message="DIAL prompt has no content", path="prompts/b/p"
        )
        _handle(stage, [exc.to_issue()])

        rendered = _stage_content(stage)
        assert rendered == (
            "- System prompt 'prompts/b/p' could not be loaded: DIAL prompt has no content"
        )
        stage.close.assert_called_once_with(Status.FAILED)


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

        _handle(stage, _mixed_issues())

        rendered = _stage_content(stage)
        assert "a warning" in rendered
        assert "an error" in rendered
        assert "connection refused" in rendered

    def test_error_level_hides_warnings(self):
        stage = MagicMock(spec=Stage)

        _handle(stage, _mixed_issues(), InitializationIssueLevel.ERROR)

        rendered = _stage_content(stage)
        assert "a warning" not in rendered
        assert "an error" in rendered
        assert "connection refused" in rendered

    def test_critical_level_shows_only_hard_issues(self):
        stage = MagicMock(spec=Stage)

        _handle(stage, _mixed_issues(), InitializationIssueLevel.CRITICAL)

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

        _handle(stage, [warning], InitializationIssueLevel.ERROR)

        stage.open.assert_not_called()

    def test_hidden_issues_are_logged(self, caplog):
        stage = MagicMock(spec=Stage)

        with caplog.at_level("INFO"):
            _handle(stage, _mixed_issues(), InitializationIssueLevel.CRITICAL)

        assert "warning prompts/b/w" in caplog.text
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
            _handle(stage, [warning, error], InitializationIssueLevel.ERROR)

        rendered = _stage_content(stage)
        assert "https://host/prompts/b/s" in caplog.text
        assert "https://host/prompts/b/s" in rendered
        assert "secret" not in caplog.text
        assert "secret" not in rendered
