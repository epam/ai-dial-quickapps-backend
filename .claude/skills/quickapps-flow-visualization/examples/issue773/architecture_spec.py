"""Worked example (epic #773): the layered architecture before and after.

What is MEASURED (scan of src/quickapp): which consumer files ask "is this a project?" (PROJECT_CONTEXT),
decide what a DIAL path is (url classification), use HomePathResolver / DialFileService, or call the Core
client directly. What is AUTHORED (design doc, section "Proposed Design" and "Migration to the unified API"):
the target components, the storage internals, and when each box and edge goes away. Per-file fates are the
ones in ``knowledge_spec.py``, so the two views cannot disagree.

States (keys): today | l = all B-series PRs, no M-series | m = all M-series PRs, no B-series | end = both.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arch_diagram import Arch, Edge, Node  # noqa: E402
from knowledge_map import cell_status  # noqa: E402
from knowledge_spec import SPEC, SRC, measure  # noqa: E402

TODAY, L, M, END = "today", "l", "m", "end"
ALL = frozenset({TODAY, L, M, END})
STATES = [(TODAY, "Today"), (L, "After the layout only"), (M, "After the migration only"), (END, "End: both done")]


def S(*keys: str) -> frozenset[str]:
    return frozenset(keys)


# consumer node key -> (title, sub, files)
LAZY = "orchestrator_attachment_strategies/lazy_on_demand"
CONSUMERS: dict[str, tuple[str, str, list[str]]] = {
    "tools": ("File tools", "dial_files_tooling/", ["dial_files_tooling/_base_file_tool.py",
                                                     "dial_files_tooling/_path_argument_transformer.py"]),
    "webfetch": ("web_fetch tool", "web_tooling/", ["web_tooling/_web_fetch_tool.py"]),
    "attach": ("AttachmentService", "dial_core_services/", ["dial_core_services/attachment_service.py"]),
    "getcontent": ("get_content tool", "lazy_on_demand/ (4 files)", [
        f"{LAZY}/_attachment_materializer.py", f"{LAZY}/_get_content_keep_policy.py", f"{LAZY}/_get_content_tool.py"]),
    "resolver": ("AttachmentResolver", "dial_deployment_tooling/", ["dial_deployment_tooling/_attachment_resolver.py"]),
    "mcp": ("MCP tool", "mcp_tooling/", ["mcp_tooling/_mcp_tool.py"]),
    "promoter": ("DialFilePromoter", "dial_core_services/", ["dial_core_services/dial_file_promoter.py"]),
    "inputh": ("InputFileHandler", "py_interpreter_tooling/", [
        "internal_tooling/py_interpreter_tooling/handlers/input_file_handler.py"]),
    "loader": ("FileLoaderService", "shared/file_transfer/", ["shared/file_transfer/_file_loader_service.py"]),
    "skillurl": ("skill_file_url", "skills/", ["skills/skill_file_url.py"]),
    "projfeat": ("Project feature", "project/ (out of scope)", [
        "project/_project_access_preflight.py", "project/_project_instructions.py",
        "project/_project_prompt_provider.py", "project/project_module.py"]),
}
CONSUMER_ORDER = list(CONSUMERS)

LAYERS = [
    ("Consumers", "Tools and services that need a file"),
    ("Path layer", "Who turns a model path into a DIAL URL"),
    ("Path primitives", "common/: the request's project and URL syntax"),
    ("File service", "One door to read and write bytes"),
    ("Storage", "Which backend serves the URL"),
    ("DIAL Core", "The server"),
]


def _nodes() -> list[Node]:
    nodes = [Node(k, t, 0, i, sub=sub, tip=f"{t}\n" + "\n".join(files), counted=(k != "projfeat"))
             for i, (k, (t, sub, files)) in enumerate(CONSUMERS.items())]
    nodes += [
        Node("home", "HomePathResolver", 1, 1.5, "shared/home_path/", present=S(TODAY, M),
             tip="Today's owner of the home folder and path canonicalisation. B5b deletes it (D-5)."),
        Node("layout", "FileLayout", 1, 3.5, "shared/file_layout/", present=S(L, END),
             tip="New (B3a/B3b). One owner of path classification, roots and the project decision."),
        Node("policy", "V1ReadPolicy", 1, 6, "shared/file_layout/", present=S(L),
             tip="New (D-6). Answers 'can the v1 client read this URL?' (C4). M4 deletes it."),
        Node("rule", "Access rule: current project only", 1, 8.5, "nobody owns it", present=S(M), question=S(M),
             tip="Today RoutedFileStorage._route and ProjectFileStorage refuse a foreign project and anything but "
                 "context/ and artifacts/. M3 deletes them; the layout that should take the rule over does not exist "
                 "in the migration-first order."),
        Node("pctx", "PROJECT_CONTEXT", 2, 2, "common/project_context.py",
             tip="The request's project. Design goal: read in exactly one provider."),
        Node("classify", "URL classification", 2, 6.5, "common/url_classification.py",
             tip="classify_url, is_dial_storage_path ...: today several definitions of a DIAL path."),
        Node("provider", "Storage provider (DI)", 3, 0.5, "dial_core_services_module",
             tip="Builds RoutedFileStorage(v1, project_storage, project) from PROJECT_CONTEXT."),
        Node("dfs", "DialFileService", 3, 4, "dial_core_services/",
             tip="Download with metadata, write_bytes / write_file, my_appdata_home()."),
        Node("v1", "V1FileStorage", 4, 2.5, "storage/", present=S(TODAY, L),
             tip="Plain files through aidial-client. M3 deletes it."),
        Node("routed", "RoutedFileStorage", 4, 4.5, "storage/", present=S(TODAY, L),
             tip="Routes a URL to the v1 or the project storage; refuses a foreign project. M3 deletes it."),
        Node("unified", "One storage over /v1", 4, 4.5, "storage/ (new)", present=S(M, END),
             tip="M1. One FileStorage for files, projects and skills through /v1/{url}."),
        Node("pstore", "ProjectFileStorage", 4, 7, "storage/", present=S(TODAY, L),
             tip="Project files through ProjectFilesClient. M3 deletes it."),
        Node("pclient", "ProjectFilesClient", 4, 9, "dial_core_services/", present=S(TODAY, L),
             tip="Hand-written client of Core's /v2 project routes. M3 deletes it."),
        Node("core_v1", "Core /v1 files", 5, 2.5, "plain user files", kind="external"),
        Node("core_new", "Core /v1 projects and skills", 5, 5, "released in Core 0.51", present=S(M, END), kind="external"),
        Node("dev", "dev DIAL (other server)", 5, 7.5, "interpreter inputs", kind="external",
             tip="InputFileHandler uploads to a different DIAL by design; out of scope."),
        Node("core_v2", "Core /v2 project routes", 5, 9, "old route", present=S(TODAY, L), kind="external"),
    ]
    return nodes


def _group_statuses(held: dict[str, set[str]], files: list[str], concern: str, state: str) -> list[str]:
    return [cell_status(SPEC, f, concern, state) for f in files if concern in held.get(f, set())]


def _from_fates(held, key: str, files: list[str], concern: str, dst: str, kind: str, tip: str) -> Edge | None:
    """An edge that exists while some file of the consumer still holds ``concern``."""
    if not any(concern in held.get(f, set()) for f in files):
        return None
    present, question = set(), set()
    for s, _ in STATES:
        sts = [x for x in _group_statuses(held, files, concern, s) if x != "clear"]
        if sts:
            present.add(s)
            if s != TODAY and all(x == "question" for x in sts):
                question.add(s)
    return Edge(key, dst, kind, frozenset(present), frozenset(question), tip)


def _uses(files: list[str], pattern: str) -> bool:
    rx = re.compile(pattern)
    return any(rx.search((SRC / f).read_text(encoding="utf-8", errors="ignore")) for f in files)


def _layout_fates(files: list[str]) -> tuple[bool, bool]:
    """(has a concern the layout clears, has a concern the design leaves undecided)."""
    cleared = undecided = False
    for f in files:
        for fate in SPEC.fates.get(f, {}).values():
            cleared |= fate.cleared_in == ("l", "end")
            undecided |= fate.question
    return cleared, undecided


def _edges(held: dict[str, set[str]]) -> list[Edge]:
    edges: list[Edge] = []
    for key, (title, _, files) in CONSUMERS.items():
        # measured: what the consumer asks for itself
        for concern, dst, tip in (("project", "pctx", "reads PROJECT_CONTEXT itself"),
                                  ("dialpath", "classify", "has its own idea of what a DIAL path is")):
            e = _from_fates(held, key, files, concern, dst, "own", f"{title}: {tip}")
            if e:
                edges.append(e)
        if key == "inputh":
            e = _from_fates(held, key, files, "core", "dev", "use", f"{title}: uploads to the dev DIAL (by design)")
        elif key == "projfeat":
            e = None
        else:
            e = _from_fates(held, key, files, "core", "core_v1", "bypass",
                            f"{title}: calls the Core client directly, not through the file service")
        if e:
            edges.append(e)
        if _uses(files, r"\bHomePathResolver\b"):
            edges.append(Edge(key, "home", "use", S(TODAY, M), tip=f"{title}: asks HomePathResolver for roots and paths"))
        if _uses(files, r"\bDialFileService\b"):
            edges.append(Edge(key, "dfs", "use", ALL, tip=f"{title}: reads and writes through DialFileService"))
        # authored: who asks the layout after the B-series
        cleared, undecided = _layout_fates(files)
        uses_home = _uses(files, r"\bHomePathResolver\b")
        if cleared or uses_home:
            edges.append(Edge(key, "layout", "via", S(L, END), tip=f"{title}: asks FileLayout (the design's 'Consumers after the refactor')"))
        elif undecided:
            # a B-series PR does not move it, so only the end state may show the link (the read flow agrees)
            edges.append(Edge(key, "layout", "via", S(END), S(END),
                              tip=f"{title}: the design table sends it to the layout, but its PR is conditional or not named"))
    # the access rule the read flow asks about when the storage classes that enforced it are gone
    edges.append(Edge("dfs", "rule", "use", S(M), S(M), tip="who checks 'current project only, context/ and artifacts/'?"))
    # the project feature calls the storage classes M3 deletes
    edges += [
        Edge("projfeat", "pclient", "use", S(TODAY, L), tip="_ProjectAccessPreflight calls ProjectFilesClient.project_metadata"),
        Edge("projfeat", "pstore", "use", S(TODAY, L), tip="_ProjectInstructions calls ProjectFileStorage.read_instructions"),
        Edge("projfeat", "unified", "use", S(M, END), S(M, END),
             tip="M3 deletes both classes the project feature calls today; the design does not say how it is re-pointed"),
        Edge("provider", "pctx", "own", S(TODAY, L), tip="builds RoutedFileStorage from the request's project"),
    ]
    # authored: the layout and the policy
    edges += [
        Edge("layout", "pctx", "use", S(L, END), tip="the one place that reads PROJECT_CONTEXT for paths (D-2)"),
        Edge("layout", "classify", "use", S(L, END), tip="classify delegates to the URL syntax helpers until they are absorbed"),
        Edge("layout", "dfs", "use", S(L, END), tip="my_appdata_home()"),
        Edge("home", "pctx", "own", S(TODAY, M), tip="HomePathResolver branches on the project"),
        Edge("home", "classify", "own", S(TODAY, M), tip="HomePathResolver.is_absolute is its own definition"),
        Edge("home", "dfs", "use", S(TODAY, M), tip="my_appdata_home()"),
        Edge("resolver", "policy", "via", S(L), tip="asks V1ReadPolicy.can_read(layout.classify(url))"),
        Edge("promoter", "policy", "via", S(L), S(L), tip="design table: asks the policy; Track C is conditional"),
        Edge("inputh", "policy", "via", S(L), S(L), tip="design table: asks the policy; Track C is conditional"),
    ]
    # authored: storage internals (design, "Problem Statement" and M1-M3)
    edges += [
        Edge("dfs", "routed", "use", S(TODAY, L)), Edge("provider", "routed", "use", S(TODAY, L)),
        Edge("routed", "v1", "use", S(TODAY, L)), Edge("routed", "pstore", "use", S(TODAY, L)),
        Edge("routed", "pctx", "own", S(TODAY, L), tip="URL routing by ProjectContext.contains"),
        Edge("pstore", "pctx", "own", S(TODAY, L), tip="project file storage checks the current project"),
        Edge("pstore", "pclient", "use", S(TODAY, L)),
        Edge("v1", "core_v1", "use", S(TODAY, L)), Edge("pclient", "core_v2", "use", S(TODAY, L)),
        Edge("dfs", "unified", "use", S(M, END)), Edge("provider", "unified", "use", S(M, END)),
        Edge("unified", "core_v1", "use", S(M, END)), Edge("unified", "core_new", "use", S(M, END)),
    ]
    # an edge to a box that is absent in a state is dropped by the renderer; narrow each edge to where both ends exist
    nodes = {n.key: n for n in _nodes()}
    out = []
    for e in edges:
        both = {s for s, _ in STATES if (nodes[e.src].present is None or s in nodes[e.src].present)
                and (nodes[e.dst].present is None or s in nodes[e.dst].present)}
        pres = both if e.present is None else (e.present & both)
        if pres:
            out.append(Edge(e.src, e.dst, e.kind, frozenset(pres), e.question & pres, e.tip))
    return out


def build() -> Arch:
    held = measure()
    return Arch(layers=LAYERS, states=STATES, nodes=_nodes(), edges=_edges(held))


# Flow class name -> architecture box. Classes that map to nothing (the test driver, the HTTP client, state holders)
# are ignored by the check. The three file_transfer classes are one box.
CLASS_TO_NODE = {
    "FileLoaderService": "loader", "FilePrefixHandlers": "loader", "_FileArgumentTransformer": "loader",
    "_WriteFileTool": "tools", "StagedBaseTool": "tools",
    "HomePathResolver": "home", "FileLayout": "layout", "DialFileService": "dfs",
    "RoutedFileStorage": "routed", "UnifiedFileStorage": "unified", "ProjectFileStorage": "pstore",
    "ProjectFilesClient": "pclient", "V1FileStorage": "v1", "V1ReadPolicy": "policy",
    "ProjectContext": "pctx", "project_context": "pctx", "url_classification": "classify", "Access rule": "rule",
}
FLOW_STATE = {"today": TODAY, "b": L, "m": M, "end": END}  # the flow tabs call the layout state "b"
