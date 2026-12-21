import json
from collections.abc import Sequence
from typing import Any

from injector import inject

from quickapp.common import TimedStageWrapper, ToolCallResult


@inject
class _ToolSearchStageWrapper(TimedStageWrapper):

    __discovered: list[str] | None = None

    def add_warnings(self, warnings: Sequence[str]) -> None:
        for warning in warnings:
            self.append_stage_content(f"> ##### Warning:\n{warning}\n")

    def _get_formatted_parameters(self, parameters: dict[str, Any]) -> str:
        query = parameters.get("query", "")
        return f"> ##### Query:\n{query}\n" if query else ""

    def _build_debug_info_from_exception(self, exception: Exception) -> str:
        return f"> ##### Exception:\n{exception}\n"

    def set_discovered(self, names: list[str]) -> None:
        """Names to show as the result, which may carry full schemas."""
        self.__discovered = names

    def _build_debug_info_from_result(self, result: ToolCallResult) -> str:
        shown = (
            json.dumps(self.__discovered, ensure_ascii=False)
            if self.__discovered
            else result.content
        )
        return f"> ##### Discovered tools:\n{shown}\n"
