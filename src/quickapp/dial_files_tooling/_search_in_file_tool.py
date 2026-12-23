import asyncio
from typing import Any

from quickapp.common.base_stage_wrapper import BaseStageWrapper
from quickapp.common.exceptions import InvalidToolCallParameterException
from quickapp.common.tool_call_result import ToolCallResult
from quickapp.common.utils import fenced_code_block
from quickapp.dial_core_services.storage.file_storage import FolderEntry
from quickapp.dial_files_tooling._base_file_tool import _MAX_DEPTH, _DialFileTool
from quickapp.dial_files_tooling._glob import _glob_to_regex
from quickapp.dial_files_tooling._utils import (
    MAX_OUTPUT_CHARS,
    cap_output,
    is_root_reference,
    relative_to,
    truncate_line,
)

_OUTPUT_MODES = ("content", "files_with_matches")
_SEARCH_DOWNLOAD_CONCURRENCY = 8
_OUTPUT_TRUNCATED_NOTICE = (
    f"-- output truncated at {MAX_OUTPUT_CHARS} characters; "
    "narrow the pattern, reduce context_lines, or use name_filter --"
)


class _SearchInFileTool(_DialFileTool):

    async def _run_in_stage_async(
        self,
        stage_wrapper: BaseStageWrapper | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> ToolCallResult:
        path: str = kwargs["path"]
        pattern: str = kwargs["pattern"]
        context_lines: int = int(kwargs.get("context_lines") or 0)
        case_insensitive: bool = bool(kwargs.get("case_insensitive", False))

        if self._is_folder_reference(path):
            content = await self._search_folder(
                path=path,
                pattern=pattern,
                context_lines=context_lines,
                case_insensitive=case_insensitive,
                output_mode=self._validate_output_mode(kwargs.get("output_mode")),
                name_filter=kwargs.get("name_filter"),
                max_depth=self._resolve_max_depth(kwargs.get("max_depth"), default=_MAX_DEPTH),
            )
        else:
            content = await self._search_file(
                path=path,
                pattern=pattern,
                context_lines=context_lines,
                case_insensitive=case_insensitive,
            )

        result = ToolCallResult(content=content, content_type="text/plain")
        if stage_wrapper:
            stage_wrapper.add_result(result)
        return result

    @staticmethod
    def _is_folder_reference(path: str) -> bool:
        return is_root_reference(path) or path.endswith("/")

    @staticmethod
    def _validate_output_mode(value: Any) -> str:
        output_mode = value or "content"
        if output_mode not in _OUTPUT_MODES:
            raise InvalidToolCallParameterException(
                "output_mode", f"must be one of {', '.join(_OUTPUT_MODES)}"
            )
        return output_mode

    async def _search_file(
        self,
        path: str,
        pattern: str,
        context_lines: int,
        case_insensitive: bool,
    ) -> str:
        url = await self._home_resolver.resolve_appdata_url(path)
        text, _ = await self._download_text(url, display_path=path)
        lines = text.splitlines()
        indices = self._matching_line_indices(lines, pattern, case_insensitive)
        if not indices:
            return "No matches found."
        return self._fence_bounded(
            self._format_matches(lines, indices, context_lines, max_chars=MAX_OUTPUT_CHARS)
        )

    @staticmethod
    def _fence_bounded(text: str) -> str:
        """Fence ``text`` after capping its size (read-back results are never offloaded)."""
        capped, truncated = cap_output(text)
        block = fenced_code_block(capped)
        return f"{block}\n{_OUTPUT_TRUNCATED_NOTICE}" if truncated else block

    async def _search_folder(
        self,
        path: str,
        pattern: str,
        context_lines: int,
        case_insensitive: bool,
        output_mode: str,
        name_filter: str | None,
        max_depth: int,
    ) -> str:
        folder_url, entries = await self._list_folder_entries(path, max_depth)

        name_regex = _glob_to_regex(name_filter) if name_filter else None
        candidates = [entry for entry in entries if not entry.is_folder]
        if name_regex is not None:
            candidates = [
                entry
                for entry in candidates
                if name_regex.fullmatch(relative_to(entry.url, folder_url))
            ]

        cap = self._dial_files_config.max_files_scanned
        truncated = len(candidates) > cap
        selected = candidates[:cap]
        ordered_blocks = await self._scan_selected(
            selected, pattern, context_lines, case_insensitive, output_mode
        )

        body = (
            self._fence_bounded(
                ("\n" if output_mode == "files_with_matches" else "\n\n").join(ordered_blocks)
            )
            if ordered_blocks
            else "No matches found."
        )
        if truncated:
            body = f"{body}\n{self._truncation_notice(cap)}"
        return body

    async def _scan_selected(
        self,
        selected: list[FolderEntry],
        pattern: str,
        context_lines: int,
        case_insensitive: bool,
        output_mode: str,
    ) -> list[str]:
        if not selected:
            return []

        semaphore = asyncio.Semaphore(_SEARCH_DOWNLOAD_CONCURRENCY)
        separator_len = 1 if output_mode == "files_with_matches" else 2

        async def _scan_one(idx: int, entry: FolderEntry) -> tuple[int, str | None]:
            async with semaphore:
                text = await self._read_text_for_scan(entry.url)
                if text is None:
                    return idx, None
                if output_mode == "files_with_matches":
                    matched = self._has_matching_line(text, pattern, case_insensitive)
                    del text
                    if not matched:
                        return idx, None
                    return idx, await self._home_resolver.to_display_path(entry.url)
                lines = text.splitlines()
                del text
                indices = self._matching_line_indices(lines, pattern, case_insensitive)
                if not indices:
                    return idx, None
                snippet = self._format_matches(
                    lines, indices, context_lines, max_chars=MAX_OUTPUT_CHARS
                )
                del lines, indices
                display = await self._home_resolver.to_display_path(entry.url)
                return idx, f"{display}\n{snippet}"

        tasks = [asyncio.create_task(_scan_one(i, entry)) for i, entry in enumerate(selected)]
        completed: dict[int, str | None] = {}
        ordered_blocks: list[str] = []
        next_idx = 0
        budget_used = 0
        try:
            for future in asyncio.as_completed(tasks):
                idx, block = await future
                completed[idx] = block
                while next_idx in completed:
                    item = completed.pop(next_idx)
                    next_idx += 1
                    if item is None:
                        continue
                    budget_used += len(item) + (separator_len if ordered_blocks else 0)
                    ordered_blocks.append(item)
                    if budget_used > MAX_OUTPUT_CHARS:
                        return ordered_blocks
        finally:
            pending = [t for t in tasks if not t.done()]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        return ordered_blocks

    @staticmethod
    def _truncation_notice(cap: int) -> str:
        return (
            f"-- search truncated after {cap} files scanned; "
            "narrow with name_filter, a subfolder, or a smaller max_depth --"
        )

    @staticmethod
    def _has_matching_line(text: str, pattern: str, case_insensitive: bool) -> bool:
        needle = pattern.lower() if case_insensitive else pattern
        for line in text.splitlines():
            haystack = line.lower() if case_insensitive else line
            if needle in haystack:
                return True
        return False

    @staticmethod
    def _matching_line_indices(lines: list[str], pattern: str, case_insensitive: bool) -> list[int]:
        needle = pattern.lower() if case_insensitive else pattern
        if case_insensitive:
            return [i for i, line in enumerate(lines) if needle in line.lower()]
        return [i for i, line in enumerate(lines) if needle in line]

    @staticmethod
    def _format_matches(
        lines: list[str],
        indices: list[int],
        context_lines: int,
        *,
        max_chars: int | None = None,
    ) -> str:
        merged: list[tuple[int, int]] = []
        for i in indices:
            start = max(0, i - context_lines)
            end = min(len(lines), i + context_lines + 1)
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        parts: list[str] = []
        total_len = 0
        for start, end in merged:
            window_lines: list[str] = []
            for n, line in enumerate(lines[start:end], start=start + 1):
                formatted_line = f"{n}:{truncate_line(line)}"
                total_len += len(formatted_line) + (1 if window_lines else (4 if parts else 0))
                window_lines.append(formatted_line)
                if max_chars is not None and total_len > max_chars:
                    break
            parts.append("\n".join(window_lines))
            if max_chars is not None and total_len > max_chars:
                break
        return "\n--\n".join(parts)
