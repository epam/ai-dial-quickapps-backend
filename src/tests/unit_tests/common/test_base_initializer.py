from typing import Any

import pytest
from injector import Injector, Module, multiprovider

from quickapp.common.base_initializer import (
    BaseInitializer,
    CompletionInitializer,
    InitializerType,
    invoke_initializers,
)
from quickapp.common.exceptions import OrchestratorSystemPromptException
from quickapp.common.initialization_issue import InitializationIssue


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
async def test_appends_issues_in_order():
    log: list[Any] = []
    issues: list[InitializationIssue] = []

    await invoke_initializers(
        _injector(_Step(10, [_issue("b")], log), _Step(-10, [_issue("a")], log)),
        InitializerType.completion,
        issues,
    )

    assert log == [-10, 10]
    assert issues == [_issue("a"), _issue("b")]


@pytest.mark.asyncio
async def test_error_propagates_and_keeps_issues_collected_so_far():
    log: list[Any] = []
    issues: list[InitializationIssue] = []
    blocking = OrchestratorSystemPromptException(message="gone", path="prompts/p")

    with pytest.raises(OrchestratorSystemPromptException):
        await invoke_initializers(
            _injector(
                _Step(0, [_issue("a")], log), _Step(1, blocking, log), _Step(2, [_issue("c")], log)
            ),
            InitializerType.completion,
            issues,
        )

    assert log == [0, 1]
    assert issues == [_issue("a")]
