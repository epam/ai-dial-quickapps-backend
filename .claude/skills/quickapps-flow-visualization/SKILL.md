---
name: quickapps-flow-visualization
description: Use when the user asks to visualize, draw, "show me" or explain in diagrams how a flow works or how a design doc, PR or refactoring step changes the architecture, or wants to plan or review a task by looking at pictures instead of code. Produces a self-contained HTML page - method-level sequence diagrams (one lane per class, nested package frames, numbered steps with captions), before/after states, an aligned diff of two cases, a PR dependency graph, files touched - and opens it in the browser.
---

# Flow visualization

Turns "how does this work / what will this change" into pictures a person can read instead of
code: who calls whom, in which order, in which module, and what each step does with real data.
The approach was worked out on epic #773 (unified file transfer); that run is the worked example in
`examples/issue773/`. The user improves this skill by editing it - see "Improving this skill".

## What the page contains

Read `reference/visual-contract.md` before building anything: it is the spec of each view (what it
must show, how it is drawn, what makes it unreadable). Short version:

| View | Answers | Source of truth |
|---|---|---|
| **Sequence diagram** (lane per class, nested package frames, numbered arrows, caption per step) | what calls what, in which order, and why | a trace of the real code, or an authored state |
| **Before / after states** (green new, red removed, orange open question) | what the change does to the flow | design doc or PR diff, always relative to "today" |
| **Aligned diff** of two cases | where two cases fork and rejoin | two traces |
| **Metrics table** per state (steps, classes, flagged steps, outside requests) | is it simpler | computed from the diagrams |
| **PR graph** | what depends on what, what shrinks or disappears under each order | the slicing table of the design doc |
| **Files touched** | the blast radius | counted from the code (regex and `ast`), never from a document |
| **Architecture before and after** (layers, components at fixed positions, coloured links, a numbers table) | how the structure changes: who talks to whom, which links go around the layers | today's links measured by a scan of the code; later states authored from the design, each link traced to a PR or a sentence |
| **Alternatives in plain words** (glossary, a card per approach, a scoreboard at each midpoint) | what each way of doing it gives you and costs | the design doc plus the numbers of the views above |

## Ground rules

1. **Say what is traced and what is authored.** A flow recorded from the running code is a fact. A
   target state drawn from a design doc is a claim. The page and your report must say which is which.
   Where the doc is silent, draw an orange **question** row and name what is missing; never fill a gap
   with a guess that looks like a fact.
2. **No payloads.** Traces carry class and method names and an HTTP method plus URL *path*. Never query
   strings, headers, bodies or message text (CODESTYLE.md section 9). Captions use fake scenario data.
3. **Never claim what you did not look at.** You verify a page by screenshot (step 5). Hover, tab
   switching and anything interactive were not seen in a headless screenshot: say so.
4. **Scratch output only.** Everything goes under `docs/temp/flow_viz/<topic>/` (untracked). Do not
   commit pages or traces. Do not edit the user's design doc or code to make a picture work.
5. **Plain words first.** A ticket or PR code (`B3a`, `M1`) is never the only label of anything. Every graph node says in words what the PR does (the code is small and grey), the page has a glossary, and every alternative is described by: the idea in one sentence, the steps in order, what you have after the big step (with numbers), what it buys early, what it costs.
6. **English everywhere in the skill and in the pages it makes** (captions, summaries, verdicts, tab names), like the rest of the repository. Talk to the user in their own language in the chat.

7. **Views must agree, and a script checks it.** A page with two views of one change (flows and architecture) is
   worthless if they tell different stories. Map each flow class to an architecture box (`CLASS_TO_NODE`) and run
   `arch_diagram.check_flow` for every flow and state: a call the flow draws must be a link of the picture of the
   same state, between boxes that exist in it. The build fails otherwise. The reverse is not checked (a flow is one
   scenario, a link means "can happen"), so mark on every box which flows touch it (`flow_badges`: R / W) and say
   in the report which boxes no flow covers. Never explain a missing box by hand: if a reader asks "why is X not in
   the flow", either add a flow that exercises X or show the badge that says it is on no flow.

## Workflow

Work from the repository root. Set the output folder once: `export FLOWVIZ_OUT=docs/temp/flow_viz/<topic>`.

### 0. Settle the question

