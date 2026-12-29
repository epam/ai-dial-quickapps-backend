"""Static call tree from pyright's call hierarchy (LSP over stdio): "who can this method call".

usage: python static_calls.py <file> <line(1-based)> <col(1-based)> [depth]
Expands outgoingCalls recursively inside src/quickapp. When a callee is an abstract method
(it has other implementations), the implementations are added as children, marked [impl].
"""

import ast
import os
import json
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path.cwd()  # run from the repository root
PACKAGE = os.environ.get("FLOWVIZ_PACKAGE", "src/quickapp")  # the code to expand into
SERVER = next(
    (c for c in (ROOT / ".venv" / "Scripts" / "pyright-langserver.exe", ROOT / ".venv" / "bin" / "pyright-langserver") if c.exists()),
    Path("pyright-langserver"),
)


def to_uri(p: Path) -> str:
    return p.resolve().as_uri()


def from_uri(uri: str) -> Path:
    path = urllib.parse.unquote(urllib.parse.urlparse(uri).path)
    if len(path) > 2 and path[0] == "/" and path[2] == ":":
        path = path[1:]  # /c:/Users/... -> c:/Users/...
    return Path(path)


class Lsp:
    def __init__(self) -> None:
        self.p = subprocess.Popen(
            [str(SERVER), "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT
        )
        self.n = 0
        self.opened: set[str] = set()

    def _send(self, msg: dict) -> None:
        body = json.dumps(msg).encode()
        self.p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        self.p.stdin.flush()

    def _read(self) -> dict:
        length = 0
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("server closed")
            if line in (b"\r\n", b"\n"):
                break
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":")[1])
        return json.loads(self.p.stdout.read(length))

    def request(self, method: str, params: dict):
        self.n += 1
        rid = self.n
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        while True:
            msg = self._read()
            if "method" in msg and "id" in msg:  # server -> client request
                result = [None] if method == "workspace/configuration" else None
                if msg["method"] == "workspace/configuration":
                    result = [{} for _ in msg["params"]["items"]]
                self._send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
            elif msg.get("id") == rid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result")

    def notify(self, method: str, params: dict) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def open(self, uri: str) -> None:
        if uri in self.opened:
            return
        self.opened.add(uri)
        text = from_uri(uri).read_text(encoding="utf-8")
        self.notify(
            "textDocument/didOpen",
            {"textDocument": {"uri": uri, "languageId": "python", "version": 1, "text": text}},
        )

    def start(self) -> None:
        self.request(
            "initialize",
            {
                "processId": None,
                "rootUri": to_uri(ROOT),
                "capabilities": {"textDocument": {"callHierarchy": {}}},
                "workspaceFolders": [{"uri": to_uri(ROOT), "name": "root"}],
            },
        )
        self.notify("initialized", {})


def label(item: dict) -> str:
    path = from_uri(item["uri"])
    owner = path.stem
    return f"{owner}.{item['name']}"


def in_scope(uri: str) -> bool:
    marker = f"/{PACKAGE}/"
    return marker in uri.replace("\\", "/") or marker in urllib.parse.unquote(uri)


_CLASSES: dict[str, list[tuple[Path, ast.ClassDef]]] = {}


def _index_classes() -> None:
    for path in (ROOT / PACKAGE).rglob("*.py"):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                _CLASSES.setdefault(node.name, []).append((path, node))


def _base_names(cls: ast.ClassDef) -> set[str]:
    return {b.id if isinstance(b, ast.Name) else getattr(b, "attr", "") for b in cls.bases}


def _subclasses(name: str) -> list[tuple[Path, ast.ClassDef]]:
    found: list[tuple[Path, ast.ClassDef]] = []
    queue = [name]
    while queue:
        current = queue.pop()
        for entries in _CLASSES.values():
            for path, cls in entries:
                if current in _base_names(cls) and (path, cls) not in found:
                    found.append((path, cls))
                    queue.append(cls.name)
    return found


def overrides(item: dict) -> list[tuple[str, dict]]:
    """Methods of subclasses that override the method of `item` (name-based, heuristic)."""
    path = from_uri(item["uri"])
    line = item["selectionRange"]["start"]["line"] + 1
    owner = next(
        (
            cls
            for cls in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(cls, ast.ClassDef)
            and any(
                isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.lineno <= line <= m.end_lineno
                for m in cls.body
            )
        ),
        None,
    )
    if owner is None:
        return []
    result: list[tuple[str, dict]] = []
    for sub_path, sub in _subclasses(owner.name):
        for m in sub.body:
            if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name == item["name"]:
                src_line = sub_path.read_text(encoding="utf-8").splitlines()[m.lineno - 1]
                col = src_line.index(m.name, m.col_offset)
                result.append((to_uri(sub_path), {"line": m.lineno - 1, "character": col}))
    return result


def main() -> None:
    _index_classes()
    file, line, col = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    depth = int(sys.argv[4]) if len(sys.argv) > 4 else 6
    lsp = Lsp()
    lsp.start()
    uri = to_uri(file)
    lsp.open(uri)
    roots = lsp.request(
        "textDocument/prepareCallHierarchy",
        {"textDocument": {"uri": uri}, "position": {"line": line - 1, "character": col - 1}},
    )
    if not roots:
        print("no call hierarchy item at that position")
        return
    seen: set[tuple[str, int, str]] = set()
    stats = {"nodes": 0}

    def key(it: dict) -> tuple[str, int, str]:
        return it["uri"], it["selectionRange"]["start"]["line"], it["name"]

    def expand(item: dict, d: int, indent: str, tag: str = "") -> None:
        stats["nodes"] += 1
        k = key(item)
        again = k in seen
        print(f"{indent}{label(item)}{tag}{'  (seen above)' if again else ''}")
        if again or d == 0:
            return
        seen.add(k)
        lsp.open(item["uri"])
        for luri, lpos in overrides(item):
            lsp.open(luri)
            found = lsp.request(
                "textDocument/prepareCallHierarchy",
                {"textDocument": {"uri": luri}, "position": lpos},
            ) or []
            for f in found:
                expand(f, d - 1, indent + "  ", " [impl]")
        outs = lsp.request("callHierarchy/outgoingCalls", {"item": item}) or []
        for out in outs:
            callee = out["to"]
            if not in_scope(callee["uri"]):
                continue
            expand(callee, d - 1, indent + "  ")

    expand(roots[0], depth, "")
    print(f"\n{stats['nodes']} nodes")
    lsp.request("shutdown", {})
    lsp.notify("exit", {})


if __name__ == "__main__":
    main()
