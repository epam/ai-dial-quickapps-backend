import re

import pytest

from quickapp.common.utils import prefixed_toolname, sanitize_toolname

_TOOL_NAME_PATTERN = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$")


class TestPrefixedToolname:

    @pytest.mark.parametrize(
        ("prefix", "tool"),
        [
            ("my toolset", "get.orders"),
            ("1st-server", "list"),
            ("a" * 31, "b" * 31),  # 63
            ("a" * 31, "b" * 32),  # 64
        ],
    )
    def test_name_that_fits_equals_sanitized_name(self, prefix: str, tool: str):
        assert prefixed_toolname(prefix, tool) == sanitize_toolname(f"{prefix}_{tool}")

    def test_65_chars_is_hashed(self):
        name = prefixed_toolname("a" * 31, "b" * 33)

        assert re.fullmatch(r"a{25}_[0-9a-f]{4}_b{33}", name)

    def test_long_prefix_is_cut_and_tool_kept_whole(self):
        name = prefixed_toolname("a" * 64, "get_orders")

        assert re.fullmatch(r"a{48}_[0-9a-f]{4}_get_orders", name)

    def test_long_prefix_and_tool_cut_prefix_to_8(self):
        name = prefixed_toolname("a" * 64, "b" * 64)

        assert re.fullmatch(r"a{8}_[0-9a-f]{4}_b{50}", name)

    def test_issue_817_long_toolset_keeps_tools_distinct(self):
        assert prefixed_toolname("a" * 64, "get_orders") != prefixed_toolname(
            "a" * 64, "get_customers"
        )

    def test_tools_differing_past_the_cut_get_distinct_hashes(self):
        first = prefixed_toolname("toolset", "b" * 60 + "_one")
        second = prefixed_toolname("toolset", "b" * 60 + "_two")

        assert first != second
        assert first[:8] == second[:8] and first[13:] == second[13:]

    def test_is_deterministic(self):
        assert prefixed_toolname("a" * 64, "tool") == prefixed_toolname("a" * 64, "tool")

    @pytest.mark.parametrize(
        ("prefix", "tool"),
        [
            ("1" * 70, "tool"),
            ("ящик " * 20, "инструмент"),
            ("", "t" * 70),
            ("a" * 64, "b" * 64),
        ],
    )
    def test_result_is_a_valid_tool_name(self, prefix: str, tool: str):
        assert _TOOL_NAME_PATTERN.fullmatch(prefixed_toolname(prefix, tool))
