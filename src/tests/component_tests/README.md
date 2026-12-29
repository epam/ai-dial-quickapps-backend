# Component tests

Deterministic tests of the whole app (real `AppFactory`, lifespan, streaming) with DIAL Core
traffic recorded once and replayed. They run in `make test` with no network and no secrets.
Design: [`docs/designs/testing_pipeline/part1_component_tests.md`](../../../docs/designs/testing_pipeline/part1_component_tests.md).

## Layout

```
component_tests/
  conftest.py            # `component` fixture, frozen time, MCP test servers
  apps.py                # preconfigured app configs (e.g. INVENTORY)
  harness/               # recorder, app client, summaries, local servers
  cases/<area>/
    test_<suite>.py      # the tests; one area folder can hold several suites
    test_<suite>/        # recorded artefacts of this module's tests
      <test name>/       # everything recorded for one test, committed with it
        cassette.yaml    #   Core traffic replayed by the test
        summary.md       #   readable flow: messages sent, model replies, tool calls
```

Add a test to an existing `test_<suite>.py`, add a new module to an area folder, or create a new
area folder (with an `__init__.py`). The artefact folders appear on the first recording.

## How it works

- `component` fixture (`conftest.py`): builds the app, records or replays all Core traffic of the
  test into its case folder.
- Local MCP test servers (`src/tests/test_servers/mcp/`, shared with the integration tests) run
  live (`src/tests/test_servers/live.py`), each started once per session, and are never recorded.
  An app config passes the server itself, `mcp_toolset("inventory", inventory_mcp)`; `component.chat`
  swaps in its live URL.
- Replay matches LLM calls by deployment + first user message + `tool_call_id`, and other calls
  by method + path. Prompts and tool descriptions are never part of the key.
- Replay also checks that each LLM request has the recorded structure: message roles, tool calls
  and the tools list. The recorded answer would otherwise hide a request that changed. Text is not
  compared, so a prompt change still passes.

## Environment

The app under test ignores app settings from your local `.env`, whichever way they arrive (the
Makefile exports `.env`, pytest-env loads it, or the shell has them): the `component` fixture
removes them (`harness/local_env.py`), so a local run behaves like CI. A recording keeps only
`DIAL_URL` and `DIAL_API_KEY`.

A case that needs other app settings asks for them with a marker; the fixture sets them before the
app is built, so they apply to everything, in recording and replay alike:

```python
@pytest.mark.app_env(ENABLE_PREVIEW_FEATURES="false")
def test_works_without_preview(component): ...
```

Markers on the module (`pytestmark`), class and test merge, the closest wins; an unknown name fails.
Don't use `monkeypatch.setenv` for app settings: the app is already built when the test body runs.

## Commands

| Task | Command |
|---|---|
| Replay (CI) | `make test` (with unit tests) or `make test_component [TEST=<-k expression>]` |
| Record / re-record a case | `make test_component_record TEST=<test name or -k expression>` (uses `DIAL_URL`/`DIAL_API_KEY` from `.env`) |
| Regenerate readable summaries | `make test_component_summaries` (no network) |

A recording is committed only if the test passes, so a transient model error never overwrites a
good cassette. Before committing, read `summary.md` and the cassette diff, and search the cassette for real
hosts and bucket IDs: the recorder itself refuses only the `DIAL_URL` host and the API key.

## When a test fails

- *"re-record this case"*: the flow changed (a new LLM call, different tools). Re-record.
- *"LLM request #N changed"*: the app sent the LLM a different structure (messages, new or missing
  tools). Fix the code, or re-record if the change is intended and say why in the PR.

## Reading a recording

`summary.md` in the case folder is a readable summary of the recorded flow: every request to Core in
order and, for each LLM call, the messages sent (only the new ones after the first call), the model's
answer and the tools it called. Long texts are folded; click to see them in full. It is written on every recording and
committed with the cassette. It does not show headers, so it cannot prove that a cassette is clean.
