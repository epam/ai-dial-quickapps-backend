"""Unit tests of isolating the app under test from a local .env."""

import os

import pytest

from tests.component_tests.harness.local_env import case_env, isolate_from_local_env


def test_removes_app_settings_and_keeps_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHOW_USAGE_STATISTICS", "true")
    monkeypatch.setenv("TOOL_CALL_RESULT_LIMIT__MAX_CHARS", "10")
    monkeypatch.setenv("DIAL_URL", "https://dev-core.example")
    monkeypatch.setenv("NOT_AN_APP_SETTING", "kept")

    isolate_from_local_env(monkeypatch, keep=["DIAL_URL"])

    assert "SHOW_USAGE_STATISTICS" not in os.environ
    assert "TOOL_CALL_RESULT_LIMIT__MAX_CHARS" not in os.environ
    assert os.environ["DIAL_URL"] == "https://dev-core.example"
    assert os.environ["NOT_AN_APP_SETTING"] == "kept"


class _Node:
    """Just enough of a pytest item: markers closest first, as ``iter_markers`` yields them."""

    def __init__(self, *marks: pytest.MarkDecorator):
        self._marks = [mark.mark for mark in marks]

    def iter_markers(self, name: str) -> list:
        return [mark for mark in self._marks if mark.name == name]


def test_case_env_merges_markers_and_the_closest_wins() -> None:
    node = _Node(
        pytest.mark.app_env(SHOW_USAGE_STATISTICS="true"),  # on the test
        pytest.mark.app_env(SHOW_USAGE_STATISTICS="false", ENABLE_PREVIEW_FEATURES="false"),
    )

    assert case_env(node) == {"SHOW_USAGE_STATISTICS": "true", "ENABLE_PREVIEW_FEATURES": "false"}


def test_case_env_rejects_unknown_names() -> None:
    with pytest.raises(AssertionError, match="SHOW_USAGE_STATISTIC"):
        case_env(_Node(pytest.mark.app_env(SHOW_USAGE_STATISTIC="true")))
