"""Worked example (epic #773): the plan of a refactoring, drawn with flow diagrams.

Run from the repository root, after the trace tests in this folder have written their JSON::

    poetry run pytest .claude/skills/quickapps-flow-visualization/examples/issue773 -s -p no:cacheprovider
    python .claude/skills/quickapps-flow-visualization/examples/issue773/build_plan_page.py

"Today" flows are TRACED from the code. The other states are AUTHORED by hand from the design doc
(docs/designs/unified_file_transfer.md): they show what the doc says will happen, not what the code
does yet. Statuses are always relative to "today": green = new, red = removed, orange = open question.
This file is the pattern to copy: authoring helpers, the states, the PR graph, the page.
"""

import copy
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import render as rv  # noqa: E402
from captions import CAPTIONS  # noqa: E402
from dag import DAG_CSS, dag_svg  # noqa: E402
from files_touched import files_table  # noqa: E402
from render import Row, finalize, load_rows, metrics  # noqa: E402

ROOT = Path.cwd()
SRC, TESTS = ROOT / "src" / "quickapp", ROOT / "src" / "tests"

rv.configure(
    captions=CAPTIONS,
    noise={"canonical_url", "_get_file_key_by_url", "headers", "split_relative_segments",
           "content_root", "context_root", "artifacts_root"},
    keep_leaf={"classify_url"},
    # the yellow band: a step that asks "is this path in a project?" from outside the project classes
    highlight=lambda r: r.dst in {"project_context", "ProjectContext"} and r.src not in {"project_context", "ProjectContext"},
    highlight_label="asks whether a path is in a project",
    boundary_caption="Request to DIAL Core: the flow leaves QuickApps here.",
)

FILE_GROUPS = [
    ("M", "Storages: RoutedFileStorage, ProjectFileStorage, V1FileStorage, ProjectFilesClient",
     r"\b(RoutedFileStorage|ProjectFileStorage|V1FileStorage|ProjectFilesClient)\b"),
    ("B", "HomePathResolver (replaced by the layout)", r"\bHomePathResolver\b"),
    ("B", "PROJECT_CONTEXT (after the layout, read by one provider)", r"\bPROJECT_CONTEXT\b"),
    ("B", "classify_url / is_dial_storage_path", r"\b(classify_url|is_dial_storage_path)\b"),
    ("B", "String literals files/ projects/ skills/ (caught by B7)",
     ("literals", ("files/", "projects/", "skills/", "metadata/files/", "*/files/"))),
]


# ---------------------------------------------------------------------------- authoring helpers
def idx(rows: list[Row], key: str) -> int:
    return next(i for i, r in enumerate(rows) if r.key == key)


def subtree_end(rows: list[Row], i: int) -> int:
    j = i
    while j + 1 < len(rows) and rows[j + 1].depth > rows[i].depth:
        j += 1
    return j


def remove(rows: list[Row], key: str) -> int:
    """Mark the call and everything under it as removed; return the index after the block."""
    i = idx(rows, key)
    e = subtree_end(rows, i)
    for k in range(i, e + 1):
        rows[k].status = "removed"
    return e + 1


def N(depth: int, src: str, dst: str, label: str, pkg: str, kind: str = "class",
      status: str = "new", note: str = "") -> Row:
    return Row(0, depth, src, dst, label, pkg, kind, status=status, note=note)


def core(depth: int, src: str, text: str) -> Row:
    return N(depth, src, "DIAL Core", text, "DIAL Core", "service")


