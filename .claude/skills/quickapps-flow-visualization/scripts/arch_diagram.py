"""Layered architecture diagram: components in rows (layers), one panel per state.

Every component sits at the same x/y in every state, so a reader compares panels by position: a box that
is gone is simply absent, a new one is green, one that will go later is outlined red.

Edge kinds (colour = what the edge MEANS, not how it is drawn):

* ``use``    - a normal call to the next layer (grey)
* ``own``    - the caller decides a path question itself: reads PROJECT_CONTEXT or classifies a URL (amber)
* ``bypass`` - the caller skips the layers and talks to the Core client directly (red)
* ``via``    - the caller asks the new layer instead (blue)

Provenance is the caller's job: edges derived from a scan of the code are facts for "today"; later states are
authored from a design doc. Say so in the page text around the diagram.
"""

from __future__ import annotations

import html
import textwrap
from dataclasses import dataclass, field

NODE_W, NODE_H = 132, 54
SLOT_X = 146
LEFT = 118
LAYER_GAP = 118
TOP = 34


@dataclass
class Node:
    key: str
    title: str
    layer: int
    col: float
    sub: str = ""  # small grey line (a package path)
    tip: str = ""  # hover text
    present: frozenset[str] | None = None  # state keys in which the box exists; None = all
    counted: bool = True  # False = out of scope of the change, still drawn
    kind: str = "class"  # "class" | "external"
    question: frozenset[str] = frozenset()  # states in which the box is a gap: a duty nobody owns


@dataclass
class Edge:
    src: str
    dst: str
    kind: str  # use | own | bypass | via
    present: frozenset[str] | None = None
    question: frozenset[str] = frozenset()  # states in which the design does not say whether it stays
    tip: str = ""


@dataclass
class Arch:
    layers: list[tuple[str, str]]  # (title, one-line hint) per row, top to bottom
    states: list[tuple[str, str]]  # (key, title); first = today, last = the end state
    nodes: list[Node]
    edges: list[Edge]
    lanes: dict[str, str] = field(default_factory=dict)

    def node(self, key: str) -> Node:
        return next(n for n in self.nodes if n.key == key)

    def has(self, n: Node | Edge, state: str) -> bool:
        return n.present is None or state in n.present


def _x(col: float) -> float:
    return LEFT + col * SLOT_X


def _y(layer: int) -> float:
    return TOP + layer * LAYER_GAP


def _wrap(text: str, width: int, lines: int) -> list[str]:
    out = textwrap.wrap(text, width=width, break_long_words=True) or [""]
    if len(out) > lines:
        out = out[: lines - 1] + [out[lines - 1][: width - 1] + "…"]
    return out


def _spread(arch: Arch, visible: list[Edge]) -> dict[tuple[int, str], float]:
    """x offset of each edge end inside its box: ends on one side are spread over the box, ordered by where the
    other end is, so edges fan out instead of meeting in one point. Key: (edge index, "src" | "dst")."""
    ends: dict[tuple[str, str], list[tuple[float, int, str]]] = {}
    for i, e in enumerate(visible):
        a, b = arch.node(e.src), arch.node(e.dst)
        down = b.layer > a.layer
        ends.setdefault((a.key, "bottom" if down else "top"), []).append((b.col, i, "src"))
        ends.setdefault((b.key, "top" if down else "bottom"), []).append((a.col, i, "dst"))
    out: dict[tuple[int, str], float] = {}
    span = NODE_W - 28
    for items in ends.values():
        items.sort()
        n = len(items)
        for k, (_, i, role) in enumerate(items):
            out[(i, role)] = 0.0 if n == 1 else -span / 2 + span * k / (n - 1)
    return out


def _edge_path(a: Node, b: Node, off_a: float, off_b: float) -> str:
    x1 = _x(a.col) + NODE_W / 2 + off_a
    x2 = _x(b.col) + NODE_W / 2 + off_b
    if b.layer > a.layer:
        y1, y2 = _y(a.layer) + NODE_H, _y(b.layer)
    else:
        y1, y2 = _y(a.layer), _y(b.layer) + NODE_H
    ym = (y1 + y2) / 2
    return f"M{x1:.1f},{y1:.1f} C{x1:.1f},{ym:.1f} {x2:.1f},{ym:.1f} {x2:.1f},{y2:.1f}"


def _going(arch: Arch, node: Node, state: str) -> bool:
    """The box exists in this state but not in the end state: it will go."""
    return state != arch.states[-1][0] and not arch.has(node, arch.states[-1][0])


