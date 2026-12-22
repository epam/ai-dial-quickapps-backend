"""Render recorded (or authored) call flows as a readable sequence diagram, as an HTML page.

One lane per class, lanes grouped into nested package frames, time flows downward, every call
is a numbered arrow with the method name; the step's description sits in the same row on the
right, joined to the arrow by a dotted line and a number badge, and the whole row lights up on
hover. Rows may carry a status (new / removed / question) to show a change against a base flow.

Per-task settings live in module globals; set them before rendering (see ``configure``):
``CAPTIONS`` (hand-written step descriptions), ``NOISE`` (helper methods to hide),
``KEEP_LEAF``, ``HIGHLIGHT`` (which steps get the yellow "look here" band).
"""

import ast
import difflib
import html
import json
import os
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

# Where traces (``<name>.json``) are read from and pages are written to. Run from the repo root.
OUT = Path(os.environ.get("FLOWVIZ_OUT", "docs/temp/flow_viz")).resolve()

CAPTIONS: dict[str, str] = {}  # "Class.method" -> what the step does with THIS scenario's data
NOISE: set[str] = set()  # helper methods hidden everywhere (cache keys, URL normalisers, ...)
KEEP_LEAF: set[str] = set()  # leaf calls of module functions are hidden in the short view, except these
BOUNDARY_CAPTION = "Call into an external system: the flow leaves the application here."
HIGHLIGHT_LABEL = "look here"  # legend and badge text of the yellow band
HIGHLIGHT: Callable[["Row"], bool] = lambda row: False  # noqa: E731  (which steps get the yellow band)


def configure(
    captions: dict[str, str] | None = None,
    noise: set[str] | None = None,
    keep_leaf: set[str] | None = None,
    highlight: Callable[["Row"], bool] | None = None,
    highlight_label: str | None = None,
    boundary_caption: str | None = None,
    out: str | Path | None = None,
) -> None:
    """Override the per-task settings in one call."""
    global OUT, BOUNDARY_CAPTION, HIGHLIGHT, HIGHLIGHT_LABEL
    if captions is not None:
        CAPTIONS.update(captions)
    if noise is not None:
        NOISE.update(noise)
    if keep_leaf is not None:
        KEEP_LEAF.update(keep_leaf)
    HIGHLIGHT = highlight or HIGHLIGHT
    HIGHLIGHT_LABEL = highlight_label or HIGHLIGHT_LABEL
    BOUNDARY_CAPTION = boundary_caption or BOUNDARY_CAPTION
    if out is not None:
        OUT = Path(out).resolve()


@dataclass
class Row:
    n: int
    depth: int
    src: str
    dst: str
    label: str
    pkg: str
    kind: str
    file: str = ""
    line: int = 0
    raised: str | None = None
    end: int = 0  # index of the last row of this call's subtree
    status: str = ""  # "" | "new" | "removed" | "question"
    note: str = ""  # explicit caption, overrides CAPTIONS

    @property
    def key(self) -> str:
        return f"{self.dst}.{self.label}"

    @property
    def flagged(self) -> bool:
        """True when the task's HIGHLIGHT rule marks this step (the yellow band)."""
        return bool(HIGHLIGHT(self))


def finalize(rows: list[Row]) -> list[Row]:
    """Number the rows (removed ones get 0) and compute each call's subtree end from depth."""
    counter = 0
    for i, r in enumerate(rows):
        j = i
        while j + 1 < len(rows) and rows[j + 1].depth > r.depth:
            j += 1
        r.end = j
        if r.status == "removed":
            r.n = 0
        else:
            counter += 1
            r.n = counter
    return rows


def _noise(node: dict) -> bool:
    label = node["label"]
    return label in NOISE or (label.startswith("__") and label.endswith("__"))


def flatten(tree: dict, short: bool) -> list[Row]:
    rows: list[Row] = []

    def walk(nodes: list[dict], depth: int) -> None:
        for node in nodes:
            if _noise(node):
                walk(node["children"], depth)
                continue
            if short and node["src"] == node["dst"]:  # self-call: its children move up
                walk(node["children"], depth)
                continue
            mark = len(rows)
            rows.append(
                Row(0, depth, node["src"], node["dst"], node["label"], node["pkg"], node["kind"],
                    node["file"], node["line"], node["raised"])
            )
            walk(node["children"], depth + 1)
            if short and node["kind"] == "module" and len(rows) == mark + 1 and node["label"] not in KEEP_LEAF:
                rows.pop()  # a leaf helper: not interesting in the short view

    walk(tree["roots"], 0)
    return finalize(rows)


