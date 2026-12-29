---
paths:
  - "src/tests/component_tests/**"
---

# Component Testing

The real app (`AppFactory`, lifespan, streaming) against recorded DIAL Core traffic. Part of `make test`:
no network, no secrets. Design: `docs/designs/testing_pipeline/part1_component_tests.md`. Layout and
commands: `src/tests/component_tests/README.md`.

## Writing a test

- Add a function taking the `component` fixture to `cases/<area>/test_<suite>.py`. Its recordings land in
  `cases/<area>/test_<suite>/<test name>/`.
- Take an app config from `apps.py` (e.g. `INVENTORY`) or add one there; `component.chat(config, "message")`
  (or a list of messages) returns an `AppResponse`.
- Assert with plain `assert` on `response.ok`, `response.calls_of(name, **args)` and `response.content`.
  Use dirty-equals (`IsList(..., check_order=False)`, `IsPartialDict`) for unordered or partial matches.
  No custom matcher DSL.
- An MCP toolset takes the test server itself: `mcp_toolset("inventory", inventory_mcp)` (servers live in
  `tests/test_servers/mcp/`). `component.chat` starts it once per session and swaps in its live URL. Its traffic
  is never recorded.

## Recording

- `make test_component_record TEST=<-k expr>` records against `DIAL_URL`/`DIAL_API_KEY` from `.env`. Files are
  replaced only when the test passes.
- Before committing, read `summary.md` and the cassette diff, and search the cassette for real hosts and
  bucket IDs. The recorder refuses only the `DIAL_URL` host and the API key.

## Rules

- Never hand-edit a cassette; re-record.
- Prompts and tool descriptions are not in the replay key: a prompt change still replays, while a new LLM
  call or a different tool flow fails with "re-record this case".
- Replay compares each LLM request with the recorded one by structure (roles, tool calls, tools list): a
  new or missing tool or message fails with "LLM request #N changed".
- Cross-module flows belong here; branch logic belongs in unit tests.
- App settings from a local `.env` are removed for every case (`harness/local_env.py`). A case asks for
  other settings with `@pytest.mark.app_env(NAME="value")`, not `monkeypatch.setenv`.
- Time is frozen (`_FROZEN_NOW` in `conftest.py`).
