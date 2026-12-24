# Design: Discovering the Reasoning Efforts a Quick App Supports

- **Status:** Approved
- **Dependencies:**
  - [Orchestrator model selection](orchestrator_model_selection.md)
- **Tracking:** [#573](https://github.com/epam/ai-dial-quickapps-backend/issues/573) (open question of the issue)

## Problem Statement

The backend honors a `reasoning_effort` sent in the chat completion request (orchestrator call only; see
[docs/agent.md](../agent.md#5-completion-initialization)). Nothing tells the chat which values to offer.

The chat shows its reasoning-effort selector from `features.reasoningEfforts` in the deployment listing. For a Quick
App that list depends on the orchestrator model chosen in the manifest, and with
[model selection](orchestrator_model_selection.md) on the model the *user picks per request*. The app-type schema has no
way to declare it, so the listing carries no `features.reasoningEfforts` for a Quick App and the selector stays hidden.

## Design Goals

- The chat can show the selector with exactly the values the orchestrator that will run accepts.
- The list follows the model the user picks, not only the manifest default.
- No change in DIAL Core and no new contract between Core and the backend.

---

## Decision

**The chat derives the list.** For a Quick App, the chat takes the orchestrator model and uses that model's
`features.reasoningEfforts` from the deployment listing:

1. The model is the one the user picked through `custom_fields.configuration.orchestrator_model`, else the entry flagged
   `default` in `orchestrator.deployments`. A manifest that still uses the deprecated `orchestrator.deployment` has a
   single model, which is the default.
2. If that model advertises a non-empty `features.reasoningEfforts`, the chat shows the selector with those values and
   sends the choice as the request's `reasoning_effort`. Otherwise it hides the selector.

The backend needs no change for this. It already checks the sent value against the same list and answers an
unsupported one with `InvalidRequestError`, so a stale list in the chat is visible, not silent.

### Why this option

- It is the only one that follows the picked model today: the chat already holds the pick and the manifest.
- It needs nothing from Core, and no work on the backend or in the app-type schema.
- The cost is that the chat reads Quick App manifest fields. This is already the case for the model picker, which reads
  `orchestrator_model` from the same app, so it adds no new coupling.

## Alternatives Considered

### Core resolves a schema hint

The app-type schema declares where the model is (for example `"dial:reasoningEffortsFrom": "orchestrator.deployments"`)
and Core fills `features.reasoningEfforts` when listing.

- Generic for every schema-based app type, and the chat would not know the manifest.
- Needs a new Core feature. A static listing field cannot follow the per-request pick: Core would return the default
  entry's list or a union, and the chat would still need the pick to narrow it.
- Whether Core lets a user-created schema-based application carry `features` at all is unverified.

### Core asks the backend

Core calls a backend endpoint (like `/configuration`) that returns features built from `OrchestratorCapabilities`.

- Exact, including the backend's model resolution.
- New Core-to-app contract, an extra call or cache on every listing, and the backend would need to query Core for each
  model's features.

### Advertise it through `/configuration`

Add a `reasoning_effort` property to the `/configuration` schema next to `orchestrator_model`.

- No Core change, but it is a form field rather than the chat's native selector, and `/configuration` is evaluated
  before the pick is known, so the values cannot follow it.

---

## Follow-ups

1. `epam/ai-dial-chat`: show the reasoning-effort selector for a Quick App as described in the decision, and send
   `reasoning_effort` in the request. To be filed with the `quickapps-editor-issue` skill.

## Out of Scope

- A Core schema hint (see the alternatives): revisit only if more schema-based app types need the same, or if the chat
  stops reading Quick App manifests.
- Forwarding the request value to deployment tools: they target other models and keep their own
  `deployment.parameters.reasoning_effort`.
- Extending the SDK `ReasoningEffort` enum: it is `none|minimal|low|medium|high`, while Core already uses `xhigh` and
  `max`, so such values are refused by SDK request parsing before the backend sees them.