# ----------------------------------------------------------------------------- the four states
def read_states() -> dict[str, list[Row]]:
    today = load_rows("in_project")
    after_b = copy.deepcopy(today)  # the design leaves the file: path through RoutedFileStorage as it is

    after_m = copy.deepcopy(today)
    i = idx(after_m, "RoutedFileStorage.download")
    d = after_m[i].depth
    at = remove(after_m, "RoutedFileStorage.download")
    after_m[at:at] = [
        N(d, "DialFileService", "Access rule", "who checks 'only context/ and artifacts/ of the current project'?",
          "(undecided)", "question", "question",
          "Today RoutedFileStorage._route and ProjectFileStorage.__ensure_readable do this. After M3 they are gone, "
          "and in this order the layout does not exist yet: the rule has to live somewhere already in M1."),
        N(d, "DialFileService", "UnifiedFileStorage", "download", "dial_core_services/storage"),
        N(d + 1, "UnifiedFileStorage", "aidial_client", "get_metadata", "aidial_client", "class", "question",
          "One request or two? The size for the limit can come from a separate metadata request (as v1 does today) "
          "or from Content-Length (as projects do). Decided in M1."),
        core(d + 2, "aidial_client", "GET /v1/metadata/projects/b/My%20Project/files/context/notes.md"),
        N(d + 1, "UnifiedFileStorage", "aidial_client", "download", "aidial_client"),
        core(d + 2, "aidial_client", "GET /v1/projects/b/My%20Project/files/context/notes.md"),
    ]

    end = copy.deepcopy(after_m)
    q = idx(end, "Access rule.who checks 'only context/ and artifacts/ of the current project'?")
    end.pop(q)
    p = idx(end, "DialFileService.download_file")
    end.insert(p, N(end[p].depth, "FileLoaderService", "FileLayout", "resolve_read", "shared/file_layout",
                    "class", "question",
                    "Assumption: the layout returns the canonical URL and rejects another project. But the design's table of "
                    "layout consumers ('Consumers after the refactor') does not name FileLoaderService: who calls it?"))
    return {"today": finalize(today), "b": finalize(after_b), "m": finalize(after_m), "end": finalize(end)}


def write_states() -> dict[str, list[Row]]:
    today = load_rows("write_in_project")

    def apply_layout(rows: list[Row]) -> None:
        i = idx(rows, "HomePathResolver.resolve_write_url")
        d = rows[i].depth
        remove(rows, "HomePathResolver.resolve_write_url")
        at = remove(rows, "HomePathResolver.to_display_path")
        rows[at:at] = [
            N(d, "_WriteFileTool", "FileLayout", "resolve_write", "shared/file_layout"),
            N(d, "_WriteFileTool", "FileLayout", "to_display_path", "shared/file_layout"),
        ]

    def apply_storage(rows: list[Row]) -> None:
        i = idx(rows, "RoutedFileStorage.upload")
        d = rows[i].depth
        at = remove(rows, "RoutedFileStorage.upload")
        rows[at:at] = [
            N(d, "DialFileService", "UnifiedFileStorage", "upload", "dial_core_services/storage"),
            N(d + 1, "UnifiedFileStorage", "aidial_client", "upload", "aidial_client"),
            core(d + 2, "aidial_client", "PUT /v1/projects/b/My%20Project/files/artifacts/notes.md"),
        ]

    after_b, after_m, end = (copy.deepcopy(today) for _ in range(3))
    apply_layout(after_b)
    apply_storage(after_m)
    apply_layout(end)
    apply_storage(end)
    return {"today": finalize(today), "b": finalize(after_b), "m": finalize(after_m), "end": finalize(end)}


