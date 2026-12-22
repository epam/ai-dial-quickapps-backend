from unittest.mock import MagicMock

from quickapp.common import ToolCallResult
from quickapp.tool_discovery._tool_search_stage_wrapper import _ToolSearchStageWrapper


def _wrapper() -> _ToolSearchStageWrapper:
    return _ToolSearchStageWrapper(stage=MagicMock())


def _result(content: str) -> ToolCallResult:
    return ToolCallResult(content=content, content_type="application/json")


def test_shows_the_result_content_by_default():
    shown = _wrapper()._build_debug_info_from_result(_result('["tool_a"]'))

    assert shown == '> ##### Discovered tools:\n["tool_a"]\n'


def test_shows_only_the_discovered_names_when_the_result_carries_schemas():
    wrapper = _wrapper()
    wrapper.set_discovered(["tool_a", "tool_b"])

    shown = wrapper._build_debug_info_from_result(_result('[{"name": "tool_a", "parameters": {}}]'))

    assert shown == '> ##### Discovered tools:\n["tool_a", "tool_b"]\n'


def test_falls_back_to_the_content_when_nothing_was_discovered():
    wrapper = _wrapper()
    wrapper.set_discovered([])

    shown = wrapper._build_debug_info_from_result(
        ToolCallResult(content="No matching tools found.", content_type="text/plain")
    )

    assert shown == "> ##### Discovered tools:\nNo matching tools found.\n"