def panel_svg(arch: Arch, state: str, uid: str, badges: dict[str, str] | None = None) -> str:
    today, end = arch.states[0][0], arch.states[-1][0]
    nodes = [n for n in arch.nodes if arch.has(n, state)]
    keys = {n.key for n in nodes}
    width = int(LEFT + (max(n.col for n in arch.nodes) + 1) * SLOT_X + 10)
    height = int(_y(len(arch.layers) - 1) + NODE_H + 18)
    parts = [f'<svg class="arch" id="{uid}" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
             f'xmlns="http://www.w3.org/2000/svg" role="img">']
    for i, (title, hint) in enumerate(arch.layers):
        y = _y(i)
        parts.append(f'<rect x="0" y="{y - 14:.0f}" width="{width}" height="{NODE_H + 28}" class="band{i % 2}"/>')
        parts.append(f'<text x="8" y="{y + 16:.0f}" class="layer">{html.escape(title)}</text>')
        for j, line in enumerate(_wrap(hint, 17, 3)):
            parts.append(f'<text x="8" y="{y + 30 + 12 * j:.0f}" class="layerhint">{html.escape(line)}</text>')
    # edges first, nodes on top: a bypass edge visibly passes *behind* the boxes it skips
    visible = [e for e in arch.edges if arch.has(e, state) and e.src in keys and e.dst in keys]
    spread = _spread(arch, visible)
    for i, e in enumerate(visible):
        a, b = arch.node(e.src), arch.node(e.dst)
        cls = f"e {e.kind}" + (" q" if state in e.question else "")
        parts.append(f'<path d="{_edge_path(a, b, spread[(i, "src")], spread[(i, "dst")])}" class="{cls}" '
                     f'data-a="{e.src}" data-b="{e.dst}">'
                     f'<title>{html.escape(e.tip or f"{a.title} -> {b.title}")}</title></path>')
    for n in nodes:
        cls = "node"
        if n.kind == "external":
            cls += " ext"
        if state in n.question:
            cls += " gap"
        elif state != today and not arch.has(n, today):
            cls += " new"
        elif _going(arch, n, state):
            cls += " going"
        if not n.counted:
            cls += " aside"
        x, y = _x(n.col), _y(n.layer)
        parts.append(f'<g class="{cls}" data-k="{n.key}" transform="translate({x:.1f},{y:.1f})">'
                     f'<title>{html.escape(n.tip or n.title)}</title>'
                     f'<rect width="{NODE_W}" height="{NODE_H}" rx="7"/>')
        lines = _wrap(n.title, 19, 2)
        y0 = 19 if n.sub else 22
        for i, line in enumerate(lines):
            parts.append(f'<text x="{NODE_W / 2}" y="{y0 + 13 * i}" class="t">{html.escape(line)}</text>')
        if n.sub:
            parts.append(f'<text x="{NODE_W / 2}" y="{NODE_H - 7}" class="s">{html.escape(n.sub[:26])}</text>')
        if badges and n.key in badges:
            parts.append(f'<text x="{NODE_W - 2}" y="-3" class="bd">{html.escape(badges[n.key])}</text>')
        parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts)


def counts(arch: Arch, state: str, readers_of: str | None = None) -> dict[str, int]:
    """Numbers read off the drawn state; ``readers_of`` is a node key whose incoming edges are counted."""
    keys = {n.key for n in arch.nodes if arch.has(n, state)}
    es = [e for e in arch.edges if arch.has(e, state) and e.src in keys and e.dst in keys]
    counted = {n.key for n in arch.nodes if n.counted and n.layer == 0}  # consumers inside the scope of the change
    out = {
        "own": len({e.src for e in es if e.kind == "own" and e.src in counted}),
        "bypass": len({e.src for e in es if e.kind == "bypass" and e.src in counted}),
        "via": len({e.src for e in es if e.kind == "via"}),
        "question": sum(state in e.question for e in es),
    }
    if readers_of:
        out["readers"] = len({e.src for e in es if e.dst == readers_of})
    return out


def flow_pairs(rows, class_map: dict[str, str]) -> set[tuple[str, str]]:
    """Caller -> callee pairs of a flow, mapped to architecture node keys. Classes that map to nothing (the test
    driver, the HTTP client, state holders) and calls inside one box are dropped."""
    out = set()
    for r in rows:
        if r.status == "removed":
            continue
        a, b = class_map.get(r.src), class_map.get(r.dst)
        if a and b and a != b:
            out.add((a, b))
    return out


def check_flow(arch: Arch, state: str, rows, class_map: dict[str, str], label: str) -> list[str]:
    """Every call the flow draws between two mapped classes must be an edge of the architecture picture of the
    same state, between boxes that exist in it. Returns one message per violation."""
    bad = []
    keys = {n.key for n in arch.nodes if arch.has(n, state)}
    links = {(e.src, e.dst) for e in arch.edges if arch.has(e, state)}
    for a, b in sorted(flow_pairs(rows, class_map)):
        for k in (a, b):
            if k not in keys:
                bad.append(f"{label}: the flow uses '{arch.node(k).title}', the architecture has no such box in '{state}'")
        if a in keys and b in keys and (a, b) not in links:
            bad.append(f"{label}: the flow calls {arch.node(a).title} -> {arch.node(b).title}, "
                       f"the architecture has no such link in '{state}'")
    return bad