def load_rows(name: str, short: bool = True) -> list[Row]:
    return flatten(json.loads((OUT / f"{name}.json").read_text(encoding="utf-8")), short)


_DOC_CACHE: dict[str, ast.Module] = {}


def docstring(file: str, line: int) -> str:
    if not file or not line:
        return ""
    tree = _DOC_CACHE.get(file)
    if tree is None:
        try:
            tree = ast.parse(Path(file).read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            return ""
        _DOC_CACHE[file] = tree
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.decorator_list[0].lineno if node.decorator_list else node.lineno
            if line in (node.lineno, first):
                doc = ast.get_docstring(node)
                return doc.strip().splitlines()[0] if doc else ""
    return ""


def caption(row: Row) -> tuple[str, str]:
    """(text, source): source is 'hand' | 'doc' | ''."""
    if row.note:
        return row.note, "hand"
    if row.kind == "service":
        return BOUNDARY_CAPTION, "hand"
    hand = CAPTIONS.get(row.key)
    if hand:
        return hand, "hand"
    doc = docstring(row.file, row.line)
    return (doc, "doc") if doc else ("", "")


def display_label(row: Row) -> str:
    return unquote(row.label) if row.kind in ("service", "question") else f"{row.label}()"


# ------------------------------------------------------------------------- sequence diagram
LANE_W, LEFT, ROW_H = 104, 8, 50
BAND_TOP_Y, BAND_SUB_Y, HEAD_Y, HEAD_H = 2, 22, 46, 46
ROWS_Y = HEAD_Y + HEAD_H + 12
CAP_W = 580


@dataclass
class Lane:
    name: str
    pkg: str
    kind: str
    first: int


def _lanes(rows: list[Row]) -> list[Lane]:
    found: dict[str, Lane] = {}
    for i, r in enumerate(rows):
        if r.src not in found:
            found[r.src] = Lane(r.src, "" if r.src == "Test" else "?", "caller" if r.src == "Test" else "class", i)
        if r.dst not in found:
            found[r.dst] = Lane(r.dst, r.pkg, r.kind, i)
        elif found[r.dst].pkg == "?":
            found[r.dst].pkg, found[r.dst].kind = r.pkg, r.kind
    lanes = list(found.values())
    top_order: dict[str, int] = {}
    sub_order: dict[tuple[str, str], int] = {}
    for lane in sorted(lanes, key=lambda x: x.first):
        top, _, sub = lane.pkg.partition("/")
        top_order.setdefault(top, len(top_order))
        sub_order.setdefault((top, sub or f"\0{lane.name}"), len(sub_order))

    def key(lane: Lane) -> tuple[int, int, int]:
        top, _, sub = lane.pkg.partition("/")
        return top_order[top], sub_order[(top, sub or f"\0{lane.name}")], lane.first

    return sorted(lanes, key=key)


def _two_lines(name: str) -> list[str]:
    if len(name) <= 14:
        return [name]
    cuts = [i for i in range(1, len(name)) if name[i - 1] == "_" or (name[i].isupper() and name[i - 1].islower())]
    if not cuts:
        return [name]
    mid = min(cuts, key=lambda i: abs(i - len(name) / 2))
    return [name[:mid], name[mid:]]


def _wrap(text: str, width: int = 66, lines: int = 3) -> list[str]:
    wrapped = textwrap.wrap(text, width)
    if len(wrapped) > lines:
        wrapped = wrapped[:lines]
        wrapped[-1] = wrapped[-1][: width - 1].rstrip() + "…"
    return wrapped


def _lane_status(lane: Lane, rows: list[Row]) -> str:
    statuses = {r.status for r in rows if r.dst == lane.name}
    if statuses == {"removed"}:
        return "removed"
    if statuses == {"new"}:
        return "new"
    return ""


def sequence_svg(rows: list[Row]) -> str:
    lanes = _lanes(rows)
    idx = {lane.name: i for i, lane in enumerate(lanes)}

    def cx(name: str) -> float:
        return LEFT + idx[name] * LANE_W + LANE_W / 2

    lanes_w = LEFT * 2 + len(lanes) * LANE_W
    width = lanes_w + CAP_W
    height = ROWS_Y + len(rows) * ROW_H + 14
    out = [f'<svg class="seq" width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">']
    out.append(
        '<defs>'
        '<marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" class="mk"/></marker>'
        '<marker id="arn" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" class="mk-new"/></marker>'
        '<marker id="arx" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" class="mk-removed"/></marker>'
        "</defs>"
    )

    # 1. nested package frames
    groups: dict[str, list[int]] = {}
    subs: dict[tuple[str, str], list[int]] = {}
    for i, lane in enumerate(lanes):
        top, _, sub = lane.pkg.partition("/")
        if lane.kind == "caller":
            continue
        groups.setdefault(top, []).append(i)
        if sub:
            subs.setdefault((top, sub), []).append(i)
    for top, members in groups.items():
        x = LEFT + members[0] * LANE_W + 1
        w = (members[-1] - members[0] + 1) * LANE_W - 2
        out.append(f'<rect class="band-top" x="{x}" y="{BAND_TOP_Y}" width="{w}" height="{height - 6}" rx="8"/>')
        out.append(f'<text class="band-label" x="{x + 8}" y="{BAND_TOP_Y + 14}">{html.escape(top)}</text>')
    for (top, sub), members in subs.items():
        x = LEFT + members[0] * LANE_W + 5
        w = (members[-1] - members[0] + 1) * LANE_W - 10
        out.append(f'<rect class="band-sub" x="{x}" y="{BAND_SUB_Y}" width="{w}" height="{height - BAND_SUB_Y - 8}" rx="6"/>')
        out.append(f'<text class="band-sublabel" x="{x + 8}" y="{BAND_SUB_Y + 14}">{html.escape(sub)}</text>')

    # 2. lifelines + lane headers
    for lane in lanes:
        x = cx(lane.name)
        out.append(f'<line class="life" x1="{x}" y1="{HEAD_Y + HEAD_H}" x2="{x}" y2="{height - 10}"/>')
        hx = LEFT + idx[lane.name] * LANE_W + 6
        status = _lane_status(lane, rows)
        dash = " dashed" if lane.kind == "module" else ""
        out.append(f'<rect class="hdr{dash} hdr-{status}" x="{hx}" y="{HEAD_Y}" width="{LANE_W - 12}" height="{HEAD_H}" rx="6"/>')
        name = "caller" if lane.kind == "caller" else lane.name
        parts = _two_lines(name)
        sub = {"module": "module functions", "caller": "test / agent", "question": "undecided"}.get(lane.kind, "")
        lines = parts + ([sub] if sub else [])
        y0 = HEAD_Y + HEAD_H / 2 - (len(lines) - 1) * 6.5 + 3
        for k, text in enumerate(lines):
            klass = "hdr-sub" if (sub and k == len(lines) - 1) else "hdr-name"
            out.append(f'<text class="{klass}" x="{x}" y="{y0 + k * 13}" text-anchor="middle">{html.escape(text)}</text>')

    # 3. activation bars
    for i, r in enumerate(rows):
        y1 = ROWS_Y + i * ROW_H + ROW_H / 2 - 7
        y2 = ROWS_Y + r.end * ROW_H + ROW_H / 2 + 7
        out.append(f'<rect class="act act-{r.status}" x="{cx(r.dst) - 4}" y="{y1}" width="8" height="{y2 - y1}" rx="2"/>')

    # 4. one group per step: row background, arrow, label, leader, badge, description
    for i, r in enumerate(rows):
        top = ROWS_Y + i * ROW_H
        y = top + ROW_H / 2 + 5
        xs, xd = cx(r.src), cx(r.dst)
        bg = "flag" if (r.flagged and not r.status) else (r.status or ("alt" if i % 2 else ""))
        out.append(f'<g class="step" data-n="{r.n}">')
        out.append(f'<rect class="bg bg-{bg}" x="0" y="{top}" width="{width}" height="{ROW_H}"/>')
        marker = {"new": "arn", "removed": "arx"}.get(r.status, "ar")
        prefix = {"new": "+ ", "removed": "− "}.get(r.status, "")
        num = f'<tspan class="num">{r.n}</tspan> ' if r.n else ""
        label = html.escape(display_label(r))
        if r.src == r.dst:
            out.append(f'<path class="call call-{r.status}" d="M{xs + 4},{y - 8} h26 v16 h-22" fill="none" marker-end="url(#{marker})"/>')
            out.append(f'<text class="msg msg-{r.status}" x="{xs + 36}" y="{y + 1}">{num}{prefix}{label}</text>')
            end_x = xs + 36
        else:
            direction = 1 if xd > xs else -1
            out.append(f'<line class="call call-{r.status}" x1="{xs + 4 * direction}" y1="{y}" x2="{xd - 5 * direction}" y2="{y}" marker-end="url(#{marker})"/>')
            if r.kind == "service":  # a long URL: end the label at the Core lane, extend to the left
                out.append(f'<text class="msg msg-{r.status}" x="{xd - 8}" y="{y - 5}" text-anchor="end">{num}{prefix}{label}</text>')
            else:
                out.append(f'<text class="msg msg-{r.status}" x="{(xs + xd) / 2}" y="{y - 5}" text-anchor="middle">{num}{prefix}{label}</text>')
            end_x = max(xs, xd)
        out.append(f'<line class="leader" x1="{end_x + 10}" y1="{y}" x2="{lanes_w + 4}" y2="{y}"/>')
        text, source = caption(r)
        cy = top + ROW_H / 2
        badge = str(r.n) if r.n else "−"
        out.append(f'<circle class="badge badge-{r.status}" cx="{lanes_w + 16}" cy="{cy}" r="10"/>')
        out.append(f'<text class="badge-n" x="{lanes_w + 16}" y="{cy + 4}" text-anchor="middle">{badge}</text>')
        if text:
            klass = ("cap-q" if r.status == "question"
                     else "cap-doc" if r.status == "removed"
                     else "cap-hand" if source == "hand" else "cap-doc")
            wrapped = _wrap(text)
            ty = cy - (len(wrapped) - 1) * 7 + 4
            for k, line in enumerate(wrapped):
                out.append(f'<text class="{klass}" x="{lanes_w + 34}" y="{ty + k * 14}">{html.escape(line)}</text>')
        if r.raised:
            out.append(f'<text class="err" x="{lanes_w + 34}" y="{top + ROW_H - 3}">raises {html.escape(r.raised)}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


# --------------------------------------------------------------------------- table, facts
def steps_table(rows: list[Row]) -> str:
    out = ['<table class="steps"><thead><tr><th>#</th><th>Caller → callee</th><th>What happens</th></tr></thead><tbody>']
    for r in rows:
        text, source = caption(r)
        flag = f' <span class="flag">{html.escape(HIGHLIGHT_LABEL)}</span>' if r.flagged and not r.status else ""
        err = f' <span class="err-inline">raises {html.escape(r.raised)}</span>' if r.raised else ""
        cls = r.status or ("hl" if r.flagged else "")
        out.append(
            f'<tr class="t-{cls}"><td class="n">{r.n or "−"}</td>'
            f'<td style="padding-left:{8 + r.depth * 20}px"><b>{html.escape(r.dst)}</b>.'
            f"<code>{html.escape(display_label(r))}</code>{flag}{err}</td>"
            f'<td class="{"cap" if source == "hand" else "doc"}">{html.escape(text)}</td></tr>'
        )
    out.append("</tbody></table>")
    return "".join(out)


def metrics(rows: list[Row]) -> dict[str, int]:
    live = [r for r in rows if r.status != "removed"]
    return {
        "steps": len(live),
        "flagged": sum(1 for r in live if r.flagged),
        "requests": sum(1 for r in live if r.kind == "service"),  # calls out to the boundary system
        "classes": len({r.dst for r in live if r.kind != "service"}),
    }


def facts(rows: list[Row]) -> str:
    m = metrics(rows)
    http = [unquote(r.label) for r in rows if r.kind == "service" and r.status != "removed"]
    flagged = f"<span>{html.escape(HIGHLIGHT_LABEL)}: <b>{m['flagged']}</b></span>"
    return (
        f"<div class='facts'><span><b>{m['steps']}</b> steps</span>"
        f"<span><b>{m['classes']}</b> classes</span>{flagged}"
        f"<span>outside requests: <b>{m['requests']}</b> ({html.escape('; '.join(http))})</span></div>"
    )


# ------------------------------------------------------------------------------ aligned diff
def _step_cell(r: Row) -> str:
    text, _ = caption(r)
    return (
        f"<div class='dstep'><span class='dn'>{r.n}</span><div><b>{html.escape(r.dst)}</b>."
        f"<code>{html.escape(display_label(r))}</code>"
        f"<div class='cap'>{html.escape(text)}</div></div></div>"
    )


def aligned_diff(a: list[Row], b: list[Row], names: tuple[str, str], verdict: str) -> str:
    ka, kb = [r.key for r in a], [r.key for r in b]
    matcher = difflib.SequenceMatcher(a=ka, b=kb, autojunk=False)
    parts = [f"<div class='verdict'>{verdict}</div>",
             f"<table class='dtable'><thead><tr><th>{names[0]}</th><th>{names[1]}</th></tr></thead><tbody>"]
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            listing = ", ".join(f"{html.escape(r.dst)}.{html.escape(r.label)}" for r in a[i1:i2])
            span = f"step {a[i1].n}" if i2 - i1 == 1 else f"steps {a[i1].n}–{a[i2 - 1].n}"
            parts.append(
                f"<tr class='same'><td colspan='2'><details><summary>Same: {span}"
                f"</summary><div class='cap'>{listing}</div></details></td></tr>"
            )
        else:
            left = "".join(_step_cell(r) for r in a[i1:i2]) or "<div class='none'>— no such steps —</div>"
            right = "".join(_step_cell(r) for r in b[j1:j2]) or "<div class='none'>— no such steps —</div>"
            parts.append(f"<tr class='fork'><td>{left}</td><td>{right}</td></tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


# ------------------------------------------------------------------------------- page chrome
CSS = """
:root{--bg:#fff;--fg:#1c1c1c;--mut:#666;--bd:#d9d9d9;--acc:#1d5fd1;--card:#f6f8fb;
--b1:#f1f4fa;--b1s:#c9d3e6;--b2:#e8eef9;--b2s:#a9bad9;--alt:rgba(128,128,128,.07);--hover:rgba(29,95,209,.14);
--flag:rgba(255,196,40,.30);--new:#2e8b46;--newbg:rgba(46,160,67,.17);--rem:#c0392b;--rembg:rgba(218,54,51,.13);
--q:#b36b00;--qbg:rgba(230,150,0,.22);--act:#cfe0ff;--acts:#6c93d6;--flagfg:#7a5200;--flags:#e8c766}
@media (prefers-color-scheme:dark){:root{--bg:#16181c;--fg:#e6e6e6;--mut:#9a9a9a;--bd:#333;--acc:#7aa7ff;--card:#20242b;
--b1:#1b2029;--b1s:#33405a;--b2:#212838;--b2s:#41547a;--hover:rgba(122,167,255,.18);--flag:rgba(255,196,40,.22);
--new:#58c776;--rem:#ff7b72;--q:#ffb454;--act:#2d4a7a;--acts:#5b86c9;--flagfg:#ffd479;--flags:#7a6320}}
body{margin:0;padding:16px 24px;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
h1{font-size:20px;margin:0 0 12px} h2{font-size:16px;margin:26px 0 8px} h3{font-size:14px;margin:12px 0 4px}
.bar{display:flex;gap:24px;align-items:center;flex-wrap:wrap;margin:12px 0 16px}
nav{display:flex;gap:8px;flex-wrap:wrap} .lvsw{display:flex;gap:8px;align-items:center;color:var(--mut);font-size:14px}
button{padding:6px 14px;border:1px solid var(--bd);background:transparent;color:var(--fg);border-radius:6px;cursor:pointer;font:inherit}
button[aria-pressed=true]{background:var(--fg);color:var(--bg)}
.lead{margin:0 0 12px;max-width:1000px} .hint{color:var(--mut);font-size:13px;margin:0 0 8px}
.facts{display:flex;gap:20px;flex-wrap:wrap;padding:8px 12px;border:1px solid var(--bd);border-radius:8px;font-size:14px;margin-bottom:12px}
.scroll{overflow:auto;border:1px solid var(--bd);border-radius:8px}
svg.seq{display:block;font-family:system-ui,sans-serif}
svg .bg{fill:transparent} svg .bg-alt{fill:var(--alt)} svg .bg-flag{fill:var(--flag)} svg .bg-new{fill:var(--newbg)}
svg .bg-removed{fill:var(--rembg)} svg .bg-question{fill:var(--qbg)}
svg g.step:hover rect.bg{fill:var(--hover)!important} svg g.step:hover .call{stroke:var(--acc);stroke-width:2.2}
svg g.step:hover .leader{stroke:var(--acc);stroke-dasharray:none} svg g.step:hover .badge{fill:var(--acc)}
svg .band-top{fill:var(--b1);stroke:var(--b1s)} svg .band-sub{fill:var(--b2);stroke:var(--b2s);stroke-dasharray:4 3}
svg .band-label{font-size:12px;font-weight:600;fill:var(--mut)} svg .band-sublabel{font-size:11px;font-style:italic;fill:var(--mut)}
svg .hdr{fill:var(--card);stroke:var(--b2s)} svg .hdr.dashed{stroke-dasharray:3 2}
svg .hdr-new{stroke:var(--new);stroke-width:2} svg .hdr-removed{stroke:var(--rem);stroke-width:2;stroke-dasharray:4 3;opacity:.75}
svg .hdr-name{font-size:11px;font-weight:600;fill:var(--fg)} svg .hdr-sub{font-size:9.5px;fill:var(--mut)}
svg .life{stroke:var(--bd);stroke-dasharray:3 4} svg .act{fill:var(--act);stroke:var(--acts)}
svg .act-new{fill:var(--newbg);stroke:var(--new)} svg .act-removed{fill:var(--rembg);stroke:var(--rem);stroke-dasharray:2 2}
svg .call{stroke:var(--fg);stroke-width:1.3;fill:none} svg .call-new{stroke:var(--new);stroke-width:1.8}
svg .call-removed{stroke:var(--rem);stroke-dasharray:5 3} svg .call-question{stroke:var(--q);stroke-width:1.8}
svg .mk{fill:var(--fg)} svg .mk-new{fill:var(--new)} svg .mk-removed{fill:var(--rem)}
svg .msg{font-size:11px;fill:var(--fg);paint-order:stroke;stroke:var(--bg);stroke-width:4px;stroke-linejoin:round}
svg .msg-new{fill:var(--new);font-weight:600} svg .msg-removed{fill:var(--rem);opacity:.9}
svg .msg-question{fill:var(--q);font-weight:600}
svg .num{font-weight:700;fill:var(--acc)} svg .leader{stroke:var(--bd);stroke-dasharray:1 4}
svg .badge{fill:var(--mut)} svg .badge-new{fill:var(--new)} svg .badge-removed{fill:var(--rem)} svg .badge-question{fill:var(--q)}
svg .badge-n{font-size:11px;font-weight:700;fill:#fff}
svg .cap-hand{font-size:12px;fill:var(--acc)} svg .cap-doc{font-size:12px;fill:var(--mut)} svg .cap-q{font-size:12px;fill:var(--q)}
svg .err{font-size:10px;fill:var(--rem)}
table.steps{border-collapse:collapse;width:100%;font-size:14px}
.steps th{text-align:left;color:var(--mut);font-weight:500;border-bottom:1px solid var(--bd);padding:4px 8px}
.steps td{padding:4px 8px;border-bottom:1px solid var(--bd);vertical-align:top}
.steps tr.t-hl td,.steps tr.t-flag td{background:var(--flag)} .steps tr.t-new td{background:var(--newbg)}
.steps tr.t-removed td{background:var(--rembg);text-decoration:line-through;opacity:.8} .steps tr.t-question td{background:var(--qbg)}
.steps .n{color:var(--mut);width:32px;text-align:right} code{font:13px ui-monospace,Consolas,monospace}
.cap{color:var(--acc)} .doc{color:var(--mut)} .err-inline{color:var(--rem);font-size:12px}
.flag{background:var(--flags);color:var(--flagfg);border-radius:4px;padding:0 6px;font-size:12px;margin-left:6px}
.verdict{border-left:4px solid var(--acc);background:var(--card);padding:8px 14px;margin:0 0 14px;border-radius:0 8px 8px 0;max-width:1100px}
.dtable{border-collapse:collapse;width:100%} .dtable th{text-align:left;padding:6px 10px;border-bottom:2px solid var(--bd)}
.dtable td{vertical-align:top;padding:8px 10px;border-bottom:1px solid var(--bd);width:50%}
.dtable tr.same td{background:var(--alt);width:auto;color:var(--mut)} .dtable tr.fork td:first-child{border-right:1px solid var(--bd)}
.dstep{display:flex;gap:8px;margin-bottom:8px} .dn{flex:none;width:22px;height:22px;border-radius:50%;background:var(--mut);color:#fff;font-size:12px;font-weight:700;text-align:center;line-height:22px}
.dstep .cap{font-size:13px;margin-top:2px} .none{color:var(--mut);font-style:italic}
summary{cursor:pointer}
body[data-level=short] .lv-full{display:none} body[data-level=full] .lv-short{display:none}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--mut);margin:0 0 8px}
.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:5px;vertical-align:-1px}
"""

JS_TABS = """
function show(id){document.querySelectorAll("section.pane").forEach(s=>s.hidden=s.id!=="pane-"+id);
 document.querySelectorAll("nav button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.t===id));
 history.replaceState(null,"","#"+id+"-"+document.body.dataset.level);}
function level(l){document.body.dataset.level=l;
 document.querySelectorAll(".lvsw button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.l===l));
 const p=[...document.querySelectorAll("section.pane")].find(s=>!s.hidden); if(p) show(p.id.slice(5));}
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>show(b.dataset.t));
document.querySelectorAll(".lvsw button").forEach(b=>b.onclick=()=>level(b.dataset.l));
"""


def page(title: str, body: str, first_pane: str, with_level: bool = True) -> str:
    sw = ('<div class="lvsw">Detail: <button data-l="short">Short</button><button data-l="full">Full</button></div>'
          if with_level else "")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>{CSS}</style></head><body data-level="short">
{body.replace("@@LEVELSWITCH@@", sw)}
<script>{JS_TABS}
const m=location.hash.slice(1).match(/^([\\w-]+?)(?:-(short|full))?$/);
level(m&&m[2]||"short"); const ids=[...document.querySelectorAll("section.pane")].map(s=>s.id.slice(5));
show(m&&ids.includes(m[1])?m[1]:"{first_pane}");
</script></body></html>"""


# ------------------------------------------------------------------------------ page assembly
def scenario_pane(tree_name: str, summary: str) -> str:
    """Inner HTML of one scenario pane: a lead, then the diagram and the step table at both
    detail levels (the page's Short / Full switch shows one of them)."""
    tree = json.loads((OUT / f"{tree_name}.json").read_text(encoding="utf-8"))
    variants = []
    for level, short in (("short", True), ("full", False)):
        rows = flatten(tree, short)
        variants.append(
            f'<div class="lv lv-{level}">{facts(rows)}<h2>Call sequence</h2>'
            f'<p class="hint">Hover a row: the arrow and its description light up. '
            f'Blue text on the right is a hand-written description of the step, grey is the first line of the method docstring.</p>'
            f'<div class="scroll">{sequence_svg(rows)}</div><h2>The same steps as a table</h2>{steps_table(rows)}</div>'
        )
    return f'<p class="lead">{summary}</p>{"".join(variants)}'


def build_page(title: str, panes: list[tuple[str, str, str]], heading: str = "") -> str:
    """``panes``: (id, tab label, inner html). The first pane opens by default."""
    tabs = "".join(f'<button data-t="{pid}">{html.escape(label)}</button>' for pid, label, _ in panes)
    sections = "".join(
        f'<section class="pane" id="pane-{pid}" hidden>{inner}</section>' for pid, _, inner in panes
    )
    body = (f"<h1>{html.escape(heading or title)}</h1>"
            f'<div class="bar"><nav>{tabs}</nav>@@LEVELSWITCH@@</div>{sections}')
    return page(title, body, panes[0][0])


def write(name: str, content: str) -> Path:
    """Write ``OUT/<name>`` (creating the folder) and return the path."""
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / name
    target.write_text(content, encoding="utf-8")
    return target


def page_shell(title: str, body: str, extra_css: str = "") -> str:
    """A plain page (no tabs, no detail switch) with the shared stylesheet; ``extra_css`` is appended."""
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>'
        f"<style>{CSS}{extra_css}</style></head><body><h1>{html.escape(title)}</h1>{body}</body></html>"
    )
