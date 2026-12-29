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
sys.path.insert(0, str(Path(__file__).resolve().parent))

import render as rv  # noqa: E402
from captions import CAPTIONS  # noqa: E402
from dag import DAG_CSS, dag_svg  # noqa: E402
from files_touched import files_table  # noqa: E402
import architecture_spec as aspec  # noqa: E402
import build_architecture_page as arch_page  # noqa: E402
from arch_diagram import ARCH_CSS, ARCH_JS, check_flow  # noqa: E402
from knowledge_spec import SPEC as KSPEC  # noqa: E402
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
    "T0": "T0 Acceptance cases against a live Core: the safety net for every later step",
    "B1a": "B1a Tests that pin today's behaviour of the path resolver and the storage router",
    "B1b": "B1b Tests that pin how output files and attachments get their paths",
    "B1c": "B1c Tests that pin get_content, the attachment resolver, the keep policy and others",
    "B1d": "B1d Tests that pin MCP tool links and skill files",
    "B2": "B2 Test that pins the appdata-root rule",
    "B3a": "B3a Introduce FileLayout: the one owner of path questions (outside projects)",
    "B3b": "B3b Teach FileLayout about projects",
    "B4": "B4 Attachments ask the layout for output and appdata paths",
    "B5": "B5 get_content, keep policy, materializer and resolver stop hard-coding paths",
    "B5b": "B5b File tools and web_fetch use the layout; delete HomePathResolver",
    "B6": "B6 MCP tools use the layout for dial_url parameters",
    "B7": "B7 Architecture test: the build fails on a new hard-coded path",
    "M1": "M1 One storage class over Core's /v1 API replaces three",
    "M2": "M2 Per-file ETags and create-only writes",
    "M3": "M3 Delete the old storages and the project client",
    "M4": "M4 Remove the temporary V1ReadPolicy",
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
        "note": "The layout is written over the three old storage classes, so the pin tests (B1a) record rules "
                "of the router that the migration deletes later, and a temporary V1ReadPolicy is built and "
                "removed again (M4).",
    },
    "m-first": {
        "title": "Migration first",
        "edges": COMMON_EDGES + [("T0", "M1"), ("M3", "B3a"), ("B1a", "B3a"), ("B2", "B3a"), ("M1", "M4")],
        "marks": {"B1a": "shrink", "B3a": "shrink", "M4": "drop"},
        "note": "The layout is written once over one storage class: the pin tests (B1a) and the layout (B3a) are "
                "smaller (orange) and the temporary V1ReadPolicy (M4, red) is never built. The price: the storage "
                "is replaced while consumers still check paths themselves (see open question 1).",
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
.card{border:1px solid var(--bd);border-radius:10px;padding:6px 18px 12px} .card h3{font-size:16px;margin:10px 0 4px}
.card .idea{font-weight:600;margin:0 0 8px} ol.stages{padding-left:20px;margin:6px 0} ol.stages li{margin:5px 0}
.card .gain{border-left:4px solid var(--new);padding:2px 10px;margin:8px 0} .card .cost{border-left:4px solid var(--q);padding:2px 10px;margin:8px 0}
.gloss{border:1px solid var(--bd);border-radius:10px;padding:4px 18px;background:var(--card);max-width:1100px}
.gloss dt{font-weight:600;margin-top:8px} .gloss dd{margin:2px 0 6px 0}
.dtab{border-collapse:collapse;font-size:14px;margin:6px 0} .dtab th,.dtab td{border:1px solid var(--bd);padding:6px 12px;text-align:left}
.dtab th{color:var(--mut);font-weight:500} .dtab .good{color:var(--new);font-weight:600} .dtab .bad{color:var(--q);font-weight:600}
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
if(m){flow=m[1];state=m[2];} else if(["overview","architecture","questions"].includes(location.hash.slice(1))) flow=location.hash.slice(1);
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
<div class="q"><b>4. The architecture test (B7) would flag files the design does not list.</b><br>
The design's survey of literals names four files (<code>skill_file_url.py</code>, <code>dial_files.py</code>,
<code>folder_context_urls.py</code>, <code>input_file_handler.py</code>). The scan of the code finds three more that
hold path literals only as <b>text for the model</b> (the tool descriptions in <code>config/tools/deployment.py</code> and
two <code>_tool_configs.py</code>). They need an allow-list entry or a rewrite.</div>
<div class="q"><b>5. 'Every file operation goes through FileStorage' is a goal, but the step that does it is optional.</b><br>
The promoter and the interpreter input handler call the Core client directly. The design moves them in Track C, which
it marks conditional ('skip unless lifting C4 is needed'). If Track C is skipped, the goal is not reached and these two
keep their own idea of a DIAL path (architecture tab: orange dashed links).</div>
<div class="q"><b>6. M3 deletes two classes that the project feature calls directly.</b><br>
<code>_ProjectAccessPreflight</code> calls <code>ProjectFilesClient.project_metadata</code> and
<code>_ProjectInstructions</code> calls <code>ProjectFileStorage.read_instructions</code>. M3 deletes both classes. The
design puts the project feature out of scope and does not say how it is re-pointed, so M1-M3 grow a step the slicing
table does not list (architecture tab, 'After the migration only': the orange dashed link from 'Project feature').</div>
"""


def _n(table: dict[str, dict[str, int]], state: str, key: str) -> int:
    return table[state][key]


def approaches_html(am: dict[str, dict[str, int]], flows: dict[str, dict[str, list[Row]]]) -> str:
    """The two orders in plain words. Numbers come from the architecture diagram and from the flow diagrams."""
    w = {k: metrics(v)["requests"] for k, v in flows["write"].items()}
    r = {k: metrics(v)["requests"] for k, v in flows["read"].items()}
    files_to_move = sum(1 for f in KSPEC.fates.values() if any(x.cleared_in == ("l", "end") for x in f.values()))
    gloss = f"""
