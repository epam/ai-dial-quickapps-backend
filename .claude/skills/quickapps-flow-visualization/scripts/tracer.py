"""Record the method-level flow of one scenario as a call tree (JSON), for flow diagrams.

Uses ``sys.monitoring`` (Python 3.12+, stdlib; no dependencies). Tracks code of the INTERNAL
package (drawn in full) and of the EXTERNAL packages (a boundary: only the first call into
them is drawn, as one participant). Every ``httpx`` request is drawn as a call into the
BOUNDARY participant, labelled with the method and the URL path only (never the query string,
headers or body: project rule, see CODESTYLE.md section 9). The caller of a call is the
innermost tracked frame, kept in a ContextVar so that it survives ``asyncio.create_task``.

Calls are recorded as a tree (node id = creation order = chronological); filtering and
collapsing happen at render time, so one trace renders at several levels of detail.

Usage::

    import tracer
    tracer.configure(internal="quickapp", external=("aidial_client",))
    with tracer.Tracer() as t:
        await scenario()
    t.trace.save("docs/temp/flow_viz/my_flow.json")
"""

import contextvars
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import CodeType
from urllib.parse import urlsplit

_TOOL_ID = sys.monitoring.PROFILER_ID
_E = sys.monitoring.events

# Defaults are this repository's; call ``configure`` to change them.
INTERNAL = "quickapp"  # the package whose classes are drawn in full
EXTERNAL: tuple[str, ...] = ("aidial_client",)  # boundary packages: one participant each
SKIP_MODULES: tuple[str, ...] = (  # dotted module prefixes that are noise in a flow
    "quickapp.common.payload_logging",
    "quickapp.common.url_sanitization",
)
BOUNDARY = "DIAL Core"  # participant that every HTTP request is drawn into
CALLER = "Test"  # participant of the root call (the scenario's driver)


def configure(
    internal: str | None = None,
    external: tuple[str, ...] | None = None,
    skip_modules: tuple[str, ...] | None = None,
    boundary: str | None = None,
) -> None:
    """Override the package settings (call before ``Tracer()``)."""
    global INTERNAL, EXTERNAL, SKIP_MODULES, BOUNDARY
    INTERNAL = internal or INTERNAL
    EXTERNAL = external if external is not None else EXTERNAL
    SKIP_MODULES = skip_modules if skip_modules is not None else SKIP_MODULES
    BOUNDARY = boundary or BOUNDARY


@dataclass(frozen=True)
class Frame:
    node_id: int | None  # None: not drawn (inside an external call)
    participant: str
    external: bool


_stack: contextvars.ContextVar[tuple[Frame, ...]] = contextvars.ContextVar(
    "flow_trace_stack", default=()
)


@dataclass
class Node:
    id: int
    parent: int | None
    src: str
    dst: str
    label: str
    raised: str | None = None
    pkg: str = ""  # package of the callee, e.g. "dial_core_services/storage"
    kind: str = "class"  # "class" | "module" | "service"
    file: str = ""
    line: int = 0
    children: list["Node"] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "src": self.src,
            "dst": self.dst,
            "label": self.label,
            "raised": self.raised,
            "pkg": self.pkg,
            "kind": self.kind,
            "file": self.file,
            "line": self.line,
            "children": [c.to_dict() for c in self.children],
        }


@dataclass
class Trace:
    nodes: list[Node] = field(default_factory=list)
    roots: list[Node] = field(default_factory=list)

    def add(self, parent: int | None, src: str, dst: str, label: str, **meta) -> Node:
        node = Node(len(self.nodes), parent, src, dst, label, **meta)
        self.nodes.append(node)
        if parent is None:
            self.roots.append(node)
        else:
            self.nodes[parent].children.append(node)
        return node

    def to_dict(self) -> dict:
        return {"roots": [r.to_dict() for r in self.roots]}

    def save(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict()), encoding="utf-8")


@dataclass(frozen=True)
class Code:
    participant: str
    method: str
    external: bool
    pkg: str = ""
    kind: str = "class"
    file: str = ""
    line: int = 0


def _module_of(code: CodeType) -> str:
    fn = code.co_filename.replace("\\", "/")
    for root in (INTERNAL, *EXTERNAL):
        marker = f"/{root}/"
        if marker in fn:
            return f"{root}." + fn.split(marker, 1)[1][: -len(".py")].replace("/", ".")
    return ""


def _classify(code: CodeType) -> Code | None:
    module = _module_of(code)
    if not module or module.startswith(SKIP_MODULES):
        return None
    qual = code.co_qualname
    if "<" in qual:  # lambdas, comprehensions, <locals>: attributed to the enclosing frame
        return None
    external = module.split(".")[0] in EXTERNAL
    kind = "class"
    if "." in qual:
        cls, _, method = qual.rpartition(".")
        participant = cls.split(".")[-1]
    else:
        participant, method, kind = module.rsplit(".", 1)[-1], qual, "module"
    fn = code.co_filename.replace("\\", "/")
    if external:
        participant = pkg = module.split(".")[0]
    else:
        pkg = "/".join(fn.split(f"/{INTERNAL}/", 1)[1].split("/")[:-1]) or "(root)"
    return Code(participant, method, external, pkg, kind, code.co_filename, code.co_firstlineno)


