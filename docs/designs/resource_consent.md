# Design: User consent to the app's access to the user's data

- **Status:** Draft
- **Issue:** TBD
- **Dependencies:**
  - [Interactive Login into DIAL Toolset](interactive_login.md) — the client channel, the service behind it (renamed
    here, see [Rename](#rename-interactiveloginservice--clientchannelservice)) and the response keepalive are reused.
  - Core [PR#2446](https://github.com/epam/ai-dial-core/pull/2446) (merged: the star `*` in `resource_dependencies`,
    the user's consent) and [PR#2454](https://github.com/epam/ai-dial-core/pull/2454) (merged).
  - Core [PR#2468](https://github.com/epam/ai-dial-core/pull/2468) (in review): `403 resource_consent_required`.
    **Nothing in this design is observable until it ships.**
  - DIAL Chat: the `resource/consent` question in the client channel. **Chat ships first** (see
    [Rollout](#rollout)).

## Problem Statement

- An application reaches the user's data (files, projects, conversations) with the user's own rights only if the user
  has consented, or an administrator has approved the app's `resource_dependencies` (the "star" entry). Core stores
  the consent and applies it on every call the app makes with its per-request key.
- Without a consent Core refuses the access. QuickApps surfaces the refusal as a dead end:
  - the file tools turn a 403 into `DialFilePermissionException` (`_DialFileTool._check_permission_denied` in
    `dial_files_tooling/_base_file_tool.py`) and the model learns only that there is no access;
  - project access fails the whole turn up front (`_ProjectAccessPreflight`: "An administrator must approve…");
  - prompt and skill loading, attachment metadata and the other Core reads fail with their own 403 handling;
  - the user has no way to fix this from the conversation — they have to find the consent page, grant it and repeat
    the question.
- From PR#2468 Core tells the app when a consent would fix a refusal: the 403 of a resource read or write carries
  `error.code = resource_consent_required` and `error.applications` (all Core resources use this code). The app is
  expected to ask the user itself, through the client channel, and repeat the call. QuickApps has the channel but no
  code that reads this error, asks the question or repeats the call.
- The Core calls are spread over many components (file storages, `ProjectFilesClient`, the prompt loader, the skills
  client, the attachment resolver, the toolset reader, the project preflight). They share one HTTP client but have
  separate error handling, and `aidial-client` keeps `error.code` on `DialException` but drops `error.applications`.

## Design Goals

- Any call that the app's Core client (`AsyncDial`) makes and Core refuses with `resource_consent_required` asks the
  user once, through the client channel, and on `success` repeats the same call once with the same key — without the
  caller knowing.
- At most one question per application per request, including when several calls are refused at the same time.
- Any other outcome (`denied`, timeout, error, no channel) leaves today's behaviour: the caller receives the original
  refusal and handles it as before.
- Without the client channel header, or in a background run, nothing is asked and nothing changes.
- The question uses the same transport as `toolset/signin` and `external-service/signin`; no new endpoint, no new
  connection, no new timeout setting.

---

## Use Cases

### UC-1: First read of a file in a conversation

**Trigger:** The user has not consented. The agent calls `read_file` on a path in the user's storage; Core answers
`403 resource_consent_required` with `applications: ["<app id>"]`. The request carries `X-DIAL-CLIENT-CHANNEL-ID`.

**Behavior:** QuickApps sends one `resource/consent` question through the channel and waits. Chat shows it; the user
allows; Chat records the consent in Core and answers `success`. QuickApps repeats the read at once with the same key.

**Outcome:** The tool call returns the file. The user answered one question and the conversation went on.

### UC-2: The user refuses

**Trigger:** As UC-1, but the user presses "Refuse" (or Chat answers `denied` itself because the user refused this
app a few minutes ago).

**Behavior:** The question result is `DENIED`. The caller receives the original 403 as before.

**Outcome:** The tool reports no access, as it does today. The refusal is remembered for the rest of the request, so
later refused calls of this app are not asked again. Core itself may answer later calls with a plain 403, without the
code; the tool then fails the same way.

### UC-3: Several calls are refused at once

**Trigger:** In one orchestrator step the model issues three file operations in parallel; all three get
`resource_consent_required` for the same application.

**Behavior:** The first refused call asks; the other two wait for that same question. When it resolves, each call
acts on the shared result: repeat on `success`, return the original refusal otherwise.

**Outcome:** One question, three resolved calls.

### UC-4: No client channel

**Trigger:** The call comes from an API key, a script or a background run: no `X-DIAL-CLIENT-CHANNEL-ID`, or a
background execution.

**Behavior:** The result is `NO_CHANNEL` without any request to Core.

**Outcome:** The original 403 is returned; the app continues without the data, as today.

### UC-5: A plain 403

**Trigger:** Core refuses with a 403 without the code (consent would not help: the user lacks the right themselves,
or the operation is one Core never marks, such as a server-side copy or move).

**Behavior:** Not recognised as a consent case; no question.

**Outcome:** Unchanged.

### UC-6: The refusal comes before the agent loop

**Trigger:** A turn starts with a project chat, a DIAL skill or a prompt skill. The project preflight, the skill
reader or the prompt loader reads a Core resource and gets `resource_consent_required`.

**Behavior:** The same question is asked from the initializer; the request start waits for the answer (the response
heartbeat keeps the connection open, as it does for sign-in during initialization). On `success` the initializer
continues as if the call had never been refused.

**Outcome:** The user answers one question at the start of the turn instead of seeing the turn fail.

### UC-7: An app called by another app

**Trigger:** App A calls QuickApps app B; B reads a resource and gets the code.

**Behavior:** Core names the app that made the access, which is B. B asks about B, through the channel header that A
passed on.

**Outcome:** The user consents to B. (To be checked on Core's test cases; if `applications` holds several ids,
`applications[0]` is used.)

---

## Proposed Design

```mermaid
sequenceDiagram
    participant T as Caller (tool, loader, preflight)
    participant H as ConsentAwareHttpClient
    participant R as ResourceConsentService
    participant L as ClientChannelService
    participant C as DIAL Core
    participant U as Chat / user
    T->>H: send(request)
    H->>C: request (per-request key)
    C-->>H: 403 resource_consent_required, applications[0]
    H->>R: ensure(applications[0])
    R->>L: ask_one("resource/consent", app)
    L->>C: POST /v1/ops/client-channel/interact (resource/consent)
    C->>U: question, id = "<app>/<uuid>"
    U->>C: POST /v1/consent/{app} (user token), report success
    C-->>L: SSE: result success
    L-->>R: SUCCESS
    R-->>H: SUCCESS
    H->>C: the same request again
    C-->>H: 200
    H-->>T: response
```

The design has these separable concerns: the rename and the transport split, the question, recognising the refusal,
the per-request coordination, and where the retry is applied.

### Decisions

| # | Decision | Why |
|---|---|---|
| D1 | `ClientChannelService` is the transport only: a public `ask(method, params_by_key)` (and `ask_one`) that knows no question types. The consent question is asked through it by the consent code itself; the sign-in questions move to `_SigninService` in `mcp_tooling`. | `ask` already handles the missing channel, background runs, the timeout, SSE parsing and the never-raise contract, so no question type reimplements it. A transport that knows no question types does not grow with each new one, and `dial_core_services` no longer knows about MCP sign-in. |
| D2 | The method name and shape are `resource/consent` and `{"application": "<id>"}`, sent through the existing mechanism (a JSON-RPC array of one entry). | The proposal in the Core client-integration note; Core only relays. Needs Chat's agreement. |
| D3 | The outcome type is `ClientChannelResult` (today `LoginResult`), with the same five values. | A consent answer and a sign-in answer are the same kind of outcome. "Login" in the name would be wrong for a consent question. |
| D4 | The application id is `error.applications[0]` from Core's response body, with no fallback to the app's own id (`X-DIAL-APPLICATION-ID`). | Core names the application that made the access (in the A → B case, B). If the body cannot be read, we do not ask: Chat refuses a question whose asker it cannot confirm. Aliases are not handled in this iteration (see [Out of Scope](#out-of-scope)). |
| D5 | The refusal is intercepted in the app's Core HTTP client (an `httpx.AsyncClient` subclass), not in each component. | All Core resources return the code, so a per-component wrapper (`FileStorage`, the prompt loader, the skills client, the attachment resolver, the preflight, …) would need a list that grows with Core. One place covers every call that goes through `AsyncDial`, and it sees the raw body, so the `applications` field that `aidial-client` drops is available without reading an exception's cause. Also rejected: a hook inside `aidial-client` (it has only a per-call `on_http_error`, no client-wide one) and a transport wrapper (an environment proxy mount would bypass a custom transport). |
| D6 | Retry exactly once, and ask at most once per application per request, by caching the outcome for the request. | Matches Core's contract (the key already carries the new consent; a repeat is allowed at once) and the `interactive_login.md` rule "retry count 1". Prevents a question loop against a refusing user. |
| D7 | `InteractiveLoginService`, `InteractiveLoginSettings` and `LoginResult` are renamed to `ClientChannelService`, `ClientChannelSettings` and `ClientChannelResult`, and the service is split into the transport and `_SigninService` (D1), in a separate preparatory PR. | The service asks the user any question over the client channel (sign-in, external-service sign-in, consent), so "interactive login" misdescribes it. A separate refactoring PR keeps the feature diff readable. See [Rename and split](#rename-and-split-interactiveloginservice--clientchannelservice--_signinservice). |

### Rename and split: `InteractiveLoginService` → `ClientChannelService` + `_SigninService`

- **What:** The class asks the user a question through Core's client channel (`/v1/ops/client-channel/interact`,
  `CLIENT_CHANNEL_ID`). Sign-in was the first question, consent is the third. The names move to the term Core and the
  rest of the code already use, and the class keeps only the transport: the sign-in questions move to their only
  caller, `mcp_tooling`.
- **Owner:** `dial_core_services` (the transport); `mcp_tooling` (`_SigninService`).
- **Semantics:** No behaviour change; ships as its own PR before the feature (see [Delivery](#delivery)).
- **Change:**

| Today | New | Notes |
|---|---|---|
| `_interactive_login_service.py` · `InteractiveLoginService` | `client_channel_service.py` · `ClientChannelService` | The module loses its underscore: `mcp_tooling` imports it, and production code must not import another package's `_` module (CLAUDE.md, Code Style → Visibility). Today's imports break that rule. |
| `_login_result.py` · `LoginResult` | `client_channel_result.py` · `ClientChannelResult` | Public for the same reason. The docstring changes from "for a single toolset" to "of one question". |
| `_interactive_login_settings.py` · `InteractiveLoginSettings` | `_client_channel_settings.py` · `ClientChannelSettings` | Used only in the package and its module; stays private. |
| field `interactive_login_timeout_seconds` | `client_channel_timeout_seconds` | See the env variable below. |
| `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS` | `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` | **A public setting.** The old name stays as a deprecated field of its own (`interactive_login_timeout_seconds`, read through `env_prefix`), so that no deployment breaks. A validator logs a deprecation `WARNING` when it is set, and uses its value only when the new variable is not set (`model_fields_set`), so the new name wins when both are set. Same pattern as `LOG_FORMAT` and `PY_INTERPRETER_CLIENT_TIMEOUT`. The docs show the new name and mark the old one deprecated. |
| `request_signin_batch`, `request_signin`, `request_external_service_signin` on the service | `mcp_tooling/_signin_service.py` · `_SigninService`, built on `ClientChannelService.ask` / `ask_one` | Same names, same behaviour; bound with `request_scope` in `MCPToolingModule`. The private `__ask` becomes the public `ask(method, params_by_key)`, plus `ask_one(method, key, params)` for a single question. Its keys are logged (through `sanitize_url`), so they must be identifiers, never content. |
| `__login_service` attribute and `login_service` constructor parameter in `_MCPTool` and `_MCPToolInitializer` | `__signin_service` / `signin_service` (type `_SigninService`) | The parameter is a keyword in the unit tests, which are updated. The `login_result` / `_LOGIN_RESULT_MESSAGES` names in `mcp_tooling` stay: they are about sign-in. |
| `dial_core_services_module.py` bindings and imports | the new names | |

  The log texts "Interactive login requested / resolved" in `ask` become "Client channel question requested /
  resolved".

  Tests: `test_interactive_login_service.py` → `test_client_channel_service.py`, with the transport cases only
  (through `ask` / `ask_one` with an arbitrary method); a new `test_signin_service.py` checks the sign-in method
  names and params; the MCP tests change imports and the keyword argument. The reach is 6 production files (3 of them renamed: the service, the result, the
  settings; the others are `dial_core_services_module.py`, `_mcp_tool.py`, `_mcp_tool_initializer.py`) and 10 test
  files that mention the old names. Docs: `CONFIGURATION.md`, `docs/agent.md` (including its logging table) and
  `docs/README.md` change; `interactive_login.md` gets a one-line note and keeps its old names as history.

### The question — `resource/consent` through `ClientChannelService.ask_one`

- **What:** The consent code asks `ask_one("resource/consent", application, {"application": application})`; there
  is no consent-specific method on the transport.
- **Owner:** the consent code in `dial_core_services` (see [Coordination](#coordination--resourceconsentservice)).
- **Semantics:** The same as the sign-in questions: never raises; `NO_CHANNEL` without a request to Core when there is
  no channel id or the run is a background one; one JSON-RPC entry with a fresh uuid4 as `id` (no `/`; Core adds the `<app>/` prefix on the way to Chat, QuickApps
  never sees it), the same
  `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`; `result == "success"` → `SUCCESS`, any other result → `DENIED`, an
  `error` entry → `ERROR`. The wait is covered by the existing response heartbeat. As with sign-in, the caller
  repeats its call at once after `SUCCESS`: the existing sign-in code (`_MCPTool.__call_tool_with_signin`) already
  does exactly that, and Core confirms the consent is valid immediately.
- **Change:** None in `ClientChannelService`. `_log_targets` passes the id through `sanitize_url`, as for toolset
  ids.

### Recognising the refusal — `consent_required_application`

- **What:** A function `consent_required_application(response: httpx.Response) -> str | None` returning
  `applications[0]` when the response is a consent refusal, otherwise `None`.
- **Owner:** `dial_core_services`, next to the HTTP client (it is about Core's wire format).
- **Semantics:** A consent refusal is a `403` whose JSON body has `error.code == "resource_consent_required"`. The
  function returns the first entry of `error.applications` if it is a non-empty string. Any failure to parse the
  body, a missing or empty list, or a non-string entry gives `None`: not a consent case, no question. The function
  reads a body that the caller has already read.
- **Change:** New function and its unit tests.

### Coordination — `ResourceConsentService`

- **What:** A request-scoped service with one method, `ensure(application: str) -> ClientChannelResult`.
- **Owner:** `dial_core_services`, bound in `DialCoreServicesModule` with `request_scope` like
  `ClientChannelService`.
- **Semantics:** Keeps one `asyncio.Task[ClientChannelResult]` per application id for the request. The first
  `ensure` for an id starts the task, which asks `ClientChannelService.ask_one("resource/consent", …)`; every call,
  the first included, awaits it through `asyncio.shield`. So the question belongs to the request, not to the call that
  happened to ask first: when one caller is cancelled (a tool timeout), only that caller leaves, and the others still
  get the answer. The outcome, including a refusal, stays for the request: no second question for the same
  application. The task ends by itself at the latest after `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`. The service itself
  never raises, apart from the cancellation of its own caller.
- **Change:** New class and its module binding.

### Where the retry is applied — `ConsentAwareHttpClient`

- **What:** A subclass of `httpx.AsyncClient` that overrides `send`. It is the internal HTTP client of the app's
  `AsyncDial`; `aidial-client` (resources, project files, raw requests) and its embedded OpenAI client send through
  it.
- **Owner:** `dial_core_services`; installed in `AppModule.__provide_async_dial`, which builds
  `AsyncDial(..., http_client=AsyncHTTPClient(..., internal_http_client=ConsentAwareHttpClient(...)))`.
- **Semantics:** `send` runs the request. A response that is not a 403 is returned untouched, with no extra reads. On a
  403 it reads the body (a small JSON error) and calls `consent_required_application`:
  - not a consent case → return the response (its body is already read, so the callers' error handling is unchanged);
  - a consent case → `ResourceConsentService.ensure(application)`; on `SUCCESS`, close the first response and send the
    same request once more with the same headers and the same key, and return that response, whatever it is (if it is
    refused again, even naming another application, the caller gets that 403 and nobody asks again); on any other
    outcome return the first response.

  `AsyncHTTPClient` retries around `send`, so the consent repeat happens inside one attempt and does not use
  `max_retries`.

  The repeat is safe: Core refuses before the operation runs. The request body is replayed: `aidial-client` sends
  bytes or multipart `files`, which `httpx` can send again; a unit test pins this for an upload. Redirects, cookies and
  proxy settings stay with the base class, which is why this is a client subclass and not a transport wrapper (a
  custom transport would be bypassed by environment proxy mounts).
- **Change:** New class; `__provide_async_dial` builds the client with it. `AsyncDial` clients built elsewhere
  (`ToolConfigService` with an explicit key for the configuration controller, the code interpreter's input handler)
  are not changed: they have no client channel, so there is nobody to ask.

  Construction: `__provide_async_dial` builds the `timeout` once (`build_async_dial_timeout`) and gives it both to
  `ConsentAwareHttpClient` and to `AsyncDial` — a prebuilt `internal_http_client` skips `AsyncHTTPClient`'s own
  timeout setup, so without this the per-tool timeouts would stop applying. The provider stays in `AppModule`, which
  now also receives `ResourceConsentService`. A unit test checks that the resulting
  `AsyncDial` still honours the tool timeout.
- **Dependency on `aidial-client`:** `AsyncDial` accepts `http_client`, and `AsyncHTTPClient` takes
  `internal_http_client`; the class is importable only from `aidial_client._http_client`. The code already imports
  private `aidial-client` helpers elsewhere (`_storage_error_processor`, `_internal_types`); the request to export
  it publicly is in [Open Questions](#open-questions).

### Rollout

There is no feature flag: the behaviour is the expected one for Core and Chat, and it is inert until Core marks a
refusal with the code (which needs the star to be set). The order matters instead:

1. Core #2468 ships.
2. Chat handles `resource/consent` (today it silently skips unknown methods, so the question would stay unanswered
   until `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`).
3. QuickApps ships this design, after Chat.
4. Only then do clients start writing the star into new applications.

### Logging

`ResourceConsentService` and `ConsentAwareHttpClient` log structured events with ids and outcomes only: consent
requested for an application, resolved with an outcome, repeat sent with its status. The 403 body that the client now
reads is never logged (CODESTYLE §9).

---

## Secondary Fixes

### The refusal after a declined consent reads as "no permission"

After a decline the model and the user see the same text as for any 403: `DialFilePermissionException` says "the app
has no permission for it". The first response of a declined call still carries `resource_consent_required`, and
`DialException.code` keeps it. `_DialFileTool._check_permission_denied` and `_ProjectAccessPreflight` can use it to
say that the user has not allowed the app to access their data, instead of "an administrator must approve…". The
preflight message for a consent refusal differs from the one for a missing admin approval, which is the case it is
written for today. This is a small wording change, and it can ship with the feature or after it.

A call refused after a decline gets the cached first response, which still carries the code, so the wording works there
too. When Core adds its own explanation to the plain 403 that follows a decline (discussed with the Core team, not
decided), the same places can show it.

---

## Out of Scope

- **Aliases.** If an app is reached through an alias, `applications[0]` and `X-DIAL-APPLICATION-ID` may differ. Core
  gives the id to use, and Chat checks the alias. A question may arise in a later iteration; not needed now.
- **Other kinds of question for the user's data.** Core asks the app for a consent only for `read` and `write`. Copy
  and move do not carry the code and should answer with a plain 403 (to be checked on a stand). QuickApps' own
  project copy and move are a download plus an upload, so they are covered by their parts.
- **Calls that do not go through `AsyncDial`.** MCP sessions and toolset calls, the REST tool and the interact request
  itself use their own clients; a toolset call always answers a plain 403.
- **Asking when an administrator's approval would help.** Core answers the code only when the user's consent would
  fix the refusal; an approval by an administrator is not something the app can ask for.

---

## Configuration / Usage Examples

| Setting | Default | Meaning |
|---|---|---|
| `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` | `120.0` | How long to wait for the user's answer to any client-channel question (sign-in, external-service sign-in, consent). Replaces `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS`, which is still read when the new one is unset. |

The question on the wire (QuickApps → Core, and what Chat receives with the application id prefixed to `id`):

```json
{"jsonrpc": "2.0", "method": "resource/consent", "id": "<uuid4>", "params": {"application": "<error.applications[0]>"}}
```

| Situation | Outcome |
|---|---|
| Refused with the code, user allows | One question; the call repeats once and succeeds. |
| Refused with the code, user refuses | The original 403 goes to the caller (`DialFilePermissionException` for a file tool); no more questions in this request. |
| Refused with the code, no channel / background run | The original 403 at once. |
| Plain 403 | The original 403 at once. |
| Question not answered in time | `TIMEOUT`; the original 403; no repeat question in this request. |

---

## Testing Strategy

- The rename PR: the existing suite passes apart from names and the transport split; the transport cases run through
  `ask` / `ask_one` with an arbitrary method; `test_signin_service.py` checks the sign-in method names and params; a
  settings test covers the new variable, the old one as a fallback with a deprecation warning, and the new one winning
  when both are set.
- The consent question: the request body (`resource/consent`, `{"application": …}`) and the outcome mapping, through
  the consent code's own tests.
- `consent_required_application`: a 403 with and without the code, a non-403 with the code, a missing or malformed
  body, an empty `applications`, a non-string entry.
- `ResourceConsentService`: one question for concurrent calls, the cached refusal, a cancelled first caller (the
  other waiters still get the answer).
- `ConsentAwareHttpClient` against a mock transport: a non-403 is not touched; success and repeat; repeat that fails
  differently; declined returns the first response with its body readable; no repeat for a plain 403; a streamed
  response; a multipart upload repeated with the same bytes.
- On a stand with Core #2468 and Chat: the cases of the Core test plan (A → B, several ids in `applications`), and
  that a v1 `copy`/`move` answers a plain 403.

---

## Migration

### Breaking changes

None. Without the code from Core and without a channel the behaviour is identical to today.

### Non-breaking changes

- No new environment variable; the existing timeout is reused.
- QuickApps must not run against a Chat that does not answer `resource/consent`: a refused call would wait until the
  timeout (once per app per request). See [Rollout](#rollout).
- The rename: `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS` keeps working, so no deployment has to change its environment.
  It is deprecated, and a `WARNING` at startup says so; removing it is a later, announced change. The Python names are internal (the
  modules are not part of a published API), so renaming them needs no compatibility layer.

## Delivery

1. **PR 1 — rename and transport split.** No behaviour change (apart from the deprecation warning); can merge now,
   independently of Core and Chat. Reviewers check that the diff is names and structure only. It also makes the
   `mcp_tooling` imports go through public modules.
2. **PR 2 — consent.** The question, `consent_required_application`, `ResourceConsentService`,
   `ConsentAwareHttpClient` and the docs. Built on PR 1; merged after Core #2468 and in step with Chat
   (see [Rollout](#rollout)).

## Documentation

- `CONFIGURATION.md` — `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` replaces `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS` (old
  name marked deprecated).
- `docs/agent.md` — the "Interactive login" text and its variable name follow the rename; a short subsection next to
  it: what the user sees, what the app does on a refusal, a `### Known issues` entry (an older Chat leaves the
  question unanswered until the timeout; a tool whose per-call timeout is below the channel timeout is cancelled
  mid-question; workaround: Chat first, or a longer tool timeout), and the new log events in
  its logging table.
- `docs/README.md` — the "Interactive login (MCP)" row of the capability map follows the rename; a row for consent.
- `docs/designs/interactive_login.md` — a one-line note under the title: the service is now `ClientChannelService`,
  and a link to this design.

## Open Questions

- **Chat and QuickApps:** the method and `params` (`resource/consent`, `{"application": …}`) need Chat's agreement.
- **Core (test cases):** that the code names the app that made the access (A → B gives B), and what the list holds
  when there are several ids. The code uses `applications[0]`.
- **Core (stand):** that a v1 `copy`/`move` answers a plain 403, not the code.
- **Core (later):** an explanation in the plain 403 that follows a decline; and what `X-DIAL-APPLICATION-ID` carries
  for a call through an alias.
- **`aidial-client`:** export `AsyncHTTPClient` (or a public way to give `AsyncDial` an `httpx` client) so that the
  integration does not import a private module.
- **Tool timeouts:** a tool with a per-call timeout below `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` is cancelled
  mid-question (same exposure as MCP sign-in). The default tool timeout is 300 s, so the default setup is safe.

## Summary of Changes

| Component | Change |
|---|---|
| **PR 1 — rename and transport split** | |
| `dial_core_services/_interactive_login_service.py` | → `client_channel_service.py`, `InteractiveLoginService` → `ClientChannelService`; transport only: public `ask` / `ask_one`, no sign-in methods |
| `dial_core_services/_login_result.py` | → `client_channel_result.py`, `LoginResult` → `ClientChannelResult` |
| `dial_core_services/_interactive_login_settings.py` | → `_client_channel_settings.py`, `InteractiveLoginSettings` → `ClientChannelSettings`; `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`, the old variable as a deprecated fallback with a warning |
| `mcp_tooling/_signin_service.py` (new) | `_SigninService`: the sign-in questions on top of `ask` / `ask_one`; bound in `MCPToolingModule` |
| `mcp_tooling/_mcp_tool.py`, `_mcp_tool_initializer.py` | `login_service` → `signin_service` (`_SigninService`) |
| `dial_core_services` tests, MCP tests | `test_interactive_login_service.py` → `test_client_channel_service.py` (transport only); new `test_signin_service.py`; imports and keyword arguments elsewhere |
| **PR 2 — consent** | |
| `dial_core_services` (new) | `consent_required_application(response)`; `ResourceConsentService`; `ConsentAwareHttpClient` |
| `core/application/app_module.py` | `__provide_async_dial` builds `AsyncDial` with `ConsentAwareHttpClient` |
| `dial_core_services/dial_core_services_module.py` | binds `ResourceConsentService` |
| `dial_files_tooling/_base_file_tool.py`, `project/_project_access_preflight.py` | optional: the wording for a declined consent |
| `CONFIGURATION.md`, `docs/agent.md`, `docs/README.md` | the variable, the behaviour, the capability-map row |

---

## Review Notes — Round 1

- **Reviewer:** Claude (quickapps-design-review skill)
- **Date:** 2026-12-11

### Verdict

`Blocking issues must be addressed`

The problem grounding is accurate (the code claims checked out: `_DialFileTool._check_permission_denied`, `_ProjectAccessPreflight`, `DialException.code` kept and `applications` dropped, `AsyncDial(http_client=...)` plus `AsyncHTTPClient(internal_http_client=...)`, the rename reach of 6 production and 10 test files, the 1 s response heartbeat). Interception at the shared `httpx` client is a sound choice, and the rename/feature split is well scoped. Two items block approval: the cancellation semantics of the shared question, and a rename detail that, implemented as described, would silently drop the new env variable.

### Blocking issues

1. **[Coordination — `ResourceConsentService`]** — "If the asking coroutine is cancelled (a tool timeout), the future is dropped so the next call may ask again, rather than hanging the waiters." This does not say what the waiters that already hold the future receive: a dropped future that is never resolved hangs them, and a cancelled future raises `CancelledError` into callers, which breaks "The service never raises". It also ties the shared question to whichever tool call happened to ask first: when that tool hits its timeout (UC-3 runs three tools in parallel, each with its own timeout), the question the other two are waiting on is cancelled too, and the user's answer is lost.
   **Suggestion:** State the contract explicitly: run the question in its own task, shielded from the first caller's cancellation, so a waiter's cancellation only removes that waiter; or, if the asker is cancelled, resolve the future with a defined outcome (for example `ERROR`) and say whether that outcome is cached for the request. Add the chosen behaviour to the `ResourceConsentService` tests.

2. **[Rename — env variable alias]** — "The new name is read first, the old one is still accepted as an alias (`AliasChoices`)". `InteractiveLoginSettings` uses `SettingsConfigDict(env_prefix='dial_')` (`_interactive_login_settings.py:6`). In `pydantic-settings`, a field with a `validation_alias` ignores `env_prefix`. I checked this in the project venv: `AliasChoices('client_channel_timeout_seconds', 'interactive_login_timeout_seconds')` with `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS=7` set yields the default `120.0`, while full names (`'dial_client_channel_timeout_seconds'`, `'dial_interactive_login_timeout_seconds'`) yield `7.0`. A reader following the doc literally ships a rename that ignores both variables, which defeats the "no deployment breaks" claim in Migration.
   **Suggestion:** Say in the Rename table that the aliases carry the full `DIAL_`-prefixed names, and keep the Testing Strategy case "old one as fallback, new one wins" (it would catch this). Also state the precedence when both are set (the order in `AliasChoices`).

### Suggestions

1. **[Configuration — kill switch / Rollout / Open Questions]** — The default of `DIAL_RESOURCE_CONSENT_ENABLED` is left as an open question, but it decides the failure mode: with `true` and a Chat that "silently skips unknown methods", every refused call waits the full `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` (120 s) once per app per request. "Why not reuse preview gating" argues the code is inert until Core marks refusals, yet the feature also depends on an unmerged Core PR and an unshipped Chat change, which is the situation `ENABLE_PREVIEW_FEATURES` gating in CLAUDE.md is for.
   **Suggestion:** Decide in the doc: either default `false` until Chat ships (then flip in the PR that follows Chat), or gate the feature as Preview. Rollout step 2 and the "steps can swap" sentence then collapse into one rule.

2. **[Documentation / Known issues]** — The doc records two environment-specific limitations only in its own body: an older Chat leaves the question unanswered until the timeout (Rollout, Migration), and a tool whose per-call timeout is below the channel timeout is cancelled mid-question (Open Questions, "Tool timeouts"). Per the L2 convention these belong in the capability's guide.
   **Suggestion:** In the new consent subsection of `docs/agent.md` (Documentation section, third bullet), add a `### Known issues` entry covering both (what happens, where observed, workaround: `DIAL_RESOURCE_CONSENT_ENABLED=false`, or a tool timeout above the channel timeout), plus a Troubleshooting row if that guide gets one. Add the pointer to the Documentation section.

3. **[Change focus]** — Several passages enumerate non-changes: Rename "Kept as they are: …" paragraph and "A pure rename. No behaviour, no signature other than names, no new logic"; ConsentAwareHttpClient Change "`DialFileService`, the storages, the tools and the loaders do not change"; Out of Scope items "Passing the header on", "Reading `GET /v1/consent/{id}`", "Renaming the MCP-specific names", "Renaming the design doc `interactive_login.md`"; the final "Unchanged" row of Summary of Changes; "nothing in this design depends on it" in Secondary Fixes.
   **Suggestion:** Cut them. Keep only the Out of Scope entries that defer real work (aliases, other question kinds, calls outside `AsyncDial`, administrator approval). The "Kept" list can be one sentence in the rename PR description, and Migration already carries the compatibility facts.

4. **[Where the retry is applied / Decisions D5]** — D5 rejects the per-component wrapper but names no other alternative. At least two are worth a line each: a hook in `aidial-client` itself (it already has a per-call `on_http_error` `ErrorHandler`, but no client-wide one) and a transport wrapper (rejected in the text for proxy mounts, which is a good reason that is currently buried in Semantics). Also say how the subclass sits relative to the `aidial-client` retry loop (`AsyncHTTPClient.request` retries around `send`, so a consent repeat happens inside one attempt and does not consume `max_retries`).
   **Suggestion:** Add a short "Alternatives considered" paragraph or extend D5.

5. **[ConsentAwareHttpClient — construction and DI]** — `AsyncDial` and `AsyncHTTPClient` both take `api_key`, `bearer_token`, `max_retries` and `timeout`, and `AsyncHTTPClient._create_internal_client` sets `timeout` on the `httpx` client; passing a prebuilt `internal_http_client` skips that. As written, `__provide_async_dial` must pass the same values twice and configure the subclass's timeout, or the per-tool timeouts from `build_async_dial_timeout` stop applying. `AppModule` (in `core/`) also gains a dependency on `ResourceConsentService` and `ResourceConsentSettings` from `dial_core_services`, which `app_module.py` does not import today.
   **Suggestion:** State that the values are built once and shared, that the subclass takes the same `timeout`, and where the provider lives (keeping it in `AppModule` is fine, but name the injected parameters). A unit test that the resulting `AsyncDial` still honours the tool timeout is cheap.

6. **[Use cases — UC-7 / D4]** — Only `applications[0]` is asked. If the repeat after `SUCCESS` is refused again naming a different application, the "return that response, whatever it is" rule returns that 403 and the user is never asked about the second application, while the per-application cache would allow it.
   **Suggestion:** Say whether the repeat's refusal is a terminal outcome by design (consistent with "retry exactly once") and note it in UC-7, so the behaviour is not discovered on the stand.

7. **[Logging]** — `__ask` logs "Interactive login requested/resolved" and `Interactive login failed for …`; the new question would reuse those texts, and `docs/agent.md` keys its logging table on `InteractiveLoginService` ("Interactive login requested / resolved"). The doc does not mention log events for the new services (consent requested, resolved with outcome, repeat sent) or that the 403 body, which `ConsentAwareHttpClient` now reads, must not be logged (CODESTYLE §9).
   **Suggestion:** Add a line to the rename PR scope for the log message texts and to the Documentation section for the logging table, and list the structured events for `ResourceConsentService` / `ConsentAwareHttpClient` (ids and outcomes only).

### Nits

1. **[Sequence diagram / wire example]** — The diagram shows Core delivering `id = "<app>/<uuid>"` while the semantics say "a fresh uuid4 as `id` (no `/`)" and the example JSON shows `"id": "<uuid4>"` with a trailing note about a prefix. Say once, in the question section, that Core adds the prefix on the way to Chat and QuickApps never sees it.
2. **[Configuration table]** — Default is written `120`, the setting is `120.0` (`_interactive_login_settings.py:9`).
3. **[Header]** — `Issue: TBD`; fill in before approval.
4. **[Secondary Fixes]** — The wording change reads `DialException.code` from the first response, but after a decline the caller sees the first response's exception, so this holds only for calls that were actually refused; clarify that the cached-refusal path also returns a first response carrying the code (the doc implies it, one clause would confirm it).