<dl class="gloss">
<dt>Layer (the PRs named B1 ... B7)</dt>
<dd>A new class, <code>FileLayout</code>, that becomes the <b>single place that knows what a file path means</b>: is it in
a project, where is the home folder, what counts as a DIAL path. Today {files_to_move} classes each check
<code>files/</code> and <code>projects/</code> themselves; after the layer they ask it.</dd>
<dt>Migration (the PRs named M1 ... M4)</dt>
<dd>Core released one file API for plain files, projects and skills. The migration moves every file read and write onto
it, so <b>four storage classes (three storages and the project client) become one</b>.</dd>
<dt>Safety net (T0 and the 'pin' tests B1, B2)</dt>
<dd>Tests written first, so each later step can be proved to change nothing: acceptance cases against a live Core, and
unit tests that record what the code does today. Both orders need it before they start.</dd>
</dl>"""
    layout = f"""
<div class="card"><h3>Approach 1 &middot; Layout first <small>(the order the design slices)</small></h3>
<p class="idea">Make one class the owner of every path question, move the {files_to_move} classes that answer them
themselves onto it, and only then replace the storage.</p>
<ol class="stages">
<li><b>Safety net</b> (T0, pin tests). No product change.</li>
<li><b>Introduce the layout</b> (B3a, B3b). <code>FileLayout</code> appears and the old path resolver calls it. Nothing
visibly changes.</li>
<li><b>Move the consumers</b> (B4, B5, B5b, B6). Attachments, <code>get_content</code>, the file tools and the MCP links
ask the layout instead of checking prefixes; the old path resolver is deleted.</li>
<li><b>Guard</b> (B7). An architecture test fails the build when new code hard-codes a path again.</li>
<li><b>Replace the storage</b> (M1-M4). Four storage classes become one; the temporary read policy is removed.</li>
</ol>
<p><b>After step 3</b> (architecture tab, 'After the layout only'): classes that read <code>PROJECT_CONTEXT</code>
<b>{_n(am, 'today', 'readers')} &rarr; {_n(am, 'l', 'readers')}</b>; consumers that answer path questions themselves
<b>{_n(am, 'today', 'own')} &rarr; {_n(am, 'l', 'own')}</b> (the rest wait for undecided PRs); storage classes still
{_n(am, 'l', 'storage')}; writing a project file still takes {w['b']} requests.</p>
<p class="gain"><b>Buys early:</b> the spread of path knowledge collapses first. After it, collision-safe output names
(I#725) and letting deployments read project files become one-place changes. Every PR is small and ships on its own.</p>
<p class="cost"><b>Costs:</b> the layout is written over four storage classes, so tests pin router rules that the migration
deletes later and a temporary <code>V1ReadPolicy</code> is built and removed again. The backend stays complicated
({_n(am, 'l', 'storage')} classes, {w['b']} requests to write) until the end, and the code is touched in two waves.</p></div>"""
    migration = f"""
<div class="card"><h3>Approach 2 &middot; Migration first</h3>
<p class="idea">Replace the four storage classes by one over Core's new API first, then write the layout once on top of it.</p>
<ol class="stages">
<li><b>Safety net</b> (T0, pin tests), the same.</li>
<li><b>Replace the storage</b> (M1-M3). One class over <code>/v1</code> serves files, projects and skills; writes use
per-file ETags and 'create, do not overwrite' (M2); the old classes and the project client are deleted.</li>
<li><b>Introduce the layout</b> (B3a, B3b), smaller: no router rules to pin and no temporary read policy.</li>
<li><b>Move the consumers</b> (B4, B5, B5b, B6), as in approach 1.</li>
<li><b>Guard</b> (B7).</li>
</ol>
<p><b>After step 2</b> (architecture tab, 'After the migration only'): classes that read <code>PROJECT_CONTEXT</code>
<b>{_n(am, 'today', 'readers')} &rarr; {_n(am, 'm', 'readers')}</b>; consumers that answer path questions themselves
still <b>{_n(am, 'm', 'own')}</b>; storage classes {_n(am, 'today', 'storage')} &rarr; {_n(am, 'm', 'storage')}; writing a project file {w['today']} &rarr; {w['m']} request;
reading one {r['today']} &rarr; {r['m']} requests (unless the size comes from Content-Length).</p>
<p class="gain"><b>Buys early:</b> a simpler backend sooner: one storage class, one request to write, per-file ETags.
Nothing is built and thrown away, and the pin tests and the layout shrink.</p>
<p class="cost"><b>Costs:</b> until the layout lands, {_n(am, 'm', 'own')} consumers still answer path questions themselves.
When the old storages go, nobody enforces 'current project only, context/ and artifacts/' (open question 1), so
the migration needs a temporary home for that rule. Project write semantics change before the layout exists.</p></div>"""
    both = f"""
<p>Both orders end in the same place (the <i>End</i> column below). The difference is <b>which pain goes away first</b>:
the spread of path knowledge (layout first) or the backend complexity (migration first).</p>"""

    SK = ("today", "l", "m", "end")

    def cls(better: bool) -> str:
        return "good" if better else "bad"

    rows = [
        ("Classes that read PROJECT_CONTEXT (goal: one)", [_n(am, s, "readers") for s in SK], True),
        ("Consumers that answer path questions themselves", [_n(am, s, "own") for s in SK], True),
        ("Consumers that go around the file service to the Core client", [_n(am, s, "bypass") for s in SK], True),
        ("Storage classes between the file service and Core", [_n(am, s, "storage") for s in SK], True),
        ("Requests to write a file in a project (from the flow diagrams)", [w[k] for k in ("today", "b", "m", "end")], True),
        ("Requests to read a file in a project (from the flow diagrams)", [r[k] for k in ("today", "b", "m", "end")], True),
        ("Links the design does not decide (architecture tab)", [_n(am, s, "question") for s in SK], True),
    ]
    head = ("<tr><th></th><th>Today</th><th>After the layout only<br><small>(layout-first midpoint)</small></th>"
            "<th>After the migration only<br><small>(migration-first midpoint)</small></th><th>End</th></tr>")
    body = ""
    for label, vals, lower_is_better in rows:
        cells = f"<td>{vals[0]}</td>" + "".join(
            f"<td class='{cls(v < vals[0]) if v != vals[0] else ''}'>{v}</td>" for v in vals[1:])
        body += f"<tr><td>{label}</td>{cells}</tr>"
    score = ("<h3>What each order delivers at its midpoint</h3><p class='hint'>Green is better than today, orange is worse. "
             "Numbers are computed from the architecture diagram and the flow diagrams.</p>"
             f"<table class='dtab'>{head}{body}</table>")
    return gloss + f"<div class='two'>{layout}{migration}</div>" + both + score


def main() -> None:
    flows = {"read": read_states(), "write": write_states()}
    arch = aspec.build()
    am = {s: arch_page.measure_state(arch, s) for s, _ in aspec.STATES}
    problems = [m for fname, states in flows.items() for fkey, rows in states.items()
                for m in check_flow(arch, aspec.FLOW_STATE[fkey], rows, aspec.CLASS_TO_NODE, f"flow {fname}/{fkey}")]
    if problems:
        raise SystemExit("Flows and architecture disagree:\n" + "\n".join("  " + m for m in problems))
    panes = []

    overview = [
        "<h2>What we are deciding</h2>",
        "<p class='lead'>Epic #773 has an open question: which to do first, the <b>layer</b> or the <b>migration</b>? "
        "Both must be done. They are described below in plain words, with what each gives you and what it costs. The "
        "PR codes (B..., M..., T0) are explained in the glossary; every box in the graphs also says what the PR does.</p>",
        approaches_html(am, flows),
        "<h2>PR graph</h2><p class='hint'>An arrow means 'must be done before'. The big text of a box says what the PR does; "
        "the small grey code is its name in the design. Orange: the PR gets smaller, red: it disappears (per the design "
        "doc, section 'Open Questions'). Finished PRs (A1, A2) are not shown.</p>",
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

    panes.append(f'<section class="pane" id="pane-architecture" hidden>{arch_page.pane(arch, flows)}</section>')

    for fkey, states in flows.items():
        for skey, rows in states.items():
            panes.append(
                f'<section class="pane" id="pane-{fkey}-{skey}" hidden><p class="lead">{STATE_LEAD[fkey][skey]}</p>'
                f"{rv.facts(rows)}{LEGEND}<div class='scroll'>{rv.sequence_svg(rows)}</div>"
                f"<h2>The same steps as a table</h2>{rv.steps_table(rows)}</section>"
            )
    panes.append(f'<section class="pane" id="pane-questions" hidden>{QUESTIONS}</section>')

    main_nav = "".join(f'<button data-f="{f}">{t}</button>' for f, t in
                       (("overview", "The decision"), ("architecture", "Architecture before and after"),
                        ("read", "Flow: reading file:"), ("write", "Flow: writing a file"),
                        ("questions", "Open questions")))
    sub_nav = "".join(f'<button data-s="{s}">{t}</button>' for s, t in STATE_TITLES.items())
    body = (f"<h1>Epic #773 · the refactoring plan in pictures</h1>"
            f'<nav class="main">{main_nav}</nav><div class="sub">{sub_nav}</div>' + "".join(panes))
    html_page = (f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                 f"<meta name='viewport' content='width=device-width,initial-scale=1'><title>Plan #773</title>"
                 f"<style>{rv.CSS}{DAG_CSS}{ARCH_CSS}{EXTRA_CSS}</style></head><body data-level='short'>{body}"
                 f"<script>{PLAN_JS}{ARCH_JS}</script></body></html>")
    print("wrote", rv.write("plan.html", html_page))
    for fkey, states in flows.items():
        for skey, rows in states.items():
            print(fkey, skey, metrics(rows))
    print("architecture", am)


if __name__ == "__main__":
    main()
