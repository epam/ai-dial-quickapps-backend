"""Knowledge map: which files hold which concern, today and in each state after a change.

A "concern" is a piece of knowledge that should have one owner (here: "decides whether a path is in
a project", "hard-codes path literals", "has its own idea of a DIAL path", ...). The map answers
"how spread out is it, and how does the plan collapse it?".

- ``scan`` MEASURES today: a file holds a concern when its text matches the concern's regex, or (for
  ``literals``) when it has a string constant, docstrings excluded, that starts with a listed prefix
  or contains a ``*``-marked fragment. Nothing here comes from a document.
- ``Spec.fates`` AUTHORS the future: for every (file, concern) found by the scan, whether the file
  keeps it by design, gives it up in some states, or the design does not decide (a question). Every
  authored cell must trace to a sentence of the design doc or PR; the scan refuses an unclassified one.
- ``Spec.owners`` AUTHORS the new holders (a new class, a "nobody owns this yet" gap).

``render`` draws one row per file and one strip of dots per concern (one dot per state), plus a
scoreboard of how many cells still have to move in each state. Include ``KMAP_CSS`` in the page.
"""

import ast
import html
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Concern:
    key: str
    title: str  # column header
    regex: str | None = None  # matched against the file's text
    literals: tuple[str, ...] = ()  # string-constant prefixes; "*frag" means "contains frag"


@dataclass(frozen=True)
class Fate:
    cleared_in: tuple[str, ...] = ()  # state keys in which the file no longer holds the concern
    question: bool = False  # the design does not say whether it stays or moves
    note: str = ""  # which PR / which sentence of the design decides it


KEEP = Fate()  # the file keeps the concern in every state (an owner by design)


@dataclass
class NewOwner:
    """A row that does not exist today: ``cells[concern][state]`` is "new" or "question"."""

    label: str
    note: str
    cells: dict[str, dict[str, str]]


@dataclass
class Spec:
    concerns: list[Concern]
    states: list[tuple[str, str, str]]  # (key, title, one-letter header); the first is "today"
    fates: dict[str, dict[str, Fate]]  # file (relative to the scan root) -> concern key -> Fate
    owners: list[NewOwner] = field(default_factory=list)
    # Row groups in display order: (key, title). ``group_of(file)`` picks the key; the default puts a
    # file with an undecided cell in "open", one that gives something up in "moves", the rest in "stays".
    groups: list[tuple[str, str]] = field(default_factory=lambda: [
        ("moves", "Give a concern up"), ("open", "Not decided in the design"), ("stays", "Hold it by design")])
    group_of: Callable[[str], str] | None = None


# ------------------------------------------------------------------------------------- scan
def _literal_hit(path: Path, prefixes: tuple[str, ...]) -> bool:
    starts = tuple(p for p in prefixes if not p.startswith("*"))
    contains = tuple(p[1:] for p in prefixes if p.startswith("*"))
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return False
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
            if (starts and n.value.startswith(starts)) or any(c in n.value for c in contains):
                return True
    return False