STATE_TITLES = {
    "today": "Today (from the code)",
    "b": "After B: layout",
    "m": "After M: migration",
    "end": "End state: B and M",
}
STATE_LEAD = {
    "read": {
        "today": "How it works today: a trace of the real code (the same flow as on the flows page).",
        "b": "The layout (B3a-B5b) barely touches this flow: the path through <code>RoutedFileStorage</code> stays "
             "until the migration. The diagram equals 'today'. The layout changes how tools compute paths - see 'Write'.",
        "m": "Migration first (M1+M3), no layout yet. The chain of three storage classes is replaced by one. Red is "
             "what disappears, green is what appears, orange is what has to be decided.",
        "end": "Both orders arrive here. Drawn from the design doc so far: the layout checks access before the load "
               "and there is one storage. Orange is an assumption the design does not make.",
    },
    "write": {
        "today": "How it works today: a trace of the real code. The question 'is this a project?' is asked twice, "
                 "both times inside the path computation.",
        "b": "Layout (B3a, B3b, B5b): <code>HomePathResolver</code> is replaced by <code>FileLayout</code>. The project "
             "question moves inside the layout; the storages do not change.",
        "m": "Migration first: the path computation stays, three storage classes are replaced by one, and the "
             "preliminary GET disappears: 'create, do not overwrite' is checked by Core itself by the file's ETag.",
        "end": "End state: the layout computes the path and the write goes through the single storage in one request.",
    },
}


# -------------------------------------------------------------------------------- PR graph
TITLES = {
    "T0": "T0 Track 0 (T1-T3, T6): cases against a live Core",
    "B1a": "B1a pin: HomePathResolver, RoutedFileStorage",
    "B1b": "B1b pin: AttachmentService",
    "B1c": "B1c pin: AttachmentResolver, get_content, ...",
    "B1d": "B1d pin: _MCPTool, skill source",
    "B2": "B2 pin: appdata root",
    "B3a": "B3a FileLayout (standalone) + V1ReadPolicy",
    "B3b": "B3b project branch of the layout",
    "B4": "B4 AttachmentService -> layout",
    "B5": "B5 literals: get_content, keep, ...",
    "B5b": "B5b file tools -> layout, delete HomePathResolver",
    "B6": "B6 _MCPTool dial_url",
    "B7": "B7 architecture test",
    "M1": "M1 one FileStorage over /v1",
    "M2": "M2 per-file ETag, create-only",
    "M3": "M3 delete the old storages",
    "M4": "M4 V1ReadPolicy -> setting -> delete",
}
COMMON_EDGES = [
    ("B3a", "B3b"), ("B3b", "B4"), ("B1b", "B4"), ("B3b", "B5"), ("B1c", "B5"), ("B5", "B5b"), ("B1a", "B5b"),
    ("B3b", "B6"), ("B1d", "B6"), ("B4", "B7"), ("B5", "B7"), ("B5b", "B7"), ("B6", "B7"), ("M1", "M2"),
    ("M2", "M3"),
]
ORDERS = {
    "b-first": {
        "title": "Layout first (as sliced in the design)",
        "edges": COMMON_EDGES + [("T0", "B3a"), ("B1a", "B3a"), ("B2", "B3a"), ("B4", "M1"), ("T0", "M1"), ("M1", "M4")],
        "marks": {},
        "note": "The layout is written over three storages, so B1a pins the RoutedFileStorage rules, and "
                "V1ReadPolicy is needed and deleted later, in M4.",
    },
    "m-first": {
        "title": "Migration first",
        "edges": COMMON_EDGES + [("T0", "M1"), ("M3", "B3a"), ("B1a", "B3a"), ("B2", "B3a"), ("M1", "M4")],
        "marks": {"B1a": "shrink", "B3a": "shrink", "M4": "drop"},
        "note": "The layout is written once over one storage: B1a and B3a are smaller (no RoutedFileStorage rules, "
                "no V1ReadPolicy) and M4 is not needed. The price: M1 goes without the layout (see question 1).",
    },
}
# ---------------------------------------------------------------------------------- the page
LEGEND = ('<div class="legend"><span><i style="background:var(--newbg);border:1px solid var(--new)"></i>new</span>'
          '<span><i style="background:var(--rembg);border:1px solid var(--rem)"></i>disappears</span>'
          '<span><i style="background:var(--qbg);border:1px solid var(--q)"></i>to be decided</span>'
          '<span><i style="background:var(--flag)"></i>asks "is this a project?"</span></div>')

