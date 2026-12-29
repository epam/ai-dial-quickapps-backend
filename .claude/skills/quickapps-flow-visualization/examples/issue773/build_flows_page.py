"""Worked example (epic #773): the flow page for traced flows, with an aligned diff of two of them.

Run from the repository root after the trace tests have written their JSON::

    python .claude/skills/quickapps-flow-visualization/examples/issue773/build_flows_page.py

Pattern to copy for any "show me how this flow works / how two cases differ" request.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import render as rv  # noqa: E402
from captions import CAPTIONS  # noqa: E402

rv.configure(
    captions=CAPTIONS,
    noise={"canonical_url", "_get_file_key_by_url", "headers", "split_relative_segments",
           "content_root", "context_root", "artifacts_root"},
    keep_leaf={"classify_url"},
    highlight=lambda r: r.dst in {"project_context", "ProjectContext"} and r.src not in {"project_context", "ProjectContext"},
    highlight_label="asks whether a path is in a project",
    boundary_caption="Request to DIAL Core: the flow leaves QuickApps here.",
)

SUMMARY = {
    "read-project": (
        "The model passed <code>file:text::projects/b/My Project/files/context/notes.md</code>. "
        "Read top to bottom: an arrow is a method call, the number is the order, a yellow row is a place where the "
        "code finds out whether the path belongs to the project."
    ),
    "read-plain": (
        "The same argument, but the path is <code>files/bucket/notes.md</code> and the chat is outside a project. "
        "The router hands the request straight to the v1 storage: it asks for the metadata (size), then the content."
    ),
    "write-project": (
        "The model called <code>write_file(path='notes.md', content='hello')</code> in a project chat. "
        "The file has to land in the project's <code>artifacts/</code>. The question 'is this a project?' is asked "
        "twice, both times inside the code that computes the path."
    ),
}


def main() -> None:
    a, b = rv.load_rows("in_project"), rv.load_rows("no_project")
    fork = next(i for i, (x, y) in enumerate(zip(a, b)) if x.key != y.key)
    verdict = (
        f"<b>Common start: steps 1-{fork}.</b> Argument parsing, the cache, URL classification and the file service "
        f"behave the same. <b>The fork is at step {fork + 1}</b>, inside <code>RoutedFileStorage</code>: the address "
        f"starts with <code>projects/</code> or it does not. After that there are two different paths, which rejoin "
        f"at the write to the cache."
    )
    panes = [
        ("read-project", "file: in a project", rv.scenario_pane("in_project", SUMMARY["read-project"])),
        ("read-plain", "file: outside a project", rv.scenario_pane("no_project", SUMMARY["read-plain"])),
        ("write-project", "Write in a project", rv.scenario_pane("write_in_project", SUMMARY["write-project"])),
        ("diff", "How they differ",
         "<h2>How 'in a project' and 'outside a project' differ</h2>"
         + rv.aligned_diff(a, b, ("In a project", "Outside a project"), verdict)),
    ]
    print("wrote", rv.write("flows.html", rv.build_page("File flow", panes, "File flow: what calls what")))


if __name__ == "__main__":
    main()
