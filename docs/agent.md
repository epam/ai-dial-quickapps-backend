# QuickApps Agent Design

## Introduction

Quick Apps is a declarative AI orchestrator that composes applications by wiring together tools, contexts, and a Large
Language Model (LLM). It enables building AI-powered applications without writing custom orchestration logic.

The core capabilities include:

- **Tool Composition**: Combine REST APIs, DIAL deployments, MCP servers, and internal tools
- **Context Management**: Attach files and user-defined contexts to conversations
- **LLM Orchestration**: Manage multi-turn interactions with automatic tool execution
- **Visual Feedback**: Display tool execution progress in the UI via stages

This document describes the internal architecture of the Quick Apps agent system.

---

## High-Level Architecture

The Quick Apps backend consists of several interconnected components that work together to process chat requests and
orchestrate tool execution.

**Main Components:**

- **Application Layer**: Handles HTTP requests, manages request context, and coordinates initialization
- **Orchestrator**: Implements the agent loop that alternates between LLM calls and tool execution
- **Tool System**: Provides a unified abstraction for different tool types with parallel execution
- **Message Pipeline**: Preprocesses messages before LLM calls and processes streaming responses
- **DI Container**: Manages component lifecycle and dependencies across request and singleton scopes

<!-- DIAGRAM: High-level architecture showing Application Layer, Orchestrator, Tool System, Message Pipeline, and DI Container with their connections -->
![High-Level Architecture](content/svg/agent_high_level.svg)

---

## Request Lifecycle

When a chat completion request arrives, it flows through several stages before the orchestrator begins its work.

### 1. Request Reception

The chat completion endpoint receives the incoming request with messages, configuration, and authentication credentials.

### 2. Messages Shape Validation

The raw `messages` array is validated against the QuickApps contract `(System)? (User Assistant)* User`
before any other request processing. The check runs outside the `create_single_choice` block so an
`InvalidRequestError` (raised from `validate_messages_shape` in `_messages_validator.py`) propagates to
the aidial_sdk exception handler and produces an HTTP 400 response. All rule violations are collected in
a single pass and returned together in `display_message`, so clients see every problem at once rather
than one at a time. Tool messages and misplaced system messages are rejected here because they are
orchestrator-internal and must never arrive from the client.

Once the shape is valid, `validate_system_message_policy` applies the `ALLOW_OVERRIDE_SYSTEM_MESSAGE` policy as a
separate check (so its violation is reported on its own, not with the shape violations): unless it is `true`, a leading
system message with text is rejected with HTTP 400 too, so the client learns its prompt is not used instead of being
silently ignored. A system message without text overrides nothing and is accepted.

### 3. Context Setup

`_QuickAppCompletion` turns the SDK request into a `CompletionInputs` value (`CompletionInputs.from_request`
is the only reader of the SDK request) and hands it to `CompletionRunner`, which owns steps 3–7 for every
run in the current request scope. The task runner (`task_tooling/`) feeds the same runner, so a delegated
task gets the same config resolution and initialization checks.

A request-scoped context is created to hold:

- API key and bearer token for authentication
- Application configuration (resolved from templates if using predefined configs)
- Conversation messages
- Response choice object for streaming output

### 4. Configuration Resolution

If the request uses predefined templates (for system prompts, tools, or toolsets), these are resolved to their actual
definitions from the predefined configuration files. Predefined references with an `override` field have the
operator-supplied JSON Merge Patch (RFC 7396) applied to the loaded template body before pydantic validation; merge
or validation failures surface as `ConfigResolutionException` and render in the *Initialization issues* stage.

`orchestrator.deployments` (or the deprecated `orchestrator.deployment`) is required by default, but operators can set
`DEFAULT_ORCHESTRATOR_DEPLOYMENT_ID` to make it optional: manifests omitting both fall back to the env value as a single
default entry, and the configuration-support schema endpoint advertises it as the JSON-schema `default` of
`deployments` so DIAL Core can pre-fill new manifests.

