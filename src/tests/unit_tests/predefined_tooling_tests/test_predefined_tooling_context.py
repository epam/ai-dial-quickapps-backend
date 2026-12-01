import pytest

from quickapp.common.exceptions import ConfigResolutionException
from quickapp.common.initialization_issue import IssueCategory
from quickapp.predefined_tooling._predefined_tooling_context import _PredefinedToolingContext


class TestPredefinedToolingContext:
    def test_issues_start_empty(self):
        assert _PredefinedToolingContext().issues == []

    def test_append_exception_records_a_tool_issue(self):
        ctx = _PredefinedToolingContext()
        ctx.append_exception(ConfigResolutionException(message="boom", template_name="dial_rag"))

        [issue] = ctx.issues
        assert issue.category == IssueCategory.TOOLS
        assert issue.subject == "template 'dial_rag'"
        assert "boom" in issue.message

    def test_append_multiple_preserves_order(self):
        ctx = _PredefinedToolingContext()
        ctx.append_exception(ConfigResolutionException(message="a", template_name="x"))
        ctx.append_exception(ConfigResolutionException(message="b", template_name="y"))
        assert [i.subject for i in ctx.issues] == ["template 'x'", "template 'y'"]

    @pytest.mark.asyncio
    async def test_initialize_returns_recorded_issues(self):
        ctx = _PredefinedToolingContext()
        ctx.append_exception(ConfigResolutionException(message="a", template_name="x"))
        assert await ctx.initialize() == ctx.issues
