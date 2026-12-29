# Design: Orchestrator Model Selection

- **Status:** Implemented
- **Dependencies:**
  - None
- **User-facing:** [CONFIGURATION - Orchestrator deployments](../../CONFIGURATION.md#orchestrator-deployments)
- **Tracking:** [#759](https://github.com/epam/ai-dial-quickapps-backend/issues/759); agreed with
  [epam/ai-dial-chat#9115](https://github.com/epam/ai-dial-chat/issues/9115)
- **Related:** [#315](https://github.com/epam/ai-dial-quickapps-backend/issues/315) (default orchestrator model via env),
  [#573](https://github.com/epam/ai-dial-quickapps-backend/issues/573) (honor `reasoning_effort` from the request)

## Problem Statement

A Quick App runs on exactly one orchestrator model: `orchestrator.deployment` in the manifest
(`OrchestratorConfig`). To offer the same agent on another model, an author has to clone the whole app and keep the
copies in sync.

DIAL Chat is adding a model picker to the agent selector: the user opens a second-level menu with the agent's available
models and runs the agent with the one they pick. The backend cannot support it today:

- The manifest has no place to list the models an app allows.
- There is no way to tell Chat which models those are.
- There is no way to take the user's pick on a request. `custom_fields.configuration` from the incoming request is never
  read by the orchestrator.

## Design Goals

- An author can preconfigure a list of orchestrator deployments in the manifest, exactly one of them marked as the
  default, each with its own model parameters.
- `orchestrator.deployment` keeps working unchanged but is deprecated.
- The manifest is rejected at load time, with a clear message, when the list is malformed (no default, several
  defaults, duplicate ids, empty list, both old and new field set).
- Chat can discover the list through the existing `/configuration` endpoint, without a new protocol.
- A user's pick, sent in `custom_fields.configuration`, selects the orchestrator deployment for that request.
- The pick can never leak to a model or tool and cause a `400 Bad Request` there.
- A request without a pick, and a manifest without the new field, behave exactly as today.
- A pick outside the allowed list is rejected; it never silently runs a different model.
- A user is only offered models they have access to (the default entry is always offered); a listed model they cannot access is refused by DIAL Core.
- The picked deployment governs the whole request consistently (call config, capability checks, caching, logging).

---

## Use Cases

### UC-1: Author offers several models

**Trigger:** The author lists several entries in `orchestrator.deployments` and marks one `"default": true`.
**Behavior:** `/configuration` advertises a model property with all accessible entries; the default is preselected.
**Outcome:** Chat renders a model picker for the app.

### UC-2: User picks a model

**Trigger:** The user picks "Claude Sonnet" in Chat and sends a message.
**Behavior:** Chat sends `custom_fields.configuration.orchestrator_model = "claude-sonnet-5-5"`. The orchestrator runs on
that deployment with the parameters configured on that entry only.
**Outcome:** The response comes from the picked model. The next message re-sends the pick, so the choice sticks for the
conversation.

### UC-3: API client sends no pick

**Trigger:** A non-Chat client calls the app without `custom_fields.configuration`.
**Behavior:** The default deployment is used.
**Outcome:** Identical to today's behavior.

### UC-4: Pick is not allowed

**Trigger:** A request names a deployment that is not in the manifest list, or one the user cannot access.
**Behavior:** A model not in the list fails with an error naming the offending value (not the full allowed list). A listed model the user cannot access is refused by DIAL Core on the model call.
**Outcome:** No model runs that the author did not allow.

### UC-5: Legacy manifest

**Trigger:** A manifest sets only `orchestrator.deployment`.
**Behavior:** It is normalized to a single-entry `deployments` list flagged as default; a deprecation warning is logged
once at load.
**Outcome:** No behavior change, no picker.

### UC-6: Quick App called as a tool

**Trigger:** An app calls another Quick App as a DIAL deployment tool.
**Behavior:** The callee uses its default unless the caller explicitly sets `orchestrator_model` in the tool's
configuration parameters.
**Outcome:** No surprise model switch for sub-apps.

---

## Proposed Design

```mermaid
sequenceDiagram
    participant Chat
    participant Core as DIAL Core
    participant QA as QuickApp
    participant LLM as Orchestrator model
    Chat->>Core: GET app configuration schema
    Core->>QA: GET /configuration
    QA-->>Chat: orchestrator_model property, oneOf with const and title, plus the default
    Note over Chat: user picks a model
    Chat->>Core: chat/completions with custom_fields.configuration.orchestrator_model
    Core->>QA: same request
    QA->>QA: request setup strips the key, resolves the entry, rejects an unlisted pick
    QA->>LLM: own request built from the picked entry, no incoming custom_fields
```

### 1. Manifest: `deployments`, with `deployment` deprecated

`OrchestratorConfig` gets a new field `deployments`; `deployment` stays only for backward compatibility.

```json
"orchestrator": {
  "deployments": [
    { "deployment_id": "gpt-4o", "default": true, "parameters": { "temperature": 0.2 } },
    { "deployment_id": "claude-sonnet-5-5", "display_name": "Claude Sonnet",
      "parameters": { "temperature": 0.7, "max_tokens": 8000 } },
    { "deployment_id": "o3", "display_name": "o3", "parameters": { "reasoning_effort": "high" } }
  ]
}
```

- **Entry shape:** `OrchestratorDeploymentConfig`, a `DialDeploymentConfig` (`deployment_id`, `parameters`, ...) extended
  with `default: bool = false` and `display_name: str | None`. The flat shape means an old `deployment` object can be
  moved into the list by adding one flag.
- **Per-deployment parameters:** `temperature`, `max_tokens`, `reasoning_effort`, `custom_fields` and every other model
  parameter live only on the entry. Nothing is inherited from a shared block or from another entry: an entry that omits
  a parameter gets the model's own default. This keeps each model's request self-contained (a parameter valid for one
  model is never sent to another) at the cost of repetition when authors want identical values.
- **Deprecated `deployment`:** still accepted; marked `deprecated` in the generated schema (Pydantic
  `Field(deprecated=...)`) and in `CONFIGURATION.md`. Setting it together with `deployments` is an error (ambiguous
  default).
- **Normalization:** a model validator rewrites a legacy `deployment` into
  `deployments=[{...deployment, default: true}]`. All runtime code reads only the normalized list through
  `OrchestratorConfig.default_deployment` and `OrchestratorConfig.deployments`; nothing reads `deployment` directly
  any more. The env default from [#315] (`default_orchestrator_deployment_id`) feeds the same normalization when the
  manifest sets neither field.

### 2. Schema validation

Rules enforced when the manifest is loaded:

| Rule                                                                              | Where enforced                               |
|-----------------------------------------------------------------------------------|----------------------------------------------|
| Exactly one of `deployment` / `deployments` is set (or neither, with env default) | model validator + JSON schema `not: {required: [...]}` |
| `deployments` is non-empty                                                        | JSON schema `minItems: 1` + model validator  |
| Exactly one entry has `default: true`                                             | JSON schema `contains` / `maxContains` + model validator |
| A single-entry list may omit `default` (that entry is the default)                | model validator                              |
| `deployment_id` unique across entries                                             | model validator (not expressible in schema)  |
| `display_name` unique across entries (it becomes the picker label)                | model validator                              |

The model validator is the source of truth and raises one error that names the broken rule and the offending id. The
JSON-schema constraints are added through `json_schema_extra` so Core's manifest UI and the editor reject the same
shapes before submission. They are best effort: `contains`/`maxContains` require JSON Schema 2019-09 or newer, and
uniqueness by property is not expressible, so the Python validator must always run. The schema is regenerated with
`make dump_app_schema` and checked by `make lint`.

### 3. Advertising the options: `/configuration`

`_QuickAppCompletion.configuration()` merges every `list[Configuration]` provider (e.g. `StartersModule`). A new
`OrchestratorModelModule` contributes the model property only when more than one entry is offered to the requesting user:

```json
{
  "properties": {
    "orchestrator_model": {
      "title": "Model",
      "type": "string",
      "oneOf": [
        { "const": "gpt-4o", "title": "GPT-4o" },
        { "const": "claude-sonnet-5-5", "title": "Claude Sonnet" }
      ],
      "default": "gpt-4o"
    }
  }
}
```

- **Titles:** `display_name`, else the deployment's display name from Core metadata, else the deployment id.
- **Access filtering:** non-default entries the requesting user cannot access (see `UserAccessModule`) are omitted. The
  default entry is always offered and is the `default` of the schema: a request without a pick runs on it, so the picker
  must not preselect another model. If the user cannot access it, Core refuses the call and the regular "no permission"
  error is shown (no silent fallback).
- **Single-model apps** advertise nothing, so Chat shows no picker and sends nothing (see §5). This covers a
  one-entry list and a longer list of which the user can access only one.

### 4. Taking the pick: request resolution

The pick arrives as `custom_fields.configuration.orchestrator_model`.

- **Ingestion:** `_RequestContextSetup` reads the key from `custom_fields.configuration`, removes it from the request
  and stores the pick on the request context. It runs before tool parameters are merged and before any initializer.
- **Owner:** `_RequestContextSetup` resolves the pick to the **effective** `OrchestratorDeploymentConfig`, stores it on
  `_RequestContext` and `AppModule` exposes it as the `ORCHESTRATOR_DEPLOYMENT` DI type. A bad pick is rejected in that
  one explicit place, before any initializer runs.
- **Semantics:** missing -> default entry. Listed id -> that entry. Unlisted id -> invalid-request error (delivered as an error event after the stream has started when the client streams, so Chat sees HTTP 200 there), message names the
  value only. Access to a listed model is not pre-checked: Core enforces it on the orchestrator call.
- **Single source of truth:** all current readers of `orchestrator.deployment` (`_OrchestratorDeploymentInitializer`,
  `_ChatCompletionConfigBuilder`, `Orchestrator`, the `agent_module` client provider, request-start logging in
  `_QuickAppCompletion`) switch to `ORCHESTRATOR_DEPLOYMENT`, so capability checks, parameter dropping, caching hints and
  logs describe the model that actually runs. `ApplicationConfig` stays immutable and shared.
- **Capability re-check:** `OrchestratorCapabilities` and unsupported-parameter dropping run against the picked entry,
  not the default, so a parameter configured for one model is never judged against another.

### 5. How Chat notifies the backend, and the `400 Bad Request` risk

**Channel: `custom_fields.configuration`.** It is the DIAL-standard per-request channel for app configuration: the app
declares properties in its `/configuration` schema, Chat renders them, Core delivers the chosen values to that app
inside `custom_fields.configuration`. No new field or header is introduced.

**Where unexpected `custom_fields` could break things, and the mitigation for each:**

| Risk                                                                                       | Mitigation |
|--------------------------------------------------------------------------------------------|------------|
| The key reaches the orchestrator LLM, which rejects an unknown field with 400              | The orchestrator builds its own outbound request; incoming `custom_fields` are not copied into it. The only `custom_fields.configuration` that goes out is what the manifest sets on the entry (`to_custom_fields_payload`). `_RequestContextSetup` additionally removes `orchestrator_model` from the stored request configuration, so no later code path can forward it. |
| The key reaches a downstream deployment tool, whose app rejects an unknown property         | The key is stripped at ingestion (above), before tool parameters are merged into `custom_fields.configuration` in `BaseDeploymentTool._pre_process_params`. |
| Chat keeps the pick in the conversation and re-sends it after the user switches to another agent or a plain model | Chat must send `configuration` only to the agent whose schema declared the property, and drop it when the agent changes. Open question 1. |
| The app later drops a model from the manifest while old conversations still send it       | Stale pick -> clear invalid-request error naming the id (delivered as an error event after the stream has started when the client streams, so Chat sees HTTP 200 there); Chat then resets to the default (decided, see Decisions below). |
| An app with a single deployment receives the key from a stale client                        | Same validation applies: the id equals the default -> accepted; any other id -> invalid-request error. The key is stripped in both cases. |

**Why not other channels:**

- A request header is not part of the DIAL protocol, is not persisted by Chat per conversation, and is not guaranteed to
  be forwarded by Core.
- `custom_content.state` is app-owned and only exists after the first response, so it cannot carry the pick for the
  first message.
- One DIAL deployment per model (virtual apps) is the clone-and-sync workflow this design removes.

### 6. Persistence

Chat stores the configuration value in the conversation and re-sends it on every request. The backend stays stateless;
nothing is stored server-side.

---

## Secondary Fixes

- Document `custom_fields.configuration` handling and the stripping rule in the L2 docs (`docs/agent.md`).
- Mark `orchestrator.deployment` as deprecated in `CONFIGURATION.md` and the schema description.

---

## Out of Scope

- **Shared parameter defaults across entries.** Every entry is self-contained by decision. A `defaults` block or YAML
  anchors could remove repetition later but would reintroduce cross-model parameter leakage.
- **`reasoning_effort` and other per-request parameters
  ([#573](https://github.com/epam/ai-dial-quickapps-backend/issues/573)).** `reasoning_effort` is implemented as the
  chat completion request field that overrides the manifest value (see [docs/agent.md](../agent.md)); this design only
  fixes model selection.
- **Editor orchestrator selector ([epam/ai-dial-chat#6515](https://github.com/epam/ai-dial-chat/issues/6515)).**
  Unrelated authoring UI.
- **Per-user or role-based allowed lists.** Access filtering uses existing Core permissions only.
- **Switching models mid-conversation with history translation.** The pick applies per request; history is passed as is.
- **Removing `deployment`.** Deferred to a later major version.

---

## Open Questions (to agree with Chat #9115)

1. **Chat contract.** Chat should (a) send `custom_fields.configuration` only to an agent whose `/configuration` schema
   declares the property, (b) never carry a pick across agents, (c) treat the property as an opaque `oneOf` rather than
   hard-coding `orchestrator_model`. A vendor marker (e.g. `"dial:role": "model-picker"`) would let Chat render it as the
   second-level menu instead of a generic form field.
2. **Schema shape.** Verify against Core that `oneOf` with `const`/`title` (versus `enum` + `enumNames`) is accepted in
   the `/configuration` response, that Core validates `custom_fields.configuration` against it, and that Core passes the
   value through to the app unchanged. The existing providers only emit starter buttons, so this path is unproven.

## Decisions

- **Invalid pick behavior.** A pick that is not listed fails with an invalid-request error naming the value (delivered as an error event after the stream has started when the client streams, so Chat sees HTTP 200 there). Falling back to the default
  would silently run a model the user did not choose. A listed model the user cannot access is refused by Core.

---

## Configuration / Usage Examples

| Request `orchestrator_model` | Manifest                                  | Effective model       |
|------------------------------|-------------------------------------------|-----------------------|
| absent                       | `deployments` with default `gpt-4o`       | `gpt-4o`              |
| `claude-sonnet-5-5`          | listed in `deployments`                   | that entry + its parameters |
| `claude-sonnet-5-5`          | not listed                                | invalid-request error |
| absent                       | legacy `deployment` only                  | that deployment       |
| any non-default id           | legacy `deployment` only                  | invalid-request error |

Invalid manifests (all rejected at load):

| Manifest                                              | Error                                  |
|-------------------------------------------------------|----------------------------------------|
| `deployments` has two entries, none `default`         | no default deployment                  |
| two entries with `"default": true`                    | more than one default deployment       |
| two entries with the same `deployment_id`             | duplicate deployment id                |
| `deployment` and `deployments` both set               | ambiguous orchestrator deployment      |
| `"deployments": []`                                   | empty deployments list                 |

---

## Migration

### Breaking changes

None. `orchestrator.deployment` is deprecated, not removed.

### Non-breaking changes

- Existing manifests keep working; they are normalized to a one-entry list and log a deprecation warning once at load.
- Existing API clients and apps called as tools behave as before.
- The generated app schema gains `deployments` and marks `deployment` deprecated; `deployment` is no longer required
  in the schema (the validator requires one of the two).
- Authors migrate by moving the `deployment` object into `deployments` and adding `"default": true`.

## Summary of Changes

- **Config:** `OrchestratorConfig.deployments: list[OrchestratorDeploymentConfig]`; new `OrchestratorDeploymentConfig`
  (`default`, `display_name` on top of `DialDeploymentConfig`); `deployment` deprecated and optional; normalization and
  validation (default count, uniqueness, exclusivity, non-empty); `default_deployment` accessor; regenerated app schema.
- **Configuration API:** new `core/orchestrator_model/` package (`OrchestratorModelModule`) contributing the
  `orchestrator_model` property to `/configuration` when more than one deployment is offered to the user.
- **Access:** access filtering moved from `ToolAccessFilter` into the shared `DeploymentAccess` (`shared/user_access/`),
  used by `ToolAccessFilter` and by the picker options.
- **Request path:** `_RequestContextSetup` resolves the pick to the effective entry and `AppModule` exposes it as
  `ORCHESTRATOR_DEPLOYMENT`; `_OrchestratorDeploymentInitializer`, `_ChatCompletionConfigBuilder`, `Orchestrator`,
  `agent_module` client provider and request-start logging read it; capability checks run against the picked entry.
- **Forwarding:** `_RequestContextSetup` strips `orchestrator_model` from the request's `custom_fields.configuration`
  at ingestion.
- **Docs:** `docs/agent.md`, `CONFIGURATION.md` (deprecation of `deployment`, new `deployments`).
