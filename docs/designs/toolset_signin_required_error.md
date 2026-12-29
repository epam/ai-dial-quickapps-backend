# Design: Structured "toolset sign-in required" error for runs without a client channel

- **Status:** Implemented
- **Approved:** 2026-12-17
- **User-facing:** [docs/agent.md](../agent.md); [Error Handling — Errors that carry their own fields](../error_handling.md#errors-that-carry-their-own-fields)
- **Issue:** [I#840](https://github.com/epam/ai-dial-quickapps-backend/issues/840)
- **Dependencies:**
  - [Interactive Login into DIAL Toolset](interactive_login.md): batch sign-in at initialization, `NO_CHANNEL`.
  - [Error Message Resolution](error_message_resolution.md): how a request failure reaches the client.
  - Consumers outside this repo, in the plan from ai-dial-chat [I#10322](https://github.com/epam/ai-dial-chat/issues/10322):
    dial-scheduler (a separate run outcome that does not use up retries), the chat BFF (passes the error through),
    DIAL Chat ("Log in and retry").

## Problem Statement

- A `DialMCPToolSet` that returns `401` at initialization gets a batch `toolset/signin` question through the client
  channel. A request without `X-DIAL-CLIENT-CHANNEL-ID` (a dial-scheduler run, an API key, a script) gets
  `NO_CHANNEL` for every toolset.
- Today `NO_CHANNEL` is recorded as an *Initialization issue* ("Toolset '…' requires sign-in, but no client channel
  is available") and the turn goes on without the toolset.
- The result is a successful run that has not done its job: the model says it has no such tool, the scheduler stores
  "Succeeded", and the cause appears only in the *Initialization issues* stage. Nobody can sign in during the run, and
  no client can tell this failure from others without parsing text.

## Design Goals

- A run that needs a toolset sign-in and has no client channel fails, with a machine-readable code and the ids of the
  toolsets to sign in to.
- The error has the same shape as Core's `resource_consent_required`, so the consumers handle both the same way.
- Runs with a client channel do not change: the user is asked, and `DENIED` / `TIMEOUT` / `ERROR` still degrade to an
  *Initialization issue*, as the user had the choice.

---

## Use Cases

### UC-1: Scheduled run, user signed out

**Trigger:** dial-scheduler runs a task on an agent with a sign-in toolset (MS Office 365). Core has no stored
credentials for the user, so the toolset returns `401` at initialization.
**Behavior:** The sign-in batch returns `NO_CHANNEL`. The initializer fails the turn with `toolset_signin_required`
before any LLM call.
**Outcome:** The scheduler gets an error with `code: toolset_signin_required` and
`toolsets: ["toolsets/…/MS-Office-365__1.0.0"]` (a `403` response if it calls without streaming, the final error
chunk of the stream if it streams; see [Wire shape](#wire-shape)). It stores the run as "sign-in required" without
spending a retry, and the chat shows "Log in and retry".

### UC-2: API client without a channel

**Trigger:** A script calls the agent with an API key; a toolset needs a sign-in.
**Behavior / Outcome:** The same error as UC-1. The answer without the toolset that the script got before is gone (see
[Migration](#migration)). Remedy: sign in to the listed toolsets for the identity the script runs as, with
`POST /v1/ops/toolset/signin` and the ids from `toolsets` (Core stores the credentials for that identity), then repeat
the call. If that is not possible for the caller, an agent with a sign-in toolset cannot be used without a channel; the
error now says so explicitly, where before the answer was silently degraded.

### UC-3: Chat, user refuses

**Trigger:** DIAL Chat sends the channel header; the user denies the sign-in (or does not answer in time).
**Outcome:** No change: an *Initialization issue* and a turn without the toolset.

### UC-4: Several toolsets

**Trigger:** Two toolsets need a sign-in, a third initializes, a fourth fails with an unrelated error.
**Outcome:** One error that lists both toolsets needing a sign-in. The unrelated failure is only logged (the
*Initialization issues* stage is not rendered for a failed turn).

---

## Proposed Design

### Decisions

| # | Decision | Why |
|---|----------|-----|
| D1 | Fail on **any** `NO_CHANNEL` at initialization, with no scheduler-specific marker. | Without a channel no one can sign in, for any caller. A marker would need a new contract with dial-scheduler and still leave API clients with a silent degraded answer. |
| D2 | Only `NO_CHANNEL` fails. `DENIED`, `TIMEOUT`, `ERROR` stay *Initialization issues*. | The user was asked and chose; failing would block a turn they asked to go on with. |
| D3 | The contract is `code: toolset_signin_required` plus `toolsets: [<DIAL toolset id>]`, with `type: permission_error`. The status is `403`. | The same shape as Core's `resource_consent_required` + `applications`. The `code` is what every consumer can read: a streamed request has already answered `200` when the initializers run, so its error chunk has no status. The `403` matters only for a non-streaming call: it is in our client-status set (kept as is, not turned into `500`), and Core does not retry it. A `401` could be read as the user's own DIAL session expiring. |
| D4 | `toolsets` holds the full DIAL ids, the `toolsetId` that `POST /v1/ops/toolset/signin` and the `toolset/signin` question take. | The consumer can start the sign-in with them as they are, with no lookup. They are configuration identity, not content. |
| D5 | One error lists every toolset that returned `401`. | The user signs in once, not once per retry. It costs nothing: the channel is checked once, before the batch, so the whole list is known up front. |
| D6 | Only `DialMCPToolSet`. A `401` from a directly addressed `MCPToolSet` keeps "Authentication required for toolset '…'". | There is no sign-in flow for it, so "Log in and retry" could not help. |
| D7 | No opt-out and no per-toolset "required" flag: a sign-in toolset always fails a channel-less run. | Nobody can know beforehand whether the model will need the tool, so a "required" flag would be a guess by the app builder, and with "optional" the bug comes back for the task that does need it. A silent partial answer is the bug this design fixes; an explicit error with a fix ("sign in and run again") is better even when the tool was not needed. An opt-out can be added later if a real caller asks for it, without changing the contract. |

### Wire shape

```json
{
  "error": {
    "message": "Sign in to these toolsets and run the request again: MS Office 365 (error reference: a1b2c3d4)",
    "display_message": "Sign in to these toolsets and run the request again: MS Office 365 (error reference: a1b2c3d4)",
    "type": "permission_error",
    "code": "toolset_signin_required",
    "toolsets": ["toolsets/<bucket>/MS-Office-365__1.0.0"]
  }
}
```

The same body comes in both delivery modes (the SDK's `json_error()` includes extra fields in both):

| Call | What the consumer gets |
|------|------------------------|
| Non-streaming | A `403` response with this body. |
| Streaming | `200` (the response choice opens before the initializers run), then this body as the final error chunk. |

Consumers classify by `code`, as with any QuickApps error. The design works the same whichever mode dial-scheduler
uses; the scheduler team confirms the mode only to know whether it can also rely on the status.

**Streaming example.** The start chunk opens the stream with `200`; the error is an ordinary SSE event, then `[DONE]`.
No chunk carries a `finish_reason` (the choice is not closed while an exception propagates), and no
*Initialization issues* or *Execution time* stage is sent. A stage opened by an earlier initializer would come between
the start chunk and the error, closed as failed.

```
HTTP/1.1 200 OK
Content-Type: text/event-stream

data: {"id":"chatcmpl-…","object":"chat.completion.chunk","created":…,"choices":[{"index":0,"finish_reason":null,"delta":{"role":"assistant"}}],"usage":null}

data: {"error":{"message":"Sign in to these toolsets and run the request again: MS Office 365 (error reference: a1b2c3d4)","display_message":"Sign in to these toolsets and run the request again: MS Office 365 (error reference: a1b2c3d4)","type":"permission_error","code":"toolset_signin_required","toolsets":["toolsets/<bucket>/MS-Office-365__1.0.0"]}}

data: [DONE]
```

**Non-streaming example.** The SDK raises the error before any body is sent:

```
HTTP/1.1 403 Forbidden
Content-Type: application/json

{"error":{"message":"…","display_message":"…","type":"permission_error","code":"toolset_signin_required","toolsets":["toolsets/<bucket>/MS-Office-365__1.0.0"]}}
```

### `_MCPToolInitializer` raises the error

- **Owner:** `mcp_tooling/_mcp_tool_initializer.py`, `_interactive_login_and_retry`.
- **Change:** before the sign-in batch, the initializer asks `_SigninService.can_ask()` (delegating to a new
  `ClientChannelService.is_available()`: a channel id is present and the run is not a background one, the same
  condition under which `ask` returns `NO_CHANNEL`). When nobody can be asked, it raises
  `ToolsetSigninRequiredException` with every toolset that returned `401`, without sending the batch. Other outcomes
  keep today's per-toolset handling. The `NO_CHANNEL` entry in `_LOGIN_RESULT_MESSAGES` goes away; the
  `NO_CHANNEL` value stays as the result of `ask` for callers that do not check first (consent, run-time sign-in).
- **Exception:** `ToolsetSigninRequiredException(DialHTTPException)` in `mcp_tooling` (its only owner, as
  `PROJECT_ACCESS_DENIED_CODE` lives with `_ProjectAccessPreflight`; re-exported from the package if the run-time path
  needs it later). Built from `(toolset_ids, labels)`, with the D3 fields and `display_message`. Like the project
  preflight error, it is a ready protocol error, so `resolve_exception` keeps its display message (rule 1), status and
  code.

### `_QuickAppCompletion` keeps extra error fields

- **Owner:** `core/application/_quick_app_completion.py`, `__handle_exception`.
- **Change:** today it rebuilds `DialHTTPException` from the resolved error and drops `extra_fields`. When the source is
  an aidial_sdk `HTTPException` raised in-process (this one or any other), its `extra_fields` are passed on. Without
  this, `toolsets` never reaches the wire. Upstream errors (`aidial_client` / `openai` exceptions) are other types, so
  their extra fields, such as Core's `applications` of `resource_consent_required`, still do not pass through.

---

## Out of Scope

- **Run-time `401` with `NO_CHANNEL`** (a token expired or revoked mid-run; `_MCPTool.__call_tool_with_signin`). Today
  it becomes a tool error the model can explain. Aborting the turn with the same error touches the code that
  [I#833](https://github.com/epam/ai-dial-quickapps-backend/issues/833) reworks (one question per toolset per
  request), so it goes with or after I#833. The initialization check covers the reported scenario (no stored
  credentials); expiry in the middle of a run is the rarer case.
- **External-service sign-in challenges** (`_meta` scope in a tool result). They name a scope, not a toolset id, so
  "Log in and retry" has nothing to open; this needs its own contract.
- **OAuth token refresh with no user present.** A Core concern; the issue lists it as not checked.
- **Scheduler, BFF and Chat changes.** Tracked in ai-dial-chat I#10322 and the scheduler's own backlog.

---

## Migration

### Breaking changes

- A request without a client channel whose toolset needs a sign-in now fails with `toolset_signin_required`
  instead of answering without the toolset. It affects API clients and scheduled runs only; DIAL Chat always sends the
  channel. A release-notes entry under *Behavior changes* covers it.

### Non-breaking changes

- Requests with a client channel, and toolsets that do not need a sign-in, do not change.
- The new `toolsets` field is additive; clients that ignore unknown error fields are not affected.

### Rollout

- **Order:** dial-scheduler learns `toolset_signin_required` first (or ships in the same release), then QuickApps. The
  chat BFF and Chat ("Log in and retry") can follow: until then the run shows as failed with the error's message,
  which already names the toolsets.
- **Known issue for mixed versions:** an environment can still run this QuickApps with an older dial-scheduler. There
  the run fails with a generic outcome and may be retried, each retry failing the same way, until the scheduler is
  upgraded. Still better than today's false "Succeeded". Recorded in `docs/agent.md` §5 *Completion Initialization* → *Known issues*, with
  the workaround from the issue: sign in to the toolset once in a normal chat with the same agent.

## Summary of Changes

| Component | Change |
|-----------|--------|
| `mcp_tooling` | New `ToolsetSigninRequiredException` (`403`, `permission_error`, `toolset_signin_required`, `toolsets`). |
| `dial_core_services/client_channel_service.py`, `mcp_tooling/_signin_service.py` | New `ClientChannelService.is_available()` (also used by `ask`) and `_SigninService.can_ask()`. |
| `mcp_tooling/_mcp_tool_initializer.py` | Without a channel, raises one error with every toolset before the batch; the `NO_CHANNEL` message template is removed. |
| `core/application/_quick_app_completion.py` | `__handle_exception` passes on `extra_fields` of an in-process aidial_sdk `HTTPException`. |
| `docs/agent.md` (L2) | Interactive login: the no-channel case fails with `toolset_signin_required` (replaces "401 errors fall through to the standard error path"). §5 *Known issues* (not the Prompt caching one): a run against an older dial-scheduler gets a generic outcome and may be retried (see [Rollout](#rollout)). |
| `docs/error_handling.md` | The new code among the known internal conditions. |
| `designs/interactive_login.md` | A header `Note:` pointing here (the doc is Implemented; its body is not edited). |
| `docs/README.md` | This doc in the L3 column of the "Interactive login" row. |
| Tests | Initializer: without a channel it raises with every id and sends no batch, `DENIED`/`TIMEOUT` still record; completion: `toolsets` is in `json_error()`, which the SDK writes for both the non-streaming response and the stream chunk. |