EXTRA_CSS = """
.mtable{border-collapse:collapse;font-size:14px} .mtable th,.mtable td{border:1px solid var(--bd);padding:6px 10px;text-align:left;vertical-align:top}
.mtable th{color:var(--mut);font-weight:500} .mtable .chg{color:var(--new);font-weight:600} .mtable .worse{color:var(--q);font-weight:600}
.two{display:grid;grid-template-columns:1fr 1fr;gap:20px} @media(max-width:1000px){.two{grid-template-columns:1fr}}
.q{border:1px solid var(--q);border-left-width:5px;border-radius:8px;padding:8px 14px;margin:10px 0;max-width:1000px;background:var(--qbg)}
.sub{display:flex;gap:8px;margin:0 0 12px;flex-wrap:wrap} nav.main{margin-bottom:10px}
"""

PLAN_JS = """
let flow="overview", state="today";
function render(){
 const id = (flow==="read"||flow==="write") ? flow+"-"+state : flow;
 document.querySelectorAll("section.pane").forEach(s=>s.hidden=s.id!=="pane-"+id);
 document.querySelectorAll("nav.main button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.f===flow));
 document.querySelector(".sub").style.display=(flow==="read"||flow==="write")?"flex":"none";
 document.querySelectorAll(".sub button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.s===state));
 history.replaceState(null,"","#"+id);}
document.querySelectorAll("nav.main button").forEach(b=>b.onclick=()=>{flow=b.dataset.f;render();});
document.querySelectorAll(".sub button").forEach(b=>b.onclick=()=>{state=b.dataset.s;render();});
const m=location.hash.slice(1).match(/^(read|write)-(today|b|m|end)$/);
if(m){flow=m[1];state=m[2];} else if(["overview","questions"].includes(location.hash.slice(1))) flow=location.hash.slice(1);
render();
"""


def delta(base: int, now: int, worse_if_up: bool = True) -> str:
    if now == base:
        return f"{now}"
    cls = "worse" if (now > base) == worse_if_up and now > base else "chg"
    return f"<span class='{cls}'>{now}</span> <small>(was {base})</small>"


def metrics_table(flows: dict[str, dict[str, list[Row]]]) -> str:
    out = ["<table class='mtable'><thead><tr><th>Flow</th><th>Metric</th>"
           + "".join(f"<th>{t}</th>" for t in STATE_TITLES.values()) + "</tr></thead><tbody>"]
    names = {"read": "Reading file:text:: in a project", "write": "Writing with write_file in a project"}
    labels = [("steps", "steps"), ("classes", "classes"), ("flagged", "'is this a project?' questions"),
              ("requests", "requests to Core")]
    for fkey, states in flows.items():
        base = metrics(states["today"])
        for n, (mk, label) in enumerate(labels):
            cells = "".join(f"<td>{delta(base[mk], metrics(states[s])[mk])}</td>" for s in STATE_TITLES)
            head = f"<td rowspan='{len(labels)}'><b>{names[fkey]}</b></td>" if n == 0 else ""
            out.append(f"<tr>{head}<td>{label}</td>{cells}</tr>")
    out.append("</tbody></table>")
    return "".join(out)


QUESTIONS = """
<h2>Open questions the pictures raised</h2>
<div class="q"><b>1. Where does the rule 'read only context/ and artifacts/ of the current project' live after M3?</b><br>
Today it is enforced by <code>RoutedFileStorage._route</code> and <code>ProjectFileStorage.__ensure_readable</code>
(tab 'Reading file:' -> 'Today', steps 8-12). The migration deletes them. The layout has such a rule
(<code>resolve_read</code>, D4/D8), but the design's table 'Consumers after the refactor' does not name
<code>FileLoaderService</code>, i.e. loading by <code>file:</code>, among the layout's consumers. With 'layout first'
the question is postponed; with 'migration first' it has to be closed before M1.</div>
<div class="q"><b>2. How many requests does reading a project file take after M1: one or two?</b><br>
Today a project is read in one request (the size comes from Content-Length) and a plain file in two (metadata, then
content). The single storage has to pick one; the 'after M' state is drawn with two, as v1 does, which is a
regression for projects unless Content-Length is used.</div>
<div class="q"><b>3. The layout barely changes the <code>file:</code> flow.</b><br>
By the design the layout changes path computation for tools and attachments. Reading by <code>file:</code> goes through
<code>RoutedFileStorage</code>, which stays until M3. The layout's effect on this flow appears only after the migration,
and only if question 1 is settled in favour of <code>FileLayout.resolve_read</code>.</div>
"""


