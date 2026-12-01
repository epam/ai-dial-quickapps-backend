from typing import Any

import pytest
from injector import Injector, Module, multiprovider

from quickapp.common.base_initializer import (
    BaseInitializer,
    CompletionInitializer,
    InitializationCrashed,
    InitializerType,
    invoke_initializers,
)
from quickapp.common.exceptions import OrchestratorSystemPromptException
from quickapp.common.initialization_issue import (
    InitializationIssue,
    InitializationReport,
    IssueCategory,
)


class _Step(BaseInitializer):
    def __init__(self, order: int, result: list[InitializationIssue] | Exception, log: list):
        self.order = order  # type: ignore[misc]
        self._result = result
        self._log = log

    async def initialize(self) -> list[InitializationIssue]:
        self._log.append(self.order)
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


def _issue(message: str) -> InitializationIssue:
    return InitializationIssue.tool(message, tool_name="t")


def _injector(*steps: _Step) -> Injector:
    class _Module(Module):
        @multiprovider
        def provide(self) -> list[CompletionInitializer]:
            return list(steps)

    return Injector([_Module()])


@pytest.mark.asyncio
async def test_aggregates_issues_in_order():
    log: list[Any] = []
    report = await invoke_initializers(
        _injector(_Step(10, [_issue("b")], log), _Step(-10, [_issue("a")], log)),
        InitializerType.completion,
    )

    assert log == [-10, 10]
    assert report == InitializationReport(issues=[_issue("a"), _issue("b")], aborted=False)


@pytest.mark.asyncio
async def test_blocking_error_aborts_with_issues_collected_so_far():
    log: list[Any] = []
    blocking = OrchestratorSystemPromptException(message="gone", path="prompts/p")
    report = await invoke_initializers(
        _injector(
            _Step(0, [_issue("a")], log), _Step(1, blocking, log), _Step(2, [_issue("c")], log)
        ),
        InitializerType.completion,
    )

    assert log == [0, 1]
    assert report.aborted
    assert [i.category for i in report.issues] == [IssueCategory.TOOLS, IssueCategory.SYSTEM_PROMPT]


@pytest.mark.asyncio
async def test_unexpected_error_carries_partial_issues_and_cause():
    log: list[Any] = []
    boom = RuntimeError("boom")

    with pytest.raises(InitializationCrashed) as excinfo:
        await invoke_initializers(
            _injector(_Step(0, [_issue("a")], log), _Step(1, boom, log)),
            InitializerType.completion,
        )

    assert excinfo.value.issues == [_issue("a")]
    assert excinfo.value.__cause__ is boom


@pytest.mark.asyncio
async def test_no_initializers_bound_returns_empty_report():
    report = await invoke_initializers(Injector(), InitializerType.startup)

    assert report == InitializationReport()