From the request, decide: which 1-3 **flows** (an entry point and what it ends in) and which **states**
(today only, today vs after a change, two cases side by side, a whole plan). Prefer a flow the change
touches visibly over an exhaustive tour. Ask the user only when the request names no flow and none can
be inferred from the doc or diff. For a design doc, read its problem, proposal and slicing sections. For
a PR, read the diff and list the classes it adds, removes or re-wires, then find the flows that pass
through them (`LSP findReferences`, or `scripts/static_calls.py` for "who can reach this").

### 1. Today's flow: trace it

Write a scenario test, copying `examples/issue773/test_trace_read.py`:

- build the **real** objects of the flow (a mock stops the trace at the mock) and mock only the network
  (`pytest-httpx`);
- run the entry point inside `with Tracer() as t:`, **assert the result** (a trace of a broken scenario
  is worthless), then `t.trace.save(OUT / "<name>.json")`;
- call `tracer.configure(internal=..., external=...)` if the package is not `quickapp`.

Run: `PYDANTIC_V2=True poetry run pytest <test file> -s -p no:cacheprovider -q`. Keep the test next to
the output, not in `src/tests` (it is a drawing aid, not a regression test).
If no deterministic scenario exists (needs live infrastructure), author "today" by reading the code
and label the whole page *authored, not traced*.

### 2. Other states: author them

Build rows with the helpers in `examples/issue773/build_plan_page.py` (`idx`, `remove`, `N`, `core`) on
a deep copy of today's rows, then `finalize()`:

- `remove(rows, "Class.method")` marks a call and its subtree **removed** (red);
- `N(depth, src, dst, label, pkg, ...)` inserts a **new** call (green); `status="question"` plus a
  `note` marks an open question (orange);
