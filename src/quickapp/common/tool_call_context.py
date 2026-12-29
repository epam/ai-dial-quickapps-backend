from contextvars import ContextVar

current_tool_call_id: ContextVar[str | None] = ContextVar("current_tool_call_id", default=None)
"""ID of the tool call whose execution is running in the current asyncio task, or ``None``.

Set by ``StagedBaseTool`` around every tool run (model calls through the executor, hooks, synthetic
calls), so parallel calls, each in its own task, do not share it, and inherited by every task the
call spawns (sub-agents, HTTP requests). Read-only for everyone else.

Known gaps, where a Core request carries no ID or another call's ID:

- result processing (e.g. the offload upload) runs after the tool, in the executor's context;
- a lazily started MCP session task keeps the ID of the call that opened the session;
- a deduplicated file promotion keeps the ID of the first call that asked for it.
"""
