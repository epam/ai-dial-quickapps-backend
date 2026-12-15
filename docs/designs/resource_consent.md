# Design: User consent to the app's access to the user's data

- **Status:** Approved
- **Approved:** 2026-12-15
- **Issue:** TBD
- **Dependencies:**
  - [Interactive Login into DIAL Toolset](interactive_login.md) — the client channel, the service behind it (renamed
    and split here, see [Rename and split](#rename-and-split)) and the response keepalive are reused.
  - Core [PR#2446](https://github.com/epam/ai-dial-core/pull/2446) (merged: the star `*` in `resource_dependencies`,
    the user's consent) and [PR#2454](https://github.com/epam/ai-dial-core/pull/2454) (merged).
  - Core [PR#2468](https://github.com/epam/ai-dial-core/pull/2468) (in review): `403 resource_consent_required`.
    **Nothing in the consent part of this design is observable until it ships.**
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
- "Refusal → question to the user → repeat once" is not new: MCP sign-in already does it (`_MCPTool`), but with no
  coordination. Parallel calls of one toolset that all get a 401 each ask the user, and a refusal is asked again by
  the next call. A consent-only implementation would be the second copy of this pattern, and every further kind of
  recoverable Core refusal would be the next one.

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
- **Extensible:** a new kind of recoverable Core refusal is one class plus one binding. The HTTP client, `AppModule`
  and the transport do not change.
- **One coordination for every question:** "one question per key per request, shared waiting, remembered outcome"
  is written once and used by consent and by MCP sign-in alike.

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
`applications[0]` is used.) If the repeat after `SUCCESS` is refused again, even naming another application, that
refusal goes to the caller: one repeat per call (D6).

### UC-8: Parallel MCP tool calls need a sign-in

**Trigger:** The model calls three tools of one `DialMCPToolSet` in parallel; all three get a 401 (or the same
external-service sign-in challenge).

**Behavior:** The first call asks `toolset/signin`; the other two join the same question. Each call repeats once on
`SUCCESS` and fails as today otherwise.

**Outcome:** One sign-in question instead of three. A refusal or a timeout is remembered for the request, so a later
call of the same toolset fails at once instead of asking again (today it asks again and, on a timeout, waits another
`DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`).

---

## Proposed Design

Three generic layers, plus one small class per kind of question:

```
┌──────────────────────────────────────────────────────────────────────────┐
│ Transport      ClientChannelService.ask(method, params_by_key)           │  PR 1
│                no channel / background, timeout, SSE, JSON-RPC, no raise │
├──────────────────────────────────────────────────────────────────────────┤
│ Coordination   ClientChannelQuestions.ask_once(key, ask)                 │  PR 2
│                one question per (method, id) per request, shared task,   │
│                shield, outcome remembered for the request                │
├──────────────────────────────────────────────────────────────────────────┤
│ HTTP           RecoveringHttpClient(recoveries: list[ResponseRecovery])  │  PR 2
│                the AsyncDial httpx client; knows no specific refusal     │
└──────────────────────────────────────────────────────────────────────────┘
  Questions:
   • ResourceConsentRecovery (403 resource_consent_required) — dial_core_services     PR 2
   • _SigninService (toolset/signin, external-service/signin) — mcp_tooling     PR 1, ask_once in PR 3
```

The consent case end to end:

```mermaid
sequenceDiagram
    participant T as Caller (tool, loader, preflight)
    participant H as RecoveringHttpClient
    participant R as ResourceConsentRecovery
    participant Q as ClientChannelQuestions
    participant L as ClientChannelService
    participant C as DIAL Core
    participant U as Chat / user
    T->>H: send(request)
    H->>C: request (per-request key)
    C-->>H: 403 resource_consent_required, applications[0]
    H->>R: recover(response)
    R->>Q: ask_once(("resource/consent", app), …)
    Q->>L: ask("resource/consent", {app: {"application": app}})
    L->>C: POST /v1/ops/client-channel/interact (resource/consent)
    C->>U: question, id = "<app>/<uuid>"
    U->>C: POST /v1/consent/{app} (user token), report success
    C-->>L: SSE: result success
    L-->>Q: SUCCESS
    Q-->>R: SUCCESS
    R-->>H: REPEAT
    H->>C: the same request again
    C-->>H: 200
    H-->>T: response
```

### Decisions

| # | Decision | Why |
|---|---|---|
| D1 | `ClientChannelService` is the transport only: a public `ask(method, params_by_key)` that knows no question types. The consent question is asked by the consent code; the sign-in questions move to `_SigninService` in `mcp_tooling`. No single-question convenience method: callers unwrap the one-key result themselves. | `ask` already handles the missing channel, background runs, the timeout, SSE parsing and the never-raise contract, so no question type reimplements it. A transport that knows no question types does not grow with each new one, and `dial_core_services` no longer knows about MCP sign-in. |
| D2 | The method name and shape are `resource/consent` and `{"application": "<id>"}`, sent through the existing mechanism (a JSON-RPC array of one entry). | The proposal in the Core client-integration note; Core only relays. Needs Chat's agreement. |
| D3 | The outcome type is `ClientChannelResult` (today `LoginResult`), with the same five values. | A consent answer and a sign-in answer are the same kind of outcome. "Login" in the name would be wrong for a consent question. |
| D4 | The application id is `error.applications[0]` from Core's response body, with no fallback to the app's own id (`X-DIAL-APPLICATION-ID`). | Core names the application that made the access (in the A → B case, B). If the body cannot be read, we do not ask: Chat refuses a question whose asker it cannot confirm. Aliases are not handled in this iteration (see [Out of Scope](#out-of-scope)). |
| D5 | The refusal is intercepted in the app's Core HTTP client (an `httpx.AsyncClient` subclass), and that client is generic: it runs a list of `ResponseRecovery` handlers and knows no specific refusal. Consent is the first handler. | One place covers every call that goes through `AsyncDial` and sees the raw body, so the `applications` field that `aidial-client` drops is available. A per-component wrapper (`FileStorage`, the loaders, the preflight, …) would need a list that grows with Core. A consent-only client would need changing for every new kind of refusal; with the handler list, a new kind is a new class. Also rejected: a hook inside `aidial-client` (it has only a per-call `on_http_error`), httpx event hooks (a response hook cannot repeat the request) and a transport wrapper (an environment proxy mount would bypass a custom transport). |
| D6 | At most one repeat per call in total, whichever handler asked for it. A question is asked at most once per key per request; every outcome is remembered for the request, `ERROR` included. | Matches Core's contract (the key already carries the new consent; a repeat is allowed at once) and the `interactive_login.md` rule "retry count 1". One repeat in total rules out loops between handlers. Remembering every outcome prevents a question loop against a refusing user, a second wait after a timeout, and a round trip per call against a Chat that answers with an error. |
| D7 | `InteractiveLoginService`, `InteractiveLoginSettings` and `LoginResult` are renamed to `ClientChannelService`, `ClientChannelSettings` and `ClientChannelResult`, and the service is split into the transport and `_SigninService` (D1), in a separate preparatory PR. | The service asks the user any question over the client channel, so "interactive login" misdescribes it. A separate refactoring PR keeps the feature diff readable. See [Rename and split](#rename-and-split). |
| D8 | The per-request coordination is one generic, request-scoped `ClientChannelQuestions.ask_once(key, ask)`, keyed by `(method, id)`. | The same guarantees (one question, shared waiting, cancellation of one caller does not cancel the question, outcome remembered) are needed by consent and by MCP sign-in. Keying by method keeps different kinds of question with the same id apart. |
| D9 | MCP sign-in from a tool call (`request_signin`, `request_external_service_signin`) goes through `ask_once`. The initializer's batch (`request_signin_batch`) stays a direct `ask`. | Fixes UC-8. The initializer runs once per request before the agent loop, so there is nothing to deduplicate, and a toolset whose sign-in failed at initialization is not loaded at all. |
| D10 | Handlers run in their binding order, and the first decision other than `NOT_MINE` wins. No priorities. | Handlers recognise different refusals (different status or code), so their order does not matter today. A priority field can come with the first real conflict. |

### Rename and split

`InteractiveLoginService` → `ClientChannelService` (transport) + `_SigninService` (MCP sign-in). **PR 1.**

- **What:** The class asks the user a question through Core's client channel (`/v1/ops/client-channel/interact`,
  `CLIENT_CHANNEL_ID`). Sign-in was the first question, consent is the third. The names move to the term Core and the
  rest of the code already use, and the class keeps only the transport: the sign-in questions move to their only
  caller, `mcp_tooling`.
- **Owner:** `dial_core_services` (the transport); `mcp_tooling` (`_SigninService`).
- **Semantics:** No behaviour change apart from the deprecation warning; ships as its own PR before the feature (see
  [Delivery](#delivery)).
- **Change:**

| Today | New | Notes |
|---|---|---|
| `_interactive_login_service.py` · `InteractiveLoginService` | `client_channel_service.py` · `ClientChannelService` | The module loses its underscore: `mcp_tooling` imports it, and production code must not import another package's `_` module (CLAUDE.md, Code Style → Visibility). |
| `_login_result.py` · `LoginResult` | `client_channel_result.py` · `ClientChannelResult` | Public for the same reason. The docstring changes from "for a single toolset" to "of one question". |
| `_interactive_login_settings.py` · `InteractiveLoginSettings` | `_client_channel_settings.py` · `ClientChannelSettings` | Used only in the package and its module; stays private. |
| field `interactive_login_timeout_seconds` | `client_channel_timeout_seconds` | See the env variable below. |
| `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS` | `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` | **A public setting.** The old name stays as a deprecated field of its own (`interactive_login_timeout_seconds`, read through `env_prefix`), so that no deployment breaks. A validator logs a deprecation `WARNING` when it is set, and uses its value only when the new variable is not set (`model_fields_set`), so the new name wins when both are set. Same pattern as `LOG_FORMAT` and `PY_INTERPRETER_CLIENT_TIMEOUT`. |
| `request_signin_batch`, `request_signin`, `request_external_service_signin` on the service | `mcp_tooling/_signin_service.py` · `_SigninService`, built on `ClientChannelService.ask` | Same names, same behaviour; bound with `request_scope` in `MCPToolingModule`. The private `__ask` becomes the public `ask(method, params_by_key)`. Its keys are logged (through `sanitize_url`), so they must be identifiers, never content. |
| `__login_service` attribute and `login_service` constructor parameter in `_MCPTool` and `_MCPToolInitializer` | `__signin_service` / `signin_service` (type `_SigninService`) | The `login_result` / `_LOGIN_RESULT_MESSAGES` names in `mcp_tooling` stay: they are about sign-in. |
| `dial_core_services_module.py` bindings and imports | the new names | |

  The log texts "Interactive login requested / resolved" become "Client channel question requested / resolved".
  `interactive_login.md` gets a one-line note and keeps its old names as history.

### The question — `resource/consent`

- **What:** `ask("resource/consent", {application: {"application": application}})`, asked by
  `ResourceConsentRecovery` through `ask_once`. There is no consent-specific method on the transport.
- **Semantics:** The same as the sign-in questions: never raises; `NO_CHANNEL` without a request to Core when there is
  no channel id or the run is a background one; one JSON-RPC entry with a fresh uuid4 as `id` (no `/`; Core adds the
  `<app>/` prefix on the way to Chat, QuickApps never sees it); the same `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`;
  `result == "success"` → `SUCCESS`, any other result → `DENIED`, an `error` entry → `ERROR`. The wait is covered by
  the existing response heartbeat. The caller repeats its call at once after `SUCCESS`; Core confirms the consent is
  valid immediately.

### Recognising the refusal — `consent_required_application`

- **What:** A function `consent_required_application(response: httpx.Response) -> str | None` returning
  `applications[0]` when the response is a consent refusal, otherwise `None`.
- **Owner:** `dial_core_services/_consent_refusal.py` (it is about Core's wire format).
- **Semantics:** A consent refusal is a `403` whose JSON body has `error.code == "resource_consent_required"`. The
  function returns the first entry of `error.applications` if it is a non-empty string. Any failure to parse the
  body (an unread body included), a missing or empty list, or a non-string entry gives `None`: not a consent case, no
  question.

### Coordination — `ClientChannelQuestions`

- **What:** A request-scoped service with one method:
  `ask_once(key: tuple[str, str], ask: Callable[[], Awaitable[ClientChannelResult]]) -> ClientChannelResult`. The
  key is `(method, id)`, for example `("resource/consent", "applications/b/app")` or
  `("toolset/signin", "toolsets/public/ts1")`.
- **Owner:** `dial_core_services/client_channel_questions.py`, bound in `DialCoreServicesModule` with
  `request_scope`. Public: `mcp_tooling` uses it.
- **Semantics:**
  - Keeps one `asyncio.Task[ClientChannelResult]` per key for the request. The first `ask_once` for a key starts the
    task with `ask()`; every call, the first included, awaits it through `asyncio.shield`. So the question belongs to
    the request, not to the call that happened to ask first: when one caller is cancelled (a tool timeout), only that
    caller leaves, and the others still get the answer.
  - Every outcome stays for the request (D6). The task ends by itself at the latest after
    `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`; if every caller has left, a later call still gets its outcome at once.
  - In a background run it returns `NO_CHANNEL` without asking and without remembering anything, so a background hook
    cannot leave a `NO_CHANNEL` behind for the foreground calls of the same request.
  - Never raises, apart from the cancellation of its own caller.

### The extension point — `ResponseRecovery`

- **What:** The contract a recoverable Core refusal implements:

  ```python
  class RecoveryDecision(Enum):
      NOT_MINE = "not_mine"   # not this handler's case: ask the next one
      GIVE_UP = "give_up"     # this handler's case, nothing helps: return the original response
      REPEAT = "repeat"       # fixed: repeat the request

  class ResponseRecovery(ABC):
      statuses: ClassVar[frozenset[int]]   # the body is read only for these

      @abstractmethod
      async def recover(self, response: httpx.Response) -> RecoveryDecision: ...
  ```

- **Owner:** `dial_core_services/response_recovery.py`.
- **Semantics:** `recover` gets a response whose body is already read and must not consume or close it. It decides
  only; the repeat is the client's job. A handler that asks the user goes through `ClientChannelQuestions.ask_once`.
  Handlers are bound as a request-scoped `list[ResponseRecovery]` multiprovider; the order is the binding order (D10).

### Where the repeat is applied — `RecoveringHttpClient`

- **What:** A subclass of `httpx.AsyncClient` that overrides `send` and takes `recoveries: list[ResponseRecovery]`.
  It is the internal HTTP client of the app's `AsyncDial`; `aidial-client` (resources, project files, raw requests)
  and its embedded OpenAI client send through it.
- **Owner:** `dial_core_services/recovering_http_client.py`; installed in `AppModule.__provide_async_dial` through
  `recovering_dial_http_client(...)`, which builds
  `AsyncHTTPClient(..., internal_http_client=RecoveringHttpClient(recoveries, timeout=timeout))`.
- **Semantics:** `send` runs the request, then:
  - the status is in no handler's `statuses` → return the response untouched, with no extra reads;
  - otherwise read the body (a small JSON error) and ask the handlers in order; all `NOT_MINE` → return the response
    (its body is read, so the callers' error handling is unchanged);
  - `GIVE_UP` → return the response;
  - `REPEAT` → send the same request once more with the same headers and key, close the first response, and return
    the second one whatever it is (D6: no handler is consulted for it).

  A request body that can be sent only once (an async iterator) makes the repeat fail with `httpx.StreamConsumed`;
  the client then logs a warning and returns the first response. `aidial-client` sends bytes or multipart `files`,
  which repeat. `AsyncHTTPClient` retries around `send`, so the repeat happens inside one attempt and does not use
  `max_retries`. The repeat is safe: Core refuses before the operation runs. Redirects, cookies and proxy settings
  stay with the base class.
- **Construction:** `__provide_async_dial` builds the `timeout` once (`build_async_dial_timeout`) and gives it both
  to the client and to `AsyncDial` — a prebuilt `internal_http_client` skips `AsyncHTTPClient`'s own timeout setup.
  `AsyncDial` clients built elsewhere (`ToolConfigService` for the configuration controller, the code interpreter's
  input handler) are not changed: they have no client channel, so there is nobody to ask.
- **Dependency on `aidial-client`:** `AsyncHTTPClient` (with `internal_http_client`) and `DEFAULT_MAX_RETRIES` are
  importable only from private modules; the code already imports private `aidial-client` helpers elsewhere. The
  request to export them is in [Open Questions](#open-questions).

### The consent handler — `ResourceConsentRecovery`

- **What:** `ResourceConsentRecovery(ResponseRecovery)` with `statuses = {403}`.
- **Owner:** `dial_core_services/_resource_consent_recovery.py`; bound in the `list[ResponseRecovery]` multiprovider of
  `DialCoreServicesModule`.
- **Semantics:** `consent_required_application(response)` is `None` → `NOT_MINE`. Otherwise
  `ask_once(("resource/consent", app), lambda: …ask("resource/consent", {app: {"application": app}}))`; `SUCCESS` →
  `REPEAT`, any other outcome → `GIVE_UP`.

### MCP sign-in on the coordination layer

- **What:** `_SigninService.request_signin(toolset_id)` goes through
  `ask_once(("toolset/signin", toolset_id), …)` and `request_external_service_signin(scope)` through
  `ask_once(("external-service/signin", scope), …)`. `request_signin_batch` stays a direct `ask` (D9).
- **Owner:** `mcp_tooling/_signin_service.py`. `_MCPTool` and `_MCPToolInitializer` do not change.
- **Semantics:** UC-8. This is a behaviour change (fewer questions; a refusal or a timeout is remembered for the
  request), so it ships as its own `fix:` PR (see [Delivery](#delivery)).

### Adding a new recoverable refusal

1. A class implementing `ResponseRecovery` with its `statuses` and a `recover` that recognises its refusal from the
   response, and returns `NOT_MINE` for anything else.
2. If it asks the user: a method name, its params, and `ClientChannelQuestions.ask_once((method, id), …)` over
   `ClientChannelService.ask`. Chat must answer the method first (see [Rollout](#rollout)).
3. One more entry in the `list[ResponseRecovery]` multiprovider.
4. Tests for the handler alone; the client's behaviour is already covered.

### Rollout

There is no feature flag: the behaviour is the expected one for Core and Chat, and it is inert until Core marks a
refusal with the code (which needs the star to be set). The order matters instead:

1. Core #2468 ships.
2. Chat handles `resource/consent` (today it silently skips unknown methods, so the question would stay unanswered
   until `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`).
3. QuickApps ships PR 2, after Chat.
4. Only then do clients start writing the star into new applications.

PR 1 and PR 3 do not depend on Core or Chat.

### Logging

Structured events with ids, statuses and outcomes only; the 403 body that the client reads is never logged (CODESTYLE
§9):

| Event | Owner |
|---|---|
| `Client channel question requested` / `resolved` (method, targets, outcomes, duration) | `ClientChannelService` |
| `Response recovery requested` (handler, status, decision) / `Response recovery repeat sent` (handler, status of the repeat) | `RecoveringHttpClient` |
| `Resource consent required` (application) | `ResourceConsentRecovery` |

A body that cannot be repeated is a `WARNING` from `RecoveringHttpClient`.

---

## Secondary Fixes

### The refusal after a declined consent reads as "no permission"

After a decline the model and the user see the same text as for any 403: `DialFilePermissionException` says "the app
has no permission for it". The first response of a declined call still carries `resource_consent_required`, and
`DialException.code` keeps it. `_DialFileTool._check_permission_denied` and `_ProjectAccessPreflight` can use it to
say that the user has not allowed the app to access their data, instead of "an administrator must approve…". The
preflight message for a consent refusal differs from the one for a missing admin approval, which is the case it is
written for today. This is a small wording change, and it can ship with the feature or after it.

A call refused after a decline gets its own first response, which still carries the code, so the wording works there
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
- **A recovery interface shared by HTTP and MCP.** The MCP refusals come from a different protocol (a 401 from a
  session, a challenge in a tool result's `_meta`) that the HTTP client never sees. What they share is the
  coordination layer, which is enough for UC-8.
- **Deduplicating the MCP initializer's batch** (D9).
- **Asking when an administrator's approval would help.** Core answers the code only when the user's consent would
  fix the refusal; an approval by an administrator is not something the app can ask for.

---

## Configuration / Usage Examples

| Setting | Default | Meaning |
|---|---|---|
| `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` | `120.0` | How long to wait for the user's answer to any client-channel question (sign-in, external-service sign-in, consent). Replaces `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS`, which is still read, with a deprecation warning, when the new one is unset. |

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

- **PR 1:** the transport cases run through `ask` with an arbitrary method; `test_signin_service.py` checks the
  sign-in method names and params; a settings test covers the new variable, the old one as a fallback with a
  deprecation warning, and the new one winning when both are set.
- **`consent_required_application`:** a 403 with and without the code, a non-403 with the code, a missing, malformed or
  unread body, an empty `applications`, a non-string entry.
- **`ClientChannelQuestions`:** one question for concurrent calls; different methods with the same id are separate
  questions; every outcome remembered; a cancelled first caller (the others still get the answer); a background run
  neither asks nor leaves an outcome.
- **`RecoveringHttpClient`** with fake handlers, against a test transport that iterates the request stream
  (`httpx.MockTransport` reads the body upfront and would hide a body that cannot be repeated): a status outside
  `statuses` is not read; all `NOT_MINE` returns the original; the first decision other than `NOT_MINE` wins;
  `REPEAT` repeats exactly once even if the repeat could be recovered again; `GIVE_UP` returns the original with a
  readable body; a streamed response; a multipart upload repeated with the same bytes; a one-shot body keeps the
  refusal; `recovering_dial_http_client` gives the tool timeout to both clients; end to end through `AsyncDial`, a
  declined consent reaches the caller as a `DialException` with `code == "resource_consent_required"`.
- **`ResourceConsentRecovery`:** a plain 403 → `NOT_MINE`; the code → `ask_once` with the key
  `("resource/consent", app)` and the right params; `SUCCESS` → `REPEAT`, any other outcome → `GIVE_UP`.
- **PR 3:** parallel `request_signin` calls for one toolset → one `ask`; a refusal → the next call does not ask; the
  same for an external-service sign-in; `request_signin_batch` is not deduplicated.
- **On a stand** with Core #2468 and Chat: the cases of the Core test plan (A → B, several ids in `applications`),
  and that a v1 `copy`/`move` answers a plain 403.

---

## Migration

### Breaking changes

None. Without the code from Core and without a channel the behaviour is identical to today.

### Non-breaking changes

- No new environment variable; the existing timeout is reused.
- QuickApps must not run against a Chat that does not answer `resource/consent`: a refused call would wait until the
  timeout (once per app per request). See [Rollout](#rollout).
- The rename: `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS` keeps working, so no deployment has to change its environment.
  It is deprecated, and a `WARNING` at startup says so; removing it is a later, announced change. The Python names are
  internal (the modules are not part of a published API), so renaming them needs no compatibility layer.
- PR 3: users see fewer MCP sign-in questions (one per toolset per request), and a refused or unanswered sign-in is
  not asked again in the same request.

## Delivery

1. **PR 1 — rename and transport split** (`refactor:`, #825). No behaviour change apart from the deprecation
   warning; independent of Core and Chat.
2. **PR 2 — consent** (`feat:`). `ClientChannelQuestions`, `ResponseRecovery` + `RecoveringHttpClient`,
   `consent_required_application`, `ResourceConsentRecovery`, the wiring in `AppModule`, and the docs. Built on PR 1;
   merged after Core #2468 and in step with Chat (see [Rollout](#rollout)).
3. **PR 3 — MCP sign-in on the coordination layer** (`fix:`). `_SigninService` uses `ask_once` for single questions.
   Built on PR 2 (it needs `ClientChannelQuestions`); independent of Core and Chat.

## Documentation

- `CONFIGURATION.md` — `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` replaces `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS` (old
  name marked deprecated) (PR 1); its description also covers consent (PR 2).
- `docs/agent.md`:
  - PR 1: the "Interactive login" text names `_SigninService` and the transport; the variable name follows the rename.
  - PR 2: a "Consent to the user's data" subsection — what the user sees, what the app does on a refusal, how to add
    a new recoverable refusal (the `ResponseRecovery` extension point), and `#### Known issues` (an older Chat leaves
    the question unanswered until the timeout; a tool whose per-call timeout is below the channel timeout is cancelled
    mid-question; a one-shot request body is not repeated); the new log events in the logging table.
  - PR 3: "at most one sign-in question per toolset per request; a refusal is remembered".
- `docs/README.md` — the "Interactive login (MCP)" row follows the rename (PR 1); a row for consent (PR 2).
- `docs/designs/interactive_login.md` — a one-line note under the title: the service is now `ClientChannelService`,
  and a link to this design (PR 1).

## Open Questions

- **Chat and QuickApps:** the method and `params` (`resource/consent`, `{"application": …}`) need Chat's agreement.
- **Core (test cases):** that the code names the app that made the access (A → B gives B), and what the list holds
  when there are several ids. The code uses `applications[0]`.
- **Core (stand):** that a v1 `copy`/`move` answers a plain 403, not the code.
- **Core (later):** an explanation in the plain 403 that follows a decline; and what `X-DIAL-APPLICATION-ID` carries
  for a call through an alias.
- **`aidial-client`:** export `AsyncHTTPClient` and `DEFAULT_MAX_RETRIES` (or a public way to give `AsyncDial` an
  `httpx` client) so that the integration does not import private modules.
- **Tool timeouts:** a tool with a per-call timeout below `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS` is cancelled
  mid-question (same exposure as MCP sign-in). The question itself goes on for the other callers. The default tool
  timeout is 300 s, so the default setup is safe.

## Summary of Changes

| Component | Change |
|---|---|
| **PR 1 — rename and transport split** | |
| `dial_core_services/_interactive_login_service.py` | → `client_channel_service.py`, `InteractiveLoginService` → `ClientChannelService`; transport only: public `ask`, no sign-in methods |
| `dial_core_services/_login_result.py` | → `client_channel_result.py`, `LoginResult` → `ClientChannelResult` |
| `dial_core_services/_interactive_login_settings.py` | → `_client_channel_settings.py`, `InteractiveLoginSettings` → `ClientChannelSettings`; `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`, the old variable as a deprecated fallback with a warning |
| `mcp_tooling/_signin_service.py` (new) | `_SigninService`: the sign-in questions on top of `ask`; bound in `MCPToolingModule` |
| `mcp_tooling/_mcp_tool.py`, `_mcp_tool_initializer.py` | `login_service` → `signin_service` (`_SigninService`) |
| `dial_core_services` tests, MCP tests | `test_interactive_login_service.py` → `test_client_channel_service.py` (transport only); new `test_signin_service.py`; imports and keyword arguments elsewhere |
| **PR 2 — consent** | |
| `dial_core_services/client_channel_questions.py` (new) | `ClientChannelQuestions.ask_once` |
| `dial_core_services/response_recovery.py` (new) | `RecoveryDecision`, `ResponseRecovery` |
| `dial_core_services/recovering_http_client.py` (new) | `RecoveringHttpClient`, `recovering_dial_http_client` |
| `dial_core_services/_consent_refusal.py` (new) | `consent_required_application` |
| `dial_core_services/_resource_consent_recovery.py` (new) | `ResourceConsentRecovery` |
| `dial_core_services/dial_core_services_module.py` | binds `ClientChannelQuestions`; `list[ResponseRecovery]` multiprovider |
| `core/application/app_module.py` | `__provide_async_dial` builds `AsyncDial` with `RecoveringHttpClient` and the bound handlers |
| `dial_files_tooling/_base_file_tool.py`, `project/_project_access_preflight.py` | optional: the wording for a declined consent |
| `CONFIGURATION.md`, `docs/agent.md`, `docs/README.md` | the timeout description, the behaviour and the extension point, the capability-map row |
| **PR 3 — MCP sign-in on the coordination layer** | |
| `mcp_tooling/_signin_service.py` | `request_signin` and `request_external_service_signin` through `ask_once` |
| `docs/agent.md` | the "Interactive login" text: one question per toolset per request |
