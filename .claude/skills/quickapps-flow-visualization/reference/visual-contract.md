# Visual contract

What every page made by this skill must show and how. It is the spec the user edits when something
looks wrong; `scripts/render.py` implements it. A picture that breaks a rule here is a bug.

## Principles

1. **Order first.** A reader must see the sequence of calls at a glance. Time flows top to bottom; every
   call has a number; nothing is laid out by a graph algorithm that could reorder it.
2. **Classes and methods, not boxes of prose.** A lane is a class (or a module of functions, drawn
   dashed). The method name is on the arrow. If a reader cannot say "class X called method m of class Y",
   the diagram has failed.
3. **Modules are outlined.** Lanes are grouped in package frames that nest (`shared` contains
   `file_transfer`). Never flatten a path into one name (`shared_file_transfer`). Lanes of one package
   are adjacent so frames are contiguous.
4. **The description sits in the same row as the arrow.** Joined by a dotted leader and the same number
   badge; the row lights up on hover. A separate legend or table far away is not enough (it was tried:
   readers could not match step to text).
5. **Tell the truth about provenance.** Traced = fact. Authored = claim. Question = missing decision.

## Sequence diagram

| Element | Rule |
|---|---|
| Lane | One per class; header = class name split on a camel-case or underscore boundary into at most two lines; module functions have a dashed header and the line "module functions". |
| Frame | Outer frame = first path segment of the package (`shared`), inner dashed frame = second (`file_transfer`). Labels sit at the top left. |
| Caller lane | The scenario's driver ("caller") at the far left, outside any frame. |
| Arrow | From caller to callee, labelled `N method()` above the line; self-calls are a small loop. A request to the outside system ends in its lane and its label (method and URL path) extends to the left so it never reaches the caption column. |
| Activation bar | On the callee's lifeline from the call to the end of its subtree: shows what is "in progress". |
| Row | Fixed height; zebra background; the highlighted rule paints the row yellow. |
| Caption | In the right column: number badge, then up to three lines (about 66 characters each). Blue = written by hand, grey = first line of the docstring, orange = open question, grey for removed steps. |
| Leader | Dotted line from the arrow's end to the caption. |
| Hover | The row background, the arrow and the leader switch to the accent colour. |
| Detail | A toggle: **Short** hides self-calls and leaf calls to module functions (except `keep_leaf`); **Full** shows them. Numbers are renumbered per level. |

### Status colours (relative to "today")

| Status | Meaning | Look |
|---|---|---|
| (none) | present today and after | black arrow, blue bar |
| `new` | appears after the change | green row, green arrow, `+` before the method |
| `removed` | exists today, gone after | red row, red dashed arrow, `-` before the method, no number (badge "-"), grey caption |
| `question` | the doc does not decide it | orange row, orange arrow; its caption states what is missing |

A lane that exists only through removed steps gets a red dashed header; one that exists only through new
steps a green header. A legend is printed above any diagram that has statuses.

## Aligned diff

Two traces aligned by sequence. Above: a one-paragraph **verdict** (where they share a start, where
they fork, what differs, where they rejoin), written by the author of the page. Below: identical stretches
collapsed to one line ("Same: steps 1-8", expandable), and each fork as two columns of numbered steps
with captions.

## Metrics table

One table per flow: rows = steps, classes, flagged steps (`highlight`), requests to the outside system;
columns = the states. A cell shows the number and, when it differs from today, the old one in brackets;
better is green, worse is orange. Never show a number that is not computed from the diagrams.

## PR graph

Columns by dependency depth, edges are "depends on" with transitive edges removed, a source node stands
next to its first dependant, orange = the PR gets smaller, red struck = the PR disappears. One graph per
alternative, one short sentence under each saying what changes. Done PRs are not drawn.

## Architecture before and after

Answers "how does the structure change": which classes there are, who talks to whom, and which links go around the layers.
Components sit in rows (layers: consumers, path layer, path primitives, file service, storage, the server) and **keep the
same x/y in every picture**, so the reader compares by position. Calls go down. One picture per state: before, after (shown
first, stacked), then each intermediate state.

| Element | Meaning |
|---|---|
| green box | exists in this state but not today |
| red dashed box | exists in this state, gone at the end |
| orange dashed box | a duty nobody owns (a gap) |
| grey line | a normal call to the next layer |
| amber line | the caller answers a path question itself (reads the request's project, classifies a URL) |
| red line | the caller goes around the layers to the Core client |
| blue line | the caller asks the new layer |
| orange dashed line | the design does not say whether the link stays |

Rules: draw edges behind boxes (a red edge visibly passes the layers it skips); spread edge ends over the box width, ordered
by the other end, so the lines fan out instead of meeting in a point; hovering a box dims everything not linked to it; every
box and link has a tooltip (file paths, the PR or sentence it rests on). A table under the pictures gives the numbers per
state, computed from the same data (readers of the shared context, consumers that decide themselves, bypass consumers,
classes in a layer, undecided links); better than today is green, worse orange. "Today" links come from a scan of the code;
later states are authored, and the page says so. The knowledge map (file x concern, dots per state) was tried first and
dropped: readers could not tell what the dots meant. Prefer this view.

**Flow badges.** A small letter above a box (R, W: the flows of the same state that touch it) says which flow shows that box. A box without a
badge is on no flow; say so. The state keys of the flow tabs and of the pictures are mapped once (`FLOW_STATE`), and the build checks that
every call of every flow is a link of the picture of the same state.

## Alternatives in plain words

When the page compares ways of doing the work, each alternative is a card with: the idea in one sentence; the steps in order,
each in words (the PR codes in brackets); "after the big step" with numbers; **buys early** (green edge); **costs** (orange edge).
A glossary above explains every code and series. Below the cards, a scoreboard of the midpoint of each alternative (rows = the
measures, columns = today / midpoint A / midpoint B / end; better than today green, worse orange). PR graph nodes show the plain
title in bold and the code small and grey, so the graph can be read without the glossary.

## Files touched

A table: what (symbol or literal pattern) x number of files in the code x number in the tests; each
number expands to the list. Counted from the code at build time.

## Open questions

Orange boxes, each: the question in one sentence, where in the diagrams it shows, why it matters, what
decides it. A question that blocks a step says which.

## Page

Self-contained HTML (inline CSS, SVG and a few lines of JS; no network, no libraries). Light and dark
theme through CSS variables. Tabs: the first pane opens by default; the URL hash `#<pane>-<short|full>`
selects pane and detail level. Written in English.
