# SDK documentation

This tree summarizes how to work with **`pipefy`**: the vendor GraphQL client, services, models, and queries shared by the MCP server and CLI.

## Using the library

- Import **`PipefyClient`** from `pipefy_sdk` and call facade methods; domain logic lives under `packages/sdk/src/pipefy_sdk/services/`.
- GraphQL operations are static `gql()` constants under `packages/sdk/src/pipefy_sdk/queries/` — do not build query strings dynamically.
- Pydantic input models live in `packages/sdk/src/pipefy_sdk/models/`.

For a short in-repo overview and dev commands, see **[`../../packages/sdk/README.md`](../../packages/sdk/README.md)**.

## Typed mutation inputs

These pipe-configuration methods take a typed input model: `update_pipe`, `update_phase`, `create_phase_field`, `update_phase_field`, `update_label`, `create_field_condition`, and `update_field_condition`. Each model mirrors its GraphQL input object.

```python
from pipefy_sdk.graphql_inputs import UpdatePipeInput

await client.update_pipe(UpdatePipeInput(id=pipe_id, name="Onboarding", color="blue"))
```

The model carries the `id`, because `UpdatePipeInput.id` is `ID!` in the schema. Fields you leave unset are not sent, so a partial update stays partial. The consequence is that no field can be sent as an explicit `null`.

A misspelled field is rejected by name, before the request:

```python
UpdatePipeInput(id=pipe_id, nmae="Onboarding")
# pydantic_core.ValidationError: nmae — Extra inputs are not permitted
```

This adds no rule of its own. Pipefy answers the same call with `InputObject 'UpdatePipeInput' doesn't accept argument 'nmae'`; the model only moves the rejection to before the round trip. `pipefy_sdk.graphql_inputs.describe_input_rejection` turns that `ValidationError` into one line naming the field, which is how the MCP tools and the CLI word their own message.

The input models follow these rules:

- **`ID` is not coerced.** A GraphQL `ID` accepts a string or an integer and the models pass through whichever you gave. `createFieldCondition` needs integers in `expressions_structure` and answers strings with an opaque 500, so coercing either way would break one caller to serve another.
- **Enums are soft.** A GraphQL enum is typed `str`, and the documented values are exported as a tuple (`COLORS_VALUES`). Any value is sent and the API validates it, so a value added server-side works without an SDK release.
- **A resolution hint is a parameter, not a field.** `update_phase_field` takes `phase_id` / `pipe_id` keyword arguments, which the mutation has no fields for. They let the SDK resolve a slug `id` to the field's `uuid` before it calls the API.
- **A field condition needs its shape repaired first.** GraphQL coerces a bare value into a single-item list, so `expressions_structure: [0]` is a legal way to write `[[0]]` on the wire. A model mirroring `[[ID]]` refuses it, so run `normalize_field_condition_fields` on the raw mapping before constructing `CreateFieldConditionInput` or `UpdateFieldConditionInput`. It is idempotent, and the service runs the same repair on the serialized payload for callers who skip it.

The models are generated from a snapshot of the live schema by `scripts/generate_graphql_inputs.py`; see [`../../packages/sdk/README.md`](../../packages/sdk/README.md) for regenerating them. Methods that still take `**attrs` are migrating one batch at a time.

## Skills in the package

The `pipefy` wheel includes the versioned skill catalog. After installing the wheel, each skill is available at `<skill-name>/SKILL.md` under the directory returned by `pipefy_sdk.skills.directory()`. Its `references/` files use the same relative paths as the source catalog. Use `parse_skill_surfaces()` to select skills for your client; an omitted `metadata.surfaces` field means SDK, MCP, and CLI all apply.

```python
from pipefy_sdk import skills

for skill_file in skills.directory().glob("*/SKILL.md"):
    if "sdk" in skills.parse_skill_surfaces(skill_file.read_text(), skill_file.parent.name):
        print(skill_file)
```

## Errors

`PipefyError` is the root of the SDK error types. Catch it to handle any SDK
error:

```python
from pipefy_sdk import PipefyError, PipefyGraphQLError

try:
    await client.get_pipe(pipe_id)
except PipefyGraphQLError as exc:
    # exc.errors is the raw per-node error dict list, each with its own
    # message and extensions; read codes off that rather than the message text.
    codes = [(e.get("extensions") or {}).get("code") for e in exc.errors]
except PipefyError:
    # any other SDK error; see the carve-outs below
    ...
```

The hierarchy:

- **`PipefyError`** — root of the SDK error types below.
- **`PipefyAPIError`** — the API returned an error payload.
- **`PipefyGraphQLError`** — a GraphQL response carried `errors`. Subclasses `PipefyAPIError`, and carries the raw list on `.errors`. This is what most failures arrive as.
- **`AiAgentConfigureError`** — `create_ai_agent` created the agent, but the update that writes its instruction and behaviors failed. The agent exists, and it is disabled when `.disabled_at` (the create's `disabledAt`) is set. If `get_ai_agent` shows a behavior with `active: true`, a trigger event can still start a run: call `toggle_ai_agent_status(agent_uuid, active=False)` to stop the runs. To recover, write its behaviors with `update_ai_agent(agent_uuid, ...)`, which keeps it disabled. Then call `toggle_ai_agent_status(agent_uuid, active=True)` only if you want the agent to run. To discard it, call `delete_ai_agent`. The error message says the same. The update's own error is `__cause__`.
- **`AiAgentDeactivateError`**: `create_ai_agent` or `update_ai_agent` saved an inactive agent, but the call that turns it off failed. The agent has the new configuration and shows `disabledAt`, but a trigger event can still start a run, which then fails. To stop the runs, call `toggle_ai_agent_status(agent_uuid, active=False)`. The error carries `.agent_uuid`, and its message says the same. The error of the failed call is `__cause__`.
- **`PipefyRequestTimeoutError`** — the request exceeded the SDK's request timeout; the SDK stopped waiting and the API reported nothing. Subclasses both `PipefyError` and `TimeoutError`, so `except PipefyError` and a plain `except TimeoutError` both catch it. A timed-out write can still have been applied — see the timeout note below before you retry.

Catch the specific type before the root, since `except PipefyError` also catches
`PipefyGraphQLError` and would otherwise shadow it.

Other exported error types sit outside this root. Catch these by name:

- **`PortalPermissionError`** subclasses `ValueError`. That parentage is what
  maps a portal permission denial to CLI exit code 2 rather than 1.
- **`AttachmentUploadError`** and **`KnowledgeBaseDocumentUploadError`**
  subclass `Exception`.

A request that exceeds the SDK's request timeout
(`GraphQLEndpoint.GRAPHQL_REQUEST_TIMEOUT_SECONDS`) raises
`PipefyRequestTimeoutError`, whose message names the limit and warns that a
timed-out write can still have been applied: the server does not abort a mutation
when the client stops waiting, so read the state back before you retry. Other
transport-level failures (connection refused, for example) surface as `gql`'s
`TransportError`, which the SDK does not wrap.

## AI agents

`create_ai_agent(CreateAiAgentInput(...))` creates the agent and then calls `update_ai_agent` to write its `instruction`, `behaviors`, and `data_source_ids`. The API disables a new agent until an update with an active behavior clears `disabledAt`, so the chained update omits `disabledAt` unless you set `disabled_at` to create the agent inactive. If that update fails, the method raises `AiAgentConfigureError`. If the save works but the call that turns an inactive agent off fails, it raises `AiAgentDeactivateError` (see [Errors](#errors)).

`CreateAiAgentInput` and `UpdateAiAgentInput` prepare raw behavior dicts while they validate, the same way as the MCP tools:

- `template_params` (or `placeholders`) fill `{{name}}` in every string of the behavior, and `instruction_template` becomes `actionParams.aiBehaviorParams.instruction`. A `{{name}}` without a value is a `ValidationError`.
- Instruction token aliases (`{field:X}`, `{action:<uuid>}`, `%{<digits>}`, `{<digits>}`) become `%{field:…}` / `%{action:…}`, on the agent `instruction` and on each behavior's.

The prep applies to raw dicts only. A `BehaviorInput` instance passes through as it is, because `BehaviorInput` itself does no prep: pass raw dicts, or build each `BehaviorInput` from the output of `pipefy_sdk.behavior_placeholders.expand_behavior_placeholders`.

## Pre-write validation

Two read-only `PipefyClient` methods dry-run a write before you make it. They have the same names and parameters as the MCP tools, and they never persist anything:

- **`validate_ai_agent_behaviors(pipe_id, behaviors, *, strict_unknown_action_types=True, data_source_ids=None)`** checks a behavior list against the pipe's fields, phases, relations, phase transitions, and knowledge bases. Call it before `create_ai_agent` / `update_ai_agent`.
- **`validate_ai_automation_prompt(pipe_id, prompt, field_ids, event_id=None)`** checks the prompt's `%{internal_id}` references, the output `field_ids`, the optional trigger, and whether AI is enabled for the pipe and the organization. Call it before `create_ai_automation`.

Both return a dict. `valid` is true only when `problems` is empty, and `warnings` holds non-blocking notices. The agent result adds a `message`; the prompt result adds a `field_map` of the referenced field IDs to their labels. A failed pipe read sets `success` to false instead of raising: the agent result then gives the reason in `problems`, and the prompt result carries only `success`, `valid`, and `error`.

## Methods named after the MCP tools

Five `PipefyClient` methods share names and parameters with MCP tools so an agent that builds its tools from the client can call the same operations. MCP and CLI call these methods; MCP `fill_card_phase_fields` still owns elicitation when a form can be shown and the caller did not skip it.

- **`get_ai_automation(automation_id)`** delegates to `get_automation`. Returns the rule record, or `None` when the id is missing.
- **`get_ai_automations(pipe_id, organization_id=None, *, first=None, after=None)`** calls `get_automations`, then keeps only `generate_with_ai` rows in `nodes` (`pipefy_sdk.ai_preflight.filter_ai_automation_summaries`). `totalCount` and `pageInfo` still describe the mixed page.
- **`delete_ai_automation(automation_id)`** delegates to `delete_automation`. Same result as that method.
- **`remove_member_from_pipe(pipe_id, user_ids)`** runs the mutation, then reads members back. Returns `{"data": <mutation result>, "warning": <str or None>}`. `warning` is `None` when every requested user is gone, or when the members read fails. A non-numeric `pipe_id` raises `ValueError` before that read. Use the singular when the caller wants confirmation that the removal took effect. **`remove_members_from_pipe`** fetches the pipe before mutating and may fetch members when resolving numeric user ids; it skips post-mutation verification. The plural is not deprecated.
- **`fill_card_phase_fields(card_id, phase_id, fields, *, required_fields_only=False)`** reads `get_phase_fields` once, filters `fields` to editable ids, and does not write a field the phase does not expose. When nothing survives: `success`, `message`, `phase_id`, `phase_name`, `skipped_field_ids`. When a write runs: the `update_card` dict, plus `skipped_field_ids` only when a key was dropped.

Skills cite `get_pipe` (labels are on the pipe) and `get_pipe_reports` (the reports connection). There is no `PipefyClient.get_labels` or `PipefyClient.get_pipe_report`; MCP keeps those names as aliases, and projection stays in MCP and CLI.

## Configuration

OAuth and endpoint variables are documented in **[`../config.md`](../config.md)** and **[`../../.env.example`](../../.env.example)**. Integration tests use `@pytest.mark.integration` and the same `PIPEFY_*` keys from local **`.env`** (e.g. `PIPEFY_PORTAL_ORG_UUID` for portal live tests). Unit tests use fictional ids in **[`../../packages/sdk/tests/_shared/fixture_ids.py`](../../packages/sdk/tests/_shared/fixture_ids.py)** — not production org UUIDs.

## Relationship to MCP and CLI

The SDK has **no** MCP or Typer dependencies. `pipefy-mcp-server` and `pipefy-cli` both depend on `pipefy` only. Feature parity between MCP tools and CLI commands is tracked in **[`../parity.md`](../parity.md)**.