`OrchestratorConfig` normalizes the manifest at validation: a legacy `deployment` becomes a one-entry `deployments` list
flagged `default` (with a deprecation warning), and the list is checked for exactly one default and unique ids and
display names. Runtime code never reads `deployment`; it reads `deployments` / `default_deployment`, or, per request,
the request-scoped `ORCHESTRATOR_DEPLOYMENT` DI type (see [Orchestrator model selection](#orchestrator-model-selection)).

### 5. Completion Initialization

Completion initializers are invoked to prepare the request for orchestration. Initializers run
*before* message preprocessing so that feature contexts they populate (e.g. resolved DIAL-prompt
skills) are visible to transformers:

- **Tool and skill construction**: Each tool module's initializer constructs tool instances based
  on the application configuration (REST API, DIAL deployment, MCP, internal). The
  `_DialPromptSkillInitializer` eagerly fetches DIAL-prompt skills so the merged skill set is
  available to the system-prompt transformer. The `_DialSystemPromptInitializer` fetches the
  orchestrator's `dial` system prompt and fails the request if it cannot be loaded; the deployment
  tool initializer fetches each deployment tool's `dial` prompt the same way, but records a failure
  as an initialization issue instead.
- **Deployment parameters**: `common/deployment_parameter_support.py` removes the request parameters
  the target deployment's DialCore `features` declare unsupported: `temperature`
  (`temperatureSupported`, `customTemperatureSupported`) and `reasoning_effort`
  (`reasoningEfforts`). It applies to the orchestrator and to deployment tools; each drop is logged
  as a warning and the request proceeds without the parameter. Boolean flags are enforced only
  when Core defaults them to `true`, so `seed` (`seedSupported` defaults to `false`) is always
  sent.
- **Request `reasoning_effort`**: a `reasoning_effort` in the chat completion request overrides the manifest
  value (`orchestrator.deployments[*].parameters.reasoning_effort`) on the orchestrator call; the manifest value
  stays the default (request > manifest > unset). The request value is checked against the orchestrator's
  `features.reasoningEfforts` by `_OrchestratorDeploymentInitializer` (`OrchestratorCapabilities.supports_reasoning_effort`)
  and an unsupported one is rejected with `InvalidRequestError` listing the supported values (raised after the
  response stream opened, like an unlisted orchestrator pick). This differs from the manifest value, which is
  dropped with a warning: the request value came from the caller, so the caller gets the error. The picked
  orchestrator model (see [Orchestrator model selection](#orchestrator-model-selection)) is the one checked.
  It applies to the orchestrator only: deployment tools keep their own `deployment.parameters.reasoning_effort`
  and never inherit the request value, and a delegated task does not receive it.
- **Message preprocessing**: after initializers, `_RequestContextSetup.setup_messages()` calls
  `_MessagesSetup.extract_tool_calls()` to expand packed tool-call state, then runs all
  `MessagesTransformer` instances (adding system prompts, injecting context notifications). After
  this step, messages are fully expanded and ready for the orchestrator.
- **Interactive login (MCP)**: When a `DialMCPToolSet` returns HTTP 401 during initialization,
  `_MCPToolInitializer` collects all unauthorized toolsets and sends a single batched sign-in request
  through `_SigninService` (`mcp_tooling`), which asks over DIAL Core's client channel via the
  transport-only `ClientChannelService`. Toolsets that succeed are retried; failures are recorded
  as `ToolInitializationException`. The same mechanism applies during tool execution: `_MCPTool` catches
  401 from `_MCPToolsetClient`, requests sign-in, and retries the call once. The
  `X-DIAL-CLIENT-CHANNEL-ID` request header enables this flow; without it, 401 errors fall through to
  the standard error path. Wall-clock wait for the user: env `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`
  (default `120.0`; the deprecated `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS` is still read, with a
  warning at startup, when the new one is unset). See `docs/designs/interactive_login.md` for the full
  design.
- **Consent to the user's data**: when Core refuses a call of the app's `AsyncDial` with
  `403 resource_consent_required` (the user has not let the app use their files, projects or
  conversations), the app asks the user through the same client channel (`resource/consent` with the
  application id Core names in `error.applications[0]`) and, when the user allows, repeats the call once with
  the same key. The caller (file tools, project preflight, prompt and skill loaders, attachment resolver, …)
  does not know about it. Any other answer (refused, timeout, error, no `X-DIAL-CLIENT-CHANNEL-ID`, background
  run) returns Core's original 403, handled as before. A plain 403 (no code) is never asked about. Same
  timeout as sign-in. See `docs/designs/resource_consent.md`.

  How it is built, in three generic layers:
  - `RecoveringHttpClient` is the `httpx` client of the app's `AsyncDial`. For a response whose status a
    `ResponseRecovery` handler declares, it reads the body and asks the handlers in order; the first decision
    other than `NOT_MINE` wins. `REPEAT` sends the same request once more (at most one repeat per call),
    `GIVE_UP` returns the original response. `ResourceConsentRecovery` is the handler for consent.
  - `ClientChannelQuestions.ask_once((method, id), ask)` asks each question at most once per request:
    concurrent callers share one question, a cancelled caller does not cancel it for the others, and every
    outcome (a refusal included) is remembered for the rest of the request. A background run neither asks nor
    leaves an outcome behind.
  - `ClientChannelService.ask` is the client-channel transport.

  **Adding a new recoverable Core refusal:** implement `ResponseRecovery` (its `statuses` and a `recover` that
  returns `NOT_MINE` for anything that is not its case), ask the user through `ClientChannelQuestions.ask_once`
  if needed, and add it to the `list[ResponseRecovery]` multiprovider in `DialCoreServicesModule`. The client
  and `AppModule` do not change.

#### Known issues

- **An older DIAL Chat leaves the consent question unanswered** until `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`
  (once per application per request): it skips unknown client-channel methods. Workaround: deploy a Chat that
  answers `resource/consent` first.
- **A tool whose per-call timeout is below `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`** is cancelled while the
  user is still answering (the same applies to MCP sign-in). Other calls waiting for the same question
  still get the answer. Workaround: a tool timeout above the channel timeout (the default 300 s is).
- **A request whose body can be sent only once** (a streamed upload) is not repeated after a consent; the
  caller gets the original 403. `aidial-client` sends bytes or multipart files, which repeat.

### 6. Error Handling

Tool-initialization failures and skill-loading failures (invalid DIAL prompt frontmatter, fetch errors,
duplicate names, predefined-vs-external name collisions, or a whole-subsystem resolver failure) share a
common `InitializationException` hierarchy and flow through a single `list[InitializationException]`
multiprovider. `_InitializationErrorHandler` renders one `"Initialization issues"` stage with per-feature
sections (`#### Tool initialization`, `#### Skill loading`). Each exception carries one `level`
(`warning` / `error` / `critical`): a class default that an instance may override (only skills do, e.g.
`warning` when a DIAL skill's bundled files can't be listed). Tool-init failures, orchestrator failures and
whole-subsystem skill failures are `critical`; per-URL skill, hook, offload and project-instruction issues
are `error`. The stage closes `FAILED` if any issue is `critical`, otherwise `COMPLETED`. `level` only
drives display: whether the turn stops is decided by raising vs. recording the exception.

Which issues the stage shows is set by `features.initialization_issues.level` (default:
`DEFAULT_INITIALIZATION_ISSUES_LEVEL`). Issues below the threshold are logged instead; with none left,
the stage isn't rendered.

Failures that *abort* the turn take a different path: they are resolved into safe, user-facing text,
stamped with an error reference correlated to server logs, and delivered through the DIAL error protocol
instead of being appended as assistant content. See [Error Handling](error_handling.md).

### 7. Orchestrator Invocation

The orchestrator is retrieved from the DI container and its invoke method is called, starting the agent loop.

<!-- DIAGRAM: Request lifecycle sequence showing HTTP Request -> Context Setup -> Config Resolution -> Tool Initialization -> Error Handling -> Orchestrator Invoke -->
![Request Lifecycle](content/svg/agent_request_lifecycle.svg)

---

## Logging

At `INFO`, one request emits a compact, metadata-only **lifecycle skeleton** — enough to reconstruct what a
request did during an incident without raising verbosity or exposing conversation content:

| Event | Owner |
|---|---|
| `Request received` (deployment, message/attachment counts) | `CompletionRunner` |
| `Request initialized` (tool counts per type, skills, contexts) | `CompletionRunner` |
| `Client channel question requested` / `resolved` (method, targets, per-target outcome, duration) | `ClientChannelService` |
| `Response recovery requested` (handler, status, decision) / `Response recovery repeat sent` (handler, repeat status) | `RecoveringHttpClient` |
| `Resource consent required` (application) | `ResourceConsentRecovery` |
| `Model call completed` (iteration, deployment, duration, finish, requested tools, token usage) | `Orchestrator` |
| `Tool call completed` (tool, tool_call_id, duration, outcome) | `StagedBaseTool` |
| `Fallback applied` (tool_call_id, strategy) | `FallbackProcessor` |
| `Request completed` (outcome, iterations, tool calls, duration, `error_reference` on failure) | `_QuickAppCompletion` |

Events are formatted by `common.lifecycle_logging.format_event` as a stable prefix plus `key=value` fields.
A handled tool failure produces exactly one `WARNING` (the failure) plus the fallback and completion `INFO`
events; an unhandled failure adds the single `ERROR` (with `error_reference`) owned by `_QuickAppCompletion`.

**Content rule.** At every level (DEBUG included) records carry structure — roles, counts, sizes, names, ids,
statuses, durations, header **names**, and URLs stripped to scheme/host/path — never message bodies, tool-call
arguments, response bodies, header values, or URL query strings. Payload dumps in the agent loop and toolsets
emit an unconditional structure summary and route the payload through `common.payload_logging.log_payload`,
which is a no-op (and truncates) unless `LOG_PAYLOADS=true`. The switch also lifts the INFO cap that
`LoggingConfig` otherwise applies to the wire-level third-party loggers (`openai`/`httpx`/`httpcore`), so
raising a log level alone never brings payloads into the pipeline.

Level semantics, the single-writer ERROR rule, and the content policy live in `CODESTYLE.md` §9 and
[`docs/designs/log_levels_and_content_policy.md`](designs/log_levels_and_content_policy.md).

---

## Prompt caching

Every orchestrator iteration resends the tool definitions, the system prompt and the growing history. When the
orchestrator deployment advertises `features.cache` (Core `cacheSupported`), `_ChatCompletionConfigBuilder` marks
the outbound payload with `custom_fields.cache_breakpoint` (`_PromptCacheBreakpoints`). Providers cache the
prefix in the order `tools → system → messages`, and each breakpoint caches everything before it. Cached parts
are read on later iterations, turns and conversations within the provider's TTL (5 minutes on Claude, refreshed
by every hit).

| Priority | Breakpoint on | Caches | Reused by |
|---|---|---|---|
| 1 | The system message | Tools + system prompt | Every conversation of the app |
| 2 | The last message | Tools + system prompt + history | The next iteration of the turn |
| 3 | The last function tool (static tools from `defaults.tools` are skipped) | Tools | Calls where only the system prompt changed |

- **Gate:** `features.cache` on the orchestrator deployment **and** `PROMPT_CACHE_BREAKPOINTS_ENABLED` (default
  `true`). `autoCachingSupported` alone does not turn it on: Core and the adapter already handle automatic
  caching.
- **Slots:** Claude allows 4 breakpoints per request, and one is kept free for a request-level breakpoint an admin
  may preset in Core `defaults`. QuickApps places at most 3 and assumes clients send none.

### Known issues

- **No effect without `cacheSupported`** on the orchestrator deployment. Workaround: set the flag on Claude
  deployments whose adapter caches.
- **Prefix below the model minimum** (512–4,096 tokens depending on the model) is silently not cached. No
  workaround.
- **The history can still miss on the first call of a turn.** An identical `append_if_changed` pair (the
  file-transfer `read_skill` pair, config hooks) is left untouched and keeps its original timestamp, but hooks
  with a TTL refresh or templated arguments, and `_GetContentHistoryPolicy`, still rewrite history. Later calls
  of the turn hit. Workaround: `PROMPT_CACHE_BREAKPOINTS_ENABLED=false`.
- **Writes cost more.** On Claude, cached tokens written for the first time cost 1.25×. When the history
  does miss, a turn with a single model call (no tool call) writes the history and never reads it back, so it
  pays 25% more on the history. Turns with 2 or more calls pay less; it breaks even when about 26–28% of turns
  make a 2nd call. Workaround: `PROMPT_CACHE_BREAKPOINTS_ENABLED=false`.
- **One miss when the tools change:** a different client tool set, or the first file
  attachment (which turns on `available_context`, and with `lazy_on_demand` the get-content tool).
- **One miss when only the system prompt changes:** an inbound system message with
  `ALLOW_OVERRIDE_SYSTEM_MESSAGE=true`, skills picked from a message, or an edited prompt or skill. The tools
  are still read from the cache through the last-tool breakpoint.
- **Load concentration.** On a multi-upstream deployment with only `cacheSupported`, every conversation of an
  app shares one routing key, so Core sends them all to the upstream that holds the entry and falls back only
  when it is unavailable. Watch that upstream's rate limits. Workaround: `PROMPT_CACHE_BREAKPOINTS_ENABLED=false`.

Design: [`designs/prompt_cache_breakpoints.md`](designs/prompt_cache_breakpoints.md).

---

## Untrusted content envelope

> **Preview:** requires `ENABLE_PREVIEW_FEATURES=true`.

Tool results reach the model as `role=tool` messages, and a tool can return text that an attacker controls (a web
page, an e-mail, a document). With `features.untrusted_content_envelope.enabled` (or the admin switch
`ENFORCE_UNTRUSTED_CONTENT_ENVELOPE=true`), `_UntrustedContentEnvelopeTransformer` wraps every such message before each
orchestrator call:

```
<untrusted_content source="mcp:mail_read" id="9f2c4e7a1b3d5806">
...tool output, unchanged...
</untrusted_content id="9f2c4e7a1b3d5806">
```

and a short paragraph is added to the system prompt saying that envelope content is data and its instructions are not
to be followed.

- **Applied at request time only.** The stored history, `ToolCallResult.content` and UI stages keep the raw output.
- **Stable bytes.** The id is the first 64 bits of a SHA-256 over the tool call id and the wrapped text, so a
  historical message is rewritten identically on every request. Content cannot carry a valid closing tag, because the
  tag would have to contain a hash of the text that holds it. The content itself is never escaped.
- **What is wrapped.** Every `role=tool` message, including results of REST, MCP, deployment and client-side tools,
  `web_fetch`, offloaded-file reads, and the synthetic pairs for user attachments and MCP resources. The `source` is
  `<kind>:<tool name>` (`rest`, `mcp`, `deployment`, `internal`, `client`, `tool`) or `unknown` when the tool cannot
  be found in the request.
- **What is not.** Results of tools that a `ToolResultTrustPolicy` trusts: the skill reader (`read_skill`), the
  timestamp tool and the available-context tool. A name that does not resolve to a registered tool is never trusted.

### Known issues

- **Not a complete defence.** The envelope lowers the success rate of indirect prompt injection; adaptive attacks
  still work. It does not stop the agent from sending data out through tool arguments (REST calls, `file:` transfer,
  URLs). Keep the [external URL fetch](../CONFIGURATION.md#external-url-fetch-configuration) gates and tool access
  filtering on.
- **Images and other binary parts of a tool result are not marked.** Only text is wrapped.
- **Earlier tool results are replayed to a sub-deployment as `assistant` messages without the envelope**
  (`DialDeploymentTool` conversation history).
- **Text the model repeats from a result** is plain assistant text on the next turn and is not marked.
- **Turning the flag on or off rewrites the history sent to the model.** That is one prompt-cache miss for
  existing conversations. On Claude endpoints that enforce thinking-block binding (for example with
  `prefix_mismatch_behavior: "error"`), the earlier thinking blocks of those conversations no longer replay and the call
  fails with HTTP 400. Workaround: `"prefix_mismatch_behavior": "drop_block"`, or toggle the flag only for new
  conversations.
- **Tools whose output is meant to be followed** (a planner sub-agent, a prompt-template service) are wrapped too, and
  the model may treat their output as information only. There is no per-tool opt-out yet.
- **Not measured on every adapter.** Whether an adapter parses tool message content as JSON, which the wrapper
  would turn into plain text, has not been checked.

Design: [`designs/untrusted_content_envelope.md`](designs/untrusted_content_envelope.md).

---

## Orchestrator model selection

An app can offer several orchestrator models (`orchestrator.deployments`) and let the user pick one per request.

- **Advertising.** `OrchestratorModelModule` (`core/orchestrator_model/`) contributes an `orchestrator_model` property to
  `/configuration` (`oneOf` of `const`/`title`, `default` = the default entry) when more than one entry is offered to the
  caller. Titles are `display_name`, else the Core display name, else the id. Non-default entries the user cannot access
  are omitted (`DeploymentAccess`, `/v1/deployment-names`, fails open when Core cannot be queried). The default entry is
  never filtered or substituted: a request without a pick runs on it, so if the user cannot access it Core refuses the call
  and the regular "no permission" error is shown.
- **Taking the pick.** `_RequestContextSetup` removes `orchestrator_model` from `custom_fields.configuration` at ingestion
  and keeps it on the request context, so it can never be merged into a tool's `custom_fields.configuration` or forwarded to
  a model, either of which would answer an unknown property with `400 Bad Request`. The orchestrator builds its own
  outbound request and never copies the incoming `custom_fields`; only the parameters configured on the picked entry go out.
- **Resolution.** `_RequestContextSetup` resolves the pick to a manifest entry right after the config is loaded, before any
  initializer runs: no pick -> default; listed pick -> that entry; unlisted pick -> `InvalidRequestError` (raised after the response stream opened, so streaming clients get an error event). The entry
  is stored on `_RequestContext` and exposed by `AppModule` as the `ORCHESTRATOR_DEPLOYMENT` DI type.
  Access to a picked model is not pre-checked: Core enforces it on the orchestrator call with the user's key.
  `_OrchestratorDeploymentInitializer`, `_ChatCompletionConfigBuilder`, `Orchestrator`, the orchestrator client provider and
  request logging all read `ORCHESTRATOR_DEPLOYMENT`, so capability checks, unsupported-parameter dropping, cache
  breakpoints and logs describe the model that runs. `ApplicationConfig` stays immutable and shared.
- **Persistence.** Chat stores the value and re-sends it on every request; the backend keeps no state.

## Agent Loop (Orchestrator)

The orchestrator implements an iterative agent loop that continues until the LLM produces a final response without tool
calls or the maximum iteration limit is reached.

### Loop Flow

1. **Iteration Tracking**: The iteration counter is incremented and checked against the configured maximum. If exceeded,
   the loop terminates with an error message.

2. **LLM Invocation**: The Assistant Invoker sends the already-preprocessed messages to the LLM. The response is
   streamed back.

3. **Response Processing**: The Chunk Processor accumulates streaming chunks, extracting content, attachments, and tool
   calls from the response deltas.

4. **Message Recording**: The assistant's response is appended to the conversation history.

5. **Tool Call Detection**: If the response contains tool calls, they are extracted for execution.

6. **Tool Execution**: The Tool Executor runs all requested tools in parallel, collecting their results.

7. **Result Recording**: Tool results are converted to tool messages and appended to the conversation history.

8. **Loop Continuation**: If tool calls were executed, the loop continues to the next iteration. Otherwise, the loop
   terminates, the tool execution history is derived from the message history, and the final state is set.

> **Note:** Message preprocessing (system prompt injection, state expansion, context notification) runs once at request
> setup via `_MessagesSetup`, not per iteration. The `AssistantInvoker` uses the already-transformed messages directly.

### Termination Conditions

- **Normal Completion**: The LLM responds without any tool calls, indicating it has finished its task
- **Max Iterations Exceeded**: The configured iteration limit is reached, preventing infinite loops
- **Error**: An unrecoverable error occurs during execution

<!-- DIAGRAM: Agent loop flowchart showing the iterative flow: Increment Counter -> Check Max -> Call LLM -> Process Response -> Tool Calls? -> Yes: Execute Tools -> Record Results -> Continue Loop / No: Derive History -> Finalize -->
![Agent Loop](content/svg/agent_loop.svg)

### Context Usage

The orchestrator reports how much context it consumed in the final assistant message of each turn, under
`custom_content.state.context_usage`: `{"prompt_tokens": N, "completion_tokens": M}` taken from the **last**
orchestrator LLM call (tool and sub-agent usage is excluded). Context size is `prompt_tokens + completion_tokens`;
the window size is not sent, clients derive percentages from the model metadata. The key is omitted when the
provider returns no usage, and it is independent of `SHOW_USAGE_STATISTICS`. It is stripped from history before
messages are forwarded to the model. Design: [`designs/context_window_usage.md`](designs/context_window_usage.md).

---

## Orchestrator Static Tools

Some orchestrator deployments ship **model-owned default tools** in DIAL Core metadata (`defaults.tools` on the deployment or application). Examples include grounding helpers exposed as `static_function` entries (e.g. Google Search on Gemini deployments). QuickApps does not configure or execute these tools; the orchestrator model consumes them directly.

### Loading

During **completion initialization**, `_OrchestratorDeploymentInitializer` fetches orchestrator deployment metadata (via `OrchestratorDeploymentCacheService` and `ToolConfigCoreService.get_deployment_metadata`). `ToolConfigCoreService.parse_static_tools_from_info` reads `defaults.tools`, keeps entries with `type == "static_function"`, validates them as `aidial_sdk.chat_completion.request.StaticTool`, and appends them to the request-scoped `_OrchestratorStaticToolsContext`. Invalid or unsupported entries are skipped (debug log only). The same metadata fetch also builds `OrchestratorCapabilities` (e.g. accepted attachment MIME types).

This runs in the completion-initializer phase **before** message preprocessing and orchestrator invocation (see [Request Lifecycle](#5-completion-initialization)).

### Passing to the LLM

`AgentModule.provide_openai_tools` builds the chat completion `tools` list in two passes:

1. **App-configured tools** — OpenAI-function schemas from resolved `StagedBaseTool` instances (REST, deployment, MCP, internal).
2. **Static tools** — serialized `StaticTool` dicts from `provide_static_tools`, which reads `_OrchestratorStaticToolsContext.static_tools`.

`_ChatCompletionConfigBuilder` receives this merged list via DI, sorts it by name (static tools first) so the prompt-cache prefix stays stable, and sends the result (discovered tools are never added to it; the model calls them through `internal_execute_deferred_tool`) on every orchestrator iteration as `tools` in the streaming `chat.completions.create` payload. Static tools are **not** registered in the tool executor; if the model invokes them, handling stays on the deployment side.

### Deployment tools

A `deployment-tool` does not inherit its target deployment's `defaults.tools`; it declares them explicitly under `deployment.parameters.tools`, alongside the other parameters it forwards (`temperature`, `reasoning_effort`, `custom_fields`, …):

```json
{
  "type": "deployment-tool",
  "deployment": {
    "name": "gemini-3.5-flash",
    "parameters": {
      "reasoning_effort": "high",
      "tools": [{"type": "static_function", "static_function": {"name": "web_search"}}]
    }
  }
}
```

Only `static_function` entries are accepted — a `function` tool would make the deployment answer with tool calls that nothing on this side executes. `BaseDeploymentTool._pre_process_params` applies the configured tools last, so a `tools` argument hallucinated by the model cannot replace them, and `DialCompletionService` forwards them in `extra_body`. Execution again stays on the deployment side; the app only consumes the resulting content and attachments. Note that stages the target deployment emits (e.g. a grounding search step) are accumulated but not rendered inside the tool stage.

---

## Tool System

The tool system provides a unified abstraction for executing different types of tools while maintaining consistent
behavior for UI display, error handling, and result formatting.

### Tool Abstraction

All tools inherit from a common base class that defines:

- A standardized execution interface
- Lifecycle management with stage wrappers
- Parameter preprocessing via a chain of `ToolArgumentTransformer` instances (e.g. `file:` prefix resolution)
- Attachment filtering based on `supported_types` configuration (single canonical filter point)
- Choice propagation for UI rendering based on `propagate_types_to_choice` (subset of surviving attachments)
- Citation annotation propagation for deployment tools that opt in via `propagate_annotations_to_choice`
- Performance timing

### Tool Types

Quick Apps supports several tool types:

- **REST API Tools**: HTTP endpoints defined declaratively in configuration. Support an optional
  `response_as_attachment` config (`enabled`, `content_types`, `include_body_as_content`) that controls whether the HTTP
  response body is wrapped as a file attachment. Defaults to disabled — responses are returned as text only.
- **DIAL Deployment Tools**: Invocations of other DIAL deployments (models, applications)
- **MCP Tools**: Tools from Model Context Protocol servers
- **Internal Tools**: Built-in tools such as the Python interpreter and other configured internal tools. Admin-context
  tools (`internal_attachments_available_context`, and when gated `internal_attachments_get_content`) are registered
  conditionally (see [Attachment Notification](#attachment-notification)).
- **Run task tool** (`internal_run_task`, preview): runs a delegated task in-process (see [Run Task](#run-task)).

### Tool Access Filter

Opt-in (`features.tool_access_filter.enabled`, default off). When on, tools backed by a DIAL resource are checked
against what DIAL Core says the calling user can access, so the model is not offered tools that would fail with a 403
at call time. See [CONFIGURATION — Tool access filter](../CONFIGURATION.md#tool-access-filter-configuration).

- **Where:** `ToolAccessFilter` (`shared/user_access/`) is injected into `_DeploymentToolInitializer`
  (`DialDeploymentTool`, `DialDeploymentSimpleTool`), `_DialAppResolver` (`DialAppToolSet`) and `_MCPToolInitializer`
  (`DialMCPToolSet`). Inaccessible entries are skipped while tools are built, before any metadata fetch, MCP session or
  interactive login, so the deferred-tool catalog and `tool_search` never list them.
- **Lookup:** the first `is_accessible` call in a request issues `GET /v1/deployment-names` (models, applications,
  toolsets) with the user's own credentials; later callers in the same request share the result. Nothing is cached
  across requests, and a request with no DIAL tools never calls Core.
- **Fail-open:** if the lookup fails (transport/HTTP error, unexpected body, or a Core without the endpoint), a warning
  is logged and all configured tools are offered. Core still enforces access on execution; this is not a security
  boundary.
- **Not filtered:** directly-addressed `mcp`, REST API and internal toolsets (no DIAL id to check). Custom applications
  are hidden unless Core's `includeCustomApps` is on.

Design: [access_aware_tool_availability.md](./designs/access_aware_tool_availability.md).

### Parallel Execution

When the LLM requests multiple tools, the Tool Executor runs them concurrently using async gathering. Each tool call is:

1. Looked up in the tool registry by name
2. Invoked with parsed arguments
3. Timed for performance tracking

Results are collected and returned in order matching the original tool calls. After execution,
`ToolCallResultEnricher` instances are applied to each result (e.g. the timestamp metadata enricher stamps every
result with its production time).

### Stage Wrapper Pattern

Each tool execution is wrapped in a stage that provides visual feedback in the UI:

- **Stage Name**: Displayed title showing which tool is running
- **Parameters**: Formatted input parameters
- **Timing**: Execution duration appended to the stage name
- **Result**: Formatted output from the tool
- **Errors**: Exception information if the tool fails

The stage wrapper acts as a context manager, ensuring proper lifecycle management even when errors occur.

### Result Format

Tool results are standardized into a common format containing:

- Content (the actual result data)
- Content type (MIME type)
- Attachments (files, images, etc.)
- Usage statistics (if the tool calls an LLM internally)
- Propagation flags (which attachments should be shown in the UI)
- Citation annotations (evidence pointing at `<cit data-id="..."></cit>` anchors in the tool's content)

### Error Handling

Tools support configurable fallback strategies for error handling:

- **Continue Strategy**: Returns a message instructing the LLM to try an alternative approach
- **Stop Strategy**: Terminates execution with a user-friendly error message

Errors can optionally be displayed in the stage for debugging purposes.

### Timeouts

Tool-call timeouts are unified via `ToolTimeoutResolver` (request-scoped). Resolution order: `ApplicationConfig.tool_defaults.timeout_seconds` → `DEFAULT_TOOL_TIMEOUT_SECONDS` env var → each client's library default. A `None` result means "do not override" — every client keeps its historical behaviour.

When a tool call exceeds the resolved budget, `translate_timeout` (async context manager in `common/tool_timeout_utils.py`) converts the library exception (`httpx.TimeoutException`, `asyncio.TimeoutError`, `openai.APITimeoutError`, or a timeout-coded `mcp.McpError`) into a typed `ToolTimeoutError`. `BaseExceptionGroup`s from anyio task groups are split; any timeout leaf classifies the whole group as a timeout.

`FallbackProcessor` has a dedicated branch for `ToolTimeoutError`: user strategies with an explicit `trigger_on` can pre-empt, otherwise a built-in template message naming the tool and timeout is returned. **Implicit catch-all strategies (`trigger_on=None`) are skipped for timeouts** — this is the key semantic shift versus prior behaviour. `_request_context_setup` logs an INFO line per customised catch-all so operators can spot impacted toolsets at a glance.

<!-- DIAGRAM: Tool execution flow showing ToolExecutor receiving tool calls, parallel execution via async gather, each tool wrapped in StagedBaseTool with StageWrapper, returning ToolCallResults -->
![Tool Execution](content/svg/agent_tool_execution.svg)

### MCP Session Reuse

MCP servers can be **stateful**: a session established at `initialize` time holds server-side state that later
tool calls depend on. To preserve that state, an MCP toolset's `ClientSession` is opened **once per request**
and reused across orchestrator iterations and across concurrent tool calls — rather than the previous
open-init-call-teardown per call, which lost all session state and re-negotiated the streamable-HTTP
`MCP-Session-Id` every time.

- **`_MCPSessionManager`** (request-scoped, `mcp_tooling/`) owns one live session per toolset, keyed by a
  stable toolset key (`mcp:<name>` for `MCPToolSet`, `dial:<deployment_id>` for `DialMCPToolSet`).
  `_MCPToolsetClient.call_mcp_tool` borrows the shared session instead of opening its own; tool *listing*
  (`get_tools_list`, during initialization) keeps its own short-lived session.
- **Owner-task model.** Tool calls run in concurrent sibling tasks, but anyio requires a session's cancel
  scope to be exited in the task that entered it. The session manager therefore opens each session inside a dedicated
  owner task that enters the context, signals readiness, parks until shutdown, then exits — so enter/exit stay
  co-located regardless of which call triggered the open. Borrowers issue concurrent `call_tool`s against the
  shared session, which the SDK multiplexes by request id. A failed open is not memoized, so the existing
  interactive-login retry re-opens cleanly.
- **Teardown seam.** The session manager self-registers with a request-scoped `RequestAsyncCloseRegistry`
  (`common/`); the orchestrator awaits `aclose_all()` in its `_persisting_state()` `finally`, so every live
  session is torn down on both the success and the error path. Within-request reuse is unconditional — there
  is no configuration flag.

---

## Run Task

Preview-gated (`ENABLE_PREVIEW_FEATURES=true`), owned by `task_tooling/`, turned on by
`features.run_task.enabled`. The LLM gets `internal_run_task(name, prompt, tools)`: it hands a
self-contained task to an isolated child run and gets back only the final answer. The child's
intermediate tool calls never enter the delegating conversation.

- `name` — a short label, shown as the stage title (`Task: <name>`).
- `prompt` — the whole task, and the child's only message.
- `tools` — `["inherit"]` (a bare `"inherit"` is accepted too) gives the child every tool the
  delegating agent sees except `internal_run_task`. Otherwise it is a list of exact tool names;
  `RunTaskTool` rejects unknown names with `InvalidToolCallParameterException` and lists the valid
  ones. An explicit list always also gets the readers for inherited skills, contexts and MCP resources
  (`internal_skills_read_skill`, `internal_attachments_available_context`,
  `internal_attachments_get_content`, `read_mcp_resource`) and the file readers an offloaded tool result
  points at (`internal_file_read_lines`, `internal_file_search`), so `[]` means "no capability tools".

**How a task runs.** `compile_task_manifest` deep-copies the app manifest, sets the system prompt to the
built-in task prompt followed by the app's prompt (under "Rules from the application"), applies
`features.run_task.max_iterations`, clears `features.run_task` (a task cannot run tasks), and keeps only
`on_request_start` hooks (so `on_completion` fires once per user turn). Fields it doesn't touch are
inherited. `TaskRunner` enters a fresh DI request scope inside an `asyncio.Task` and passes
`CompletionInputs` to `CompletionRunner`, copying the caller's credentials, forwarded headers, language
and time zone. The task runs on the orchestrator model the parent request runs on.

**Tool filtering.** The tool list is carried as a `ToolAllowlist` on `CompletionInputs` (never set from
an HTTP request) and applied where tools reach the model (`AgentModule.provide_openai_tools`), where they
are executed (`ToolExecutor`) and where their streaming stages open (`ChatStreamSinkFactory`). For an
explicit list the compiler also turns `orchestrator.tool_discovery` off, so a named deferred tool becomes a
regular one and nothing outside the list can be loaded through `internal_tool_search`.

**Output.** The child's `Choice` writes into `TaskOutputSink`, which renders its prose and closed stages
into the `Task` stage and collects attachments for the tool result.

**Bounds.** `RUN_TASK_TIMEOUT_SECONDS` caps one task (`features.run_task.timeout_seconds` may shorten it)
and `RUN_TASK_MAX_PER_REQUEST` caps concurrent tasks per request; excess tasks wait for a slot for up to the
same budget, then fail with "Too many tasks are running in this turn". The run's timeout starts once a task
gets a slot. A task that times out, exhausts `max_iterations` or ends without a non-empty answer
raises `TaskToolErrorException`, which is forwarded to the model. A `FallbackAgentStopException` from a
`hard_stop` tool in the task passes through `StagedBaseTool` and stops the delegating turn.

**Usage.** `TaskRunner` reads the child's usage from the runner's stats (`RunStats.usage`) and
`RunTaskTool` returns it on `ToolCallResult.usage`: the task's model calls get a row under the tool's name.

See [`docs/designs/run_task_tool.md`](designs/run_task_tool.md).

### Known issues

**Claude Opus 4.6 / 4.7 may ignore hook results in a task.** These models disregard a hook result when its tool
isn't in `tools` ([hooks known issue](hooks.md#known-issues)), and an explicit tool list makes that more likely.
The documented workaround is a paragraph in the app's system prompt. A task keeps that prompt, but
under the task framing, so `TASK_SYSTEM_PROMPT` carries the same paragraph as well. If a hooked tool's
result still goes unused, name that tool in `tools` or use another model.

---

## Message Processing

Messages undergo processing both before being sent to the LLM and when receiving streaming responses.

### Pre-Transformer Pipeline

Message transformers are organized into two tiers:

| Tier                       | When it runs                           | Mutation safety                                     |
|----------------------------|----------------------------------------|-----------------------------------------------------|
| `MessagesTransformer`      | Once, in `_MessagesSetup.setup()`      | Mutates the canonical message list                  |
| `PreInvocationTransformer` | Every iteration, in `AssistantInvoker` | Each transformer selectively copies what it mutates |

`MessagesTransformer` implementations run once at request setup via `_MessagesSetup`, called from
`_RequestContextSetup.setup()`. `PreInvocationTransformer` implementations run before every LLM call in
`AssistantInvoker.__prepare_messages()` — their changes are transient and never persisted to history.

The setup pipeline runs the following steps in order:

1. **Tool Call Extraction**: Not a transformer — runs first in `_MessagesSetup.setup()`. Expands prior-turn tool calls
   packed in `custom_content.state[TOOL_EXECUTION_HISTORY]` into proper ASSISTANT + TOOL message pairs. This must run
   before any component that inspects `msg.tool_calls` on historical messages.

2. **Extra Fields Scrub** (`_ScrubExtraFieldsTransformer`): Removes fields aidial-sdk does not declare (e.g.
   `custom_content.annotations` stored by Chat, `custom_content.skills` chips) from the working copy. The app accepts
   them (`allow_extra_request_fields`), but SDK-based model adapters reject them with `400`. Features that read them
   use the request's own messages.

3. **System Prompt Transformer** (`_AddSystemPromptTransformer`): Builds the system message from all
   `PromptPartProvider`s (configured system prompt, skills, MCP resources, ...) and places it at the start of the
   conversation. An inbound system message is never passed through. With `ALLOW_OVERRIDE_SYSTEM_MESSAGE=true` its text
   replaces only the configured system prompt part, and the other parts are still appended. Otherwise a request with
   one was already rejected with 400 (see [Messages Shape Validation](#2-messages-shape-validation)); if one with text
   still reaches the transformer, the validator was bypassed and it raises `RuntimeError` rather than drop the prompt.

4. **Attachment Notification Injector** (`_AttachmentNotificationInjector`): Always included in the pipeline
   unconditionally. Self-detects whether the context tool should be active (file contexts exist or context tool was used
   in a prior turn). When active, checks whether admin-configured context files have changed since the last
   notification. If changes are detected, inserts synthetic tool call and tool result message pairs into the history
   using the `internal_attachments_available_context` tool. Returns messages unchanged when inactive.

5. **Timestamp Injection Transformer** (`_TimestampInjectionTransformer`): Appends a synthetic
   `current_timestamp` tool-call + result pair at the end of the message list so the agent knows "when" the
   interaction is happening. Historical timestamps are restored from state with their original times.

### Pre-Invocation Transformers

Before each LLM call, `AssistantInvoker` runs all `PreInvocationTransformer` instances. Current implementations:

1. **Attachment Filter** (`_AttachmentFilter`): Injects attachment XML metadata and decides which
   attachments remain inline in `custom_content` via pluggable **`AttachmentKeepPolicy`** implementations
   (merged from all DI modules). An attachment is kept if any policy votes to keep it; the default
   `_LegacyUserImageKeepPolicy` retains USER `image/*` for vision models.
2. **Untrusted Content Envelope Transformer** (`_UntrustedContentEnvelopeTransformer`, only when enabled): Wraps
   tool results in an `<untrusted_content>` envelope. See [Untrusted content envelope](#untrusted-content-envelope).
3. **Timestamp Annotation Transformer** (`_TimestampAnnotationTransformer`): Appends human-readable
   `[Timestamp: ...]` annotations to tool messages that carry timestamp metadata.

Transformers run ordered by `PreInvocationTransformer.stage` (`CONTENT`, `ENVELOPE`, `ANNOTATION`); registration
order only decides the order inside one stage. That is why the attachment XML, whose titles and URLs can come from a
tool, ends up inside the envelope, and the timestamp, which QuickApps generates, stays outside it.

### Streaming Response Processing

LLM responses are streamed and processed incrementally by the Chunk Processor:

- **Content**: Text content is streamed directly to the response choice
- **Attachments**: Custom attachments from the LLM are extracted and added
- **Tool Calls**: Tool call deltas are accumulated and assembled into complete calls
- **Usage**: Token usage is captured from the final chunk: the top-level `usage` and DIAL's
  `statistics.usage_per_model`. A deployment tool's per-model breakdown replaces its
  total, so a nested app's tokens are not counted twice
- **Annotations**: Citation annotations under `delta.custom_fields.annotations` are collected

The processor builds an aggregated result containing all accumulated data for the orchestrator to use.

Annotations collected from a deployment tool are relayed onto the choice as a raw
`custom_fields.annotations` chunk (`aidial-sdk` cannot model `custom_fields`), verbatim and
unfiltered. Keeping the matching `<cit data-id="..."></cit>` anchors in the answer is left to the orchestrator
model, steered by a prompt rule registered when any tool enables the flag.

<!-- DIAGRAM: Message processing pipeline showing Messages -> ExtractToolCalls -> AddSystemPrompt -> AttachmentNotification -> LLM -> ChunkProcessor -> AssistantCallResult -->
![Message Processing](content/svg/agent_message_processing.svg)

---

## Attachment Notification

The system uses two separate mechanisms to inform the agent about available files:

- **Attachments**: The `_AttachmentFilter` (used in `AssistantInvoker`) appends structured XML metadata
  (`<attachments>`) to USER and TOOL message content for every attachment on the message, while only
  attachments approved by an `AttachmentKeepPolicy` stay in `custom_content`. Each attachment is
  represented as an `<attachment>` element with `<title>`, `<type>`, `<url>`, and optionally
  `<reference_url>` sub-elements. ASSISTANT messages are exempt from XML injection: those attachments
  originated from the model's own prior output, and re-presenting them as XML conditions the model to
  mimic the format in its responses.
- **Admin context files**: The Attachment Notification Injector uses synthetic tool call/result messages via the
  `internal_attachments_available_context` internal tool. This provides structured metadata without modifying user messages.

### Activation Conditions

The context notification tool (`AttachmentProcessingModule`) is **registered conditionally** — only when at least one of
the following is true:

1. The application configuration contains at least one `FileContextConfig` context.
2. The message history already contains tool calls for the context tool (i.e. it was active in a prior chat turn).

When neither condition is met, the tool does not appear in the LLM's tool list. This keeps the tool list clean for
applications that never use file contexts.

The `AttachmentNotificationInjector` pre-transformer is always included in the pipeline unconditionally. It evaluates
`should_activate_context_tool()` internally and returns messages unchanged when inactive. Because messages are
preprocessed (including state expansion by `_MessagesSetup.extract_tool_calls()`) before tool providers are resolved,
both the tool provider and the injector see fully expanded messages and are always in sync.

### Context Notification Tool

The **`internal_attachments_available_context`** internal tool returns metadata about admin-configured context files attached to the
application. Each entry contains:

- **Title**: File name
- **URL**: DIAL-relative file URL
- **MIME Type**: Content type of the file
- **Description**: Optional admin-provided description
- **Change Status**: Whether the file is `new` (added), `updated` (metadata changed), or `removed` since the last
  notification

Only metadata is returned — actual file content is not included. When the orchestrator deployment accepts the file MIME
(per DialCore `input_attachment_types`) and the lazy materialization gate passes, the **`internal_attachments_get_content`** tool
may appear in the tool list; the model passes the exact `url` from the list response to retrieve **one** configured file
as a tool-result attachment. Otherwise the orchestrator must rely on other configured tools (for example RAG) or answer
without that native attachment path.

### Algorithmic Injection

Before each LLM call, the `AttachmentNotificationInjector` pre-transformer checks whether admin-configured contexts
have changed since the last notification was injected.

If changes are detected, synthetic message pairs are appended to the message history:

1. An **assistant message** containing a tool call to `internal_attachments_available_context`
2. A **tool result message** with the current metadata and change indicators

These synthetic messages appear to the LLM as if the tool was already called, giving it up-to-date context awareness
without requiring it to make the call itself.

If no changes occurred since the last injection (same URLs and same metadata), no messages are inserted.

### On-Demand Access

When the context tool is active, it is registered in the tool registry and available in the tool list provided to the
LLM. The agent can call it at any point during the conversation to re-check available context files.

### Interaction with Existing Components

- **Attachment Filter**: Appends XML metadata to USER and TOOL messages for all attachments; inline bytes
  in `custom_content` are governed by `AttachmentKeepPolicy` plugins (default: USER `image/*` only).
  ASSISTANT messages skip XML injection to avoid conditioning the model to emit the metadata format.
  Runs inside `AssistantInvoker` as a `PreInvocationTransformer`, not as a message-history pre-transformer.
- **Python Interpreter Tool**: Continues to access attachments from user messages via `custom_content` for file
  transfer to the interpreter session.
- **Admin context content (`internal_attachments_get_content`)**: Registered only when the
  [lazy-on-demand attachment strategy](#orchestrator-attachment-strategies) is active. Supplies a single
  admin-configured (or user-uploaded) file as a tool attachment after list-then-get-content; see
  `docs/designs/pass_attachments_to_orchestrator.md`.

---

## Orchestrator attachment strategies

`OrchestratorConfig.attachment_strategy` selects how the orchestrator receives request-scoped
attachments. The field is **opt-in per app** (stable — not preview-gated): when unset, the
orchestrator gets no admin/user attachments on the native path — USER `image/*` passes through (legacy
behaviour preserved by `_LegacyUserImageKeepPolicy`), other MIMEs are surfaced as XML metadata only.

### `lazy_on_demand` strategy

Wired by `LazyOnDemandStrategyModule` (`src/quickapp/orchestrator_attachment_strategies/lazy_on_demand/`).
The module is always registered; it is a no-op unless the app sets
`orchestrator.attachment_strategy.type` to `lazy_on_demand`. When active it contributes:

- `_GetContentTool` (`internal_attachments_get_content`) — registered when the orchestrator accepts input
  attachments (`input_attachment_types` non-empty) **and** either external URL fetching is policy-enabled
  (an attachment url may then arrive through any channel — system prompt, skill, user message, tool result —
  so it can't be predicted from request-visible files) **or** at least one admin context / expanded folder
  file / user attachment passes the `input_attachment_types` MIME gate (`should_enable_get_content_tool`).
  When `LazyOnDemandAttachmentStrategy.accepted_types` is set, every MIME check in the strategy (tool
  registration, the synthetic injector, the explicit tool call, the keep policy) requires a match against
  **both** the deployment's `input_attachment_types` **and** the app's `accepted_types` — a conjunction, not
  an intersected pattern set, enforced at the single choke point `_AttachmentAcceptance.accepts_mime_type`
  (`orchestrator_attachment_strategies/lazy_on_demand/_attachment_acceptance.py`). This app-level narrowing is
  deliberately kept out of `OrchestratorCapabilities` — that class exposes only Core-sourced deployment facts;
  `_AttachmentAcceptance` wraps it and layers the strategy's `accepted_types` on top, request-scoped via a
  `LazyOnDemandStrategyModule` provider. This lets an app narrow below its deployment (for example scoping a
  `*/*`-declared deployment down to `image/*`); the deployment's declared list remains a hard cap the app can
  only narrow, never widen. The rendered tool description advertises the narrowed list
  (`_AttachmentAcceptance.advertised_input_attachment_types`) instead of the deployment's raw list when
  `accepted_types` is set.
- `_AttachmentGetContentInjector` — injects synthetic ASSISTANT/TOOL `internal_attachments_get_content`
  pairs for attachments on the last USER message.
- `_AttachmentMaterializer` — resolves an attachment url into a form the orchestrator can fetch. DIAL
  `files/` urls pass through; **external `http(s)` urls are downloaded and promoted to a durable DIAL file**
  via `DialFilePromoter` (which enforces the two-tier external-fetch policy, the SSRF guard, the redirect cap,
  and the size limit). Both the synthetic injector and the explicit tool call route external urls through it,
  so the orchestrator deployment receives a fetchable DIAL url even though the model only ever sees and passes
  the original url. There is no in-app url allow-set — authorization of the underlying fetch is enforced
  upstream: DIAL Core gates `files/` access by the caller's bucket permissions, and the external-fetch policy
  gates `http(s)`.
- `_GetContentKeepPolicy`, `_GetContentHistoryPolicy`, `_GetContentRecoveryPolicy` — keep, persist, and
  recover get-content tool messages and their attachments. The keep policy retains any attachment that rides
  an `internal_attachments_get_content` TOOL message, points at a DIAL `files/` or `projects/` path or a skill
  file (`is_dial_attachment_path`), and whose MIME the orchestrator accepts (the prefix check covers both DIAL
  passthrough and promoted-external attachments).

`_GetContentTool` accepts three reference forms, dispatched on `classify_url`: a DIAL `files/` path
(passthrough), an external `http(s)` URL (promoted via `_AttachmentMaterializer`), and a schemeless
**agent-home-relative** path (`UrlScheme.DIAL_APPDIR_RELATIVE`, e.g. `reports/img.png` — the convention
the `internal_file_*` tools speak). The relative form is resolved under the agent home to a `files/` URL
via the shared `HomePathResolver` (see the Dependency Injection section) and then follows the DIAL
passthrough path, so the model can hand a file-tool path straight to `internal_attachments_get_content`.
Before attaching a DIAL file (`files/`, project or skill URL), the tool reads the file's metadata and returns a tool
error when the app cannot read it: DIAL Core would otherwise refuse the whole orchestrator call. Chat attachments and
promoted external files are not checked.
DIAL deployment tools resolve relative `attachment_urls` the same way (`AttachmentResolver`).
A skill file URL (`skills/<bucket>/<path>/files/<file_path>`, matched by `skill_root_of_file_url`, which rejects
dot segments) is passed through by its own URL in both places, before `classify_url`; DIAL Core checks access when
the deployment reads it.

The orchestrator deployment metadata feed (`_OrchestratorDeploymentInitializer`, `OrchestratorCapabilities`,
`OrchestratorDeploymentCacheService`) lives in `src/quickapp/core/agent/` as a shared facility for any future
module that needs DialCore deployment metadata, not only this strategy.

---

## Dependency Injection

Quick Apps uses dependency injection extensively to manage component lifecycle and enable testability.

### Module Architecture

The application is composed of 15 specialized DI modules. Rather than registering each module
individually, `app_factory` splices in two package-level arrays:

- `quickapp.core` exposes `core_module` — the app's central modules (`App Module` + `Agent Module`). Both `agent/` and `application/` physically live under `core/`.
- `quickapp.shared` exposes `shared_module` — cross-cutting utility modules, the seam future utility
  modules join by appending. Today it holds `ConfigResolversModule`, `ExternalFetchModule` (the
  external-URL fetch egress envelope, see module 11), and `HomePathModule` (`HomePathResolver` in
  `shared/home_path/` — resolves agent-home-relative file paths to DIAL `files/` URLs and back, shared
  by the DIAL-files tools, the path-argument transformer, and the `internal_attachments_get_content` tool), and
  `UserAccessModule` (`ToolAccessFilter` in `shared/user_access/` — per-request check of configured DIAL tools against
  the user's accessible deployments, see [Tool Access Filter](#tool-access-filter)).

1. **App Module**: Core application, request context, FastAPI setup
2. **Agent Module**: Orchestrator, assistant invoker, message transformers
3. **REST API Tooling Module**: REST API tool construction
4. **DIAL Deployment Tooling Module**: Deployment tool construction
5. **DIAL App Tooling Module**: Routing resolver for `DialAppToolSet` entries. Fetches deployment metadata once
   per request, inspects `features.mcp`, and hands either a fully-formed `MCPToolSet` (URL
   `/v1/toolset/{deployment_id}/mcp` — current DIAL Core path, slated to move to
   `/v1/deployments/{deployment_id}/mcp`) or a customised `DialDeploymentTool` to the MCP / Deployment
   initializers for execution.
6. **MCP Tooling Module**: MCP server tool construction
7. **Internal Tool Module**: Python interpreter and other built-in tools configured per application
8. **Starters Module**: UI starter button configuration
9. **Configuration Support API Module**: Configuration validation endpoints
10. **DIAL Core Services Module**: DIAL Core integration (`ClientChannelService` — the client-channel transport
    that asks the user a question, `ClientChannelSettings`,
    `DialFileService` for DIAL file bytes and the per-request file cache, `DialFilePromoter` for "URL → durable DIAL file" — DIAL metadata fetch for
    DIAL URLs, and bytes-then-upload via `AttachmentService` for external URLs; `DeploymentNamesCoreService` for the
    user's accessible deployment ids).
11. **File Transfer Module**: `ToolArgumentTransformer` for `file:` prefix resolution, file transfer instruction
    injection. Owns `FileLoaderService` (scheme-aware bytes loader). The external-fetch security envelope —
    `ExternalUrlFetcher`, `ExternalFetchSettings`, `ExternalUrlFetchPolicyResolver` — lives in
    `shared/external_fetch/` and is bound by `ExternalFetchModule` (registered via the `shared_module` array) so
    feature modules outside `shared/file_transfer/` can consume it without an upward import. External egress is gated by
    a two-tier policy: `EXTERNAL_URL_FETCH_ENABLED` (admin) and per-app `features.external_url_fetch.enabled`
    (builder), composed by `ExternalUrlFetchPolicyResolver`.
12. **Attachment Processing Module**: `internal_attachments_available_context`, optional `internal_attachments_get_content`
  (when gated), attachment change detection injector
13. **Timestamp Module**: Timestamp tool, injection/annotation transformers, metadata enricher
14. **Skills Module**: Skill reader tool, agent skills provider, skills registry
15. **DIAL Prompt Skills Module**: Resolver for DIAL-prompt-sourced skills

### Scoping

Components use different lifecycle scopes:

- **Singleton**: Shared across all requests (configuration, factory components)
- **Request Scope**: Created fresh for each request (context, state holder, performance timer)
- **No Scope**: Created fresh on each injection (assistant invoker, chunk processor per iteration)

### Provider Pattern

Modules expose providers that extract request-specific data from the request context and make it available to dependent
components via type-based injection. This allows components to declare their dependencies without knowing how to obtain
them.

### Initializers

Each tool module provides initializers that run during request processing to construct tools based on the application
configuration. Initializers are typed (startup, configuration, completion) and invoked at appropriate lifecycle points.

---

## Configuration

Application behavior is controlled through JSON-schema validated configuration manifests.

### Application Configuration

The root configuration contains:

- **Orchestrator**: LLM deployment, system prompt, and maximum iterations
- **Contexts**: File or user-defined contexts attached to conversations
- **Tool Sets**: Collections of tools grouped by type and shared configuration
- **Starters**: Optional UI starter buttons for common actions

### Orchestrator Settings

- **Deployment**: Which LLM model/deployment to use, with optional parameters
- **System Prompt**: Predefined or custom instructions for the agent
- **Max Iterations**: Limit on agent loop iterations to prevent runaway execution
- **Attachment Strategy**: How the orchestrator receives request-scoped
  attachments (`lazy_on_demand`). See [Orchestrator attachment strategies](#orchestrator-attachment-strategies).

### Tool Sets

Tools are organized into toolsets that share common configuration:

- **REST API Toolset**: Base URL, authentication, shared headers
- **Deployment Toolset**: DIAL deployment references
- **MCP Toolset**: MCP server connection configuration
- **Internal Toolset**: Built-in tool configuration
- **Predefined Toolset**: Reference to predefined tool templates

### Template Resolution

`PredefinedContentProvider` is the single source of truth for all predefined content (prompts, tools, toolsets, skills). It scans a built-in layer (auto-detected at `/app/predefined` or `config/predefined/`) and optional extra layers (`PREDEFINED_EXTRA_PATHS`), eagerly loads all files, and merges them by filename stem (last wins).

`ConfigResolver` delegates all I/O to `PredefinedContentProvider` and focuses on config resolution logic:

- System prompts are loaded from markdown files
- Tools are loaded from JSON definitions
- Toolsets are loaded and their tools recursively resolved

`AgentSkillsProvider` also delegates to `PredefinedContentProvider` for skill file reading. At request time,
`SkillsRegistry` merges predefined skills with any DIAL-prompt-sourced skills configured in the `skills` field
(see [Skills documentation](skills.md#dial-prompt-skills) for details).

This enables reusable configuration building blocks that can be shared across applications, with layered override support for customization.

---

## Source Reference

For implementation details, refer to:

| Area                  | Directory                             |
|-----------------------|---------------------------------------|
| Agent and processors  | `src/quickapp/core/agent/`            |
| Base abstractions     | `src/quickapp/common/`                |
| Request handling      | `src/quickapp/core/application/`      |
| Configuration schemas | `src/quickapp/config/`                |
| Attachment processing | `src/quickapp/attachment_processing/` |
| Attachment strategies | `src/quickapp/orchestrator_attachment_strategies/` |
| Tool implementations  | `src/quickapp/*_tooling/`             |