def _is_http_send(code: CodeType) -> bool:
    fn = code.co_filename.replace("\\", "/")
    return fn.endswith("httpx/_client.py") and code.co_qualname == "AsyncClient.send"


class Tracer:
    def __init__(self) -> None:
        self.trace = Trace()
        self._cache: dict[CodeType, Code | None] = {}

    def _lookup(self, code: CodeType) -> Code | None:
        if code not in self._cache:
            self._cache[code] = _classify(code)
        return self._cache[code]

    def _on_start(self, code: CodeType, offset: int):  # PY_START
        info = self._lookup(code)
        stack = _stack.get()
        if info is None:
            if _is_http_send(code):
                self._record_http(stack)
                return None
            return sys.monitoring.DISABLE
        caller = stack[-1] if stack else None
        node_id: int | None = None
        meta = {"pkg": info.pkg, "kind": info.kind, "file": info.file, "line": info.line}
        if caller is None:
            node_id = self.trace.add(None, CALLER, info.participant, info.method, **meta).id
        elif not caller.external:
            parent = caller.node_id
            node_id = self.trace.add(
                parent, caller.participant, info.participant, info.method, **meta
            ).id
        _stack.set(stack + (Frame(node_id, info.participant, info.external),))
        return None

    def _record_http(self, stack: tuple[Frame, ...]) -> None:
        parent = next((f for f in reversed(stack) if f.node_id is not None), None)
        if parent is None:
            return
        # The monitored frame is the caller of this callback. Method and path only: never the
        # query string, headers or body.
        request = sys._getframe(2).f_locals.get("request")
        label = "HTTP"
        if request is not None:
            label = f"{request.method} {urlsplit(str(request.url)).path}"
        self.trace.add(
            parent.node_id, parent.participant, BOUNDARY, label, pkg=BOUNDARY, kind="service"
        )

    def _on_resume(self, code: CodeType, offset: int):  # PY_RESUME
        info = self._lookup(code)
        if info is None:
            return sys.monitoring.DISABLE
        stack = _stack.get()
        # Keep the node id this coroutine had when it suspended.
        saved = self._suspended.pop(id(_current_coroutine_key(code)), None)
        _stack.set(stack + (saved or Frame(None, info.participant, info.external),))
        return None

    # A suspended coroutine must come back with the same node id. A coroutine frame is the
    # only owner of its node, so remember it per code object + stack depth of its task.
    _suspended: dict[int, Frame] = {}

    def _on_yield(self, code: CodeType, offset: int, retval: object):  # PY_YIELD
        info = self._lookup(code)
        if info is None:
            return sys.monitoring.DISABLE
        stack = _stack.get()
        if stack:
            self._suspended[id(_current_coroutine_key(code))] = stack[-1]
            _stack.set(stack[:-1])
        return None

    def _on_return(self, code: CodeType, offset: int, retval: object):  # PY_RETURN
        info = self._lookup(code)
        if info is None:
            return sys.monitoring.DISABLE
        stack = _stack.get()
        if stack:
            _stack.set(stack[:-1])
        return None

    def _on_unwind(self, code: CodeType, offset: int, exc: BaseException):  # PY_UNWIND
        info = self._lookup(code)
        if info is None:
            return None  # PY_UNWIND cannot be disabled
        stack = _stack.get()
        if stack:
            top = stack[-1]
            if top.node_id is not None:
                self.trace.nodes[top.node_id].raised = type(exc).__name__
            _stack.set(stack[:-1])
        return None

    def __enter__(self) -> "Tracer":
        mon = sys.monitoring
        mon.use_tool_id(_TOOL_ID, "flow_trace")
        for ev, cb in (
            (_E.PY_START, self._on_start),
            (_E.PY_RESUME, self._on_resume),
            (_E.PY_YIELD, self._on_yield),
            (_E.PY_RETURN, self._on_return),
            (_E.PY_UNWIND, self._on_unwind),
        ):
            mon.register_callback(_TOOL_ID, ev, cb)
        mon.set_events(
            _TOOL_ID, _E.PY_START | _E.PY_RESUME | _E.PY_YIELD | _E.PY_RETURN | _E.PY_UNWIND
        )
        return self

    def __exit__(self, *exc: object) -> None:
        mon = sys.monitoring
        mon.set_events(_TOOL_ID, 0)
        for ev in (_E.PY_START, _E.PY_RESUME, _E.PY_YIELD, _E.PY_RETURN, _E.PY_UNWIND):
            mon.register_callback(_TOOL_ID, ev, None)
        mon.free_tool_id(_TOOL_ID)
        mon.restart_events()


def _current_coroutine_key(code: CodeType) -> object:
    """Key identifying one suspended coroutine frame: the caller's frame object, which is
    the coroutine's own frame for the monitored code (the callback is one level above)."""
    return sys._getframe(2)
