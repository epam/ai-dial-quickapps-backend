"""A dependency graph of PRs (or any DAG) as inline SVG, laid out in columns.

``dag_svg(edges, titles, marks)``: ``edges`` are ``(a, b)`` meaning "b depends on a";
``titles`` maps a node id to ``"<ID> <plain-language title>"`` (the first word is the PR id, shown
small; the title is what the reader should understand, up to three lines);
``marks`` maps a node id to ``"shrink"`` (the PR gets smaller, orange) or ``"drop"``
(the PR disappears, red, struck). Transitive edges are removed, sources are moved next to their
first dependant, and each column is ordered by barycentre sweeps so edges stay short.
Include ``DAG_CSS`` in the page's stylesheet.
"""

import html
import textwrap

NODE_W, NODE_H, GAP_X, GAP_Y = 214, 68, 50, 14

DAG_CSS = """
svg.dag{display:block} svg .edge{fill:none;stroke:var(--mut);stroke-width:1.2;opacity:.7}
svg .edge-drop{stroke-dasharray:4 3;stroke:var(--rem)}
svg .pr rect{fill:var(--card);stroke:var(--b2s)} svg .pr-shrink rect{stroke:var(--q);stroke-width:2;fill:var(--qbg)}
svg .pr-drop rect{stroke:var(--rem);stroke-dasharray:4 3;stroke-width:2;fill:var(--rembg)}
svg .pr-drop text{text-decoration:line-through}
svg .pr-id{font-size:10px;font-weight:700;fill:var(--mut)} svg .pr-t{font-size:11.5px;font-weight:600;fill:var(--fg)}
"""


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def reduce_edges(edges: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Drop an edge a->b when b is also reachable from a through other nodes."""

    def reachable(src: str, dst: str, skip: tuple[str, str]) -> bool:
        stack, seen = [src], set()
        while stack:
            cur = stack.pop()
            for a, b in edges:
                if a == cur and (a, b) != skip and b not in seen:
                    if b == dst:
                        return True
                    seen.add(b)
                    stack.append(b)
        return False

    return [e for e in edges if not reachable(e[0], e[1], e)]


def dag_svg(edges: list[tuple[str, str]], titles: dict[str, str], marks: dict[str, str] | None = None) -> str:
    marks = marks or {}
    edges = reduce_edges(edges)
    nodes = list(dict.fromkeys(n for e in edges for n in e))
    depth: dict[str, int] = {}

    def d(n: str) -> int:
        if n not in depth:
            depth[n] = 1 + max((d(a) for a, b in edges if b == n), default=-1)
        return depth[n]

    for n in nodes:
        d(n)
    for n in nodes:  # a source stands just before its first dependant, not at the far left
        children = [depth[b] for a, b in edges if a == n]
        if children and not any(b == n for _, b in edges):
            depth[n] = min(children) - 1
    cols: dict[int, list[str]] = {}
    for n in nodes:
        cols.setdefault(depth[n], []).append(n)

    pos: dict[str, tuple[float, float]] = {}

    def place() -> None:
        for c in sorted(cols):
            for r, n in enumerate(cols[c]):
                pos[n] = (12 + c * (NODE_W + GAP_X), 12 + r * (NODE_H + GAP_Y))

    place()
    for _ in range(4):  # barycentre sweeps: keep a node level with its neighbours
        for c in sorted(cols)[1:]:
            cols[c].sort(key=lambda n: _mean([pos[a][1] for a, b in edges if b == n]))
            place()
        for c in sorted(cols, reverse=True)[1:]:
            cols[c].sort(key=lambda n: _mean([pos[b][1] for a, b in edges if a == n]))
            place()

    width = 24 + (max(cols) + 1) * (NODE_W + GAP_X) - GAP_X
    height = 24 + max(len(v) for v in cols.values()) * (NODE_H + GAP_Y)
    out = [
        f'<svg class="dag" width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">',
        '<defs><marker id="dg" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M0,0 L10,5 L0,10 z" class="mk"/></marker></defs>',
    ]
    for a, b in edges:
        x1, y1 = pos[a][0] + NODE_W, pos[a][1] + NODE_H / 2
        x2, y2 = pos[b][0], pos[b][1] + NODE_H / 2
        cls = "edge edge-drop" if marks.get(b) == "drop" else "edge"
        out.append(
            f'<path class="{cls}" d="M{x1},{y1} C{x1 + GAP_X / 2},{y1} {x2 - GAP_X / 2},{y2} {x2},{y2}" '
            f'marker-end="url(#dg)"/>'
        )
    for n in nodes:
        x, y = pos[n]
        out.append(f'<g class="pr pr-{marks.get(n, "")}"><rect x="{x}" y="{y}" width="{NODE_W}" height="{NODE_H}" rx="8"/>')
        code, _, rest = titles[n].partition(" ")
        out.append(f'<text class="pr-id" x="{x + 10}" y="{y + 14}">{html.escape(code)}</text>')
        for k, line in enumerate(textwrap.wrap(rest, 33)[:3]):
            out.append(f'<text class="pr-t" x="{x + 10}" y="{y + 30 + k * 13}">{html.escape(line)}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)