def main() -> None:
    flows = {"read": read_states(), "write": write_states()}
    panes = []

    overview = [
        "<h2>What we are deciding</h2>",
        "<p class='lead'>Epic #773 has an open question: build the <b>layout</b> (<code>FileLayout</code>, the B series) "
        "before or after the <b>migration</b> to Core's unified file API (the M series). Below is the same work in two "
        "orders. The flow states on the 'Reading' and 'Writing' tabs are drawn from the design doc, except the 'today' "
        "column, which is traced from the real code.</p>",
        "<h2>PR graph</h2><p class='hint'>An arrow means 'depends on'. Orange: the PR gets smaller, red: it disappears "
        "(per the design doc, section 'Open Questions'). Done PRs (A1, A2) are not shown.</p>",
    ]
    for key, order in ORDERS.items():
        overview.append(f"<h3>{order['title']}</h3><p class='hint'>{order['note']}</p>"
                        f"<div class='scroll'>{dag_svg(order['edges'], TITLES, order['marks'])}</div>")
    overview += ["<h2>What changes in the flows</h2><p class='hint'>The numbers are computed from the diagrams. Green is "
                 "less, orange is more than today.</p>", metrics_table(flows),
                 "<h2>Which files it touches</h2><p class='hint'>Counted from the code now (regexes and AST), including "
                 "the files where a symbol is defined. A number expands into a list.</p>",
                 files_table(FILE_GROUPS, ROOT, SRC, TESTS)]
    panes.append(f'<section class="pane" id="pane-overview" hidden>{"".join(overview)}</section>')

    for fkey, states in flows.items():
        for skey, rows in states.items():
            panes.append(
                f'<section class="pane" id="pane-{fkey}-{skey}" hidden><p class="lead">{STATE_LEAD[fkey][skey]}</p>'
                f"{rv.facts(rows)}{LEGEND}<div class='scroll'>{rv.sequence_svg(rows)}</div>"
                f"<h2>The same steps as a table</h2>{rv.steps_table(rows)}</section>"
            )
    panes.append(f'<section class="pane" id="pane-questions" hidden>{QUESTIONS}</section>')

    main_nav = "".join(f'<button data-f="{f}">{t}</button>' for f, t in
                       (("overview", "Overview and decision"), ("read", "Reading file:"), ("write", "Writing a file"),
                        ("questions", "Open questions")))
    sub_nav = "".join(f'<button data-s="{s}">{t}</button>' for s, t in STATE_TITLES.items())
    body = (f"<h1>Epic #773 · the refactoring plan in pictures</h1>"
            f'<nav class="main">{main_nav}</nav><div class="sub">{sub_nav}</div>' + "".join(panes))
    html_page = (f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                 f"<meta name='viewport' content='width=device-width,initial-scale=1'><title>Plan #773</title>"
                 f"<style>{rv.CSS}{DAG_CSS}{EXTRA_CSS}</style></head><body data-level='short'>{body}"
                 f"<script>{PLAN_JS}</script></body></html>")
    print("wrote", rv.write("plan.html", html_page))
    for fkey, states in flows.items():
        for skey, rows in states.items():
            print(fkey, skey, metrics(rows))


if __name__ == "__main__":
    main()