def flow_badges(arch: Arch, flows: dict[str, list], class_map: dict[str, str], tags: dict[str, str]) -> dict[str, str]:
    """``{node key: "R W"}``: the flows (by name) whose rows of this state touch the box."""
    hit: dict[str, list[str]] = {}
    for name, rows in flows.items():
        for r in rows:
            for cls in (r.src, r.dst):
                k = class_map.get(cls)
                if k and tags[name] not in hit.setdefault(k, []):
                    hit[k].append(tags[name])
    return {k: " ".join(v) for k, v in hit.items()}


ARCH_CSS = """
svg.arch{display:block;max-width:none;font-family:system-ui,Segoe UI,sans-serif}
svg.arch .band0{fill:var(--b1)} svg.arch .band1{fill:var(--alt)}
svg.arch .layer{font-size:12px;font-weight:700;fill:var(--fg)} svg.arch .layerhint{font-size:10px;fill:var(--mut)}
svg.arch .node rect{fill:var(--bg);stroke:var(--b2s);stroke-width:1.4}
svg.arch .node .t{font-size:11.5px;font-weight:600;fill:var(--fg);text-anchor:middle}
svg.arch .node .s{font-size:9.5px;fill:var(--mut);text-anchor:middle}
svg.arch .node.new rect{fill:var(--newbg);stroke:var(--new);stroke-width:2}
svg.arch .node.going rect{fill:var(--rembg);stroke:var(--rem);stroke-width:2;stroke-dasharray:5 3}
svg.arch .node.gap rect{fill:var(--qbg);stroke:var(--q);stroke-width:2;stroke-dasharray:6 4}
svg.arch .node .bd{font-size:9.5px;font-weight:700;fill:var(--acc);text-anchor:end}
svg.arch .node.ext rect{fill:var(--card);stroke-dasharray:2 3}
svg.arch .node.aside{opacity:.55}
svg.arch .e{fill:none;stroke-width:1.5;opacity:.8}
svg.arch .e.use{stroke:var(--mut);opacity:.38;stroke-width:1.2}
svg.arch .e.own{stroke:var(--own)} svg.arch .e.bypass{stroke:var(--rem);stroke-width:2}
svg.arch .e.via{stroke:var(--acc);stroke-width:2}
svg.arch .e.q{stroke:var(--q);stroke-dasharray:6 4}
svg.arch .dim{opacity:.07} svg.arch .e.hl{opacity:1;stroke-width:3}
.archlegend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:13px;margin:6px 0 10px}
.archlegend span{display:inline-flex;align-items:center;gap:6px}
.archlegend svg{width:34px;height:10px}
:root{--own:#b8860b} @media (prefers-color-scheme:dark){:root{--own:#e0b341}}
.panel{margin:0 0 6px} .panel h3{margin:14px 0 4px}
"""

ARCH_JS = """
document.querySelectorAll('svg.arch').forEach(svg=>{
 const edges=[...svg.querySelectorAll('.e')], nodes=[...svg.querySelectorAll('.node')];
 nodes.forEach(n=>{
  n.addEventListener('mouseenter',()=>{
   const k=n.dataset.k, near=new Set([k]);
   edges.forEach(e=>{const on=e.dataset.a===k||e.dataset.b===k; e.classList.toggle('dim',!on); e.classList.toggle('hl',on);
     if(on){near.add(e.dataset.a);near.add(e.dataset.b);}});
   nodes.forEach(m=>m.classList.toggle('dim',!near.has(m.dataset.k)));});
  n.addEventListener('mouseleave',()=>{edges.forEach(e=>e.classList.remove('dim','hl'));nodes.forEach(m=>m.classList.remove('dim'));});
 });});
"""

LEGEND = (
    '<div class="archlegend">'
    '<span><svg><line x1="0" y1="5" x2="34" y2="5" stroke="var(--mut)" stroke-width="1.5"/></svg>normal call</span>'
    '<span><svg><line x1="0" y1="5" x2="34" y2="5" stroke="var(--own)" stroke-width="2"/></svg>caller answers a path question itself</span>'
    '<span><svg><line x1="0" y1="5" x2="34" y2="5" stroke="var(--rem)" stroke-width="2.5"/></svg>goes around the layers to the Core client</span>'
    '<span><svg><line x1="0" y1="5" x2="34" y2="5" stroke="var(--acc)" stroke-width="2.5"/></svg>asks the new layer</span>'
    '<span><svg><line x1="0" y1="5" x2="34" y2="5" stroke="var(--q)" stroke-width="2" stroke-dasharray="6 4"/></svg>the design does not say</span>'
    '<span><svg><rect x="1" y="1" width="32" height="8" rx="3" fill="var(--qbg)" stroke="var(--q)" stroke-width="1.5" stroke-dasharray="5 3"/></svg>a duty nobody owns</span>'
    '<span><svg><rect x="1" y="1" width="32" height="8" rx="3" fill="var(--newbg)" stroke="var(--new)" stroke-width="1.5"/></svg>new box</span>'
    '<span><svg><rect x="1" y="1" width="32" height="8" rx="3" fill="var(--rembg)" stroke="var(--rem)" stroke-width="1.5" stroke-dasharray="4 2"/></svg>box that will go</span>'
    "</div>"
)
