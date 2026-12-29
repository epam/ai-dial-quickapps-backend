"""Worked example (epic #773): the architecture before and after, as a standalone page.

Run from the repository root::

    python .claude/skills/quickapps-flow-visualization/examples/issue773/build_architecture_page.py

``pane()`` is also embedded as a tab by ``build_plan_page.py``.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import render as rv  # noqa: E402
from architecture_spec import CLASS_TO_NODE, FLOW_STATE, STATES, build  # noqa: E402
from arch_diagram import ARCH_CSS, ARCH_JS, LEGEND, Arch, counts, flow_badges, panel_svg  # noqa: E402

ROWS = [
    ("own_project", "Consumers that read <code>PROJECT_CONTEXT</code> themselves", "own", False),
    ("bypass", "Consumers that call the Core client directly, around the file service", "bypass", False),
    ("via", "Consumers that ask the new layer", "via", True),
    ("readers", "Classes that read <code>PROJECT_CONTEXT</code> (goal: one)", "readers", False),
    ("storage", "Storage classes between the file service and Core", "storage", False),
    ("question", "Links the design does not decide", "question", False),
]


def measure_state(arch: Arch, state: str) -> dict[str, int]:
    c = counts(arch, state, readers_of="pctx")
    keys = {n.key for n in arch.nodes if arch.has(n, state)}
    pctx = {e.src for e in arch.edges if e.dst == "pctx" and arch.has(e, state) and e.src in keys}
    c["own_project"] = len(pctx & {n.key for n in arch.nodes if n.layer == 0 and n.counted})
    c["storage"] = sum(1 for n in arch.nodes if n.layer == 4 and n.key in keys)
    c["question"] += sum(state in n.question for n in arch.nodes)
    return c


def metrics(arch: Arch) -> str:
    per = {s: measure_state(arch, s) for s, _ in arch.states}
    head = "".join(f"<th>{t}</th>" for _, t in arch.states)
    body = ""
    for key, label, _, good_up in ROWS:
        base = per[arch.states[0][0]][key]
        cells = ""
        for s, _ in arch.states:
            v = per[s][key]
            cls = "" if v == base else ("good" if (v > base) == good_up else "bad")
            if key == "question" and v:
                cls = "bad"
            cells += f"<td class='{cls}'>{v}</td>"
        body += f"<tr><td>{label}</td>{cells}</tr>"
    return f"<table class='dtab'><tr><th></th>{head}</tr>{body}</table>"


TAGS = {"read": "R", "write": "W"}


def _badges(arch: Arch, flows: dict | None, state: str) -> dict[str, str] | None:
    """R / W on the boxes that the read / write flow of the same state touches."""
    if not flows:
        return None
    flow_state = next(k for k, v in FLOW_STATE.items() if v == state)
    return flow_badges(arch, {n: flows[n][flow_state] for n in flows}, CLASS_TO_NODE, TAGS)


def pane(arch: Arch | None = None, flows: dict | None = None) -> str:
    """``flows`` = ``{"read": {state: rows}, "write": {...}}``; with it, boxes carry R / W badges."""
    arch = arch or build()
    today, end = arch.states[0][0], arch.states[-1][0]
    ba = (f"<div class='scroll'><h3>Before: today</h3>{panel_svg(arch, today, 'a-before', _badges(arch, flows, today))}</div>"
          f"<div class='scroll'><h3>After: the end state</h3>{panel_svg(arch, end, 'a-after', _badges(arch, flows, end))}</div>")
    mid = "".join(f"<div class='scroll'><h3>{t}</h3>{panel_svg(arch, s, 'a-' + s, _badges(arch, flows, s))}</div>"
                  for s, t in arch.states[1:-1])
    return (
        "<h2>Before and after, layer by layer</h2>"
        "<p class='lead'>Every box stays at the same place in every picture, so compare by position. Rows are layers; "
        "a call goes down. <b>Today's links from the consumers are measured</b> from the code (a scan of "
        "<code>src/quickapp</code>). <b>Later states are authored</b> from the design doc: the new boxes, the storage "
        "internals, and which consumer gives up which link (the PR or sentence is in the tooltip of the link). "
        "Hover a box to isolate its links.</p>"
        + LEGEND + ("<p class='hint'><b>R</b> / <b>W</b> in the corner of a box: the box appears in the <b>R</b>ead (<code>file:</code>) "
                    "or <b>W</b>rite flow of the same state, tabs 'Flow: ...'. A box without a badge is on no flow yet. "
                    "A consistency check at build time fails if a flow calls something the picture has no link for.</p>"
                    if flows else "") + ba +
        "<h2>The same numbers, state by state</h2>"
        "<p class='hint'>Green is better than today, orange is worse. The two middle columns are the two orders of the "
        "decision: all of the layout first (L), or all of the migration first (M).</p>" + metrics(arch) +
        "<h2>The two orders, drawn</h2><p class='hint'>Red dashed boxes are classes that still exist in this picture "
        "but are gone at the end.</p>" + mid
    )


def main() -> None:
    arch = build()
    page = rv.page_shell("Architecture", pane(arch),
                         extra_css=ARCH_CSS + ".dtab{border-collapse:collapse;font-size:14px;margin:6px 0}"
                                   ".dtab th,.dtab td{border:1px solid var(--bd);padding:6px 12px;text-align:left}"
                                   ".dtab th{color:var(--mut);font-weight:500} .dtab .good{color:var(--new);font-weight:600}"
                                   ".dtab .bad{color:var(--q);font-weight:600} .scroll{overflow-x:auto}"
                                   ".lead{max-width:1100px}")
    page = page.replace("</body>", f"<script>{ARCH_JS}</script></body>")
    print("wrote", rv.write("architecture.html", page))
    for s, t in STATES:
        print(t, measure_state(arch, s))


if __name__ == "__main__":
    main()
