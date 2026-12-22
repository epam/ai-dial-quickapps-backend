"""Worked example (epic #773): the knowledge map data.

``CONCERNS`` and ``scan`` are MEASURED (regex / ast over src/quickapp). ``FATES`` and ``OWNERS`` are
AUTHORED from docs/designs/unified_file_transfer.md; every entry's note names the PR or the sentence
of the design it rests on. Where the design is silent the fate is a QUESTION, not a guess.

The four states are order-independent: "layout first" goes today -> L -> end, "migration first" goes
today -> M -> end. L = every B-series PR done and no M-series PR; M = the reverse.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from knowledge_map import KEEP, Concern, Fate, NewOwner, Spec, scan, unclassified  # noqa: E402

SRC = Path.cwd() / "src" / "quickapp"

CONCERNS = [
    Concern("project", "Decides whether a path is in a project",
            regex=r"\b(PROJECT_CONTEXT|ProjectContext|current_project_url)\b"),
    Concern("literals", "Hard-codes path literals (files/, projects/, skills/)",
            literals=("files/", "projects/", "skills/", "metadata/files/", "*/files/")),
    Concern("dialpath", "Has its own idea of what a DIAL path is",
            regex=r"\b(classify_url|is_dial_storage_path|is_dial_attachment_path|skill_root_of_file_url|is_appdir_relative)\b"),
    Concern("roots", "Computes roots (home, output, appdata)",
            regex=r"(my_appdata_home|bucket\.get_raw|\bappdata\b|agent_home_dir|artifacts_root|context_root|content_root|resolve_home_dir|\bhome_root\b)"),
    Concern("core", "Calls the Core client directly",
            regex=r"(dial_client\.files|\.files\.(get_metadata|download|upload|delete|copy_to|move_to)|ProjectFilesClient|dial_client\.bucket|\.bucket\.get_raw)"),
]

STATES = [
    ("today", "Today", "T"),
    ("l", "After the layout only (all B-series PRs)", "L"),
    ("m", "After the migration only (all M-series PRs)", "M"),
    ("end", "End: layout and migration both done", "E"),
]

L = ("l", "end")  # a B-series PR gives the concern up: cleared in the layout state and at the end
M = ("m", "end")  # an M-series PR gives it up


def by_layout(note: str) -> Fate:
    return Fate(cleared_in=L, note=note)


def by_migration(note: str) -> Fate:
    return Fate(cleared_in=M, note=note)


def keeps(note: str) -> Fate:
    return Fate(note=note)


def question(note: str) -> Fate:
    return Fate(question=True, note=note)


ALLOW = "in the design's architecture-test allow-list (B7)"
OUT_OF_SCOPE = "ProjectModule features are out of scope of the epic"
TEXT_FOR_MODEL = "model-facing tool text with path examples; the design's literal survey does not list it, B7 would flag it"
DEV_DIAL = "the dev-DIAL upload is a different server by design (out of scope)"
TRACK_C = "Track C (conditional): moves only if lifting C4 is needed first"
B7_DECIDES = "B7 decides for each remaining literal: behind the layout or into the allow-list"
LAZY = "orchestrator_attachment_strategies/lazy_on_demand"

FATES: dict[str, dict[str, Fate]] = {
    "common/folder_context_urls.py": {"literals": question(B7_DECIDES)},
    "common/project_context.py": {"project": keeps(ALLOW), "literals": keeps(ALLOW),
                                  "roots": keeps("pure URL syntax stays in common/")},
    "common/url_classification.py": {"literals": keeps(ALLOW + ", 'until absorbed'"), "dialpath": keeps(ALLOW + ", 'until absorbed'"),
                                     "roots": keeps(ALLOW + ", 'until absorbed'")},
    "config/dial_files.py": {"literals": question(B7_DECIDES), "roots": keeps("agent_home_dir is a config field")},
    "config/tools/deployment.py": {"literals": question(TEXT_FOR_MODEL)},
    "core/application/_request_context.py": {"project": keeps("creates PROJECT_CONTEXT; " + ALLOW)},
    "core/application/app_module.py": {"project": keeps("creates PROJECT_CONTEXT; " + ALLOW)},
    "dial_core_services/attachment_service.py": {
        "project": by_layout("B4: AttachmentService uses output_url / appdata_url and drops PROJECT_CONTEXT"),
        "literals": by_layout("B4"), "roots": by_layout("B4: the appdata root gets one owner"),
        "core": by_layout("B4: the appdata call moves into the layout"),
    },
    "dial_core_services/dial_core_services_module.py": {
        "project": by_migration("M1/M3: the storage provider no longer needs the project"),
        "core": by_migration("M3: ProjectFilesClient is deleted"),
    },
    "dial_core_services/dial_file_promoter.py": {"dialpath": question(TRACK_C), "core": question(TRACK_C)},
    "dial_core_services/dial_file_service.py": {"roots": keeps("provides my_appdata_home(); the layout calls it")},
    "dial_core_services/project_files.py": {"core": by_migration("M3 deletes ProjectFilesClient")},
    "dial_core_services/storage/_routed_file_storage.py": {
        "project": by_migration("M3 deletes RoutedFileStorage"), "literals": by_migration("M3 deletes RoutedFileStorage"),
    },
    "dial_core_services/storage/_v1_file_storage.py": {"core": by_migration("M1/M3: replaced by one storage over /v1")},
    "dial_core_services/storage/project_file_storage.py": {
        "project": by_migration("M3 deletes ProjectFileStorage"), "roots": by_migration("M3"), "core": by_migration("M3"),
    },
    "dial_deployment_tooling/_attachment_resolver.py": {
        "project": by_layout("B5: AttachmentResolver loses its PROJECT_CONTEXT and projects/ branch"),
        "literals": by_layout("B5"), "dialpath": by_layout("B5: takes classify from the layout"),
    },
    "dial_files_tooling/_base_file_tool.py": {"roots": by_layout("B5b: file tools take resolve_read/write from the layout")},
    "dial_files_tooling/_path_argument_transformer.py": {"roots": by_layout("B5: takes resolve_read from the layout")},
    "dial_files_tooling/_tool_configs.py": {"literals": question(TEXT_FOR_MODEL)},
    "internal_tooling/py_interpreter_tooling/handlers/input_file_handler.py": {
        "literals": question(B7_DECIDES), "dialpath": question(TRACK_C),
        "roots": keeps(DEV_DIAL), "core": keeps(DEV_DIAL),
    },
    "mcp_tooling/_mcp_tool.py": {"dialpath": by_layout("B6: dial_url parameters use classify / resolve_read")},
    f"{LAZY}/_attachment_materializer.py": {"dialpath": by_layout("B5")},
    f"{LAZY}/_get_content_keep_policy.py": {"dialpath": by_layout("B5")},
    f"{LAZY}/_get_content_tool.py": {
        "project": by_layout("B5: the get_content tool also reads PROJECT_CONTEXT"),
        "literals": by_layout("B5"), "dialpath": by_layout("B5"),
    },
    f"{LAZY}/_tool_configs.py": {"literals": question(TEXT_FOR_MODEL)},
    "project/_project_access_preflight.py": {"project": keeps(OUT_OF_SCOPE), "core": keeps(OUT_OF_SCOPE)},
    "project/_project_instructions.py": {"project": keeps(OUT_OF_SCOPE)},
    "project/_project_prompt_provider.py": {"project": keeps(OUT_OF_SCOPE), "roots": keeps(OUT_OF_SCOPE)},
    "project/project_module.py": {"project": keeps(OUT_OF_SCOPE)},
    "shared/file_transfer/_file_loader_service.py": {
        "dialpath": question("the design's table 'Consumers after the refactor' does not name FileLoaderService"),
    },
    "shared/home_path/home_path_resolver.py": {
        "project": by_layout("B5b deletes HomePathResolver"), "literals": by_layout("B5b"),
        "dialpath": by_layout("B5b"), "roots": by_layout("B5b: the layout takes the roots"),
    },
    "skills/skill_file_url.py": {
        "literals": question(B7_DECIDES),
        "dialpath": question("B6 stops importing skill_root_of_file_url into mcp_tooling; the helper's own home is not decided"),
    },
    "web_tooling/_web_fetch_tool.py": {"dialpath": by_layout("B5b: web_fetch save_path takes resolve_write from the layout")},
}

OWNERS = [
    NewOwner(
        "shared/file_layout/  (new: FileLayout)",
        "B3a/B3b: one owner of path classification, roots and the project decision",
        {c: {"l": "new", "end": "new"} for c in ("project", "literals", "dialpath", "roots")},
    ),
    NewOwner(
        "one storage over /v1  (new)",
        "M1: replaces V1FileStorage, ProjectFileStorage and RoutedFileStorage; the only holder of the Core client",
        {"core": {"m": "new", "end": "new"}},
    ),
    NewOwner(
        "rule 'current project only, context/ and artifacts/'  (nobody owns it)",
        "Today RoutedFileStorage._route and ProjectFileStorage.__ensure_readable enforce it. M3 deletes them; the "
        "layout that should take it over does not exist yet in the migration-first order.",
        {"project": {"m": "question"}},
    ),
]


def _group(file: str) -> str:
    fates = FATES.get(file, {})
    if any(f.question for f in fates.values()):
        return "open"
    if any(f.cleared_in == M for f in fates.values()):
        return "storage"
    return "consumers" if any(f.cleared_in for f in fates.values()) else "stays"


SPEC = Spec(
    concerns=CONCERNS, states=STATES, fates=FATES, owners=OWNERS, group_of=_group,
    groups=[("consumers", "Consumers: hand the concern to the layout"),
            ("storage", "Storage: replaced by one class in the migration"),
            ("open", "Not decided in the design"),
            ("stays", "Hold it by design")],
)


def measure() -> dict[str, set[str]]:
    """Scan the code and fail loudly if the code grew a cell the spec does not classify."""
    held = scan(CONCERNS, SRC)
    missing = unclassified(SPEC, held)
    if missing:
        raise SystemExit("Unclassified (file, concern) cells - add a fate for each:\n"
                         + "\n".join(f"  {f}: {c}" for f, c in missing))
    stale = [(f, c) for f, per in FATES.items() for c in per if c not in held.get(f, set())]
    if stale:
        raise SystemExit("Spec lists cells the scan no longer finds - remove them:\n"
                         + "\n".join(f"  {f}: {c}" for f, c in stale))
    return held