def scan(concerns: list[Concern], root: Path) -> dict[str, set[str]]:
    """``{relative path: {concern keys held today}}`` for every file that holds at least one."""
    held: dict[str, set[str]] = {}
    for p in sorted(root.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        keys = {
            c.key
            for c in concerns
            if (c.regex and re.search(c.regex, text)) or (c.literals and _literal_hit(p, c.literals))
        }
        if keys:
            held[str(p.relative_to(root)).replace("\\", "/")] = keys
    return held


def unclassified(spec: Spec, held: dict[str, set[str]]) -> list[tuple[str, str]]:
    """(file, concern) pairs the scan found but the spec has no fate for: fix the spec."""
    return [(f, c) for f, keys in held.items() for c in sorted(keys) if c not in spec.fates.get(f, {})]


# ----------------------------------------------------------------------------------- statuses
def cell_status(spec: Spec, file: str, concern: str, state: str) -> str:
    """"hold" (still there, will move) | "keep" (an owner by design) | "clear" | "question"."""
    fate = spec.fates.get(file, {}).get(concern)
    if fate is None:
        return "question"
    if state == spec.states[0][0]:
        return "hold" if (fate.cleared_in or fate.question) else "keep"
    if fate.question:
        return "question"
    if not fate.cleared_in:
        return "keep"
    return "clear" if state in fate.cleared_in else "hold"


def summary(spec: Spec, held: dict[str, set[str]]) -> dict[str, dict[str, dict[str, int]]]:
    """``[concern][state] -> {"move": cells still to move, "own": owners, "open": questions}``."""
    out: dict[str, dict[str, dict[str, int]]] = {}
    for c in spec.concerns:
        out[c.key] = {}
        for state, _, _ in spec.states:
            move = own = open_ = 0
            for f, keys in held.items():
                if c.key not in keys:
                    continue
                fate = spec.fates.get(f, {}).get(c.key)
                if fate is None or fate.question:
                    open_ += 1
                    continue
                st = cell_status(spec, f, c.key, state)
                move += st == "hold"
                own += st == "keep"
            for o in spec.owners:
                st = o.cells.get(c.key, {}).get(state)
                own += st == "new"
                open_ += st == "question"
            out[c.key][state] = {"move": move, "own": own, "open": open_}
    return out


def totals(spec: Spec, held: dict[str, set[str]]) -> dict[str, dict[str, int]]:
    """The same as ``summary`` added up over all concerns: ``[state] -> {...}``."""
    sm = summary(spec, held)
    return {
        s: {k: sum(sm[c.key][s][k] for c in spec.concerns) for k in ("move", "own", "open")}
        for s, _, _ in spec.states
    }


# ------------------------------------------------------------------------------------ render
KMAP_CSS = """
table.kmap{border-collapse:collapse;font-size:13px}
.kmap th,.kmap td{border-bottom:1px solid var(--bd);padding:3px 8px;vertical-align:middle}
.kmap thead th{color:var(--mut);font-weight:500;text-align:center;border-left:1px solid var(--bd)}
.kmap thead tr.letters th{padding:0 0 3px;border-left:1px solid var(--bd)}
.kmap th.lt i{display:inline-block;width:11px;margin:0 2px;font-style:normal;font-size:10px;color:var(--mut)}
.kmap thead th{max-width:150px;font-size:12px}
.kmap td.f{font-family:ui-monospace,Consolas,monospace;font-size:12px;white-space:nowrap}
.kmap td.c{text-align:center;border-left:1px solid var(--bd);white-space:nowrap}
.kmap tr.grp td{background:var(--card);font-weight:600;padding:5px 8px;border-left:none}
.kmap tr.new td{background:var(--newbg)} .kmap tr.gap td{background:var(--qbg)}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin:0 2px;vertical-align:middle;box-sizing:border-box}
.dot.hold{background:var(--mut)} .dot.keep{background:var(--acc)} .dot.clear{border:1.5px solid var(--bd)}
.dot.question{background:var(--qbg);border:2px solid var(--q)} .dot.new{background:var(--new)} .dot.none{visibility:hidden}
.kmap-legend{display:flex;gap:18px;flex-wrap:wrap;font-size:13px;color:var(--mut);margin:0 0 10px}
.kmap-legend .dot{margin-right:5px}
.kscore{border-collapse:collapse;font-size:14px} .kscore th,.kscore td{border:1px solid var(--bd);padding:5px 10px;text-align:left}
.kscore th{color:var(--mut);font-weight:500} .kscore td.sum{background:var(--card);font-weight:600}
.kscore .mv{color:var(--fg)} .kscore .ow{color:var(--acc)} .kscore .op{color:var(--q)}
"""

LEGEND = (
    '<div class="kmap-legend">'
    '<span><i class="dot hold"></i>holds it, has to give it up</span>'
    '<span><i class="dot keep"></i>holds it by design (an owner)</span>'
    '<span><i class="dot clear"></i>has given it up</span>'
    '<span><i class="dot new"></i>new owner</span>'
    '<span><i class="dot question"></i>not decided / nobody owns it</span></div>'
)


def _dots(statuses: list[str], titles: list[str]) -> str:
    return "".join(f'<i class="dot {s}" title="{html.escape(t)}"></i>' for s, t in zip(statuses, titles))


def _group(spec: Spec, file: str) -> str:
    if spec.group_of is not None:
        return spec.group_of(file)
    fates = spec.fates.get(file, {})
    if any(f.question for f in fates.values()):
        return "open"
    return "moves" if any(f.cleared_in for f in fates.values()) else "stays"


def render(spec: Spec, held: dict[str, set[str]]) -> str:
    keys = [k for k, _, _ in spec.states]
    letters = "<th class='lt'>" + "".join(
        f"<i title='{html.escape(t)}'>{html.escape(letter)}</i>" for _, t, letter in spec.states) + "</th>"
    head = ("<thead><tr><th>File</th>" + "".join(f"<th>{html.escape(c.title)}</th>" for c in spec.concerns)
            + "</tr><tr class='letters'><th></th>" + letters * len(spec.concerns) + "</tr></thead>")
    order = [k for k, _ in spec.groups]
    titles = dict(spec.groups)
    by_group: dict[str, list[str]] = {g: [] for g in order}
    for f in held:
        by_group[_group(spec, f)].append(f)
    body = []
    width = 1 + len(spec.concerns)
    for g in order:
        if not by_group[g]:
            continue
        body.append(f"<tr class='grp'><td colspan='{width}'>{html.escape(titles[g])} ({len(by_group[g])})</td></tr>")
        for f in sorted(by_group[g]):
            cells = []
            for c in spec.concerns:
                if c.key in held[f]:
                    sts = [cell_status(spec, f, c.key, k) for k in keys]
                    tip = [f"{t}: {s}" for (_, t, _), s in zip(spec.states, sts)]
                    cells.append(f"<td class='c' title='{html.escape(spec.fates[f][c.key].note)}'>{_dots(sts, tip)}</td>"
                                 if c.key in spec.fates.get(f, {}) else f"<td class='c'>{_dots(['question'] * len(keys), tip)}</td>")
                else:
                    cells.append(f"<td class='c'>{_dots(['none'] * len(keys), [''] * len(keys))}</td>")
            body.append(f"<tr><td class='f'>{html.escape(f)}</td>{''.join(cells)}</tr>")
    for o in spec.owners:
        cells = []
        for c in spec.concerns:
            per = o.cells.get(c.key)
            sts = [per.get(k, "none") if per else "none" for k in keys]
            tip = [f"{t}: {s}" for (_, t, _), s in zip(spec.states, sts)]
            cells.append(f"<td class='c'>{_dots(sts, tip)}</td>")
        cls = "gap" if any(v == "question" for per in o.cells.values() for v in per.values()) else "new"
        body.append(f"<tr class='{cls}' title='{html.escape(o.note)}'><td class='f'>{html.escape(o.label)}</td>{''.join(cells)}</tr>")
    return (LEGEND + "<table class='kmap'>" + head + "<tbody>" + "".join(body) + "</tbody></table>")


def scoreboard(spec: Spec, held: dict[str, set[str]]) -> str:
    """Per concern and state: cells still to move / owners / open questions."""
    sm = summary(spec, held)
    head = "<tr><th>Concern</th>" + "".join(f"<th>{html.escape(t)}</th>" for _, t, _ in spec.states) + "</tr>"
    rows = []
    for c in spec.concerns:
        cells = "".join(
            f"<td><span class='mv' title='files that still hold it and have to give it up'>{sm[c.key][s]['move']}</span>"
            f" · <span class='ow' title='owners (by design or new)'>{sm[c.key][s]['own']}</span>"
            f" · <span class='op' title='not decided / nobody owns it'>{sm[c.key][s]['open']}</span></td>"
            for s, _, _ in spec.states
        )
        rows.append(f"<tr><td>{html.escape(c.title)}</td>{cells}</tr>")
    tt = totals(spec, held)
    rows.append("<tr><td class='sum'>All concerns</td>" + "".join(
        f"<td class='sum'><span class='mv'>{tt[s]['move']}</span> · <span class='ow'>{tt[s]['own']}</span> · "
        f"<span class='op'>{tt[s]['open']}</span></td>" for s, _, _ in spec.states) + "</tr>")
    note = ("<p class='hint'>Each cell: <b>to move</b> · <span class='ow'>owners</span> · <span class='op'>not decided</span>. "
            "'To move' is the number of files that still hold the concern but have to give it up; it is the spread "
            "the plan has to remove.</p>")
    return note + "<table class='kscore'>" + head + "".join(rows) + "</table>"
