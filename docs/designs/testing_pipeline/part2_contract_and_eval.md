# Design: Testing Pipeline, Part 2: Contract and Eval Stages

- **Status:** Draft
- **Issue:** TBD (follow-up to [I#864](https://github.com/epam/ai-dial-quickapps-backend/issues/864))
- **Dependencies:**
  - [Part 1: Component Tests](part1_component_tests.md)

## Problem Statement

[Part 1](part1_component_tests.md) proves our code on recorded traffic. Two questions stay open:

- **Core drift.** Cassettes freeze Core's behaviour on the day they were recorded. If Core changes a response shape, an error code or an API, replay stays green while production breaks. Some flows (MCP through Core's proxy, provider acceptance per model family, projects v2) are not in the component stage at all.
- **Model behaviour.** Replay never shows how a model reacts to a prompt change or how models compare. Today's suite tries to answer this with live 3/3 runs and similarity asserts, which is what makes it flaky.

The old integration suite also has to go once both questions have a home.

## Design Goals

- Drift of the Core API is caught nightly, without blocking PRs.
- Model behaviour is measured separately, as non-blocking pass-rate trends.
- The old integration framework and its heavy dependencies are deleted.

---

## Proposed Design

### 1. Stages

| Stage | When | Blocking | Proves | Talks to |
|---|---|---|---|---|
| **Component** ([Part 1](part1_component_tests.md)) | every PR, inside `make test` | yes | our code | cassettes plus local test servers |
| **Contract** | nightly / manual | no | our code still works with *today's* Core | real dev Core (LLM turns from cassettes) |
| **Eval** | nightly | no | model behaviour across models (tool choice, arguments, answer quality) as pass-rate trends | real models via the DIAL Admin Evaluation Framework (EF) |

### 2. Contract stage

- **Hybrid replay of the component cases:** the orchestrator's LLM completions come from the cassettes. Every other request (files, skills, code interpreter, deployment tools such as RAG) goes live to dev Core. The intent asserts and the structural snapshot check the result. No separate contract tests are written; the same cases are reused.
  - Placeholders (`http://core`, the bucket placeholders) are swapped for live values, as in replay.
  - Responses from live deployment tools differ from the recorded ones; the next orchestrator turn is still replayed, so the flow stays deterministic.
- **2–3 live smoke flows** for what the component stage excludes: MCP through Core's proxy (`/v1/toolset/{id}/mcp`, `/v1/deployments/{id}/mcp`), provider acceptance of our request per model family (e.g. Claude thinking replay), and projects v2.
- It replaces today's manual `integration-tests.yml`: scheduled nightly, skipped when secrets are missing, with JUnit reporting.

### 3. Eval stage (high-level)

- Engine: DIAL Admin Evaluation Framework, using eval-cli once per model deployment, multi-turn, `numberOfRuns` repeats, pass-rate trends from its API.
- Trajectory is read from `custom_content.state[TOOL_EXECUTION_HISTORY]`, which becomes a documented, versioned contract. Metrics are tool-call accuracy and LLM-judge criteria.
- Non-blocking, with an alert when the pass rate drops below a threshold.
- **On-demand evals:** a `run-evals` label runs the eval stage on a PR branch that changes model-facing text, non-blocking, and posts pass rates next to the `development` baseline.
- Details (instance, suite storage, thresholds) are deferred to a follow-up design.

### 4. Retiring the old integration suite

Once the logic suites are ported (Part 1) and the contract stage runs nightly:
- **Delete** `test_runner/cache/`, `similarity_checker.py`, `e2e_runner.py`, `app_test_module.py`, the committed `.response` files, `test_e2e.py`, `test_usage_statistics.py` and `stub_deployment.py`'s `usage-stub-*` handling (Usage Statistics is out of scope).
- `test_projects.py` is replaced by the component projects case (Part 1, OQ-1) plus the projects smoke flow.
- **Remove** the `sentence-transformers`/`torch` integration group, the `make test_e2e` and `make test_integration*` targets, and the `e2e`/`integration` markers.
- **Update** `.claude/rules/integration-testing.md`, `src/tests/integration_tests/README.md`, `docs/local-development.md` and the Testing sections of `CLAUDE.md`.

---

## Out of Scope

- **EF eval stage details:** instance ownership, suite storage in git vs the EF database, thresholds. A follow-up design, once the component stage is green.
- **Real Core in Docker for the contract stage:** a reproducible alternative to the shared dev Core. Revisit if dev Core availability becomes the bottleneck.

---

## Open Questions

### OQ-1: One case set for both component and eval stages?

Depends on YAML cases, which Part 1 leaves out of scope for now.

Recommended answer: **one scenario format and one directory, with each case opting in per stage**, instead of two separate sets.

```yaml
stages: [component, eval]
expect:
  tool_calls: {...}       # component: assert on replay;           eval: reference_tool_calls
  contains_text: [...]    # component: assert on golden output;    eval: rule metric
  answer_criteria: "States the total stock correctly"   # eval only: LLM-judge criterion
```

- **Shared by both:** inputs (app config, messages, attachments) and intent expectations. An exporter turns `eval`-tagged cases into an EF dataset.
- **Component only:** error overrides, preview-off smoke, request-shape checks per family.
- **Eval only:** phrasing variants and harder reasoning cases, where a recorded single run proves nothing.
- **Why not force every case into both:** component cases need exactly one recorded run, while eval cases need many runs and variations.

---

## Migration

1. **Contract stage:** the hybrid replay mode and the smoke flows; `integration-tests.yml` becomes the nightly job.
2. **Retire the old suite** (Section 4), after the Part 1 logic suites are ported.
3. **Later:** the EF eval stage (separate design).

### Breaking changes

None for users. For developers, `make test_integration*` and `make test_e2e` are removed; `make test_component*` (Part 1) and the contract target replace them.

## Summary of Changes

| Component | Change |
|---|---|
| `Makefile` | **New** `test_contract`; `test_integration*` and `test_e2e` removed |
| `pyproject.toml` | **Remove** the integration group (`torch`, `sentence-transformers`) and the `e2e`/`integration` markers |
| `src/tests/integration_tests/` | Harness, cache, `test_e2e.py`, `test_usage_statistics.py`, `test_projects.py` **deleted** |
| `.github/workflows/integration-tests.yml` | Becomes the nightly contract stage |
| `.claude/rules/integration-testing.md`, `src/tests/integration_tests/README.md`, `docs/local-development.md`, `CLAUDE.md` | Updated to the new stages and commands |
| `custom_content.state[TOOL_EXECUTION_HISTORY]` | Documented as a stable trajectory contract |