- statuses are always relative to today, so one flow can show *today / after B / after M / end state*;
- for a PR review, trace the same scenario on the base and on the head (`git worktree add`, never
  switch the user's working tree) and use `aligned_diff` instead of authoring.

### 3. Captions

One entry per step in a `CAPTIONS` dict, keyed `"Class.method"`, passed to `render.configure(captions=...)`.
This is the part a tool cannot do: say what the step does **with this scenario's data**, one or two
sentences, at most ~170 characters, concrete values (`path = file:text::projects/b/...`), and what
happens on the other branch when that is the point. Steps without a caption fall back to the first line
of the method's docstring (grey); a missing description is better than an invented one.

### 4. Build the page

Copy `examples/issue773/build_flows_page.py` (traced flows plus aligned diff) or
`build_plan_page.py` (states, PR graph, metrics, files touched, open questions). Configure
`render.configure(noise=..., keep_leaf=..., highlight=..., highlight_label=...)`:

- `noise`: helper methods that clutter the flow (cache keys, URL normalisers, properties);
- `highlight`: the rule for the yellow band - the steps the task is about (here: "asks whether a path
  is in a project"). Count them in the metrics; a number the reader can compare is the point;
- the PR graph needs the slicing table's dependencies as `(a, b)` edges (`scripts/dag.py`); give every node a plain-language title;
- for any change to structure (new class, deleted class, moved responsibility) add the architecture view: copy
  `examples/issue773/architecture_spec.py` (layers, boxes with fixed columns, edges), measure today's consumer links
  with a regex scan, derive later states from authored per-file fates (`examples/issue773/knowledge_spec.py`;
  `measure()` fails on a missing or stale fate) and put the PR or design sentence in each `tip`; where the design is
  silent the link or box is a question;
- "files touched" comes from `scripts/files_touched.py` patterns over the code, never copied from a doc.

### 5. Verify by looking

Render a screenshot and read the PNG; fix and repeat until it is legible. Windows (Git Bash):

```bash
"/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" --headless=new --disable-gpu \
  --hide-scrollbars --window-size=2000,1250 --screenshot="$(pwd -W)\\shot.png" \
  "file:///$(pwd -W | tr '\\' '/')/page.html#<pane-id>-short"
```

(Chrome at `/c/Program Files/Google/Chrome/Application/chrome.exe`; elsewhere `google-chrome` or
`chromium` with the same flags.) `#<pane>-short` / `#<pane>-full` selects the tab and detail level.
Check: no overlapping or clipped text, captions fit in three lines, every arrow's caption is in its own
row, lanes are not cut, statuses are visible, dark theme is not required but colours come from CSS
variables. Delete the screenshots afterwards.

### 6. Open it and report

`start "" page.html` (Windows; `open` on macOS, `xdg-open` on Linux). Then tell the user, briefly:

- what the page shows and where the file is;
- the findings that the numbers and the orange rows give (this is the value; lead with them);
- which parts are traced and which authored, and anything you could not verify;
- the decision or question the picture raises.

Do not paste the diagram's content into the chat; the page is the artifact.

## Gotchas (learned the hard way)

- **Scenario tests: import order.** `quickapp.common.project_context` must be imported before
  `quickapp.config.application`, otherwise a circular import fails collection. Mirror the import order of
  the existing unit test you copy from.
- **`sys.monitoring`:** `PY_UNWIND` events cannot return `DISABLE` (a callback that tries it is removed).
  Only one `Tracer` at a time. Resuming a coroutine uses `sys._getframe`, verified on Python 3.13 only.
- **Mocks cut the trace.** The classic unit-test style (every collaborator mocked) gives a one-class flow.
- **Lambdas and comprehensions** are not recorded; their calls are attributed to the enclosing function.
- **The LSP tool of a Claude session may not find `pyright-langserver`** (it is in `.venv/Scripts`, not on
  its PATH), and pyright does not implement `goToImplementation`. `scripts/static_calls.py` starts the
  server itself and finds overriding methods by base-class name (a heuristic: it over-approximates
  dependency injection, so a router can look recursive). Use it for "who can reach X", not for a flow.
- **HTML ids vs URL hash:** a section whose id equals the hash makes the browser scroll on load. Panes
  are `pane-<id>`; keep that.
- **SVG text:** strike-through plus a halo stroke is unreadable; removed steps are red with a leading "-".
- **Mermaid was tried first and dropped:** no nested package frames, no control over lane order, class
  diagrams turn into tangles. Do not go back without a reason that fixes those.
- **Wide diagrams:** the full-detail view can be wider than a screen; it scrolls horizontally. Take
  screenshots at width 2000 or more.
- **Windows:** `start "" file` (the empty title is required); run Python tests with `PYDANTIC_V2=True`.

## Improving this skill

The user will refine this skill after real use. Where to change what:

| To change | Edit |
|---|---|
| what a view must show, or how a status looks | `reference/visual-contract.md` (the spec), then `scripts/render.py` |
| colours, fonts, hover, dark theme | the `CSS` constant in `scripts/render.py` |
| lane order, package frames, row height, caption width | `LANE_W`, `ROW_H`, `CAP_W`, `sequence_svg` in `scripts/render.py` |
| what the Short level hides | `flatten` in `scripts/render.py`, and `noise` / `keep_leaf` per task |
| the aligned diff | `aligned_diff` in `scripts/render.py` |
| what the tracer records | `scripts/tracer.py` (`configure`, `_classify`) |
| the PR graph layout | `scripts/dag.py` |
| how files touched are counted | `scripts/files_touched.py` |
| the architecture view (layers, boxes, link colours, hover) | `scripts/arch_diagram.py`; the data in `examples/issue773/architecture_spec.py` |
| the per-file fates the architecture data is derived from | `scripts/knowledge_map.py` (scan and statuses), `examples/issue773/knowledge_spec.py` |
| the process, rules, gotchas | this file |

After a change: rerun the worked example end to end (`pytest examples/issue773` then both
`build_*_page.py`), compare against the screenshot checklist in step 5, and add a line to the changelog.

**Backlog (ideas, not done):** group steps into named phases on the diagram; draft captions with a model
and let the user edit; a script that traces a scenario on base and head of a PR in a worktree and builds
the diff page; export a PNG or a Mermaid text of the short view for a PR description; a drift guard that
fails when a traced flow no longer matches its committed diagram; draw `asyncio.gather` branches as
parallel; check authored target states against the code once the change is implemented.

**Changelog**

| Date | Change |
|---|---|
| 2026-12-21 | First version, from the epic #773 session (file transfer): tracer, renderer, aligned diff, PR graph, files touched, worked example. |
| 2026-12-21 | Everything in the skill is English: docs, code, page UI strings, captions and the worked example. |
| 2026-12-22 | Knowledge map view (`scripts/knowledge_map.py`) and the 'plain words first' rule: alternatives are described, not just named; graph nodes carry plain titles. |
| 2026-12-23 | Architecture before/after view (`scripts/arch_diagram.py`) replaces the knowledge map, which readers found unclear; the plan page's numbers now come from it. |
| 2026-12-23 | Consistency between views: `check_flow` fails the build when a flow calls something the architecture picture has no link for; boxes carry R / W badges for the flows that touch them (ground rule 7). |
