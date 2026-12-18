import re

import pytest

from quickapp.common.utils import prefixed_toolname

_TOOL_NAME_PATTERN = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$")


class TestPrefixedToolname:

    @pytest.mark.parametrize(
        ("prefix", "tool", "expected"),
        [
            ("my toolset", "get.orders", "my_toolset_get_orders"),
            ("my//server", "list", "my_server_list"),
            ("applications/public/my-app", "tool", "applications_public_my-app_tool"),
            ("App with fetch", "v1.0", "App_with_fetch_v1_0"),
            ("27.03 notion", "list", "_27_03_notion_list"),
            ("-notion", "list", "_-notion_list"),
            ("_abc", "list", "_abc_list"),
            ("", "list", "_list"),
            ("a" * 31, "b" * 32, "a" * 31 + "_" + "b" * 32),  # 64
        ],
    )
    def test_cleans_up_names_that_fit(self, prefix: str, tool: str, expected: str):
        assert prefixed_toolname(prefix, tool) == expected

    def test_cleanup_is_counted_before_the_cut(self):
        # cleaned up to 57 chars, so it fits
        assert prefixed_toolname("Мой сервер", "t" * 55) == "__" + "t" * 55

    def test_leading_underscore_is_counted_in_the_budget(self):
        first = prefixed_toolname("1st", "x" * 59 + "a")
        second = prefixed_toolname("1st", "x" * 59 + "b")

        assert first != second
        assert len(first) <= 64 and len(second) <= 64

    def test_long_prefix_is_shared_by_all_tools_of_a_toolset(self):
        prefix = "customer_relationship_management_production_eu_west"
        names = [
            prefixed_toolname(prefix, tool)
            for tool in [
                "get_orders",
                "list_customers_by_region",
                "get_customer_order_history_by_region_and_date",
            ]
        ]

        assert re.fullmatch(r"customer_relationship_manag_[0-9a-f]{4}_get_orders", names[0])
        assert len({name[:33] for name in names}) == 1

    def test_prefix_of_32_chars_is_kept(self):
        assert prefixed_toolname("a" * 32, "tool") == "a" * 32 + "_tool"

    def test_long_tool_is_cut_and_hashed(self):
        name = prefixed_toolname("toolset", "b" * 70)

        assert re.fullmatch(r"toolset_b{51}_[0-9a-f]{4}", name)

    def test_tools_differing_past_the_cut_get_distinct_names(self):
        assert prefixed_toolname("toolset", "b" * 60 + "_one") != prefixed_toolname(
            "toolset", "b" * 60 + "_two"
        )

    def test_issue_817_long_toolset_keeps_tools_distinct(self):
        assert prefixed_toolname("a" * 64, "get_orders") != prefixed_toolname(
            "a" * 64, "get_customers"
        )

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
