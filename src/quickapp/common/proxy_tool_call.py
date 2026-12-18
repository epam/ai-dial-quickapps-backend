import json

from quickapp.common.tool_names import INTERNAL_EXECUTE_DEFERRED_TOOL_NAME


def parse_proxy_arguments(raw: str | None) -> tuple[str, dict[str, object]] | None:
    """`(name, arguments)` of an `internal_execute_deferred_tool` call, None when malformed.

    The arguments may arrive as an object or, as some models send nested objects, as a string
    holding a JSON object.
    """
    try:
        payload = json.loads(raw or "")
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    name = payload.get("name")
    arguments = payload.get("arguments", {})
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    if not isinstance(name, str) or not name or not isinstance(arguments, dict):
        return None
    return name, arguments


def effective_tool_call(name: str, raw_arguments: str) -> tuple[str, str]:
    """The `(name, raw arguments)` of the tool a call really runs.

    The history keeps the call the model made, so a deferred tool appears there as
    `internal_execute_deferred_tool` with the real call nested in its arguments. Code that looks
    earlier calls up by tool name reads them through this. Any other call, and a malformed proxy
    call, is returned unchanged.
    """
    if name != INTERNAL_EXECUTE_DEFERRED_TOOL_NAME:
        return name, raw_arguments
    unwrapped = parse_proxy_arguments(raw_arguments)
    if unwrapped is None:
        return name, raw_arguments
    inner_name, inner_arguments = unwrapped
    return inner_name, json.dumps(inner_arguments)


def tool_call_log_label(name: str, raw_arguments: str) -> str:
    """The tool name for logs: a proxied call reads `internal_execute_deferred_tool:<real name>`.

    Both the proxy and the real tool stay visible, so a proxied call is not mistaken for a direct
    one. Only names are returned, never arguments.
    """
    effective_name, _ = effective_tool_call(name, raw_arguments)
    if effective_name == name:
        return name
    return f"{name}:{effective_name}"
