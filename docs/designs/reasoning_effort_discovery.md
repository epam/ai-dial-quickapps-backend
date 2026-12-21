# Design: Discovering the Reasoning Efforts a Quick App Supports

- **Status:** Draft
- **Dependencies:**
  - [Orchestrator model selection](orchestrator_model_selection.md)
- **Tracking:** [#573](https://github.com/epam/ai-dial-quickapps-backend/issues/573) (open question of the issue)

## Problem Statement

The backend now honors a `reasoning_effort` sent in the chat completion request (orchestrator call only; see
[docs/agent.md](../agent.md#5-completion-initialization)). Nothing tells the chat which values to offer.

The chat shows its reasoning-effort selector from `features.reasoningEfforts` in the deployment listing. For a Quick
App that list depends on the orchestrator model chosen in the manifest, and with
[model selection](orchestrator_model_selection.md) on the model the *user picks per request*. The app-type schema has no
way to declare it, so the listing carries no `features.reasoningEfforts` for a Quick App and the selector stays hidden.

## Design Goals

- The chat can show the selector with exactly the values the orchestrator that will run accepts.
- The list follows the model the user picks, not only the manifest default.
- No Quick App knowledge is hard-coded in Core or in the chat, if it can be avoided.

---

## Findings

- Core's `Application` extends `Deployment`, so `features` (including `reasoningEfforts`) is a regular application
  field, and `GET /v1/deployments` can return it (also per interface under `interface_configs.*.features`).
- **Not yet verified:** whether a schema-rich application created by a user (the editor's path, stored in a bucket) may
  carry `features`, or whether Core only honors them for applications of the admin config. This decides which option
  below is feasible without Core work; ask in `epam/ai-dial-core` before choosing.
- An unsupported request value is rejected by the backend with `InvalidRequestError` (an error event for streaming
  clients, since it is raised after the response stream opened), so a wrong guess by the chat is visible, not silent.
- `aidial_sdk`'s `ReasoningEffort` enum is `none|minimal|low|medium|high`. Core already has `xhigh` and `max` in its
  tests; such values are refused by SDK request parsing before the backend sees them. A separate SDK concern.

---

## Options

### A. The chat derives it

The chat reads the app's `orchestrator.deployments[*].deployment_id` (or the model the user picked through
`orchestrator_model`) and uses *that model's* `features.reasoningEfforts` from the listing.

- No Core or backend change; works as soon as the chat ships it, and follows the picker because the chat already holds
  the pick.
- The chat has to know Quick App manifest internals, and the legacy `orchestrator.deployment` shape too.

### B. Core resolves a schema hint

The app-type schema declares where the model is, for example
`"dial:reasoningEffortsFrom": "orchestrator.deployments"`, and Core fills `features.reasoningEfforts` when listing.

- Generic for every schema-based app type; the chat stays unaware of the manifest.
- Needs a Core feature. A static listing field cannot follow the per-request pick: Core would have to return the union
  or the default entry's list, so the chat still needs the pick to narrow it.

### C. Core asks the backend

Core calls a backend endpoint (like `/configuration`) that returns features built from `OrchestratorCapabilities`.

- Always exact, including model resolution rules of the backend.
- New Core-to-app contract and an extra call or cache on every listing; the backend would need to query Core for the
  model's features for each app.

### D. Advertise it through `/configuration`

Add a `reasoning_effort` property to the `/configuration` schema next to `orchestrator_model`.

- No Core change. But it is a form field, not the chat's native selector, and `/configuration` is evaluated before the
  pick is known, so the values cannot follow it. Not recommended.

---

## Recommendation

Ship **A** first: it needs nothing outside the chat, and it is the only option that follows the picked model today. Pursue
**B** in Core for the long run if the verification above shows `features` cannot be set on user-created applications, or
if more schema-based app types need the same. Do not pursue C or D.

## Follow-ups (drafts; not filed)

1. `epam/ai-dial-core`: question — can a schema-rich application in a user bucket carry `features`? If a schema hint
   like B is wanted, a feature request.
2. `epam/ai-dial-chat`: show the reasoning-effort selector for a Quick App from the orchestrator model's
   `features.reasoningEfforts` (default entry, or the picked `orchestrator_model`), and send `reasoning_effort` in the
   request (draft with the `quickapps-editor-issue` skill).

## Out of Scope

- Forwarding the request value to deployment tools: they target other models and keep their own
  `deployment.parameters.reasoning_effort`.
- Extending the SDK `ReasoningEffort` enum.
