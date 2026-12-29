# Quick Apps (2.0) — Configuration Reference

This file contains the full configuration reference for Quick Apps (2.0): configuration model,
orchestrator configuration, contexts, tool sets, tool fallback and attachments, authorization types, parameters,
display configuration, environment variables, examples and notes for registering and running Quick Apps.

Navigation: [Documentation hub](docs/README.md) · [Local development](docs/local-development.md) · [Root README](README.md)

## Configuration model

Quick Apps are defined by a JSON-schema–validated manifest.
Schema reference:

- Generated locally via: make dump_app_schema
- Hosted reference: https://mydial.epam.com/custom_application_schemas/quickapps2

The `$id` written into the generated schema defaults to that hosted URL. Override it with
`APP_SCHEMA_ID` when your DIAL installation uses a different hostname or schema name
(see [Environment Variables](#environment-variables)). When unset, the current default is kept
for backward compatibility.

## Agent Configuration:

<details>
<summary><b>Configuration JSON Sample</b></summary>

The project contains predefined configs of application and predefined tools

* [Sample application](../docker_compose_files/core/configuration/applications.json).
* [Chat-hub application](../docker_compose_files/core/configuration/chathub/openai.json).
* [Predefined Tools/Toolsets](../config/predefined).

<br>Here's a full example of configuration:

```json
{
  "orchestrator": {
    "deployments": [
      {
        "deployment_id": "gpt-4o-2024-05-13",
        "default": true,
        "parameters": {
          "temperature": 1.0,
          "seed": 820288
        }
      }
    ],
    "system_prompt": {
      "type": "custom",
      "variables": {},
      "content": "This is base Agent prompt."
    },
    "max_iterations": 10
  },
  "contexts": [
    {
      "type": "file",
      "description": "Some file context description",
      "url": "files/mybucket/file_to_convert.png"
    },
    {
      "type": "user-defined",
      "description": "Some user context description",
      "content": "Content of user defined context"
    }
  ],
  "tool_sets": [
    {
      "name": "Location rest-api toolset",
      "type": "rest-api",
      "authorization": {
        "type": "api_key",
        "key": "<API_KEY>",
        "name": "api_key",
        "location": "query"
      },
      "tools": [
        {
          "rest_api_method_info": {
            "method_url": "https://geocode.maps.co/search",
            "method_type": "get"
          },
          "display": {
            "stage": {
              "name": "Get GEO code: "
            }
          },
          "open_ai_tool": {
            "type": "function",
            "function": {
              "name": "geo_code",
              "description": "To get geo information (lat, lon, etc.) for the address, or city, or location",
              "parameters": {
                "type": "object",
                "properties": {
                  "q": {
                    "type": "string",
                    "description": "location you want to get geo information about",
                    "parameter_info": {
                      "type": "query",
                      "key": "q"
                    },
                    "display": {
                      "stage": {
                        "show_value_in_stage_title": true
                      }
                    }
                  }
                },
                "required": [
                  "q"
                ]
              }
            }
          }
        }
      ]
    },
    {
      "name": "dial-deployment-tool-set",
      "type": "dial-deployment",
      "description": "Set with DIAL deployments tools",
      "tools": [
        {
          "type": "predefined-tool",
          "template_name": "dial_rag"
        },
        {
          "type": "deployment-tool",
          "display": {
            "stage": {
              "name": "Image Generation: "
            }
          },
          "deployment": {
            "deployment_id": "dall-e-3"
          },
          "open_ai_tool": {
            "type": "function",
            "function": {
              "name": "image_generation_tool",
              "description": "**Image generator** Generates image based on the provided description.\n\n## Instructions:\n- Use that tool when user asks to generate an image based on the description or to visualize some text or information.\n- Choose the best size from available options based on user request or image type. For specific size requests, use the closest supported option.\n- When the tool returns a markdown image URL, always include it in your response and follow it with a brief description.\n\n## Restrictions:\n- Never use this tool for data or numerical information visualization.",
              "parameters": {
                "type": "object",
                "properties": {
                  "query": {
                    "type": "string",
                    "description": "Extensive description of the image that should be generated.",
                    "display": {
                      "stage": {
                        "show_value_in_stage_title": true,
                        "name": "**Prompt:** "
                      }
                    }
                  },
                  "size": {
                    "type": "string",
                    "description": "The size of the generated image. ",
                    "enum": [
                      "1024x1024",
                      "1024x1792",
                      "1792x1024"
                    ],
                    "default": "1024x1024",
                    "display": {
                      "stage": {
                        "name": "**Image size:** "
                      }
                    }
                  },
                  "style": {
                    "type": "string",
                    "description": "The style of the generated image. Must be one of vivid or natural. Vivid causes the model to lean towards generating hyper-real and dramatic images. Natural causes the model to produce more natural, less hyper-real looking images.",
                    "enum": [
                      "natural",
                      "vivid"
                    ],
                    "default": "natural",
                    "display": {
                      "stage": {
                        "name": "**Image style:** "
                      }
                    }
                  },
                  "quality": {
                    "type": "string",
                    "description": "The quality of the image that will be generated. `hd` creates images with finer details and greater consistency across the image.",
                    "enum": [
                      "standard",
                      "hd"
                    ],
                    "default": "standard",
                    "display": {
                      "stage": {
                        "name": "**Image quality:** "
                      }
                    }
                  }
                },
                "required": [
                  "query",
                  "size",
                  "style",
                  "quality"
                ]
              }
            }
          },
          "attachment": {
            "propagate_types_to_choice": [
              "image/*"
            ]
          },
          "fallback_configuration": {
            "strategies": [
              {
                "type": "continue"
              }
            ]
          }
        },
        {
          "type": "predefined-tool",
          "template_name": "web_search"
        }
      ]
    },
    {
      "type": "predefined",
      "template_name": "py_interpreter"
    },
    {
      "name": "mcp-toolset",
      "description": "Set with MCP tools",
      "type": "mcp",
      "mcp_server_info": {
        "url": "https://remote.mcpservers.org/fetch/mcp",
        "protocol": "streamable_http",
        "authorization": null
      }
    }
  ]
}
```

</details>

## Main Configuration Structure

| Field        | Required | Type         | Description                                                                                                                                           | Available Values | Default Value |
|--------------|----------|--------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|------------------|---------------|
| orchestrator | Yes      | Object       | Configurations for Agent (model, system prompt, etc.). [Orchestrator configuration](#orchestrator-configuration)                                      | -                | -             |
| contexts     | Yes      | List[Object] | The list of contexts. [Contexts configuration](#contexts-configuration)                                                                               | -                | -             |
| tool_sets    | Yes      | List[Object] | The list of tool sets. Toolset contains tools with their configurations that groped by some type. [Tool sets configuration](#tool-sets-configuration) | -                | -             |
| features     | No       | Object       | Per-app feature overrides (file loading, external URL egress, stage display, dial files, etc.). [Features configuration](#features-configuration)      | -                | `{}`          |
| skills       | No       | List[Object] | Optional list of DIAL prompt / DIAL skill resources. [Skills configuration](#skills-configuration)                                                    | -                | `null`        |
| hooks        | No       | List[Object] | Config-driven tool-call hooks fired at orchestrator seams (`on_request_start`, `on_completion`). [Hooks configuration](#hooks-configuration)                                                      | -                | `null`        |
| tool_defaults | No      | Object       | Defaults applied to every tool call (e.g. timeout). [Tool defaults configuration](#tool-defaults-configuration)                                       | -                | `{}`          |
| conversation_starters | No | Object    | Conversation starter chips. [Conversation starters](#conversation-starters-configuration). Deprecated top-level `starters` still accepted. | -                | `null`        |

### Orchestrator configuration

| Field          | Required | Type    | Description                                                                                              | Available Values | Default Value |
|----------------|----------|---------|----------------------------------------------------------------------------------------------------------|------------------|---------------|
| deployments    | Yes (or the deprecated `deployment`) | Array | The orchestrator models the app can run on, exactly one marked `"default": true`. See [Orchestrator deployments](#orchestrator-deployments) | - | - |
| deployment     | No       | Object  | **Deprecated, use `deployments`.** A single orchestrator deployment. Cannot be combined with `deployments`; it is treated as a one-entry `deployments` list. See [Deployment configuration](#deployment-configuration) | - | - |
| system_prompt  | Yes      | Object  | The configuration for the system prompt. See [System prompt configuration](#system-prompt-configuration) | -                | -             |
| max_iterations | No       | Integer | The max count of orchestrator(agent) operations                                                            | Integer          | 15            |
| attachment_strategy | No  | Object  | How the orchestrator receives request-scoped attachments. See [Attachment strategy](#attachment-strategy-configuration) | - | `null` |
| tool_discovery | No       | Object  | Dynamic tool discovery configuration. See [Tool discovery configuration](#tool-discovery-configuration) | -   | `null`        |

#### Attachment strategy configuration

Opt-in. When unset (`null`), the orchestrator does not receive admin/user attachments on the native
path (USER `image/*` still passes through; other MIMEs appear as XML metadata only).

| Field  | Required | Type   | Description | Default |
|--------|----------|--------|-------------|---------|
| `type` | Yes      | String | Only `lazy_on_demand` today — attachments load via `internal_attachments_get_content` on demand (MIME-gated by the orchestrator deployment's `input_attachment_types`) | `lazy_on_demand` |

```json
{
  "orchestrator": {
    "deployments": [{ "deployment_id": "gpt-4o", "default": true }],
    "attachment_strategy": { "type": "lazy_on_demand" }
  }
}
```

See [docs/agent.md — Orchestrator attachment strategies](./agent.md#orchestrator-attachment-strategies).

#### Orchestrator deployments

`orchestrator.deployments` lists the models the app can run on. Every entry is a
[Deployment configuration](#deployment-configuration) plus:

| Field          | Required | Type    | Description                                                                                                                   | Default |
|----------------|----------|---------|-------------------------------------------------------------------------------------------------------------------------------|---------|
| `default`      | No\*     | Boolean | Marks the model used when a request does not pick one. Exactly one entry must be the default; a single-entry list may omit it. | `false` |
| `display_name` | No       | String  | Label in the model picker. Falls back to the deployment's display name in DIAL Core, then its id. Unique across entries.      | `null`  |

```json
{
  "orchestrator": {
    "deployments": [
      { "deployment_id": "gpt-4o", "default": true, "parameters": { "temperature": 0.2 } },
      { "deployment_id": "claude-sonnet-5-5", "display_name": "Claude Sonnet",
        "parameters": { "temperature": 0.7, "max_tokens": 8000 } }
    ]
  }
}
```

- **Parameters are per entry.** Nothing is inherited from another entry: an entry that omits a parameter gets the
  model's own default, and a parameter configured for one model is never sent to another.
- **Model picker.** With more than one entry the app's `/configuration` schema advertises an `orchestrator_model`
  property (`oneOf` of `const`/`title`, defaulting to the default entry), omitting non-default models the user cannot access. Chat
  sends the pick as `custom_fields.configuration.orchestrator_model`. A single-entry app advertises nothing.
- **Invalid picks are rejected** with an error naming the value when the model is not listed (streaming clients receive it as an error event). A listed model the user
  cannot access is refused by DIAL Core on the model call. Without a pick the default is used. An app called as a tool uses its default unless the caller sets
  `orchestrator_model` in the tool's configuration parameters.
- **Request `reasoning_effort`.** A `reasoning_effort` in the chat completion request overrides the entry's
  `parameters.reasoning_effort` on the orchestrator call (request > manifest > unset). A value the picked model does not
  advertise in its `reasoningEfforts` is rejected with an error listing the supported values (streaming clients receive it
  as an error event), whereas an unsupported manifest value is dropped with a warning. Deployment tools and delegated
  tasks do not inherit it.
- **Validation at load.** The manifest is rejected for an empty list, no default, several defaults, a duplicate
  `deployment_id` or `display_name`, or both `deployment` and `deployments` set.
- **Migration.** Move the `deployment` object into `deployments` and add `"default": true`.

See [docs/agent.md — Orchestrator model selection](./docs/agent.md#orchestrator-model-selection).

#### Deployment configuration

| Field      | Required | Type   | Description                                                                                                                      | Available Values          | Default Value |
|------------|----------|--------|----------------------------------------------------------------------------------------------------------------------------------|---------------------------|---------------|
| name       | Yes      | String | The DIAL deployment name to be used for the agent                                                                                | Any valid deployment name | -             |
| parameters | No       | Object | The parameters to configure Agent model, [See Request parameters](https://dialx.ai/dial_api#operation/sendChatCompletionRequest) | -                         | `null`        |

<details>
<summary><b>Deployment configuration JSON sample</b></summary>

Sample:

```json
{
  "deployment": {
    "name": "gpt-4o-2024-08-06",
    "parameters": {
      "temperature": 1.1,
      "seed": 820288
    }
  }
}
```

With custom fields sample:

```json
{
  "deployment": {
    "name": "us.anthropic.claude-3-7-sonnet-20250219-v1",
    "parameters": {
      "temperature": 1.0,
      "custom_fields": {
        "configuration": {
          "betas": [
            "token-efficient-tools-2025-02-19"
          ]
        }
      }
    }
  }
}
```

</details>

#### System prompt configuration

| Field     | Required                        | Type                 | Description                                                      | Available Values               | Default Value |
|-----------|---------------------------------|----------------------|------------------------------------------------------------------|--------------------------------|---------------|
| type      | Yes                             | String               | The type of the System prompt                                    | `dial`, `custom`, `predefined` | -             |
| variables | Yes (if `type` is `custom`)     | Dict[String, String] | Dict with variables that should be replaced in the system prompt | -                              | -             |
| content   | Yes (if `type` is `custom`)     | String               | The system prompt itself                                         | -                              | -             |
| path      | Yes (if `type` is `dial`)       | String               | Relative prompt URL in DIAL (e.g. `prompts/<bucket>/<path>`)     | -                              | -             |
| template  | Yes (if `type` is `predefined`) | String               | The predefined template name for a system prompt                 | -                              | -             |

A `dial` prompt is loaded from DIAL on each request. If the orchestrator's prompt cannot be loaded or is empty, the request fails. If a deployment tool's prompt cannot be loaded, the tool runs without it and the problem is shown in the "Initialization issues" stage.

A deployment tool's prompt is sent as a `system` message. If the deployment is another Quick App, that app rejects
the request with HTTP 400 unless its operator set `ALLOW_OVERRIDE_SYSTEM_MESSAGE=true`.

<details>
<summary><b>System prompt configuration JSON sample</b></summary>

Custom system prompt:

```json
{
  "system_prompt": {
    "type": "custom",
    "variables": {
      "reason_of_life": "42"
    },
    "content": "This is base Agent prompt. The reason of life is {reason_of_life}"
  }
}
```

DIAL system prompt:

```json
{
  "system_prompt": {
    "type": "dial",
    "path": "prompts/<bucket>/<path>"
  }
}
```

</details>

#### Tool discovery configuration

When enabled, toolsets withheld from the initial LLM payload
(see the per-toolset `deferred` field in [Tool sets configuration](#tool-sets-configuration)) are surfaced on demand
via the `internal_tool_search` meta-tool (referred to as "tool search" below), which routes the query to the matching
tool schemas through an isolated LLM call. The model's tools list stays fixed: discovered tools are called through
`internal_execute_deferred_tool`, and a direct call to a deferred tool is rejected with a hint to use it.

| Field                  | Required | Type    | Description                                                                                                                                                | Available Values | Default Value |
|------------------------|----------|---------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------|---------------|
| enabled                | No       | Boolean | Enable dynamic tool discovery. When `true`, toolsets with `deferred: true` are withheld from the initial LLM payload and surfaced via the `internal_tool_search` meta-tool. | -                 | `false`       |
| service_model          | When `enabled` is `true` | String  | DIAL deployment used for the anonymous routing call inside `internal_tool_search`. It must support structured output (`response_format` with a JSON schema); when it rejects the request (HTTP 400), tool search finds nothing and the error is shown as a warning in the tool search stage. | -                 | -             |
| min_tools_for_deferral | No       | Integer | Minimum number of tools in a toolset for deferral to apply. Toolsets smaller than this threshold are promoted to eager loading even when `deferred: true`. Deployment-wide default set by `MIN_TOOLS_FOR_DEFERRAL`. | -    | `10`          |
| strategy               | No       | Object  | How `internal_tool_search` finds tools. Discriminated by `type`; see the table below. | `plain`, `window`, `hierarchy` | `{"type": "plain"}` |

Search strategies (`tool_discovery.strategy`). All routing calls use `service_model`; the model scores each pick from 0 to 1.

| `type`      | Behaviour | Own fields (default) |
|-------------|-----------|----------------------|
| `plain`     | One routing call over the whole deferred catalog. | - |
| `window`    | The catalog is split into windows searched in parallel, then one final call filters the union. Best recall on large catalogs; reads the whole catalog on every search. | `window_size_chars` (`40000`, window size in characters of rendered catalog text), `per_window_top_k` (`3`) |
| `hierarchy` | First call picks toolsets from their descriptions, second picks tools among the chosen toolsets. Cheapest on large catalogs; recall is bounded by the toolset choice. | `toolset_top_k` (`3`) |

Every strategy also accepts `top_k` (default `10`, maximum tools returned) and `score_threshold` (default `0.5`, picks scored lower are dropped; `hierarchy` also applies it to toolsets in its first call).

> **Behaviour change for existing apps with `tool_discovery.enabled`:** even with the default `plain` strategy, `internal_tool_search` now returns at most `top_k` (10) tools, drops picks scored below `0.5`, uses a scoring routing prompt, and returns tool names only (`["name", ...]`) to the model instead of `{name, description}` objects. `service_model` now takes effect for the routing call (it was previously ignored). `service_model` is also now **required** whenever a `tool_discovery` block is present (even with `enabled: false`) and must name a deployment that supports structured output: the routing call always sends `response_format`, with no plain-text fallback, and an answer that does not match the schema yields no matches. Existing configs with a `tool_discovery` block must add `service_model` before upgrading.

<details>
<summary><b>Tool discovery configuration JSON sample</b></summary>

```json
{
  "orchestrator": {
    "deployments": [{ "deployment_id": "gpt-4o", "default": true }],
    "tool_discovery": {
      "enabled": true,
      "service_model": "gpt-4o-mini",
      "min_tools_for_deferral": 5,
      "strategy": { "type": "window", "window_size_chars": 40000, "top_k": 10 }
    }
  }
}
```

</details>

`internal_tool_search` returns the matching tools as `{name, description, parameters}` objects instead of names, a discovered tool is **not** added to the model's tools list (so it stays the same for the whole conversation, which keeps the thinking-block signatures of Claude models valid and the list below provider tool-count limits), and the model calls it as `internal_execute_deferred_tool({"name": "<tool>", "arguments": {...}})`. A direct call to a deferred tool is rejected with a hint to use the proxy. The tool-search result is never offloaded to a file, so its schemas always reach the model.

See [Dynamic Tool Discovery design doc](docs/designs/dynamic_tool_discovery.md) for the full behavioral reference.

### Contexts configuration

Contexts are a discriminated union on `type`. Each entry is one of the shapes below.

#### User-defined context (`type: user-defined`)

| Field   | Required | Type   | Description                    | Default Value |
|---------|----------|--------|--------------------------------|---------------|
| type    | Yes      | String | Must be `user-defined`         | -             |
| content | Yes      | String | Inline context text            | -             |

#### File context (`type: file`)

| Field       | Required | Type   | Description                                              | Default Value |
|-------------|----------|--------|----------------------------------------------------------|---------------|
| type        | Yes      | String | Must be `file`                                           | -             |
| url         | Yes      | String | Relative DIAL file URL (e.g. `files/{bucket}/{path}`)    | -             |
| description | No       | String | Optional description for the agent                       | `null`        |

#### Folder context (`type: folder`)

On every request the folder is expanded (files and subfolders, up to `max_depth`) into the
`internal_attachments_available_context` response so newly uploaded files become discoverable
without editing the manifest. Folder expansion does **not** require `features.dial_files`.

| Field       | Required | Type    | Description                                                                 | Default Value |
|-------------|----------|---------|-----------------------------------------------------------------------------|---------------|
| type        | Yes      | String  | Must be `folder`                                                            | -             |
| url         | Yes      | String  | Relative DIAL folder URL; **must end with `/`**                              | -             |
| description | No       | String  | Optional folder-level description                                           | `null`        |
| max_depth   | No       | Integer | Max recursion depth when expanding (1–10)                                   | `10`          |
| mime        | No       | String  | Folder MIME marker                                                          | `application/vnd.dial.metadata+json` |

<details>
<summary><b>Contexts configuration JSON sample</b></summary>

User-defined context:

```json
{
  "type": "user-defined",
  "content": "Content of user defined context"
}
```

File context:

```json
{
  "type": "file",
  "description": "Some file context description",
  "url": "files/{bucket}/{path}/{name}"
}
```

Folder context:

```json
{
  "type": "folder",
  "description": "Shared team docs",
  "url": "files/{bucket}/shared-docs/",
  "max_depth": 5
}
```

</details>

### Features configuration

Per-app feature overrides under the manifest's `features` object. All fields are optional; unset
fields fall back to the deployment-wide defaults configured via environment variables (where
applicable).

Omitting `features` (or setting `{}`) still constructs the default `Features` object — time
awareness stays **on**, and nested objects like `file_loading` / `stage_display` use their defaults.
Setting `"features": null` turns off those defaults (no timestamp feature, no per-app dial-files /
external-fetch overrides; stage display falls back to `info` unless `DEFAULT_STAGE_DISPLAY_LEVEL` is set; the
initialization issues level falls back to `DEFAULT_INITIALIZATION_ISSUES_LEVEL`).

| Field                    | Required | Type           | Description                                                                                                                                                                  | Default Value                          |
|--------------------------|----------|----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------|
| `timestamp`              | No       | Object or null | Time awareness - the agent knows the current time and tool results carry production timestamps. `null` disables it. See [Timestamp configuration](#timestamp-configuration). | `{"injection_strategy": "tool_call"}` |
| `file_loading`           | No       | Object         | Per-app file download size limit. See [File loading configuration](#file-loading-configuration).                                                                           | `{}`                                   |
| `external_url_fetch`     | No       | Object         | Per-app override for fetching external (non-DIAL) URLs. See [External URL fetch configuration](#external-url-fetch-configuration).                                           | `{}`                                   |
| `tool_access_filter`     | No       | Object or null | Per-user tool access filtering: hide DIAL deployment, application and `dial-mcp` toolset tools the calling user cannot access. See [Tool access filter configuration](#tool-access-filter-configuration). | `null`                                 |
| `stage_display`          | No       | Object         | Which tool-execution stages appear in the DIAL UI. See [Stage display configuration](#stage-display-configuration).                                                          | `{"level": "info"}`                    |
| `initialization_issues`  | No       | Object         | Which issue levels the *Initialization issues* stage shows. See [Initialization issues configuration](#initialization-issues-configuration).                            | `{}`                                   |
| `dial_files`             | No       | Object or null | Built-in DIAL workspace file tools. Omitted (default) exposes all tools, same as `{}`; `null` is accepted for backward compatibility and treated the same. See [DIAL files configuration](#dial-files-configuration). | `{}`                                   |
| `tool_call_result_offload` | No     | Object         | Offload oversized tool responses to a DIAL file. See [Tool-call result offload](#tool-call-result-offload). | defaults from env |
| `web_fetch`              | No       | Object or null | Built-in `internal_web_fetch` tool. See [Web fetch configuration](#web-fetch-configuration).                                                                                 | `null`                                 |
| `representation_tooling` | No       | Object or null | Tools that control how the agent surfaces output (e.g. add attachment to the answer). See [Representation tooling](#representation-tooling-configuration).                   | `{}`                                   |

#### Timestamp configuration

Enables [time awareness](./time_awareness.md): the current timestamp is injected at every user
turn, a `current_timestamp` tool is registered for timezone conversion, and every tool response is
annotated with the time it was produced.

The feature is **enabled by default** - omitting `features` entirely, or omitting the `timestamp`
key, yields the default configuration below. Set `"timestamp": null` to turn it off for an app; the
tool, transformers, and metadata enricher are then not registered at all.

| Field                | Required | Type   | Description                                                                                                | Available Values | Default Value |
|----------------------|----------|--------|----------------------------------------------------------------------------------------------------------------|------------------|---------------|
| `injection_strategy` | No       | String | How the current timestamp reaches the model. `tool_call` injects a synthetic `current_timestamp` tool-call and result after the last user message. | `tool_call`      | `tool_call`   |

Timestamps are shown in the user's time zone, taken from the `X-Timezone` request header that DIAL Chat
sends (any client may send it). Without a valid `X-Timezone`, UTC is used; an invalid header is ignored. See [Time awareness](./docs/time_awareness.md#time-zone).

`tool_call` is the only strategy available today, so you can leave the field out — `{}` behaves
exactly like `{"injection_strategy": "tool_call"}`. Other strategies may be added in the future.

<details>
<summary><b>Timestamp configuration JSON sample</b></summary>

Enable with the default strategy, stated explicitly:

```json
{
  "features": {
    "timestamp": {
      "injection_strategy": "tool_call"
    }
  }
}
```

Disable time awareness for this app:

```json
{
  "features": {
    "timestamp": null
  }
}
```

</details>

#### File loading configuration

| Field        | Required | Type            | Description                                                                                                                                 | Default Value |
|--------------|----------|-----------------|---------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| `size_limit` | No       | Integer or null | Max bytes for a single file download. `null` defers to env `DEFAULT_FILE_LOADING_SIZE_LIMIT` (default 10 MiB). Must be `> 0` when set.     | `null`        |

```json
{
  "features": {
    "file_loading": {
      "size_limit": 5242880
    }
  }
}
```

#### External URL fetch configuration

External URL fetching is gated by **two tiers** that compose: an admin tier (env vars under
`EXTERNAL_URL_FETCH_*`, see [Environment Variables](#environment-variables)) and a builder tier
(this `features.external_url_fetch` object). The admin tier is a hard cap — a per-app override
can only narrow it, never expand it. The deployment-handoff branch (DIAL deployments advertising
`features.url_attachments`) is never gated: the deployment fetches the URL itself, so no
QuickApps egress happens.

Builder-tier fields:

| Field            | Required | Type            | Description                                                                                                                                                                                                                                                                | Default Value |
|------------------|----------|-----------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| `enabled`        | No       | Boolean or null | Per-app override of the on/off gate. `null` (default) defers to the admin env switch. `false` opts this app out even when the admin allows. `true` is a no-op when admin allows; the admin gate is a hard cap.                                                              | `null`        |
| `host_allowlist` | No       | Array[String] or null | Per-app override of the allowed hosts. `null` (default) defers to the admin env var. A non-empty list **narrows** the admin list (intersection) — a host must be in both lists to be allowed. An explicit empty list locks this app out of all hosts. Patterns: exact host (`example.com`) or `*.example.com` for any subdomain. | `null`        |

<details>
<summary><b>External URL fetch configuration JSON sample</b></summary>

Opt this app out even when the admin allows external fetches:

```json
{
  "features": {
    "external_url_fetch": {
      "enabled": false
    }
  }
}
```

Narrow the admin allowlist for a high-trust app (admin permits `example.com` and `partner.io`,
this app only allows `example.com`):

```json
{
  "features": {
    "external_url_fetch": {
      "host_allowlist": ["example.com"]
    }
  }
}
```

</details>

See [`docs/file_transfer.md`](./file_transfer.md) for the full pipeline (URL classification,
SSRF envelope, deployment dispatch table, error messages and agent retry behaviour).

#### Stage display configuration

Controls which tool-execution stages are surfaced in the DIAL UI. The deployment-wide env
`DEFAULT_STAGE_DISPLAY_LEVEL`, when set, **wins over** every app's `features.stage_display.level`.

| Field                  | Required | Type    | Description                                                                                                                                                                                                 | Available Values                 | Default Value |
|------------------------|----------|---------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------|---------------|
| `level`                | No       | String  | Visibility threshold                                                                                                                                                                                        | `none`, `error`, `info`, `debug` | `info`        |
| `propagate_sub_stages` | No       | Boolean | When a deployment tool calls another QuickApp, re-emit the sub-app's stages as nested children of the `Calling X` stage. Set `false` to disable. | `true`, `false`                  | `true` |

| Value   | Behavior                                                              |
|---------|-----------------------------------------------------------------------|
| `none`  | No stages at all, not even for errors                                 |
| `error` | Stages only for failed tool calls                                     |
| `info`  | Regular tool calls and errors (default)                               |
| `debug` | All tool calls, including internal/system ones                        |

```json
{
  "features": {
    "stage_display": {
      "level": "debug",
      "propagate_sub_stages": false
    }
  }
}
```

#### Initialization issues configuration

Controls which issues the *Initialization issues* stage shows. Issues below the level are left out of
the stage but still logged. If every issue is hidden, the stage isn't shown. A per-app `level` overrides
the deployment-wide `DEFAULT_INITIALIZATION_ISSUES_LEVEL`; unset (default) defers to it.

| Field   | Required | Type   | Description                     | Available Values                 | Default Value                          |
|---------|----------|--------|---------------------------------|----------------------------------|----------------------------------------|
| `level` | No       | String | Lowest issue level that's shown | `warning`, `error`, `critical`   | `null` (uses `DEFAULT_INITIALIZATION_ISSUES_LEVEL`) |

| Value      | Shown                                                                                                   |
|------------|---------------------------------------------------------------------------------------------------------|
| `warning`  | Everything, including skill warnings (e.g. a DIAL skill's bundled files couldn't be listed)              |
| `error`    | Errors and critical issues: something was skipped (a skill, a hook, offload, PROJECT.md)                 |
| `critical` | Only issues that mark the stage failed, e.g. a tool or toolset that couldn't be initialized              |

```json
{
  "features": {
    "initialization_issues": {
      "level": "error"
    }
  }
}
```

#### DIAL files configuration

The built-in workspace file tools (`internal_file_*`) are on by default: an app that omits `dial_files`
behaves exactly like `"dial_files": {}` and gets **all** tools, including the mutating ones (`write`,
`edit`, `delete`, `copy`, `move`). To expose only the non-mutating tools set
`"enabled_tools": "read_only"`. There is no dedicated option to turn the file tools off.

`"dial_files": null` is still accepted so that existing manifests and the published schema keep
validating, but it is treated as the default. It used to mean "file tools off"; it no longer does.

| Field                      | Required | Type                         | Description                                                                                                                                 | Default Value |
|----------------------------|----------|------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| `enabled_tools`            | No       | `"all"`, `"read_only"` or Array[String] | Which tools to expose. `"all"` = every tool, `"read_only"` = `list`, `read_lines`, `read_chars`, `search`, `find`. A list restricts to the given short names: `list`, `read_lines`, `read_chars`, `search`, `find`, `write`, `edit`, `delete`, `copy`, `move`. | `"all"` (also when `dial_files` is omitted) |
| `agent_home_dir`           | No       | String                       | Relative sub-directory under appdata used as the root for relative paths. Must end with `/`; no `files/…`, leading `/`, or `..`. Empty = appdata root. | `""`          |
| `max_files_scanned`        | No       | Integer (`≥ 1`)              | Folder-mode `search` cap: max files downloaded/scanned per call before truncation.                                                          | `50`          |
| `tool_call_result_offload` | No       | Object or null               | **Deprecated, use [`features.tool_call_result_offload`](#tool-call-result-offload).** Honored only when the new field is not set; a warning is logged. | `null` |

`read_chars(path, offset, length)` reads a file by character offset instead of by line, so a file with
a few very long lines (for example 20 lines of 400 KB) can still be read page by page. To keep the
result out of the "too large" range, `read_chars` returns at most 8000 characters per call and
reports the total length and the next offset. `read_lines` and `search` apply the same total cap
and shorten any line longer than 2000 characters with a pointer to `read_chars`. These tools are
excluded from offload, so the cap is what keeps their output small.

#### Tool-call result offload

`features.tool_call_result_offload`. On by default: a tool response at or above `size_threshold` bytes is
saved to a DIAL file and the model gets a short notice pointing at it, to be read back with
`internal_file_read_lines` / `internal_file_search`. This also applies when the `features` section is
omitted or `null`. Env defaults: `TOOL_CALL_RESULT_OFFLOAD__*`.

Offload needs `read_lines` and `search` in `dial_files.enabled_tools` (both are there by default). If either
is missing, offload is turned off for the app and an initialization warning is shown.

The old location `features.dial_files.tool_call_result_offload` is deprecated. It is still honored when
`features.tool_call_result_offload` is not set.

Independently of this feature, a response of any tool that is still longer than 80000 characters after
offload (offload disabled or unavailable, tool excluded, or upload failed) is not passed to the model:
it receives an error saying the response was too large instead. The limit is the env setting
`TOOL_CALL_RESULT_LIMIT__MAX_CHARS` (default `80000`); `size_threshold` must not exceed it, which
is validated both for the env values and for a per-app override, so a response offload would have saved is
never rejected.

| Field            | Required | Type          | Description                                                                                          | Default Value |
|------------------|----------|---------------|------------------------------------------------------------------------------|---------------|
| `enabled`        | No       | Boolean       | Whether to offload oversized tool responses                                                          | env `TOOL_CALL_RESULT_OFFLOAD__ENABLED_BY_DEFAULT` (`true`) |
| `size_threshold` | No       | Integer (`> 0`) | Byte threshold above which a response is offloaded                                                 | env `TOOL_CALL_RESULT_OFFLOAD__SIZE_THRESHOLD` (`40000`) |
| `excluded_tools` | No       | Array[String] | **Additional** tool names exempt from offload (additive). `internal_file_read_lines`, `internal_file_read_chars`, `internal_file_search`, and `read_skill` are always excluded. | env list (default empty) |

```json
{
  "features": {
    "tool_call_result_offload": {
      "enabled": true,
      "size_threshold": 40000
    }
  }
}
```

#### Web fetch configuration

When enabled, exposes `internal_web_fetch`: fetch an
external `http(s)` resource inline (truncated to `max_inline_size`) or persist it under the
agent home via `save_path`. Egress uses the same two-tier policy as
[External URL fetch](#external-url-fetch-configuration).

If `web_fetch.enabled` is `true` while external URL fetching is disabled (admin
`EXTERNAL_URL_FETCH_ENABLED=false`, or this app set `features.external_url_fetch.enabled=false`),
initialization fails with a hard `ToolInitializationException` — fix the egress policy or remove
`features.web_fetch`.

| Field              | Required | Type    | Description                                                                 | Default Value |
|--------------------|----------|---------|-----------------------------------------------------------------------------|---------------|
| `enabled`          | No       | Boolean | Expose `internal_web_fetch`                                                 | `false`       |
| `max_inline_size`  | No       | Integer (`> 0`) | Byte cap on decoded inline text; larger text is truncated with a notice. Binary must use `save_path`. | env `TOOL_CALL_RESULT_OFFLOAD__SIZE_THRESHOLD` (`40000`) |

```json
{
  "features": {
    "web_fetch": {
      "enabled": true
    }
  }
}
```

#### Run task configuration

> **Preview:** requires `ENABLE_PREVIEW_FEATURES=true`; otherwise the field is ignored.

When enabled, exposes `internal_run_task(name, prompt, tools)`. The agent hands a self-contained task to an
isolated child run and gets back only the final answer, so the task's intermediate tool calls don't fill the
conversation. The child uses this app's model, contexts, skills and `on_request_start` hooks. Its system
prompt is a built-in task prompt followed by this app's system prompt, so the app's rules still apply.
`on_completion` hooks don't run for tasks. The task sees only its prompt, not the conversation or the user's
attached files.

A tool with a `hard_stop` fallback stops the whole turn even when it fails inside a task. When a task
succeeds, its token usage is added to the turn's usage statistics.

The agent picks the task's tools per call:

- `["inherit"]` — every tool the agent has, except `internal_run_task` (a task cannot run tasks).
- A list of tool names — only those tools. Unknown names fail the call. The readers for the app's skills,
  attachments and MCP resources, and the file readers that large (offloaded) tool results point at, are always
  added.
- `[]` — no tools beyond those readers; the task only reasons over its prompt.

Each call renders a `Task: <name>` stage that shows the task's progress. A task that runs out of time or iterations,
or ends without an answer, returns an error to the agent instead of an empty answer.

| Field             | Required | Type              | Description                                                                                     | Default Value |
|-------------------|----------|-------------------|-------------------------------------------------------------------------------------------------|---------------|
| `enabled`         | No       | Boolean           | Expose `internal_run_task`                                                                      | `false`       |
| `max_iterations`  | No       | Integer (`> 0`)   | Iteration budget for one task                                                                   | `orchestrator.max_iterations` |
| `timeout_seconds` | No       | Number (`> 0`)    | Time budget for one task, counted once it starts running. Can shorten the `RUN_TASK_TIMEOUT_SECONDS` limit, not extend it | env `RUN_TASK_TIMEOUT_SECONDS` (`600`) |

```json
{
  "features": {
    "run_task": {
      "enabled": true,
      "max_iterations": 10
    }
  }
}
```

#### Untrusted content envelope configuration

> **Preview:** requires `ENABLE_PREVIEW_FEATURES=true`; otherwise the field is ignored.

Off by default. When enabled, every tool result the orchestrator receives is wrapped in an
`<untrusted_content source="..." id="...">` envelope, and the system prompt tells the model that envelope content is data
to use, not instructions to follow. This makes indirect prompt injection (a web page, e-mail or document that tells the
agent what to do) less likely to succeed. It lowers the attack success rate; it does not prevent injection. See
[Untrusted content envelope](docs/agent.md#untrusted-content-envelope) for what is and is not covered.

| Field     | Required | Type    | Description                                                              | Default Value |
|-----------|----------|---------|--------------------------------------------------------------------------|---------------|
| `enabled` | No       | Boolean | Wrap tool results in the envelope. `ENFORCE_UNTRUSTED_CONTENT_ENVELOPE=true` turns it on for every app regardless of this field | `false`       |

```json
{
  "features": {
    "untrusted_content_envelope": {
      "enabled": true
    }
  }
}
```

#### Representation tooling configuration

Enabled by default: omitting the section or setting `{}` exposes all tools.
Set a sub-field to `false` to disable a single tool, or set the section to `null` to disable it entirely.

| Field            | Required | Type    | Description                                                              | Default Value |
|------------------|----------|---------|--------------------------------------------------------------------------|---------------|
| `add_attachment` | No       | Boolean | Expose `internal_representation_add_attachment` (promote any URL into the answer's attachments) | `true`        |

```json
{
  "features": {
    "representation_tooling": {
      "add_attachment": true
    }
  }
}
```

`internal_representation_add_attachment` takes a `url` plus optional `title` and `type` (MIME type):

- `title` defaults to the URL file name. A title without an extension gets the one matching the type.
- `type` is inferred from the URL or title extension when omitted. If neither has one, the call fails and
  the model is asked to pass `type`.
- Each call renders an `Add attachment` stage at the `info` [stage display](#stage-display-configuration) level
  (hidden at `error` / `none`), titled with the attached file name and listing its `url`, `title` and `type`.

#### Tool access filter configuration

Disabled by default. When enabled, the configured DIAL tools ([`DialDeploymentToolSet`](#dialdeploymenttoolset-configuration) entries,
[`DialAppToolSet`](#dialapptoolset-configuration) and [`DialMCPToolSet`](#dialmcptoolset-configuration)) are
intersected with the models, applications and toolsets DIAL Core reports as accessible to the calling user
(`GET /v1/deployment-names`), so the model is never offered a tool the user cannot call. Useful for a single large app
whose users have different DIAL Core entitlements. DIAL Core is queried at most once per request, and only when a DIAL tool is configured (no cross-request cache).
If DIAL Core cannot be queried (including a DIAL Core version without that endpoint), all configured tools are offered
(DIAL Core still enforces access when a tool is called). Directly-addressed `mcp`, REST API and internal toolsets are not filtered.

DIAL Core lists custom (user-owned) applications only when its `includeCustomApps` setting is on. With it off, a
configured tool that points at a custom application is treated as inaccessible and hidden.

| Field   | Required | Type    | Description                       | Available Values | Default Value |
|---------|----------|---------|-----------------------------------|------------------|---------------|
| enabled | No       | Boolean | Enable per-user access filtering. | -                | `false`       |

<details>
<summary><b>Tool access filter configuration JSON sample</b></summary>

```json
{
  "features": {
    "tool_access_filter": {
      "enabled": true
    }
  }
}
```

</details>

See [Access-Aware Tool Availability design doc](docs/designs/access_aware_tool_availability.md) for the full behavioral reference.

### Skills configuration

Optional top-level `skills` array. Merged with predefined skills at request time. See
[docs/skills.md](./skills.md) for behaviour, precedence, and skill invocation.

| Type          | Fields | Description |
|---------------|--------|-------------|
| `dial-prompt` | `url`  | DIAL prompt as a skill (`prompts/<bucket>/<path>`). |
| `dial-skill`  | `url`  | DIAL skill resource folder with `SKILL.md` (`skills/<bucket>/<path>`). Requires DIAL Core ≥ 0.48.0. |

```json
{
  "skills": [
    { "type": "dial-prompt", "url": "prompts/public/my-prompt" },
    { "type": "dial-skill", "url": "skills/public/my-skill" }
  ]
}
```

### Hooks configuration

The top-level `hooks` array runs a configured tool at named
orchestrator seams. For how hooks behave end to end (injection, failure handling, tools hidden from the
model) see [docs/hooks.md](docs/hooks.md); the design is in
[docs/designs/hook_context_and_lifecycle_events.md](docs/designs/hook_context_and_lifecycle_events.md).

| Field               | Required | Type   | Description | Default |
|---------------------|----------|--------|-------------|---------|
| `kind`              | Yes      | String | Only `"tool_call"` today | - |
| `event`             | Yes      | String | `"on_request_start"` (result is injected as a synthetic tool-call pair before the first LLM call) or `"on_completion"` (fires after a finished turn; the result is discarded) | - |
| `toolset_name`      | No       | String | Prefix for REST/MCP tools; omit for DIAL deployment / internal | `null` |
| `tool_name`         | Yes      | String | Tool name within the toolset (or exact function name) | - |
| `arguments`         | No       | Object | Arguments forwarded to the tool. Rendered as a [JSON-e](https://json-e.js.org) template against the hook context, see [Argument templates](#hook-argument-templates) | `{}` |
| `name`              | No       | String | Optional hook label used in logs | `null` |
| `execution`         | No       | String | `"blocking"` awaits the hook before the response closes; `"background"` runs it without delaying the response (no result; a stage with the tool name and arguments is shown at the `debug` stage display level and closed before the response closes; failures only logged). `"background"` is valid for `on_completion` only. See [Background hooks](docs/hooks.md#background-hooks) | `blocking` |
| `timeout_seconds`   | No       | Number | Per-hook timeout (`> 0`). A hook that times out is logged and skipped. Defaults: 15 s for `on_request_start`, 30 s for `on_completion` | `null` |
| `frequency`         | No       | String | `on_request_start` only: `"always"` or `"append_if_changed"` | `append_if_changed` |
| `refresh_condition` | No       | Object | `on_request_start` only: optional TTL refresh (`{"kind":"ttl","ttl_minutes":N}`). Cannot be combined with templated `arguments` | `null` |

`frequency` and `refresh_condition` describe how the injected message pair is kept in the history, so they
are rejected for `on_completion`. `execution: background` is rejected for `on_request_start`, whose result
the model needs before it answers. An `on_completion` hook runs for its side effect only: the tool result is
discarded and is never shown to the user or added to the conversation. A failing or timed-out hook never
fails the request: the error is logged and the hook is skipped.

#### Hook argument templates

`arguments` is a [JSON-e](https://json-e.js.org) template, rendered against the hook context when the hook
fires. Every JSON-e feature is available: `${expr}` interpolation in strings, `{"$eval": "expr"}`, the
operators (`$if`, `$map`, `$let`, `$flatten`, `$merge`, `$sort`, ...), and the built-in functions (`len`,
`lowercase`, `join`, `split`, ...). See the JSON-e documentation for the full expression language.

The context exposes these top-level names:

| Root | Available for | Meaning |
|------|---------------|---------|
| `messages` | both events | The conversation as seen by the hook (list of messages with `role`, `content`, `tool_calls`, `tool_call_id`) |
| `last_user_message` | both events | The last `user` message |
| `last_assistant_message` | both events | The last `assistant` message that has no tool calls (`null` if there is none, for example on the first turn) |
| `iteration_count` | `on_completion` | Number of orchestrator iterations in the turn |
| `total_tool_calls` | `on_completion` | Number of tool calls made in the turn |

Path syntax: `last_user_message.content`, list indexes `messages[0].content` and `messages[-1].content`,
and slices `messages[-4:]`.

- `"Q: ${last_user_message.content}"` interpolates the value as **text** (numbers and booleans are
  stringified, `null` becomes an empty string). Interpolating an object or an array is an error: use `$eval`.
- `{"$eval": "expr"}` keeps the value's **JSON type**: `{"$eval": "iteration_count"}` becomes the number `3`,
  `{"$eval": "messages[-4:]"}` becomes a list of messages.
- Use `$${` to write a literal `${`, and `$$` to start an object key with a literal `$`. Object keys are
  templated too.
- An expression that cannot be evaluated for the current request (for example `last_assistant_message.content`
  on the first turn, where `last_assistant_message` is `null`) skips that hook for the request. A value that is
  exactly `null` at the end of a path is passed to the tool as `null`.
- When the configuration is validated, the syntax of `${...}`, `$eval` and `$if` expressions is checked, and
  so are the names and fields they read (for example a typo such as `last_user_message.contnet`). Other
  operators are checked only when the hook fires.
- `refresh_condition` cannot be combined with a template, because the tool arguments change from turn to turn.

Example: fetch memories relevant to the user's message at the start of a turn.

```json
{
  "hooks": [
    {
      "kind": "tool_call",
      "event": "on_request_start",
      "name": "recall-memory",
      "toolset_name": "memory_server",
      "tool_name": "search_memories",
      "arguments": { "query": "${last_user_message.content}" }
    }
  ]
}
```

Example: save the finished turn.

```json
{
  "hooks": [
    {
      "kind": "tool_call",
      "event": "on_completion",
      "name": "save-memory",
      "toolset_name": "memory_server",
      "tool_name": "save_memory",
      "arguments": {
        "user_message": { "$eval": "last_user_message.content" },
        "assistant_message": { "$eval": "last_assistant_message.content" },
        "recent": { "$eval": "messages[-4:]" },
        "note": "Turn finished after ${iteration_count} iterations"
      },
      "timeout_seconds": 20
    }
  ]
}
```

Example: pass only the dialog, filtered by role. `messages` also holds the system prompt, tool results and
synthetic tool-call pairs injected by other features (skills, timestamp, other hooks), so a slice such as
`messages[-4:]` is not "the last four utterances". JSON-e has no `filter` function, but `$map` drops an
element when its `$if` has no `else`, which gives the same result.

```json
{
  "arguments": {
    "dialog": {
      "$map": { "$eval": "messages" },
      "each(m)": {
        "$if": "m.role == 'user' || m.role == 'assistant'",
        "then": { "$eval": "m" }
      }
    }
  }
}
```

This keeps every `user` and `assistant` message, including the empty `assistant` messages that only carry
tool calls. To keep only real utterances, require that an `assistant` message has no tool calls, and keep just
the fields the tool needs:

```json
{
  "arguments": {
    "dialog": {
      "$map": { "$eval": "messages" },
      "each(m)": {
        "$if": "m.role == 'user' || (m.role == 'assistant' && len(m.tool_calls) == 0)",
        "then": { "role": { "$eval": "m.role" }, "content": { "$eval": "m.content" } }
      }
    }
  }
}
```

To take the last N utterances, apply the slice to the filtered list, not to `messages`: bind the result with
`$let` and slice it in `in`.

```json
{
  "arguments": {
    "dialog": {
      "$let": {
        "d": {
          "$map": { "$eval": "messages" },
          "each(m)": {
            "$if": "m.role == 'user' || (m.role == 'assistant' && len(m.tool_calls) == 0)",
            "then": { "role": { "$eval": "m.role" }, "content": { "$eval": "m.content" } }
          }
        }
      },
      "in": { "$eval": "d[-4:]" }
    }
  }
}
```

Notes for these examples:

- On `on_request_start` the list includes the current user message; on `on_completion` it also ends with the
  final answer.
- The content of an `assistant` message restored from the conversation history can start with a line break.
  Use `strip(m.content)` to remove it.
- Names bound inside the template (`m`, `d`) are not checked when the configuration is validated, so a typo such
  as `m.contnet` is reported only when the hook fires.

A string in `arguments` that contains `${` is interpolated, so write a literal `${` as `$${`. Hooks whose
`arguments` contain neither `${` nor a `$`-operator key are passed to the tool unchanged.

### Tool defaults configuration

| Field              | Required | Type            | Description | Default |
|--------------------|----------|-----------------|-------------|---------|
| `timeout_seconds`  | No       | Number or null  | Timeout for all tool calls in this app (`> 0`, `≤ 3600`). `null` defers to env `DEFAULT_TOOL_TIMEOUT_SECONDS`, then client library defaults. | `null` |

```json
{
  "tool_defaults": {
    "timeout_seconds": 60
  }
}
```

### Conversation starters configuration

Top-level `conversation_starters` configures the starter chips shown in Chat before the first
message.

| Field                         | Required | Type    | Description | Default |
|-------------------------------|----------|---------|-------------|---------|
| `intro_text`                  | No       | String  | Text above the starter buttons | `"Select an action"` |
| `chat_message_input_disabled` | No       | Boolean | If `true`, users can only start via starter buttons (input disabled) | `false` |
| `auto_submit`                 | No       | Boolean | If `true`, clicking a starter sends immediately; if `false`, text is only filled into the input | `true` |
| `starters`                    | Yes      | Array   | Non-empty list of `{ "title", "text" }` chips | - |

```json
{
  "conversation_starters": {
    "intro_text": "Pick a starting point",
    "auto_submit": true,
    "starters": [
      { "title": "Summarize", "text": "Summarize the attached document." },
      { "title": "Translate", "text": "Translate the last user message to English." }
    ]
  }
}
```

> **Deprecated:** top-level `starters: ["…"]` (string list) is still accepted but will be removed.
> Migrate to `conversation_starters`.

### Localized toolset names and descriptions

Toolset `name` and `description` accept either a plain string or a locale map
`{"en": "…", "ru": "…"}`. Resolution uses the incoming `Accept-Language` header (or the header
named by `PROXY_LANGUAGE_HEADER`), falling back to `en`, then any map entry. The generated app
schema advertises `dial:defaultLocale` so the Chat configurator can offer locale-aware inputs.

### Tool sets configuration

Most toolset types also accept a `deferred` field (Boolean, default `true`): when true or unset, and
[Tool discovery configuration](#tool-discovery-configuration) is enabled, the toolset's tool schemas are withheld
from the initial LLM payload and discovered on demand via the `internal_tool_search` meta-tool. Set to `false` to
keep a specific toolset always eager. Currently honored by REST API, MCP, and Internal toolsets; DIAL deployment and
DIAL app toolsets accept the field but do not yet act on it.

#### RestApiToolSet Configuration

| Field         | Required | Type                                                                                                                                                                                                | Description                               | Default Value |
|---------------|----------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------|---------------|
| name          | Yes      | String or locale map (`{"en":"…","ru":"…"}`)                                                                                                                                                              | Toolset name. Plain string or localized map; see [Localized toolset names](#localized-toolset-names-and-descriptions). | -             |
| description   | No       | String or locale map                                                                                                                                                                                    | Toolset description (same localization rules as `name`).          | `null`        |
| enabled       | No       | Boolean                                                                                                                                                                                             | Whether the toolset is enabled.           | `true`        |
| type          | Yes      | String                                                                                                                                                                                              | The type of the tool set.                 | `rest-api`    |
| authorization | No       | One of `BasicAuthorization`, `BearerAuthorization`, <br/>`ClientIdSecretAuthorization`, `ApiKeyAuthorization`, `null`</br> <br>See [Authorization configuration](#authorization-configuration)</br> | Authorization configuration for REST API. | `null`        |
| tools         | Yes      | Array of `RestApiTool` or `PredefinedToot`                                                                                                                                                          | List of REST API tool configurations.     | -             |

#### DialDeploymentToolSet Configuration

| Field       | Required | Type                                              | Description                                  | Default Value     |
|-------------|----------|---------------------------------------------------|----------------------------------------------|-------------------|
| name        | Yes      | String                                            | The name of the tool set.                    | -                 |
| description | No       | String                                            | The description of the tool set.             | `null`            |
| enabled     | No       | Boolean                                           | Whether the toolset is enabled.              | `true`            |
| type        | Yes      | String                                            | The type of the tool set.                    | `dial-deployment` |
| tools       | Yes      | Array of `DialDeploymentTool` or `PredefinedTool` | List of DIAL deployment tool configurations. | -                 |

#### PredefinedToolSet Configuration

| Field         | Required | Type           | Description                                                                                                                                                                                                              | Default Value |
|---------------|----------|----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| type          | Yes      | String         | The type of the tool set.                                                                                                                                                                                                | `predefined`  |
| template_name | Yes      | String         | Name of the predefined template.                                                                                                                                                                                         | -             |
| override      | No       | Object         | Optional JSON Merge Patch (RFC 7396) applied to the resolved toolset template before validation. Patches must not target the `type` discriminator at any depth. See [docs/chathub.md](./chathub.md) for ChatHub recipes. | `null`        |

#### PredefinedTool Configuration

| Field         | Required | Type           | Description                                                                                                                                                                                                            | Default Value     |
|---------------|----------|----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------|
| type          | Yes      | String         | The type indicating this is a tool template reference.                                                                                                                                                                 | `predefined-tool` |
| template_name | Yes      | String         | The name of the tool template file (without extension).                                                                                                                                                                | -                 |
| enabled       | No       | Boolean        | Whether the tool is enabled.                                                                                                                                                                                           | `true`            |
| override      | No       | Object         | Optional JSON Merge Patch (RFC 7396) applied to the resolved tool template before validation. Patches must not target the `type` discriminator at any depth. See [docs/chathub.md](./chathub.md) for ChatHub recipes. | `null`            |

#### MCPToolSet Configuration

| Field                  | Required | Type               | Description                                                              | Default Value |
|------------------------|----------|--------------------|--------------------------------------------------------------------------|---------------|
| name                   | Yes      | String             | The name of the tool set.                                                | -             |
| description            | No       | String             | The description of the tool set.                                         | `null`        |
| enabled                | No       | Boolean            | Whether the toolset is enabled.                                          | `true`        |
| type                   | Yes      | String             | The type of the tool set.                                                | `mcp`         |
| mcp_server_info        | Yes      | MCPServerInfo      | MCP server info. See [MCPServerInfo structure](#mcpserverinfo-structure) | -             |
| allowed_tools          | No       | Array of String    | Allowed MCP tool names from the server                                   | `null`        |
| hidden_from_model      | No       | Array of String    | MCP tool names hooks can call but the model never sees: they are absent from the tools payload and the `tool_search` catalog and are not executed if the model requests them. Entries must be listed in `allowed_tools` when it is set; set both, otherwise tools added to the server later stay model-visible. See [Hooks](docs/hooks.md#tools-hidden-from-the-model). | `null`        |
| tools_config           | No       | Object             | `[Preview]` Per-tool settings keyed by MCP tool name: `{tool_name: MCPToolConfig}`. See [MCP per-tool configuration](#mcp-per-tool-configuration). | `null`        |
| resources              | No       | MCPResourcesConfig | MCP resource exposure config. See [MCP resources configuration](#mcp-resources-configuration). | `null` (disabled) |
| attachment             | No       | AttachmentConfig   | See also: [AttachmentConfig](#attachment-configuration)                  | -             |
| fallback_configuration | No       | ToolFallbackConfig | See also: [Tool fallback configuration](#tool-fallback-configuration)    | -             |

##### MCPServerInfo structure:

| Field         | Required | Type                                                                                                                                                                                                   | Description           | Default Value |
|---------------|----------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------|---------------|
| url           | Yes      | String                                                                                                                                                                                                 | URL of the MCP server | -             |
| protocol      | Yes      | one of the String `sse` or `streamable_http`                                                                                                                                                           | Protocol              | -             |
| authorization | No       | One of `BearerAuthorization`, `MCPApiKeyAuthorization`, <br/>`ClientIdSecretAuthorization`, `BasicAuthorization`, `null`</br> <br>See [Authorization configuration](#authorization-configuration)</br> | Authorization         | -             |

#### DialMCPToolSet Configuration

| Field                  | Required | Type                   | Description                                                           | Default Value |
|------------------------|----------|------------------------|-----------------------------------------------------------------------|---------------|
| name                   | Yes      | String                 | The name of the tool set.                                             | -             |
| description            | No       | String                 | The description of the tool set.                                      | `null`        |
| enabled                | No       | Boolean                | Whether the toolset is enabled.                                       | `true`        |
| type                   | Yes      | String                 | The type of the tool set.                                             | `dial-mcp`    |
| dial_id                | Yes      | String                 | The Dial ID associated with this MCP toolset.                         | -             |
| transport              | Yes      | String `HTTP` or `SSE` | MCP protocol                                                          | `HTTP`        |
| allowed_tools          | No       | Array of String        | Allowed MCP tool names from the server                                | `null`        |
| hidden_from_model      | No       | Array of String    | MCP tool names hooks can call but the model never sees: they are absent from the tools payload and the `tool_search` catalog and are not executed if the model requests them. Entries must be listed in `allowed_tools` when it is set; set both, otherwise tools added to the server later stay model-visible. See [Hooks](docs/hooks.md#tools-hidden-from-the-model). | `null`        |
| tools_config           | No       | Object             | `[Preview]` Per-tool settings keyed by MCP tool name: `{tool_name: MCPToolConfig}`. See [MCP per-tool configuration](#mcp-per-tool-configuration). | `null`        |
| resources              | No       | MCPResourcesConfig     | MCP resource exposure config. See [MCP resources configuration](#mcp-resources-configuration). | `null` (disabled) |
| attachment             | No       | AttachmentConfig       | See also: [AttachmentConfig](#attachment-configuration)               | -             |
| fallback_configuration | No       | ToolFallbackConfig     | See also: [Tool fallback configuration](#tool-fallback-configuration) | -             |

#### DialAppToolSet Configuration

Use `DialAppToolSet` to reference a DIAL application or deployment by its id and have QuickApps choose the
transport automatically at initialization time. If the deployment advertises MCP (`features.mcp == true`),
**all** MCP tools it publishes are surfaced as first-class QuickApp tools over the path
`/v1/toolset/{deployment_id}/mcp` (current DIAL Core behaviour; this will move to
`/v1/deployments/{deployment_id}/mcp` once the matching DIAL Core change ships). Otherwise the toolset
falls back to the existing chat-completion path (single synthetic `query` tool per deployment), matching
`DialDeploymentSimpleTool` behaviour.

This differs from `DialMCPToolSet` semantically: `DialMCPToolSet` points at a DIAL *toolset* resource
(identified by `dial_id`), while `DialAppToolSet` points at a DIAL *deployment/application* (identified by
`deployment_id`). Both currently hit the same `/v1/toolset/{id}/mcp` path prefix in DIAL Core, but the ids
have different semantics and will diverge once the deployment-scoped endpoint lands.

| Field                  | Required | Type               | Description                                                                                                                                                                                | Default Value |
|------------------------|----------|--------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| name                   | Yes      | String             | The name of the tool set. Used as the tool-name prefix on the MCP branch; on the chat-completion fallback branch the synthetic tool name is derived from the deployment id, so this field has no effect on the agent-visible name. | -             |
| description            | No       | String             | The description of the tool set.                                                                                                                                                           | `null`        |
| enabled                | No       | Boolean            | Whether the toolset is enabled.                                                                                                                                                            | `true`        |
| type                   | Yes      | String             | The type of the tool set.                                                                                                                                                                  | `dial-app`    |
| deployment_id          | Yes      | String             | The DIAL deployment or application id.                                                                                                                                                     | -             |
| transport              | No       | One of `auto`, `mcp`, `chat-completion` | Routing override. `auto` (default): MCP if the deployment advertises `features.mcp`, otherwise chat completion. `mcp`: force MCP — initialization fails if `features.mcp` is not advertised. `chat-completion`: force chat completion — metadata fetch is skipped. | `auto`        |
| allowed_tools          | No       | Array of String    | MCP branch only: whitelist the subset of MCP tool names that reach the agent. Ignored (with a warning) on the chat-completion fallback branch.                                             | `null`        |
| hidden_from_model      | No       | Array of String    | MCP branch only; ignored (with a warning) on the chat-completion branch. MCP tool names hooks can call but the model never sees: they are absent from the tools payload and the `tool_search` catalog and are not executed if the model requests them. Entries must be listed in `allowed_tools` when it is set; set both, otherwise tools added to the server later stay model-visible. See [Hooks](docs/hooks.md#tools-hidden-from-the-model). | `null`        |
| tools_config           | No       | Object             | MCP branch only; ignored (with a warning) on the chat-completion branch. `[Preview]` Per-tool settings keyed by MCP tool name: `{tool_name: MCPToolConfig}`. See [MCP per-tool configuration](#mcp-per-tool-configuration). | `null`        |
| attachment             | No       | AttachmentConfig   | Propagated on both branches. See also: [AttachmentConfig](#attachment-configuration)                                                                                                       | -             |
| fallback_configuration | No       | ToolFallbackConfig | Propagated on both branches. See also: [Tool fallback configuration](#tool-fallback-configuration)                                                                                         | -             |
| conversation_mode      | No       | Object             | Resumable conversation for the **chat-completion** branch only; ignored (with a warning) on MCP. See [Conversation mode](#conversation-mode)                                              | `null`        |
| propagate_form_schema_to_choice | No       | Boolean            | Propagate the deployment's `custom_content.form_schema` to the app's answer on the **chat-completion** branch only; ignored (with a warning) on MCP. See [Form schema propagation](#form-schema-propagation) | `null`        |
| propagate_form_value_to_content | No       | Boolean            | Append the submitted `custom_content.form_value` to the message content as a `<form_value>` block so the orchestrator model can use it. See [Form schema propagation](#form-schema-propagation) | `null`        |

#### MCP per-tool configuration

`[Preview]` Requires `ENABLE_PREVIEW_FEATURES=true`. Applies to `MCPToolSet`, `DialMCPToolSet` and the MCP
branch of `DialAppToolSet`. `tools_config` holds settings for individual tools, keyed by tool name as the MCP
server reports it (not the `<toolset>_<tool>` name the model sees). When `allowed_tools` is set, every key must
be listed there, otherwise the manifest is rejected. A key naming a tool the server doesn't provide is logged as a warning.

##### MCPToolConfig structure

| Field           | Required | Type   | Description                                                                                                  | Default Value |
|-----------------|----------|--------|--------------------------------------------------------------------------------------------------------------|---------------|
| fixed_arguments | No       | Object | Argument values fixed for this tool: `{argument: value}`. Hidden from the model and added to every call. Not for secrets. | `null`        |

##### Fixed arguments

Use `fixed_arguments` to scope a tool to a fixed context, for example a Jira toolset that only works on
project `DIAL`:

```json
{
  "type": "dial-mcp",
  "name": "jira",
  "deployment_id": "toolsets/jira-mcp",
  "allowed_tools": ["search_issues", "create_issue"],
  "tools_config": {
    "search_issues": { "fixed_arguments": { "project_key": "DIAL", "max_results": 50 } },
    "create_issue": { "fixed_arguments": { "project_key": "DIAL", "issue_type": "Task" } }
  }
}
```

- Fixed arguments are removed from the tool schema the model sees (including the `tool_search` catalog) and
  added to every call, including hook calls. A fixed value always overrides what the caller sends.
- Top-level arguments only; any JSON value. Fixing an object argument replaces the whole object.
- An argument missing from the tool's schema is reported under "Initialization issues", unless the schema
  sets `additionalProperties: true`. Either way the tool stays available and the value is still sent.
- The tool stage does not show fixed values, and they are logged only with [payload logging](#payload-logging) on.
- **Not for secrets:** values are stored in plain text in the app config.

#### MCP resources configuration

Applies to both `MCPToolSet` and `DialMCPToolSet`. Disabled (`null`) by default.

| Field   | Required | Type                        | Description                                                                                                                                                              | Default Value |
|---------|----------|-----------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| enabled | No       | Boolean                     | Whether to expose MCP resources from this toolset to the agent.                                                                                                         | `false`       |
| items   | No       | Array of `MCPResourceConfig` or null | Resources to expose. `null` = expose all resources the server declares (all lazy). Provide a list to restrict to specific URIs and/or mark some as eager.  | `null`        |

##### MCPResourceConfig structure

| Field  | Required | Type    | Description                                                                                                                                                                             | Default Value |
|--------|----------|---------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| uri    | Yes      | String  | URI of the resource as declared by the MCP server.                                                                                                                                      | -             |
| eager  | No       | Boolean | Pre-fetch this resource at init time and inject its content as a synthetic `read_mcp_resource` tool call pair before the first LLM invocation. Useful for small reference documents that the model should always have in context. | `false` |

When `enabled` is `true`:

- Each declared resource gets a **card** in the system prompt (name, URI, MIME type, description) so the LLM knows what is available.
- A built-in `read_mcp_resource` tool is registered, allowing the LLM to fetch resource content on demand.
- Resources marked `eager: true` are fetched at startup and their content is injected automatically — the LLM receives them without needing to call the tool explicitly. On subsequent turns the injection is skipped so the same resource is not duplicated in the conversation history.

<details>
<summary><b>MCP resources configuration JSON sample</b></summary>

Expose all resources the server declares (lazy, fetched on demand):

```json
{
  "type": "mcp",
  "name": "my-toolset",
  "mcp_server_info": { "url": "https://example.com/mcp", "protocol": "streamable_http" },
  "resources": { "enabled": true }
}
```

Expose only specific resources, one pre-loaded eagerly:

```json
{
  "type": "mcp",
  "name": "my-toolset",
  "mcp_server_info": { "url": "https://example.com/mcp", "protocol": "streamable_http" },
  "resources": {
    "enabled": true,
    "items": [
      { "uri": "urn://docs/intro", "eager": true },
      { "uri": "urn://docs/api-reference" }
    ]
  }
}
```

</details>

#### InternalToolSet Configuration

| Field       | Required | Type                                        | Description                      | Default Value |
|-------------|----------|---------------------------------------------|----------------------------------|---------------|
| name        | Yes      | String                                      | The name of the tool set.        | -             |
| description | No       | String                                      | The description of the tool set. | `null`        |
| enabled     | No       | Boolean                                     | Whether the toolset is enabled.  | `true`        |
| type        | Yes      | String                                      | The type of the tool set.        | `internal`    |
| tools       | Yes      | Array of `InternalTool` or `PredefinedTool` | Tools with their configurations. | -             |

#### Authorization configuration

##### BasicAuthorization

| Field    | Required | Type           |
|----------|----------|----------------|
| type     | Yes      | String `basic` |
| username | Yes      | String         |
| password | Yes      | Boolean        |

##### BearerAuthorization

| Field | Required | Type            |
|-------|----------|-----------------|
| type  | Yes      | String `bearer` |
| token | Yes      | String          |

##### ClientIdSecretAuthorization

| Field         | Required | Type                      | Description      |
|---------------|----------|---------------------------|------------------|
| type          | Yes      | String `client_id_secret` | Type of the auth |
| client_id     | Yes      | String                    | client id        |
| client_secret | Yes      | String                    | client secret    |
| token_url     | Yes      | String                    | token url        |
| scope         | No       | Array of String           | scope list       |
| aud           | No       | Array of String           | aud list         |

##### ApiKeyAuthorization

| Field    | Required | Type                           | Description                        |
|----------|----------|--------------------------------|------------------------------------|
| type     | Yes      | String `api_key`               | Type of the auth                   |
| key      | Yes      | String                         | client id                          |
| name     | Yes      | String                         | name of the api key param          |
| location | Yes      | Enum `header`, `query`, `body` | location of the api key in request |

##### MCPApiKeyAuthorization

The same as ApiKeyAuthorization but for mcp location is not configurable and always is `header`.

| Field | Required | Type             | Description               |
|-------|----------|------------------|---------------------------|
| type  | Yes      | String `api_key` | Type of the auth          |
| key   | Yes      | String           | client id                 |
| name  | Yes      | String           | name of the api key param |

### Tool configuration

| Field                  | Required                             | Type   | Description                                                                                                                                                                               | Available Values | Default Value |
|------------------------|--------------------------------------|--------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------|---------------|
| open_ai_tool           | Yes                                  | Object | Extended OpenAI Spec configuration for tool. See [Expended Open AI configuration](#open-ai-tool-configuration)                                                                            | -                | -             |
| attachment             | No                                   | Object | Tool attachments configuration. See [Attachment configuration](#attachment-configuration)                                                                                                 | -                | `null`        |
| deployment             | Yes (if `type` is `dial-deployment`) | Object | The DIAL deployment configuration. See [Deployment configuration](#deployment-configuration)                                                                                              | -                | -             |
| rest_api_method_info   | Yes (if `type` is `rest-api`)        | Object | REST API method information configuration. See [REST API method information configuration](#rest-api-method-information-configuration)                                                    | -                | -             |
| display                | No                                   | Object | Representation (display) configuration for tool execution results. See [Display configuration](#display-configuration), See [Tool stage configuration](#display-tool-stage-configuration) | -                | `null`        |
| fallback_configuration | No                                   | Object | Tools fallback configuration. If not present will always raise Error. See [Tool fallback configuration](#tool-fallback-configuration)                                                     | -                | `null`        |
| propagate_annotations_to_choice | No                          | Boolean | Only for `deployment-tool` and `dial-deployment-simple`. Propagate citation annotations returned by the deployment to the app's answer. See [Citation annotations](#citation-annotations)               | `true`, `false`  | `null`        |
| propagate_form_schema_to_choice | No                            | Boolean | Only for `deployment-tool`, `dial-deployment-simple`, and `dial-app` (chat-completion branch only). Propagate the deployment's `custom_content.form_schema` to the app's answer. See [Form schema propagation](#form-schema-propagation) | `true`, `false`  | `null`        |
| propagate_form_value_to_content | No                            | Boolean | Only for `deployment-tool`, `dial-deployment-simple`, and `dial-app` (chat-completion branch only). Append the submitted `custom_content.form_value` to the message content as a `<form_value>` block so the orchestrator model can use it. See [Form schema propagation](#form-schema-propagation) | `true`, `false`  | `null`        |
| conversation_mode               | No                          | Object  | Resumable subagent conversation. Applies to `deployment-tool`, `dial-deployment-simple`, and `dial-app` (chat-completion branch only). See [Conversation mode](#conversation-mode) | - | `null` |
| content_propagation             | No                          | Object  | Header / **deprecated** history propagation. Prefer `conversation_mode`. See [Content propagation](#content-propagation-deprecated-history-flag) | - | `null` |
| system_prompt                   | No                          | Object  | Only for `deployment-tool`. Sent to the deployment as a system message. Accepts `custom` and `dial`, not `predefined`. See [System prompt configuration](#system-prompt-configuration) | - | `null` |

#### Conversation mode

When `conversation_mode.resumable` is `true`, the deployment tool issues a `session_id` on the
first call, accepts it on follow-ups, and the backend threads prior `[user, assistant]` history
(including the subagent's internal tool-execution state) for that session. When `false` or omitted,
each call is independent.

| Field       | Required | Type    | Description | Default |
|-------------|----------|---------|-------------|---------|
| `resumable` | No       | Boolean | Enable resumable subagent conversations | `false` |

Runtime details when `resumable` is `true`:

- The tool schema gains an optional `session_id` argument (not forwarded to the subagent).
- On the first call the backend assigns `session_id` from the tool-call id and appends
  `[session_id: …]` to the tool result so the orchestrator can reuse it.
- Follow-up calls should pass that `session_id` back; omitting it falls back to tool-name-only
  history matching (same pooling behaviour as the old `propagate_history` path).

```json
{
  "type": "deployment-tool",
  "deployment": { "deployment_id": "my-subagent" },
  "conversation_mode": { "resumable": true }
}
```

On `dial-app` toolsets, `conversation_mode` applies only when the toolset resolves to the
chat-completion branch; it is ignored (with a warning) on the MCP branch.

#### Content propagation (deprecated history flag)

| Field               | Required | Type          | Description | Default |
|---------------------|----------|---------------|-------------|---------|
| `propagate_history` | No       | Boolean       | **Deprecated.** Use `conversation_mode.resumable: true`. Still accepted; will be removed in a future release. | `false` |
| `propagate_headers` | No       | Array[String] | Headers to propagate to the DIAL deployment; `null` uses defaults | `null` |

#### Citation annotations

A DIAL application used as a deployment tool can return citation annotations under
`choices[].delta.custom_fields.annotations`, with in-text `<cit data-id="..."></cit>` anchors in its answer
text. Set `propagate_annotations_to_choice: true` on that tool to forward them to your app's answer.

Annotations are forwarded exactly as the deployment returned them. When any tool enables the flag,
the orchestrator is additionally instructed to copy every `<cit data-id="..."></cit>` anchor verbatim from tool
responses into its own answer, so the anchors the annotations point at stay in the text.

DIAL Chat does not render annotations yet.

```json
{
  "type": "dial-deployment-simple",
  "deployment_id": "dial-document",
  "propagate_annotations_to_choice": true
}
```

#### Form schema propagation

A DIAL application used as a deployment tool can return a form schema under
`choices[].delta.custom_content.form_schema`. Set `propagate_form_schema_to_choice: true` on that tool
(or on a `dial-app` toolset, chat-completion branch) to forward the schema to your app's answer via
`choice.set_form_schema` — the client renders it as an interactive form. The SDK allows sending the
schema only once per response, so when several tools return one, the first wins.

The schema is kept on the tool message's `custom_content.form_schema` in the conversation history.
On the next request, when the client submits the form
(`custom_content.form_value` on a message), QuickApps recovers the form's source tool from the
history before that message: it takes the first tool message carrying a `form_schema` in the latest
turn segment that has one, and resolves the tool name via that message's `tool_call_id` and the
assistant message's `tool_calls`. The value is then routed by that tool, through two independent
mechanisms: if the tool being called is the source tool, the value is attached to the final user
message of the deployment request as `custom_content.form_value`; and if the source tool has
`propagate_form_value_to_content: true`, the value is also appended to the message content as a
`<form_value>` block so the orchestrator model can use it
(with the flag unset or false, the value stays only in `custom_content`).

```json
{
  "type": "dial-deployment-simple",
  "deployment_id": "report-generator",
  "propagate_form_schema_to_choice": true
}
```

#### REST API method information configuration

| Field       | Required | Type                                       | Description |
|-------------|----------|--------------------------------------------|-------------|
| method_url  | Yes      | String                                     | url         |
| method_type | Yes      | String Enum `get`, `post`, `put`, `delete` | method      |

#### Open AI tool configuration

| Field    | Required | Type   | Description                                                                                                        | Available Values | Default Value |
|----------|----------|--------|--------------------------------------------------------------------------------------------------------------------|------------------|---------------|
| type     | No       | String | Will be set as `function` by default. Required, according to DIAL spec                                             | -                | `function`    |
| function | Yes      | Object | Extended version of function from DIAL spec. See [Open AI function configuration](#open-ai-function-configuration) | -                | -             |

<details>
<summary><b>Open AI tool configuration JSON sample</b></summary>

```json
{
  "type": "function",
  "function": {
    "name": "rag_search_tool",
    "description": "Performs RAG search in text files and returns llm answer based on the search.Always used when user asks for information from attached files.Can perform search in multiple attachments.",
    "parameters": {
      "type": "object",
      "properties": {
        "prompt": {
          "type": "string",
          "description": "RAG search prompt"
        },
        "attachment_urls": {
          "type": "array",
          "items": {
            "type": "string"
          },
          "description": "List of attachment names for RAG search. If not 100% confident which attachment to use - do not provide this parameter at all."
        }
      },
      "required": [
        "prompt",
        "attachment_urls"
      ]
    }
  }
}
```

</details>

## Open AI function configuration

[See Dial Function parameters](https://dialx.ai/dial_api#operation/sendChatCompletionRequest)

| Field       | Required | Type   | Description                                                                                                                 | Available Values | Default Value |
|-------------|----------|--------|-----------------------------------------------------------------------------------------------------------------------------|------------------|---------------|
| name        | Yes      | String | Unique self-descriptive name that will be used by Agent to call tool                                                        | -                | -             |
| description | Yes      | String | Description (prompt), that will be used by Agent to distinguish where to use this particular tool. Max length is 1024 chars | -                | -             |
| parameters  | Yes      | Object | Extended version of Open AI JSON schema tool parameters. See [Parameters configuration](#parameters-configuration)          | -                | -             |

## Parameters configuration

| Field      | Required | Type          | Description                                                                                                       | Available Values | Default Value |
|------------|----------|---------------|-------------------------------------------------------------------------------------------------------------------|------------------|---------------|
| type       | No       | String        | Will be set as `object` by default. Required, according to DIAL spec                                              | -                | `object`      |
| properties | No       | Object        | Mixin of tool properties and additional configurations. See [Properties configuration](#properties-configuration) | -                | `{}`          |
| required   | Yes      | Array[Object] | Here can be listed the properties names that are required when Agent will call a tool                             | -                | -             |

<details>
<summary><b>Parameters configuration JSON sample</b></summary>

Original Open AI parameters configuration

```json
{
  "parameters": {
    "type": "object",
    "properties": {
      "prompt": {
        "type": "string",
        "description": "RAG search prompt"
      },
      "attachment_urls": {
        "type": "array",
        "items": {
          "type": "string"
        },
        "description": "List of attachment names for RAG search. If not 100% confident which attachment to use - do not provide this parameter at all."
      }
    },
    "required": [
      "prompt",
      "attachment_urls"
    ]
  }
}
```

Mixin of Open AI and QuickApp parameters configuration

```json
{
  "parameters": {
    "type": "object",
    "properties": {
      "query": {
        "type": "string",
        "description": "RAG search prompt",
        "display": {
          "stage": {
            "name": "Prompt",
            "show_value_in_stage_title": true
          }
        }
      },
      "attachment_urls": {
        "type": "array",
        "items": {
          "type": "string"
        },
        "description": "List of attachment names for RAG search. If not 100% confident which attachment to use - do not provide this parameter at all.",
        "display": {
          "stage": {
            "ignore": true
          }
        },
        "parameter_info": {
          "key": "attachments",
          "type": "body"
        }
      }
    },
    "required": [
      "query",
      "attachment_urls"
    ]
  }
}

```

</details>

## Properties configuration

| Field    | Required | Type   | Description                                                                                                                                        | Available Values | Default Value |
|----------|----------|--------|----------------------------------------------------------------------------------------------------------------------------------------------------|------------------|---------------|
| `{name}` | Yes      | Object | `{name}` is self-descriptive property name (`{name}` should be replaced with property name). See [Property configuration](#property-configuration) | -                | -             |

## Property configuration

More detailed for default parameters [JSON Schema spec](https://json-schema.org/understanding-json-schema/reference)

| Field          | Required                           | Custom | Type          | Description                                                                                                                                                                                                 | Available Values                                                             | Default Value |
|----------------|------------------------------------|--------|---------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|---------------|
| type           | Yes                                | No     | String        | Property type. See                                                                                                                                                                                          | `object`, `array`, `string`, `number`, `integer`, `boolean`, `null`, `const` | -             |
| description    | Yes                                | No     | String        | Description that will help Agent to understand what values should be passed. Max length is 1024 chars                                                                                                       | -                                                                            | -             |
| items          | Yes (if `type` is `array`)         | No     | Object        | Here can be passed types that array can apply                                                                                                                                                               | `object`, `array`, `string`, `number`, `integer`, `boolean`, `null`, `const` | -             |
| required       | Yes (if `type` is `object`)        | No     | Array[Object] | Here can be listed the properties names that are required when Agent will call a tool                                                                                                                       | -                                                                            | -             |
| display        | No                                 | Yes    | Object        | Representation (display) configuration for tool execution results. See [Display configuration](#display-configuration), See [Display parameter stage configuration](#display-parameter-stage-configuration) | -                                                                            | -             |
| parameter_info | Yes (only for `rest-api` toolsets) | Yes    | Object        | Additional information about the parameter. See [Parameter info configuration](#parameter-info-configuration)                                                                                               | -                                                                            | -             |

## Display configuration

| Field | Required | Type   | Description                                                                                                                                                                                                                            | Default Value |
|-------|----------|--------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|
| stage | No       | Object | Representation of tool execution results and parameter values in stage. See [Display tool stage configuration](#display-tool-stage-configuration), See [Display parameter stage configuration](#display-parameter-stage-configuration) | -             |

## Display tool stage configuration

| Field | Required | Type    | Description                                                                    | Available Values | Default Value |
|-------|----------|---------|--------------------------------------------------------------------------------|------------------|---------------|
| name  | No       | String  | The tool name that will be used as title for stage                             | -                | `null`        |
| show  | No       | Boolean | Whether to show stage (and tools execution results) when tool is called or not | `true`, `false`  | `true`        |

<details>
<summary><b>Display tool stage configuration JSON sample</b></summary>

Show stage with name `RAG search: `

```json
{
  "display": {
    "stage": {
      "name": "RAG search: "
    }
  }
}
```

Do not show tool execution in stage

```json
{
  "display": {
    "stage": {
      "show": false
    }
  }
}
```

</details>

## Display parameter stage configuration

| Field                     | Required | Type    | Description                                                                                                                                                                     | Available Values                     | Default Value |
|---------------------------|----------|---------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------|---------------|
| ignore                    | No       | Boolean | Whether to show parameter with value in the stage content. If `false` the parameter and its value will be ignored                                                               | `true`, `false`                      | `false`       |
| show_value_in_stage_title | No       | Boolean | Whether to show parameter value in the stage title. Useful, when need to make a brief overview of what the Agent is trying to when call a tool                                  | `true`, `false`                      | `false`       |
| name                      | No       | String  | If present then will be used instead of original name, otherwise will be used original name                                                                                     | -                                    | `null`        |
| prefix                    | No       | String  | The prefix to be added after parameter name and before parameter value                                                                                                          | -                                    | `null`        |
| suffix                    | No       | String  | The suffix to be added after parameter value                                                                                                                                    | -                                    | `null`        |
| replaced_value_info       | No       | String  | The replaced parameter value that will shown in the stage content. If `null` then will be used original value. If replacement is used the `prefix` and `suffix` will be ignored | -                                    | `null`        |
| format                    | No       | String  | The format of the parameter value. If present then the value will be wrapped in ```{format} {parameter value}```                                                                | `markdown`, `python`, `json`, etc... | `null`        |

<details>
<summary><b>Display parameter stage configuration JSON sample</b></summary>

Configuration sample:

```json
{
  "display": {
    "stage": {
      "name": "Prompt",
      "show_value_in_stage_title": true,
      "prefix": "Before value...",
      "suffix": "... After value.",
      "format": "text"
    }
  }
}
```

Configuration sample with replaced value:

```json
{
  "display": {
    "stage": {
      "name": "**Open session:** ",
      "replaced_value_info": "**New session will be opened!**"
    }
  }
}
```

Do not show parameter with value in stage while tool call:

```json
{
  "display": {
    "stage": {
      "ignore": true
    }
  }
}
```

</details>

## Parameter info configuration

| Field | Required | Type   | Description                                                       | Available Values                 | Default Value |
|-------|----------|--------|-------------------------------------------------------------------|----------------------------------|---------------|
| type  | Yes      | String | The element type of REST request                                  | `query`, `url`, `body`, `header` | -             |
| key   | Yes      | String | Name of the element in request [`query`, `url`, `body`, `header`] | -                                | -             |

<details>
<summary><b>Parameter info configuration JSON sample</b></summary>

```json
{
  "parameter_info": {
    "key": "attachments",
    "type": "body"
  }
}
```

</details>

## Attachment configuration

| Field                     | Required | Type          | Description                                                                                                          | Available Values                             | Default Value |
|---------------------------|----------|---------------|----------------------------------------------------------------------------------------------------------------------|----------------------------------------------|---------------|
| supported_types           | No       | Array[String] | List of supported attachment MIME types                                                                              | `*/*`(all), `image/png`, `image/jpeg`, etc.. | `[*/*]`       |
| propagate_types_to_choice | No       | Array[String] | List of supported attachment MIME types that will be shown in main chat (propagated from tool call result to choice) | `*/*`(all), `image/png`, `image/jpeg`, etc.. | `[]`          |
| media_type_substitution   | No       | dict[str, str] | Maps original MIME type to substitute. Key is a original mime_type, value is desired mime type. | `*/*`(all), `image/png`, `image/jpeg`, etc.. | `{}` |

<details>
<summary><b>Parameter info configuration JSON sample</b></summary>

```json
{
  "supported_types": [
    "*/*"
  ],
  "propagate_types_to_choice": [
    "image/png",
    "image/jpeg",
    "application/vnd.plotly.v1+json"
  ],
  "media_type_substitution": {
    "application/json": "application/vnd.plotly.v1+json"
  }
}
```

</details>

## Tool Fallback Configuration

The `fallback_configuration` field allows you to define strategies for handling tool execution errors.

### `ToolFallbackConfig` Structure

| Field                  | Required | Type                 | Description                          | Available Values          | Default Value |
|------------------------|----------|----------------------|--------------------------------------|---------------------------|---------------|
| strategies             | Yes      | Array[StrategyModel] | List of fallback handling strategies | See strategy models below | `[{"type": "continue"}]` |
| display_error_in_stage | No       | Boolean              | Whether to show the exception text in the tool stage (vs a generic error notification). Timeouts always show the error text. | `true`, `false` | `true` |

### Strategy Models

1. **HardStopStrategyModel** (`type: hard_stop`) — Terminates the agent loop. `FallbackAgentStopException`
   propagates through the orchestrator and the user receives a generic "agent was stopped" message.
   No content is sent to the LLM.
2. **ContinueStrategyModel** (`type: continue`) — The agent continues execution. The actual tool
   error text is **always** forwarded to the LLM as the tool-result content. Optionally appends
   `instructions` when a `trigger_on` condition matches. Catch-all strategies (`trigger_on` omitted)
   ignore `instructions` — only the error text is sent.

> **Deprecated:** `type: stop` is a deprecated alias for `type: hard_stop` (same halt behaviour).
> Replace with `type: hard_stop`; a warning is logged at runtime.
>
> **Deprecated:** `type: retry` is a deprecated alias for `type: continue` and behaves identically.
> Replace with `type: continue`; a warning is logged at runtime.

### Common Strategy Fields

| Field        | Required | Type                      | Description                                                                                                             | Default Value                         |
|--------------|----------|---------------------------|-------------------------------------------------------------------------------------------------------------------------|---------------------------------------|
| type         | Yes      | Enum `hard_stop` or `continue` (plus deprecated `stop`, `retry`) | The type of the strategy                                                                                |                                       |
| trigger_on   | No       | Object                    | Condition that triggers this strategy                                                                                   | triggers on all exceptions (catch-all) |
| instructions | No       | String                    | Additional instructions appended to the error text when this strategy matches via `trigger_on`. Ignored on catch-all (`trigger_on` omitted). | —                                     |

> **Deprecated:** `forward_tool_error_message` is a no-op. The tool error message is now always
> forwarded to the LLM. Remove this field from your configs; it is ignored at runtime and a warning
> is logged when it is set to `true`.

### `TriggerOn` Structure

| Field          | Required | Type                       | Description                               | Default Value |
|----------------|----------|----------------------------|-------------------------------------------|---------------|
| type           | Yes      | Enum  "contains", "equals" | The type of matching to perform           | -             |
| value          | Yes      | String                     | The error message text to match against   | -             |
| case_sensitive | No       | Boolean                    | Whether matching should be case-sensitive | `false`       |

<details>
<summary><b>Example Of Strategies Configuration</b></summary>

```json
{
  "fallback_configuration": {
    "display_error_in_stage": true,
    "strategies": [
      {
        "type": "hard_stop",
        "trigger_on": {
          "type": "contains",
          "value": "quota exceeded",
          "case_sensitive": false
        }
      },
      {
        "type": "continue",
        "trigger_on": {
          "type": "contains",
          "value": "rate limit",
          "case_sensitive": false
        },
        "instructions": "Wait a moment and retry with a smaller request."
      },
      {
        "type": "continue"
      }
    ]
  }
}
```

The first strategy terminates the agent loop on a quota error. The second strategy forwards the
rate-limit error text to the LLM with additional instructions. The final catch-all forwards any
other error text as-is.

</details>

### Behavior Notes

- If no fallback configuration is provided, the default behaviour is to forward the error text to
  the LLM and continue (`ContinueStrategyModel` catch-all).
- Strategies are evaluated in the order they appear in the array. The first matching strategy is used.
- A `hard_stop` (or deprecated `stop`) strategy raises `FallbackAgentStopException`, which terminates
  the agent loop immediately. The LLM does not receive any tool-result content for that call; the
  user sees a generic "agent was stopped" message.
- A `continue` strategy always forwards the actual tool error text to the LLM as the tool-result
  content. When `trigger_on` matches and `instructions` is set, the instructions are appended
  after the error text.
- `instructions` on a catch-all strategy (no `trigger_on`) are **deprecated and ignored**. A
  warning is logged at startup when such a configuration is detected. To preserve instruction
  injection, add a `trigger_on` matcher.
- For `ToolTimeoutError`, implicit catch-all strategies are skipped and a built-in timeout message
  is used instead. Explicit `trigger_on: contains("timed out")` strategies still pre-empt the
  built-in. See [Configurable Tool Timeouts](docs/designs/configurable_timeouts.md).

## Forwarding headers

Incoming request headers whose names start with `X-` (case-insensitive) are automatically forwarded to all outbound
calls made during that chat completion. No configuration is required.

- **Orchestrator (Azure OpenAI):** forwarded headers are sent on each chat completion request.
- **MCP tools:** forwarded headers are merged into the HTTP/SSE headers used when connecting to MCP servers.
- **DIAL deployment tools:** forwarded headers are sent as `extra_headers` when calling DIAL chat completions.
- **REST API tools:** forwarded headers are merged into the outgoing HTTP request headers.

Use this for tracing (e.g. `X-Request-Id`, `X-Correlation-Id`), multi-tenancy (`X-Tenant-Id`), or any custom header
your gateways or downstream services expect.

## Projects

`[Preview]` Requires `ENABLE_PREVIEW_FEATURES=true`. No manifest field: a chat inside a DIAL Chat project sends the
`x-project-id` header, and QuickApps then reads the project instructions and context files and keeps its files in the
project's `artifacts/` folder (see [docs/projects.md](./docs/projects.md)).

The app needs access to the project. An admin declares it as resource dependencies of the app in DIAL Core and
approves them (DIAL Core [#1930](https://github.com/epam/ai-dial-core/issues/1930); Admin UI → Resource Dependencies):

```json
"resourceDependencies": [
  { "kind": "...", "linkId": "project-read",  "target": { "path": "projects/{current-user}/" }, "access": ["READ"],  "required": false },
  { "kind": "...", "linkId": "project-write", "target": { "path": "projects/{current-user}/" }, "access": ["WRITE"], "required": false }
]
```

Core checks the dependencies on every call to the app. Without the user's consent, `"required": true` makes Core reject
every call to the app with 403 "Required resource dependencies are not accessible", even outside projects; with
`"required": false` the app keeps working and only project chats end with `project_access_denied`. With consent both
behave the same. Use `true` only for apps that make no sense outside a project.

- `projects/{current-user}/` covers all of the requesting user's own projects. QuickApps itself touches only the
  project in the header.
- The exact `kind` values are to be confirmed when the Core feature is released.
- Without an approved dependency a project chat fails at the start of the turn with 403 `project_access_denied`.
- Keep `ENABLE_PREVIEW_FEATURES=false` where DIAL Core has no resource dependencies for projects: project chats then
  run as ordinary chats.

## Environment Variables

| Variable                                   | Default                                                         | Required | Description                                                                                                  |
|--------------------------------------------|-----------------------------------------------------------------|----------|----------------------------------------------------------------------------------------------------------------|
| **DIAL Core**                              |                                                                 |          |                                                                                                              |
| `DIAL_URL`                                 | —                                                               | Yes      | URL of the DIAL Core API                                                                                     |
| `DIAL_API_VERSION`                         | `2025-01-01-preview`                                            | No       | API version for DIAL Core API                                                                                |
| `APP_SCHEMA_ID`                            | `https://mydial.epam.com/custom_application_schemas/quickapps2` | No       | Full application type schema `$id` emitted in the generated app schema. When unset, the built-in default is used. |
| `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`      | `120.0`                                                         | No       | Wall-clock timeout (seconds) waiting for the user's answer to a client-channel question: interactive sign-in when an MCP toolset returns 401 / an external-service sign-in challenge, and the consent to the app's access to the user's data when Core answers `403 resource_consent_required`. See [docs/agent.md](./docs/agent.md) (Interactive login, Consent to the user's data). |
| `DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS`   | —                                                               | No       | **Deprecated**, use `DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS`. Still read when the new variable is unset (a deprecation warning is logged at startup); the new one wins when both are set. |
| **Server**                                 |                                                                 |          |                                                                                                              |
| `UVICORN_TIMEOUT_KEEP_ALIVE`               | `310` *(set in the Docker image)*                               | No       | Seconds an idle keep-alive connection stays open before the server closes it. Must stay **above** DIAL Core's upstream `client.idleTimeout` (default 300 s), so Core closes idle pooled connections first; otherwise Core can reuse a connection the server already closed and fail the request with `502`. Raise it whenever Core's `client.idleTimeout` is raised. An explicit `--timeout-keep-alive` flag in the container command wins over this variable. Read only by the `uvicorn` CLI (the image's `CMD`); it has no effect on `python src/quickapp/app.py`. |
| `CORE_HTTP_POOL_KEEPALIVE_EXPIRY_SECONDS`  | `5.0`                                                           | No       | Seconds an idle connection in the pool shared by the DIAL Core clients stays open before this side closes it. Must stay **below** the idle timeout of DIAL Core and of every proxy, load balancer or service mesh in between, so this side closes an idle connection first; otherwise a request can go out on a connection the other side already closed and fail. Must be greater than 0. The pool is not used when `HTTP_PROXY`, `HTTPS_PROXY` or `ALL_PROXY` is set: each DIAL Core client then opens its own connections (no reuse across requests), and this variable and `CORE_HTTP_POOL_MAX_KEEPALIVE_CONNECTIONS` have no effect. |
| `CORE_HTTP_POOL_MAX_KEEPALIVE_CONNECTIONS` | `100`                                                           | No       | Most idle connections to DIAL Core the shared pool keeps open for reuse. Open connections in use are not capped. Must be greater than 0. |
| **Background hooks**                       |                                                                 |          |                                                                                                              |
| `BACKGROUND_HOOKS_MAX_CONCURRENT`          | `50`                                                            | No       | Maximum `execution: background` hooks running at once in one process. A hook over the limit is rejected: logged at ERROR level and shown to the user as a failed stage. See [docs/hooks.md](docs/hooks.md#background-hooks). |
| `BACKGROUND_HOOKS_WARN_THRESHOLD`          | `40`                                                            | No       | Running background hooks above which each newly started hook is logged with a warning. Must be below `BACKGROUND_HOOKS_MAX_CONCURRENT`. |
| `BACKGROUND_HOOKS_RESPONSE_HOLD_SECONDS`   | `3.0`                                                           | No       | At most how long the response stays open after a turn so background hooks' calls can reach DIAL Core (a call arriving after the response closed gets a 401). A hook ends the wait early by finishing or, when it streams through a DIAL deployment, by its first chunk; MCP and REST hooks release the response only by finishing or at this limit. |
| `BACKGROUND_HOOKS_SHUTDOWN_GRACE_SECONDS`  | `30.0`                                                          | No       | On shutdown, how long to wait for running background hooks before cancelling them. Keep it below the pod's termination grace period (Kubernetes default: 30 s), or the drain is killed partway. |
| **Proxy**                                  |                                                                 |          |                                                                                                              |
| `PROXY_LANGUAGE_HEADER`                    | `accept-language`                                               | No       | Name of the incoming HTTP request header that carries the locale for UI display (stage name localization). Override when a reverse proxy rewrites the standard `Accept-Language` header before forwarding the request. |
| **Logging**                                |                                                                 |          |                                                                                                              |
| `DIAL_SDK_LOG_FORMAT`                      | `text`                                                          | No       | Console log output format: `text` (human-readable) or `json` (escape-safe, one record per line). See [docs/logging.md](./logging.md). |
| `DIAL_SDK_TEXT_LOG_FORMAT`                 | [see docs/logging.md](./logging.md)                          | No       | Custom `%`-style format string for `text` output. Unset (default) keeps the built-in format with the conditional OTEL trace block. |
| `DIAL_SDK_JSON_LOG_FORMAT`                 | [see docs/logging.md](./logging.md)                          | No       | Custom template for `json` output — a JSON document whose string leaves are `%`-style format strings, values escaped via `json.dumps`. |
| `LOG_LEVEL`                                | `INFO`                                                          | No       | Root logger level (all loggers except quickapp)                                                              |
| `QUICKAPP_LOG_LEVEL`                       | `INFO`                                                          | No       | Log level for quickapp loggers                                                                               |
| `LOG_PAYLOADS`                             | `false`                                                         | No       | Emit payload content (message bodies, tool-call arguments, tool/LLM response bodies) at DEBUG. When `false`, no payload content is logged at **any** level and the payload-capable third-party loggers (`openai`/`httpx`/`httpcore`) are capped at INFO. **Local development only** — see [Payload Logging](#payload-logging). |
| `LOG_PAYLOADS_MAX_LENGTH`                  | `2000`                                                          | No       | Per-field character cap applied to each payload value when `LOG_PAYLOADS=true`; longer values are truncated. Inert when `LOG_PAYLOADS=false`. |
| **Agent**                                  |                                                                 |          |                                                                                                              |
| `DEFAULT_AGENT_MAX_ITERATIONS`             | `15`                                                            | No       | Maximum number of orchestrator iterations per turn                                                           |
| `DEFAULT_ORCHESTRATOR_DEPLOYMENT_ID`       | —                                                               | No       | Default DIAL deployment id used as the orchestrator model when a QuickApp manifest sets neither `orchestrator.deployments` nor the deprecated `orchestrator.deployment` (it becomes a single default entry). When unset, every manifest must set one of them. Also surfaces as the JSON-schema `default` of `orchestrator.deployments` so DIAL Core can pre-fill new manifests. Apps can override per-app. |
| `SHOW_USAGE_STATISTICS`                    | `false`                                                         | No       | Show a "Usage Statistics" stage (a row per model with tokens and cost, including models used by nested apps) and request usage from deployment tools. **For non-production environments only.** |
| `SHOW_EXECUTION_TIME_STAGE`                | `false`                                                         | No       | Show execution time stage in the UI. **For non-production environments only.**                               |
| `ALLOW_OVERRIDE_SYSTEM_MESSAGE`            | `false`                                                         | No       | Security switch (deployment-wide; apps cannot opt out once enabled). When `false` (default), a request whose `system` message has text is rejected with HTTP 400 so the client knows the application uses its own configured system prompt. When `true`, the inbound system message replaces only the configured prompt; other injected parts (skills, MCP resources, etc.) are still appended. |
| `PROMPT_CACHE_BREAKPOINTS_ENABLED`         | `true`                                                          | No       | Mark the orchestrator's system message, last message and last function tool with prompt-cache breakpoints (`custom_fields.cache_breakpoint`) when the orchestrator deployment advertises `features.cache` (Core `cacheSupported`). Caches the tool definitions, the system prompt and the conversation history on Claude deployments; no effect elsewhere. Set `false` to stop sending them. See [Prompt caching](docs/agent.md#prompt-caching). |
| **Python Interpreter**                     |                                                                 |          |                                                                                                              |
| `PY_INTERPRETER_LOCAL_RUN`                 | `false`                                                         | No       | Run PyInterpreter locally instead of via DIAL Core API                                                       |
| `PY_INTERPRETER_URL`                       | *(falls back to DIAL_URL)*                                      | No       | URL of the PyInterpreter service                                                                             |
| `PY_INTERPRETER_API_KEY`                   | —                                                               | No       | API key for local-run PyInterpreter                                                                          |
| `PY_INTERPRETER_DEFAULT_SESSION_ID`        | —                                                               | No       | Default session ID for the PyInterpreter                                                                     |
| `PY_INTERPRETER_CLIENT_MAX_RETRIES`        | `3`                                                             | No       | Max retries for PyInterpreter client requests                                                                |
| **Tool Timeouts**                          |                                                                 |          |                                                                                                              |
| `DEFAULT_TOOL_TIMEOUT_SECONDS`             | `300.0`                                                         | No       | Deployment-wide default timeout (seconds, `0 < x ≤ 3600`) applied to every tool call (deployment, REST API, MCP, Python interpreter). Apps can override per-app via `tool_defaults.timeout_seconds`. |
| `DEFAULT_FILE_LOADING_SIZE_LIMIT`          | `10485760`                                                      | No       | Deployment-wide default maximum size (in bytes) for files the agent downloads. Apps can override per-app via `features.file_loading.size_limit`. |
| **Stage Display**                          |                                                                 |          |                                                                                                              |
| `DEFAULT_STAGE_DISPLAY_LEVEL`              | —                                                               | No       | Deployment-wide override for stage visibility threshold (`none`, `error`, `info`, `debug`; case-insensitive). When set, wins over every app's `features.stage_display.level`. Unset (default) defers to the per-app config, which defaults to `info`. |
| **Initialization Issues**                  |                                                                 |          |                                                                                                              |
| `DEFAULT_INITIALIZATION_ISSUES_LEVEL`      | `warning`                                                       | No       | Deployment-wide lowest level shown in the *Initialization issues* stage (`warning`, `error`, `critical`; case-insensitive). Apps can override per-app via `features.initialization_issues.level`. |
| **Tool-Response Offload**                  |                                                                 |          |                                                                                                              |
| `TOOL_CALL_RESULT_OFFLOAD__ENABLED_BY_DEFAULT` | `true`                                                          | No       | Default value of the per-app `enabled` flag (`features.tool_call_result_offload.enabled`). Apps override per-app; `enabled: false` disables offload for that app. |
| `TOOL_CALL_RESULT_OFFLOAD__SIZE_THRESHOLD` | `40000`                                                         | No       | Default byte threshold above which a tool-call response is offloaded to a DIAL file. Apps override per-app via `features.tool_call_result_offload.size_threshold`. |
| `TOOL_CALL_RESULT_LIMIT__MAX_CHARS`        | `80000`                                                         | No       | Maximum length, in characters, of any tool response that reaches the model. A longer response (still over the limit after offload) is replaced by a "response too large" error. Must be at least `TOOL_CALL_RESULT_OFFLOAD__SIZE_THRESHOLD`, and at least any per-app `size_threshold`. |
| `TOOL_CALL_RESULT_OFFLOAD__EXCLUDED_TOOLS` | `[]`                                                            | No       | Default JSON list of **additional** tool names exempt from offloading. The read-back tools (`internal_file_read_lines`, `internal_file_read_chars`, `internal_file_search`), `read_skill` and `internal_tool_search` are always excluded regardless of this value, so a large read-back slice is never re-offloaded. Apps add more per-app via `features.tool_call_result_offload.excluded_tools`. |
| **External URL Egress**                    |                                                                 |          |                                                                                                              |
| `EXTERNAL_URL_FETCH_ENABLED`                 | `false`                                                         | No       | Admin cap on fetching external (non-DIAL) URLs. When `false` (default), no app may fetch external URLs regardless of its manifest; the deployment-handoff branch (deployments with `features.url_attachments`) is unaffected. Apps can opt out per-app via `features.external_url_fetch.enabled=false` even when the admin allows. |
| `EXTERNAL_URL_FETCH_HOST_ALLOWLIST`        | —                                                               | No       | Comma-separated allowlist of host patterns for external URL fetches. Unset (default) means no admin-level host restriction. Patterns: exact host (`example.com`) or `*.example.com` for any subdomain. Re-checked on every redirect hop. Per-app `features.external_url_fetch.host_allowlist` narrows further (intersection) but never expands. |
| `EXTERNAL_URL_FETCH_MAX_REDIRECTS`         | `5`                                                             | No       | Maximum HTTP redirects on external URL fetches. Each hop is SSRF-checked. Hard ceiling 10.                   |
| `EXTERNAL_URL_FETCH_CONNECT_TIMEOUT_SECONDS` | `5.0`                                                           | No       | TCP connect timeout (seconds) for external URL fetches. Read/write/pool timeouts use the resolved tool timeout. |
| `EXTERNAL_URL_FETCH_USER_AGENT`            | `QuickApps-ExternalFetch/1.0 (+https://github.com/epam/ai-dial-quickapps-backend)` | No       | `User-Agent` header sent on external URL fetches. Some sites (e.g. Wikipedia) reject generic library user agents with `403`. Must not be empty. |
| **Dynamic Tool Discovery**                 |                                                                 |          |                                                                                                              |
| `MIN_TOOLS_FOR_DEFERRAL`                   | `10`                                                            | No       | Deployment-wide minimum toolset size for deferral to apply. Toolsets with fewer tools than this threshold are promoted to eager loading even when `deferred=true`. Apps override per-app via `orchestrator.tool_discovery.min_tools_for_deferral`. |
| **Run Task (preview)**                     |                                                                 |          |                                                                                                              |
| `RUN_TASK_TIMEOUT_SECONDS`                 | `600`                                                           | No       | Limit on how long one `internal_run_task` call may run. An app's `features.run_task.timeout_seconds` may shorten it, never extend it. |
| `RUN_TASK_MAX_PER_REQUEST`                 | `4`                                                             | No       | Maximum tasks running at once in one request (one user turn). Extra tasks wait for a slot for up to the task's time budget, then the call fails; the wait doesn't count toward the run's budget. |
| **Untrusted content envelope (preview)**   |                                                                 |          |                                                                                                              |
| `ENFORCE_UNTRUSTED_CONTENT_ENVELOPE`       | `false`                                                         | No       | Admin override. When `true`, every app wraps tool results in the untrusted-content envelope and `features.untrusted_content_envelope` cannot turn it off. When `false`, each app decides (off by default). Needs `ENABLE_PREVIEW_FEATURES=true`. See [Untrusted content envelope](docs/agent.md#untrusted-content-envelope). |
| **Skills**                                 |                                                                 |          |                                                                                                              |
| `DIAL_SKILLS_FILE_MAX_BYTES`               | `262144`                                                        | No       | Cap on a single file read from a DIAL skill resource, `SKILL.md` included. Must exceed the largest manifest you expect: an over-cap manifest drops the skill. See [docs/skills.md](docs/skills.md). |
| `DIAL_SKILLS_MAX_FILES`                    | `200`                                                           | No       | Maximum bundled files advertised to the agent per DIAL skill resource; beyond it the listing is truncated     |
| `DIAL_SKILLS_LISTING_MAX_PAGES`            | `10`                                                            | No       | Maximum file-listing pages followed per DIAL skill resource, bounding a server-supplied cursor                |
| `SKILL_INVOCATION_MAX_SKILLS`              | `10`                                                            | No       | Maximum distinct skills a user may have invoked from the messages of one conversation (`custom_content.skills`), counted newest first. Each one adds a `<skill>` block to the system prompt and one DIAL Core fetch per turn; beyond the cap the oldest picks stop being registered. See [docs/skills.md](docs/skills.md). |
| `PROJECT_INSTRUCTIONS_MAX_CHARS`           | `32000`                                                         | No       | Maximum length, in characters, of the project's `PROJECT.md` body added to the system prompt in a project chat; a longer body is cut with a note. See [docs/projects.md](docs/projects.md). |
| **Feature Gating**                         |                                                                 |          |                                                                                                              |
| `ENABLE_PREVIEW_FEATURES`                  | `false`                                                         | No       | Enable preview features across the deployment (schema visibility + runtime activation)                       |
| **Templates**                              |                                                                 |          |                                                                                                              |
| `PREDEFINED_EXTRA_PATHS`                   | —                                                               | No       | JSON list of directories layered on top of built-in predefined content (later entries override earlier ones) |
| `CONFIG_PROMPT_MAPPING`                    | *(built-in mapping)*                                            | No       | JSON mapping of predefined system prompts to DIAL Core deployments                                           |
| **Observability**                          |                                                                 |          |                                                                                                              |
| `OTEL_SERVICE_NAME`                        | `quickapps`                                                     | No       | Service name stamped on all exported telemetry (traces, metrics, logs)                                       |
| `OTEL_TRACES_EXPORTER`                     | —                                                               | No       | Set to `otlp` to enable tracing and export spans over OTLP/gRPC. Instruments the FastAPI server and outgoing HTTP clients (`httpx`, `requests`, `aiohttp`, `urllib`) and stamps trace context onto log records — see [docs/logging.md](./logging.md). |
| `OTEL_METRICS_EXPORTER`                    | —                                                               | No       | Comma-separated metric exporters: `otlp` (push over OTLP/gRPC) and/or `prometheus` (serve a scrape endpoint). Enables FastAPI and system/process metrics.  |
| `OTEL_LOGS_EXPORTER`                       | —                                                               | No       | Set to `otlp` to export log records (INFO and above) over OTLP/gRPC alongside console output — see [docs/logging.md](./logging.md). |
| `OTEL_EXPORTER_OTLP_ENDPOINT`              | `http://localhost:4317`                                         | No       | OTLP/gRPC collector endpoint shared by trace, metric, and log export. One of the [standard OpenTelemetry SDK variables](https://opentelemetry.io/docs/specs/otel/configuration/sdk-environment-variables/), which the underlying exporters honor as usual (per-signal endpoints, headers, timeouts, resource attributes, …). |
| `OTEL_EXPORTER_PROMETHEUS_PORT`            | `9464`                                                          | No       | Port of the Prometheus scrape endpoint (effective only with `prometheus` in `OTEL_METRICS_EXPORTER`)         |
| **Scripts & Tests**                        |                                                                 |          |                                                                                                              |
| `REMOTE_DIAL_URL`                          | —                                                               | No       | URL of the remote DIAL Core, used only by `generate_dial_config` script and e2e/integration tests            |
| `REMOTE_DIAL_API_KEY`                      | —                                                               | No       | API key of the remote DIAL Core, used only by `generate_dial_config` script and e2e/integration tests        |

### Deprecated Environment Variables

> [!CAUTION]
> These variables still work but will be removed in a future major version.

| Variable                        | Replacement                                                        | Description                                                                                                                  |
|---------------------------------|--------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------|
| `PREDEFINED_BASE_PATH`          | `PREDEFINED_EXTRA_PATHS`                                           | If set alone, treated as a single extra layer on top of the built-in content                                                 |
| `PY_INTERPRETER_CLIENT_TIMEOUT` | `DEFAULT_TOOL_TIMEOUT_SECONDS` or `tool_defaults.timeout_seconds`  | When set, still controls the PyInterpreter client timeout (seconds, default `60.0`), but the unified tool-timeout settings are preferred. |
| `LOG_FORMAT`                    | `DIAL_SDK_TEXT_LOG_FORMAT` or `DIAL_SDK_LOG_FORMAT=json`           | When set, still controls the `text` output format (and wins over the replacements); a warning is emitted at startup. See [docs/logging.md](./logging.md). |
| `LOG_DATE_FORMAT`               | —                                                                  | Still honored alongside `LOG_FORMAT`; going forward the timestamp format is fixed to `%Y-%m-%d %H:%M:%S` (the previous default). |
| `OTEL_PYTHON_LOG_CORRELATION`   | — *(automatic)*                                                    | Deprecated by aidial-sdk; a warning is emitted at startup. Trace fields are stamped onto log records whenever tracing is enabled, so the switch is redundant — and setting it installs OTel's legacy root-logger format, which double-logs SDK records and bypasses this service's console formatting. See [docs/logging.md](./logging.md). |

**Notes:**

- Variables listed above are a superset used across development and deployment modes. Some variables (e.g.
  `REMOTE_DIAL_*`) are only used when running the full local stack via docker-compose or during testing.
- Telemetry is opt-in: when none of `OTEL_TRACES_EXPORTER` / `OTEL_METRICS_EXPORTER` / `OTEL_LOGS_EXPORTER`
  is set, OpenTelemetry is not initialized at all.
- For a standalone Quick Apps deployment the essential variable is only `DIAL_URL`
- For PyInterpreter tool setup
  see: [DIAL Core](https://github.com/epam/ai-dial-core), [PyInterpreter](https://github.com/epam/ai-dial-code-interpreter).

### Log Format Configuration

Moved to [docs/logging.md](./logging.md), which covers the text and JSON output modes, format
customization, OTEL trace correlation, and OTLP log export.

### Payload Logging

By policy, logs carry **structure** — roles, counts, sizes, names, ids, statuses, durations, HTTP codes,
header **names**, and URLs stripped to scheme/host/path — and never **content**: message bodies, tool-call
argument values, tool/LLM response bodies, attachment content, header **values**, or URL query strings. This
holds at every level, DEBUG included, so raising verbosity during an incident never brings conversation
content into the logs.

`LOG_PAYLOADS=true` is the single, explicit exception: it re-enables the payload-bearing DEBUG records (message
context, tool-call arguments, raw responses), each field truncated to `LOG_PAYLOADS_MAX_LENGTH`, and lifts the
INFO cap on the wire-level third-party loggers (`openai`, `httpx`, `httpcore`). Every payload record is prefixed
with a `[payload]` marker so these lines can be found — or excluded — with a single filter. Forwarded header **values** are
never logged, even with the switch on. The switch is additive to the level — content appears only when
`QUICKAPP_LOG_LEVEL=DEBUG` **and** `LOG_PAYLOADS=true`.

> [!CAUTION]
> `LOG_PAYLOADS` is intended for **local development only**. It writes conversation content and wire-level
> third-party payloads to the log pipeline (including any OTLP export). Do **not** enable it in shared or
> production environments.
