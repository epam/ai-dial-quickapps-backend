# Design: Testing Pipeline, Part 1: Component Tests (Record/Replay)

- **Status:** Approved
- **Issue:** [I#864](https://github.com/epam/ai-dial-quickapps-backend/issues/864)
- **Dependencies:**
  - None
- **Related:** [Part 2: Contract and Eval Stages](part2_contract_and_eval.md) (draft)

## Problem Statement

The integration suite (`src/tests/integration_tests/`, 38 cases) mixes two questions: *does our code work* and *does
model X behave well*. As a result it is slow, flaky, red on CI and expensive to maintain.

| Symptom | Root cause |
|---|---|
| Flaky | The orchestrator LLM runs **live** on every run (GPT-5 at temperature 1). A test passes only if 3/3 runs pass, judged by embedding similarity to hand-written answers, some of them real-world facts (weather, sports, GDP). |
| Cache misses | Only tool deployments (RAG, image, search) are cached. The cache key is text written by the live LLM, matched fuzzily (cosine ≥ 0.7). A miss surfaces as a proxy 500, which cascades into unrelated failures. One matrix model (`gemini-3.5-flash`) has no cache at all. |
| Red on CI | The manual workflow runs sequentially (20–46 min) against a shared dev Core. The last 10 runs failed or were cancelled. There is a Hugging Face model download race and a heavy `torch` install. |
| Tests real code poorly | `TestApp` keeps its own DI module list, now 8 modules behind `AppFactory`. The lifespan never runs, and everything is non-streaming. |
| Hard to maintain | Every new model adds more alternative-answer lists. Strict "unexpected tool" checks fail whenever a model calls a globally enabled tool. A single shared stateful MCP/REST server is used across workers. |

There is no deterministic, network-free test of the app's cross-module flows, so no integration test gates PRs today.

This part adds that test: the **component stage**. The question *does model X behave well* and drift of the Core API
are covered by [Part 2](part2_contract_and_eval.md).

## Design Goals

- A deterministic stage that gates every PR: no secrets, no network, under about 5 minutes. A flake means a harness bug.
- No hand-written stubs of DIAL Core. Responses are recorded from real Core and replayed.
- Writing a test case is cheap: describe the scenario, record once, review, commit.
- Changes to prompts and requests show up as readable diffs, not as cache misses.

---

## Use Cases

### UC-1: Add a test case

**Trigger:** A developer writes a test (app config, user messages, intent asserts) and runs `make test_component_record TEST=…`.\
**Behavior:** The case runs against real dev Core. Every Core HTTP exchange is saved to a cassette, with a readable `summary.md`.\
**Outcome:** The developer reads `summary.md`; if the result is what they expect, they commit the case folder. That result is the expected one. CI replays the case offline.

### UC-2: A prompt or request changes

**Trigger:** A PR changes the system prompt or a tool description.\
**Behavior:** Replay still matches, because matching never uses our prompts or tool definitions. The request-structure check (Section 3) compares only roles, tool calls and tool names, so it passes. The cassette's prompt/tool-schema hash differs, so the case is marked stale (the staleness hash is a follow-up PR, see Migration).\
**Outcome:** The test passes, and the case appears in the CI "stale cassettes" summary. The author re-records the affected cases (Section 6) or leaves them stale knowingly. If the change also alters the request structure, replay fails with "LLM request #N changed", and the author fixes the code or re-records, explaining why in the PR.

### UC-3: The flow changes

**Trigger:** A PR changes our code so that the app sends a different sequence of Core requests: an extra LLM call, a new file upload, a different tool invoked by our code. In replay the model's choices come from the cassette, so only our code can change the flow; a model that behaves differently between live runs only matters when recording (UC-1).\
**Behavior:** The recorder detects a missing interaction or unconsumed turns.\
**Outcome:** The test fails with "re-record this case". The author re-records in the same PR.

### UC-4: An error path

**Trigger:** A test needs a 429 from the LLM on the second call, or a stream that breaks mid-way.\
**Behavior:** A helper overrides one recorded interaction on top of a normal cassette.\
**Outcome:** The error path is tested on real recorded traffic, without a stub server.

---

## Proposed Design

### 1. The component stage

| When | Blocking | Proves | Talks to |
|---|---|---|---|
| every PR, inside `make test` | yes | our code: DI wiring, orchestrator loop, tool adapters, streaming, error flows | cassettes plus local MCP/REST test servers |

Existing mock-based unit tests (`src/tests/unit_tests/`) are unchanged. Component tests own **cross-module flows,
streaming and errors only**. Logic that depends on individual branches stays in unit tests.

### 2. Harness

- **What:** `src/tests/component_tests/`, added to `PYTEST_UNIT` so the shared PR workflow (`make test`) runs it. Dev and test dependencies only.
- **App under test:** the real `AppFactory`. Each test gets a fresh app, `TestClient` is used as a context manager (so the lifespan runs), and requests stream.
  - `CoreHttpPool` is a singleton closed in the lifespan, which is why each test gets a fresh app.
  - An `AppFactory.create(overrides: list[Module])` hook is added only when a case needs to replace a module. Beware: `@multiprovider` bindings append rather than replace.
- **Caller identity:** the test client calls the app the way Core does, with `Api-Key` (the `.env` key when recording, a dummy in replay). See OQ-1 for user identity.
- **Live local servers:** our MCP (FastMCP, streamable HTTP) and REST test servers run in-process on a free port and are never recorded. The MCP server is shared with the integration tests (`src/tests/test_servers/mcp/`).
  - MCP toolsets point **directly** at the local MCP server, not at Core's MCP proxy. MCP through Core's proxy is covered by Part 2.
- **Determinism:** `TimeProvider` is frozen, UUID generation is seeded, and our own recovery and stream retries stay on.
- **SDK retries:** `ORCHESTRATOR_AZURE_CLIENT` and `DEPLOYMENT_AZURE_CLIENT` use `max_retries=0` in replay, so a miss fails at once. Error-path cases switch the production retry count back on with zero backoff (the sleep is patched), and the override supplies a 429 followed by a success, so they stay fast.
- **Preview features:** on by default, plus one smoke test with preview features off (`monkeypatch.setenv` before the app is built, because the env variable drives both module selection and the config validators).

### 3. Record/replay

- **Mechanism:** VCR.py at the httpx level. It catches every httpx client, including the ones that create their own `AsyncClient`. Requests to the registered local test servers pass through live. The prototype on this branch confirmed that streaming SSE replays through the openai and aidial-sdk clients and that the `tool_call_id` context reaches the requests. Fallback, if VCR stops fitting: a recording reverse proxy at `DIAL_URL`.
- **What is recorded:** all Core traffic (completions for the orchestrator and for deployment tools, files, skills, code interpreter). Binary bodies are stored as side files.
- **Keep only on pass:** a recording replaces the committed case files only when the test passed, so a transient model error never overwrites a good cassette.
- **Scrubbing (at record time):** cassettes are committed to a public repo, so before writing:
  - the Core host is replaced with the placeholder `http://core`, and replay serves that placeholder;
  - local test-server ports never reach the cassette (that traffic is live); if a recorded LLM turn carries a `localhost:<port>` link, `<port>` is swapped for the live port on replay;
  - bucket and user IDs are masked with stable placeholders that keep the bucket's **role** (`<user-bucket>`, `<app-bucket>`, `<project-bucket>`), so a case can still assert that a file went to the right bucket (OQ-1);
  - headers are dropped except for an allowlist (`content-type`, the internal `x-recorded-tool-call-id`);
  - URLs go through `common.url_sanitization.sanitize_url`, and the same sanitising is applied to live requests **before matching**.

  A CI check scans every cassette (URIs, headers, bodies, side files) against **allowlists**, so CI needs no secrets: hosts (`core`, `localhost`), headers, and bucket-shaped segments (the path segment after `files/`, and the `bucket`/`appdata` values from `/v1/bucket`) that must be placeholders.
- **Matching (playback):**

  | Request | Match on |
  |---|---|
  | `…/chat/completions` | deployment + **thread fingerprint** (a hash of the first user message only) + the **current `tool_call_id`** (empty for the root conversation; set for `run_task` sub-agents and deployment tools). Never the system prompt or tool definitions |
  | anything else | method + path with only generated segments masked (UUIDs, timestamps) + the **current `tool_call_id`**. File names stay in the key |

  - **`tool_call_id` context (small production change):** a `ContextVar` in `common/`, set by `StagedBaseTool` around **every tool run** (model calls, hooks, synthetic calls); each parallel call runs in its own task, so it sees its own ID. Every HTTP request made during a tool call then carries which call caused it. The IDs come from replayed LLM output, so they are stable.
  - Requests with the same key are played **once, in order**. Two requests *in flight at the same time* with the same key and different recorded responses are **ambiguous** and fail loudly.
  - Apart from the first user message, request bodies are not used for matching; they go to the structure check below. Code that rewrites the first user message (attachment injection, skill invocation, hooks, `run_task` task text) causes a **flow change**: "re-record", not a structure diff.
- **Request structure:** on replay, each LLM request is compared with the recorded one it matched: message roles and order, tool-call names, and the set of tool names. The recorded answer would otherwise hide a request that changed (a lost tool result, a missing synthetic pair, a tool leaking into the list). Text is not compared, so a wording change still passes. A difference fails with "LLM request #N changed: …"; the author fixes the code or re-records. No separate snapshot file: the cassette is the expected value.
- **Summary:** `summary.md` in the case folder, generated from the cassette on recording: every Core request in order and, per LLM call, the messages sent, the model's reply and the tools it called. Reviewers read it instead of the cassette.
- **Staleness:** each recorded completion call stores a hash of its system prompt and tool schemas. On replay, a differing hash marks the case **stale**: it still passes, and a "stale cassettes" summary goes to the CI job summary. This is the only signal for a pure wording change.
- **Errors:** a cassette override helper, e.g. `cassette.fail(deployment=…, call=2, status=429)` or `cassette.stream_cut(after_chunks=3)`. Error body shapes come from `src/tests/sample_apps/error_injection_app`.
- **Recording** is a developer-only step (`make test_component_record`), which needs dev Core and secrets. CI only replays; a missing cassette fails with "record this case".
- **Model families:** one default recording model. Family-specific tests (temperature rules, Claude thinking blocks, Gemini quirks) assert only the *request shape*; provider acceptance belongs to Part 2.

### 4. Test cases

```
component_tests/
  conftest.py, harness/
  cases/<area>/
    test_<suite>.py          # the tests; an area can hold several suites
    test_<suite>/            # recorded artefacts, grouped by suite
      <case>/                # everything recorded for one test
        cassette.yaml  summary.md
```

- A case is a Python test function using the `component` fixture; its name is the case folder name, under a folder named after its module.
- Asserts are plain pytest `assert`s over `AppResponse` accessors (`ok`, `calls_of(name, **args)`), with dirty-equals (`IsList(check_order=False)`, `IsPartialDict`) for partial and unordered comparisons. No custom matcher DSL.
- Only current features and config shapes get cases. Not covered: deprecated config aliases, Usage Statistics, behaviour specific to the v1 files API, py-interpreter, DIAL prompt skills.
- The request structure is checked for every case. Intent asserts guard the scenario's purpose when a case is later re-recorded without a close look.

### 5. Flaky quarantine

A `@pytest.mark.quarantine` marker excluded from the PR run, a linked issue, and a 2-week fix-or-delete deadline.
Because replay is deterministic, a flake is treated as a harness bug and never retried.

### 6. Changes to model-facing text

Replay proves our code, not how the model reacts. A change to a system prompt, tool description or predefined config
is **visible** (the stale-cassettes summary, plus a structure failure if the request structure changes), but its **effect** on the model is not.

- **Re-record the affected cases** in the same PR: one live run per case. The intent asserts check the new behaviour, and the `summary.md` diff shows it to the reviewer. A checkbox in the PR template asks for it, and the stale summary shows what was skipped.
- Measuring the effect across models is Part 2 (eval stage).

### 7. Alternatives considered

| Alternative | Why not |
|---|---|
| Fix the current fuzzy cache | The key is text written by a live LLM. Any matching on it misses when the model rewords, and it never covers the orchestrator LLM. |
| Hand-written fake DIAL Core | About 12 endpoint families of hand-written behaviour (errors, ETags, consent) to maintain, and it drifts from real Core. Recording gives real responses with only generic code. |
| Real Core in Docker plus a scripted model | 30–60 s startup, Docker in the PR job, Core config to maintain. |
| Recording reverse proxy at `DIAL_URL` | Viable fallback. VCR at the httpx level needs less code and also catches self-built httpx clients without rerouting them. |
| Scripted LLM written by hand per test | Deterministic, but every case needs hand-written turns. Recording produces them, and they can still be edited for error cases. |
| Custom matcher DSL (`expect(x).to(...)`) | RSpec-style, not idiomatic Python; loses pytest's assertion diffs. Plain `assert` plus dirty-equals is enough. |
| Separate `snapshot.yaml` of the request structure | Duplicates the cassette, which already holds every request, and adds a file, an update command and diffs to review. |
| Comparing the full request body with the recording | Also catches wording changes, but every prompt, skill or tool-result edit then needs a live re-record of every case it touches. |

---

## Out of Scope

- **Contract and eval stages, retiring the old suite:** [Part 2](part2_contract_and_eval.md).
- **MCP through Core's proxy (`dial-mcp`, `dial-app` over MCP):** the main production MCP path, so it should get PR-gate coverage later. It needs MCP-aware matching (JSON-RPC `method` + tool name + arguments, response `id` rewritten on replay, sessionless replay) and a real MCP toolset registered in Core for recording. Until then Part 2 covers it.
- **YAML cases:** a test written as data (app config, messages with attachments and other UI inputs, optional `expect:`), collected by a pytest plugin, so a case needs no Python. Deferred until the Python harness has settled. Open details for its own design: collection rules, local-server URLs in configs, multi-turn history, attachment upload, a shared `configs/` folder, per-turn `expect:`.
- **Pruning unit tests that overlap component tests:** only after the component stage has proven itself.

---

## Open Questions

### OQ-1: Whose identity does a recording use?

Today a recording calls the app with only `Api-Key` = the static key from `.env`, and no `Authorization`, so `bearer` is `None`. Core sees an API key, not a user. In production Core passes a per-request key bound to the user plus the user's JWT, and the app acts as that user: their bucket, their rights, their projects.

- **Doesn't matter for:** LLM-only and local MCP/REST cases.
- **Matters for:** user files and attachments, projects (`x-project-id`), the per-user tool filter (`UserAccessModule`), and DIAL toolsets/deployments with per-user access. A case recorded with a key tests a different path than production.
- **Must be covered:** projects. A case has to show that files land where they should, for example `artifacts/` in the project bucket and not the user's bucket. The assert reads the recorded Core request paths, which is why bucket placeholders keep their role.

Recommended answer: **a per-case `auth` option**, `api_key` (default) or `user`. `user` records with a test user's JWT (Keycloak in the local docker stack, or a dev-Core test user) sent as `Authorization` next to the key. The token never reaches the cassette, because auth headers are dropped. Decide together with attachments; the first projects case settles how the token is obtained.

---

## Migration

Small PRs, each reviewable on its own, opened as one linear stack (each PR based on the previous one) so `poetry.lock` never conflicts. Generated case files are marked `linguist-generated` in `.gitattributes`, so cassettes collapse in review and reviewers read `summary.md` instead.

**Harness (one recorded MCP case end to end):**

| # | PR | Content | Depends on |
|---|---|---|---|
| 1 | `docs: testing pipeline designs` | This design (Part 1) and the Part 2 draft | — |
| 2 | `chore(tests): share the MCP test server` | Move it to `src/tests/test_servers/mcp/`, `pillow` to the test group, drop the header `print`; integration tests unchanged | — |
| 3 | `feat(tools): expose current tool_call_id` | `current_tool_call_id` ContextVar in `common/`, set by `StagedBaseTool`, plus unit tests | — |
| 4 | `test: component-test recorder` | `recording.py`, `vcrpy`, unit tests of the recorder itself (key, scrubbing, serializer, keep-only-on-pass, leak guard); `component_tests` added to `make test` | 3 |
| 5 | `test: first component test (MCP)` | App client, response accessors, live servers, `conftest`, the MCP case, `dirty-equals`, `make test_component` / `test_component_record`, README, `.claude/rules/component-testing.md`, the Testing sections of `CLAUDE.md` and `docs/local-development.md`, the `.gitattributes` `linguist-generated` entry | 2, 4 |
| 6 | `test: check LLM request structure on replay` | Compare each replayed LLM request with the recorded one by structure; re-record the MCP case | 5 |
| 7 | `test: readable recording summaries` | `summary.md` per case, `make test_component_summaries` | 5 |

**Then, one PR each:**
- Reliability: `max_retries=0` in replay, the cassette scrub CI check, role-keeping bucket placeholders, replacing only the `DIAL_URL` host (not every recorded host), and the loud failure for two same-key requests in flight (Section 3).
- The staleness hash together with the PR-template re-record checkbox (Section 6).
- Authoring: trimmed request bodies in cassettes.
- Determinism: seeded UUIDs (e.g. `synth_mcp_res_` call IDs) and `sanitize_url` before matching.
- Coverage: a DIAL deployment tool (with a stable request order for parallel deployment calls), the code interpreter, attachments/file transfer, the error-override helper, and `calls_of` for tools run through the deferred executor.
- Identity and projects (OQ-1): `auth: user` and a projects case that asserts which bucket files land in.
- Port the logic suites from the old integration tests: `hidden_from_model`, `tool_choice`, external client tools (`test_tools.py`), `orchestrator_contexts`, the wiring parts of `test_simple_tool` and `test_multi_tool`; error scenarios, `/v2/skills`, per-user access and consent 403s.

Deleting the old framework follows in Part 2.

### Breaking changes

None.

### Non-breaking changes

- `current_tool_call_id` ContextVar in `common/`: additive, read only by tests.
- `AppFactory.create(overrides)`, if added: additive. Production keeps calling the existing path.

## Summary of Changes

| Component | Change |
|---|---|
| `src/tests/component_tests/` | **New**: harness, `cases/<area>/test_<suite>.py` tests with artefacts in `test_<suite>/<case>/` (cassette, summary), cassette scrub check |
| `src/tests/test_servers/mcp/` | **Moved** from `integration_tests/test_runner/mcp_server/`, shared by both test suites |
| `common/` (`staged_base_tool.py`) | **New** `ContextVar` holding the executing `tool_call_id`, set around every tool run |
| `Makefile` | `PYTEST_UNIT` includes component tests; **new** `test_component`, `test_component_record`, `test_component_summaries` |
| `pyproject.toml` | **Add** `vcrpy`, `dirty-equals` (test); **move** `pillow` from the integration group to test |
| `CLAUDE.md`, `docs/local-development.md`, `src/tests/component_tests/README.md`, **new** `.claude/rules/component-testing.md` | Component-test commands and layout (PR 5) |
| `.gitattributes` | **New** `linguist-generated` entry for case cassettes (PR 5) |
| `.github/pull_request_template.md` | **New** checkbox: affected cases re-recorded after a model-facing text change (with the staleness hash) |
| CI | **New** cassette scrub check job |

---
