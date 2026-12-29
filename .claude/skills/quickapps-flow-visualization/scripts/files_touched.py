"""Count the files a change touches, from the code (never from a document).

``files_table(groups, root)`` returns an HTML table. Each group is ``(tag, title, spec)`` where
``spec`` is either a regex (files whose text matches it) or ``("literals", prefixes)`` (files
that hold a string constant, docstrings excluded, starting with one of ``prefixes`` or
containing the ``/files/``-style marker given as the second prefix item starting with "*").
Source files and test files are counted separately. Numbers expand into file lists.
"""

import ast
import html
import re
from pathlib import Path

Spec = str | tuple[str, tuple[str, ...]]


def _py(root: Path) -> list[Path]:
    return [p for p in root.rglob("*.py") if "__pycache__" not in p.parts]


def _literal_files(root: Path, prefixes: tuple[str, ...]) -> list[Path]:
    starts = tuple(p for p in prefixes if not p.startswith("*"))
    contains = tuple(p[1:] for p in prefixes if p.startswith("*"))
    hits = []
    for p in _py(root):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        docs = {
            id(n.body[0].value)
            for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and n.body
            and isinstance(n.body[0], ast.Expr)
            and isinstance(n.body[0].value, ast.Constant)
        }
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
                if n.value.startswith(starts) or any(c in n.value for c in contains):
                    hits.append(p)
                    break
    return hits


def _grep(pattern: str, root: Path) -> list[Path]:
    rx = re.compile(pattern)
    return [p for p in _py(root) if rx.search(p.read_text(encoding="utf-8", errors="ignore"))]


def files_table(groups: list[tuple[str, str, Spec]], repo: Path, src: Path, tests: Path) -> str:
    out = [
        "<table class='steps'><thead><tr><th></th><th>What</th><th>Files in the code</th>"
        "<th>Files in the tests</th></tr></thead><tbody>"
    ]
    for tag, title, spec in groups:
        if isinstance(spec, tuple):
            prod, tst = _literal_files(src, spec[1]), _literal_files(tests, spec[1])
        else:
            prod, tst = _grep(spec, src), _grep(spec, tests)

        def listing(files: list[Path]) -> str:
            return "<br>".join(html.escape(str(p.relative_to(repo)).replace("\\", "/")) for p in sorted(files))

        out.append(
            f"<tr><td><b>{html.escape(tag)}</b></td><td>{html.escape(title)}</td>"
            f"<td><details><summary><b>{len(prod)}</b></summary><code>{listing(prod)}</code></details></td>"
            f"<td><details><summary><b>{len(tst)}</b></summary><code>{listing(tst)}</code></details></td></tr>"
        )
    out.append("</tbody></table>")
    return "".join(out)
