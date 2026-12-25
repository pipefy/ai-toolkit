# Automations & AI

Traditional automations (if/then rules) and AI-powered automations and agents. **24 tools.** (Execution logs, usage exports, and credit dashboards are in [Observability](observability.md).)

---

## Traditional automations (rules engine)

Eleven tools manage Pipefy traditional automations: if/then rules bound to a pipe via the standard GraphQL API.

**Tip:** For **send-a-task** rules (`send_a_task` action), use `create_send_task_automation` (pipe, trigger, task title, recipients) instead of hand-building `action_params.taskParams` on `create_automation`. For other actions, call `get_automation_events` (global event catalog) and `get_automation_actions` with the target pipe (`repoId`) before `create_automation` to pick valid `trigger_id` / `action_id` values. Writes accept optional `extra_input` and `debug=true` on errors. In `extra_input`, top-level keys use the names that `get_automation` returns, such as `action_params`, `event_params`, and `schedulerCron`. The client also accepts the other casing of each key.

| Tool | Read-only | Role |
|------|-----------|------|
| `get_automation` | Yes | Loads one rule by ID (trigger, actions, `active`). To copy a recurring (`scheduler`) rule, read `schedulerCron`, `scheduler_frequency`, and `searchFor`. `responseSchema` is the schema set for the rule's response. `create_automation` and `update_automation` take all four under the same names in `extra_input`. A rule with a different trigger can return `schedulerCron` with all fields null. Do not copy that object, because the input requires a string in all five fields. `action_repo_v2` is the pipe or table where the action runs (`__typename` tells which). Send its `id` as `action_repo_id`. `uuid`, `url`, `updatedAt`, `createdBy`, `updatedBy`, and `runsOnlyInProduction` are read-only. |
| `get_automations` | Yes | Lists one page of rules (the API caps a page at 50) with `event_id`, `event_params`, `condition`, `actionEnabled`, and `disabledReason`; `organization_id` and/or `pipe_id`, optional `first` (1 to 50), `after`. Optional filters `action_ids`, `event_id`, `active`, `search`, `sort_by`, and `sort_order` take the same values as on `get_automation_execution_metrics`. A call needs `organization_id` or `pipe_id`. Without one of them, the tool returns an error. When you set a filter, `pagination.total_count` counts only the rules that match it. `pagination.total_count` and `pagination.has_more` say whether the page is the whole set; continue with `after=pagination.end_cursor`. Use `get_automation` for full action parameters. |
| `get_automation_actions` | Yes | Catalog of action types for a pipe (IDs and field metadata). |
| `get_automation_events` | Yes | Catalog of trigger event definitions (global list; tool still takes `pipe_id` for context). |
| `get_automation_event_attributes` | Yes | **Event-scoped only** (today: one token). Full `field_map.value` list: see [Common value tokens](#common-value-tokens-copy_from) below. |
| `simulate_automation` | No | Starts a simulation of an AI automation (`generate_with_ai` only) on a sample card and reads it one time. When `status` is `processing`, read the result with `get_automation_simulation` and send the returned `field_ids`. If that list is empty, omit `field_ids`. When the first read is final, `warnings` follows the rules of `get_automation_simulation`, with the `fieldIds` that the call sends after the `extra_input` merge. |
| `get_automation_simulation` | Yes | Reads a simulation again until `status` is not `processing` or `timeout_seconds` passes (0 to 45, default 30). It starts no simulation. The first read always runs, also with 0, and uses the client's request timeout (30 seconds). Each later wait and read ends by the limit, counted from the start of the call. So one call ends by the limit, unless the first read alone takes longer. `warnings` lists bracket placeholders such as `[Your Name]` and, with `field_ids`, each field that got no value. A warning does not stop the call. Compare each flagged text with the output that the prompt asks for. Accept text that the prompt asks for, such as a literal `[URGENT]` prefix. For an unfilled marker, such as `[Your Name]` where the reply needs a real name, correct the instruction in the prompt and simulate again. |
| `create_automation` | No | Creates a rule: `pipe_id`, `name`, `trigger_id`, `action_id`; `active` defaults to true. Set `active: false` to create disabled. Optional first-class typed `condition` (see [Condition contract](#condition-contract-condition)); other fields via `extra_input`. |
| `create_send_task_automation` | No | Creates a send-a-task automation (`pipe_id`, trigger, task title, recipients). Created active; disable via `update_automation`. |
| `update_automation` | No | Patches a rule: first-class typed `condition` (see [Condition contract](#condition-contract-condition)) and/or `extra_input` (`UpdateAutomationInput` fields). Requires at least one. |
| `delete_automation` | No | Permanently deletes a rule (`destructiveHint=True`; [two-step](cross-cutting.md#destructive-operations) with `confirmation_token`). |

**Catalog limit: no action applies a label.** The action catalog has no label action, so an if/then rule that labels a card cannot be created through the API or MCP. `get_automation_actions(pipe_id)` is the dynamic source of truth for what a pipe offers; read it instead of assuming. The durable path for that intent is a rule configured in Pipefy itself, where it lives in the process and keeps running unattended. Record that manual step in the plan given to the user, and confirm in the product what is available for that trigger. `update_card(label_ids=[...])` **replaces** the whole label list on a single card as a one-off correction: include every id that should remain, not only the new one. Something has to run the call each time and nothing persists as process behavior, so it does not stand in for the missing action. `create_label` / `update_label` / `delete_label` manage label definitions on the pipe, not label assignment on cards.

**Event and action compatibility.** A pair is invalid when the `event_id` appears in that action's `eventsBlacklist` (`get_automation_actions`), equivalently when the `action_id` appears in that event's `actionsBlacklist` (`get_automation_events`); the two lists agree throughout the catalog. `triggerEvents` is not that list. It reflects which pairings the builder offers first, and the denylist allows pairs outside it, so a membership test on `triggerEvents` refuses valid rules: `field_updated` + `move_single_card` sits outside `triggerEvents` and moves the card. `create_automation` rejects a blacklisted pair with an untranslated error whose readable part is the key `event_action_blacklist`, and writes nothing. `update_automation` does not enforce the denylist: patching a stored rule's `event_id` onto its action's `eventsBlacklist` succeeds and persists, so a caller that updates a rule checks the pair itself.

### Traditional automation: `field_map` and dynamic values

Use action `update_card_field` when a rule should **stamp or copy values onto the triggering card** (for example, set a datetime field when a card is created). Do **not** use the MCP tool `update_card_field` for this — that tool updates one card field by **slug** in a single call. Automations use numeric `fieldId` values inside `extra_input.action_params.field_map`.

**`get_automation_actions` catalog gap:** for action `update_card_field`, `acceptedParameters` lists only `fields_map_order` and `card_id`. The API still requires `field_map` in `action_params`; shape and tokens are documented here and in the `create_automation` tool docstring.

#### Example: `card_created` → stamp execution datetime

Discover the destination field’s `internal_id` with `get_start_form_fields(pipe_id)` and/or `get_phase_fields(phase_id)` (use digits only in `fieldId`, not slug).

```json
{
  "pipe_id": "<pipe_id>",
  "name": "Stamp execution time on new cards",
  "trigger_id": "card_created",
  "action_id": "update_card_field",
  "active": false,
  "extra_input": {
    "action_params": {
      "card_id": "%{id}",
      "field_map": [
        {
          "fieldId": "<destination_internal_id>",
          "inputMode": "copy_from",
          "value": "%{automation_event_execution_datetime}"
        }
      ],
      "fields_map_order": ["<destination_internal_id>"]
    }
  }
}
```

| `field_map[]` key | Type | Meaning |
| --- | --- | --- |
| `fieldId` | string of digits | Destination field `internal_id` (`fields.id`) |
| `inputMode` | `copy_from` \| `fixed_value` \| `fill_with_ai` | How `value` is interpreted |
| `value` | string | Literal, or `%{…}` template when `inputMode` is `copy_from` |

Also set `action_params.card_id` to `"%{id}"` for the triggering card. `fields_map_order` is an array of the same destination `internal_id` strings as in `field_map`.

#### Common `value` tokens (`copy_from`)

| Token | Meaning |
| --- | --- |
| `%{id}` | Triggering card id (use in `card_id`, not only in `value`) |
| `%{title}` | Card title |
| `%{created_at}` | Card creation timestamp |
| `%{finished_at}` | Card finished timestamp |
| `%{due_date}` | Card due date |
| `%{current_phase}` | Current phase name |
| `%{assignees}` | Assignee list |
| `%{labels}` | Card labels |
| `%{created_by}` | Card creator |
| `%{automation_event_execution_datetime}` | Automation run timestamp (only token in `get_automation_event_attributes`) |
| `%{<internal_id>}` | Copy value from another field on the card (digits only, e.g. `%{421234567}`) |

Relative date ops (e.g. `%{created_at|plus:86400}`) are supported at runtime; see Pipefy's automation docs.

Official **event-scoped** catalog only: `get_automation_event_attributes` (MCP) or `pipefy automation event-attributes` (CLI) — today returns **one row** (`automation_event_execution_datetime`). See also [Automation Event Attributes](https://developers.pipefy.com/reference/automation-event-attributes). For the full set above, use this table, the `create_automation` docstring, or `get_automation` on an existing rule.

#### Slug vs `internal_id`

Full cross-tool identifier map: [identifiers.md](identifiers.md#field-references-slug-vs-internal_id).

| Surface | Field identifier |
| --- | --- |
| MCP `update_card_field` (`field_id` arg) | **slug** (`id` on field rows from `get_phase_fields`) |
| Traditional automation `field_map[].fieldId` | **numeric `internal_id`** |
| AI automation prompt `%{…}` | **numeric `internal_id`** (separate feature) |

Using a slug in `fieldId` typically yields `INTERNAL_SERVER_ERROR` on create; a wrong numeric id may fail silently at runtime (field not updated).

#### `field_map` preflight on `create_automation`

Before the GraphQL mutation, **`create_automation` only** validates each `field_map[].fieldId` against numeric `internal_id` values on the action pipe (`action_repo_id`, default `pipe_id`). Unknown ids and slug-shaped values return `success: false` with the offending `fieldId` and pointers to `get_start_form_fields` / `get_phase_fields`. `update_automation` does not run this check. Upstream field-load failures are skipped so transient API errors do not block creates.

#### Move-transition preflight on `create_automation`

For `card_moved` + `move_single_card`, when `extra_input` includes source and destination phase ids, `create_automation` rejects impossible transitions before GraphQL (same transition data as `move_card_to_phase`). The error is a **text** message listing allowed destination phases; there is no `valid_destinations` field on the automation error envelope. Recovery: parse allowed phases from the message or call `get_phase_allowed_move_targets` on the source phase id.

#### Recommended workflow

1. **Discover** — `get_automation_events(pipe_id)`, `get_automation_actions(pipe_id)`, `get_automation_event_attributes()` for official `field_map` tokens; field ids via `get_start_form_fields` / `get_phase_fields`.
2. **Create disabled** — `create_automation` with `active: false` and the `extra_input` payload above.
3. **Verify** — `get_automation(automation_id)` and confirm `action_params.field_map` round-trip.
4. **Enable** — `update_automation` with `extra_input: { "active": true }`.

### Condition contract (`condition`)

`create_automation` and `update_automation` take a first-class typed `condition` (you no longer have to bury it in `extra_input`). The same `ConditionInput` shape backs `create_send_task_automation`, `simulate_automation`, the AI automations, and phase field conditions.

Shape:

```json
{
  "expressions": [
    {"field_address": "900000101", "operation": "equals", "value": "Done", "structure_id": 0},
    {"field_address": "900000102", "operation": "present", "structure_id": 1}
  ],
  "expressions_structure": [[0, 1]]
}
```

- **`field_address`** is the field **`internal_id`** (numeric), **not** the slug. To test a field on a connected card, use the dotted path `<connectorFieldId>.<targetFieldId>`; only the last segment resolves to a field. Discover internal ids via `get_start_form_fields` / `get_phase_fields`.
- **`operation`** is one of: `equals`, `not_equals`, `present`, `blank`, `string_contains`, `string_not_contains`, `number_greater_than`, `number_less_than`, `date_is_today`, `date_is_yesterday`, `date_in_current_week`, `date_in_last_week`, `date_in_current_month`, `date_in_last_month`, `date_in_current_year`, `date_in_last_year`, `date_is`, `date_is_after`, `date_is_before`. It is a **soft enum**: any string is passed through and the API validates it, so new operations work without an SDK release. Omit `value` for `present` / `blank`.
- **`structure_id`** labels an expression so `expressions_structure` can reference it. The numbers in `expressions_structure` are these labels, not positions in `expressions`. Give each expression its own `structure_id`. Two expressions that share one, sent as `[[0], [0]]`, save with `expressions` empty and `expressions_structure` still `[[0], [0]]`. That rule does not match cards.
- **`expressions_structure`** groups expressions into an OR-of-ANDs tree: the expressions in one inner array are AND'd, and the inner arrays are OR'd. `[[0, 1], [2]]` means `(expr0 AND expr1) OR expr2`. A single group `[[0, 1]]` is `expr0 AND expr1`; one expression per group `[[0], [1]]` is `expr0 OR expr1`.
- **What the API drops on save.** The API removes these without returning an error: a number that matches no `structure_id`, an empty inner array, an expression whose `structure_id` is not listed, and an expression with no `field_address` or no `operation`. Dropping one expression from an AND group makes that group easier to satisfy, so the rule can match more cards (`[[0, 1]]` with one expression dropped saves as `[[0]]`). Dropping the only expression in an OR group removes that group, so the rule matches fewer cards (`[[0], [1]]` with one expression dropped saves as `[[0]]`). Read the rule back with `get_automation` after a write. An empty `expressions_structure`, including one left empty after the drops, is always true, so the rule fires on every card. A number listed twice makes the API reject the condition with `is invalid`.
- A `condition` argument **wins** over any `condition` nested in `extra_input`.

---

## AI automations

AI automations are separate from traditional rules above. They are prompt-driven (`generate_with_ai`) and go through the same public `createAutomation` / `updateAutomation` mutations as traditional rules, using the session's normal auth. No service-account credentials are required.

| Tool | Read-only | Role |
|------|-----------|------|
| `create_ai_automation` | No | Prompt-driven automation writing to one or more card fields (AI must be enabled on the pipe). Optional `active` (default `true`). `false` creates the rule disabled in the same call. |
| `update_ai_automation` | No | Change name, `active`, prompt, `field_ids`, or `condition`. |
| `get_ai_automation` | Yes | Loads one AI automation by id (same GraphQL read path as `get_automation`). |
| `get_ai_automations` | Yes | Lists **only** `generate_with_ai` automations from one page of the pipe's rules (optional org resolution, `first` 1 to 50, `after`). `pagination` describes the mixed connection, not the AI subset; continue while `has_more` is true before concluding an AI rule does not exist. |
| `delete_ai_automation` | No | Permanently deletes an AI automation (`destructiveHint=True`; [two-step](cross-cutting.md#destructive-operations) with `confirmation_token`). |
| `validate_ai_automation_prompt` | Yes | Pre-flight validation: field refs in the prompt, `field_ids`, optional `event_id`, and `pipe.preferences.aiAgentsEnabled`. |

### `create_ai_automation`: `condition` (contract)

The `condition` shape (expressions, `field_address` = internal_id, `operation` values, and the `expressions_structure` OR-of-ANDs grouping) is the shared [Condition contract](#condition-contract-condition) documented above.

On **create**, if the caller omits `condition`, the MCP layer supplies `DEFAULT_CONDITION` (see `CreateAiAutomationInput` in `pipefy_sdk.models.ai_automation`) so Pipefy always receives an explicit condition object. Pass a `condition` dict to override. On **`update_ai_automation`**, omit `condition` to leave the existing rule unchanged; pass a dict to replace it. Traditional `create_automation` / `update_automation` do **not** inject a default — omit `condition` to leave the rule unconditional.

## AI agents

| Tool | Read-only | Role |
|------|-----------|------|
| `create_ai_agent` | No | Creates and configures an AI agent with `instruction` (= Pipefy UI "Description") and 1–5 `behaviors` in one call. `repo_uuid` is the pipe UUID from `get_pipe`. Optional: `data_source_ids`; optional `active` (default `true`; `false` = inactive-on-create via `disabled_at`). Success payload includes `disabled_at` / `active`. |
| `update_ai_agent` | No | Replaces full agent config; send the complete `behaviors` list (1-5). Keep each behavior's `id` from `get_ai_agent` to update that behavior in place; leave `id` out to create a behavior. A behavior whose id is not in the list is deleted. An `id` that is not on the agent is rejected before any change. Preserves disabled status (optional `disabled_at` pass-through from `get_ai_agent` skips the re-read). Use `toggle_ai_agent_status` to activate or deactivate. Success payload includes `disabled_at` / `active`. |
| `toggle_ai_agent_status` | No | Enable/disable without resending configuration. |

**Tip:** Pipefy UI **Description** maps to the API/tool field `instruction` (agent-level purpose). The per-behavior prompt in the UI maps to `actionParams.aiBehaviorParams.instruction` on each behavior (behavior-level).

**Tip:** For `create_ai_agent` / `update_ai_agent`, each behavior must include `actionParams.aiBehaviorParams.actionsAttributes` with **at least one** action. The API returns *"The instructions must contain at least 1 action"* if this list is missing or empty.

**Discovery workflow** — call these tools before `create_ai_agent`:

1. `get_pipe(pipe_id)` → get the pipe `uuid` (use as `repo_uuid`) and its phase IDs.
2. `get_ai_agents(repo_uuid)` → check existing agents to avoid duplicates.
3. `get_automation_events(pipe_id)` → pick a valid `event_id` for the behavior trigger.
4. `get_automation_actions(pipe_id)` → find available action types for `actionsAttributes`.

### Behavior dict shape

```json
{
  "name": "When card is created: move to Doing",
  "event_id": "card_created",
  "actionParams": {
    "aiBehaviorParams": {
      "instruction": "Analyze the card and summarize key points.",
      "actionsAttributes": [
        {
          "name": "Move to Doing",
          "actionType": "move_card",
          "metadata": { "destinationPhaseId": "<phase_id>" }
        }
      ]
    }
  }
}
```

### Known `actionType` values

| `actionType` | Required `metadata` |
|---|---|
| `move_card` | `{ "destinationPhaseId": "<phase_id>" }` |
| `update_card` | `{ "pipeId": "<pipe_id>", "fieldsAttributes": [{ "fieldId": "...", "inputMode": "fill_with_ai", "value": "" }] }` |
| `create_card` | `{ "pipeId": "<pipe_id>", "fieldsAttributes": [...] }` |
| `create_connected_card` | `{ "pipeId": "<pipe_id>", "fieldsAttributes": [...] }` |
| `create_table_record` | `{ "tableId": "<table_id>", "fieldsAttributes": [...] }` (`pipeId` not required; MCP does not check table `fieldId` values against the pipe — use `get_table` / `get_table_record`.) |
| `send_email_template` | `{ "emailTemplateId": "<template_id>" }` (optional: `allowTemplateModifications` boolean; MCP does not verify that the template ID exists.) |
| `human_validation` | `{ "emails": ["<email>"], "title": "<task title>" }` (the API accepts either key alone and rejects empty `metadata`.) |
| `mcp_tool` | `{ "mcpServerId": "<server_id>", "toolName": "<tool>", "toolInputs": [...] }` (each input has `name` and `source`: `fixed_value` with `value`, or `card_field` with `fieldId`.) |

Optional inside `actionParams.aiBehaviorParams`:

- **`capabilitiesAttributes`** — list of capability entries, each exactly `{ "capabilityType": "<type>", "enabled": true|false }`. Both keys are required and no other keys are accepted; legacy shapes (bare string lists, `{ "type": ... }`) are rejected. Common `capabilityType` values: `advanced_ocr` (product name IDP / Intelligent Document Processing), `math_operations` (Calculations & Analysis), `web_search`, `web_scraping`, `max_effort`. `capabilityType` is not checked against a fixed set — any value passes through and the API validates the enum on write. Validation checks shape only, not plan/feature entitlement — a capability may still require organization-level enablement to take effect.
- **`providerId`** / **`systemProviderId`** — select the behavior's LLM provider; set at most one (reads resolve a single active provider). Discover IDs with `get_llm_providers` (see [LLM providers](llm-providers.md)): use `providerId` for a custom (`byom`) provider and `systemProviderId` for a Pipefy-managed (`system`) one. IDs are also visible in the organization's AI settings in the Pipefy UI.

### Optional `eventParams` (trigger filters)

| `event_id` | `eventParams` key | Purpose |
|---|---|---|
| `field_updated` | `triggerFieldIds` | Fire only when specific fields change |
| `card_moved` | `to_phase_id` | Fire only when card moves to a specific phase |
| `sla_based` | `kindOfSla` | Fire on one alert kind: `Late`, `Expired`, or `Overdue` |
| `card_left_phase` | `fromPhaseId` | Fire only when the card leaves a specific phase |
| `card_inbox_received_email` | `inPhaseId` | Fire only when the card is in a specific phase |
| `all_children_in_phase` | `to_phase_id` | A phase of the agent's pipe |
| `http_response_received` | `triggerAutomationId` | The traditional automation that sends the HTTP request |

`card_created` and `manually_triggered` take no `eventParams`. `scheduler` is in the `get_automation_events` catalog, but AI agents do not accept it: `create_ai_agent`, `update_ai_agent`, and `validate_ai_agent_behaviors` reject it before any API call.

For `all_children_in_phase`, use a phase from the agent's pipe. Read its phases with `get_pipe`. `validate_ai_agent_behaviors` rejects a phase outside that pipe.

For `field_updated`, keep the fields in `triggerFieldIds` out of the behavior's own outputs that write the same pipe: a field that both fires the behavior and is written back makes each run trigger the next, and the save is rejected with a `RECORD_NOT_SAVED` loop error whatever the `inputMode` — a static value does not break the loop. The fix is a different trigger or output field so the two no longer overlap. `validate_ai_agent_behaviors` reports the overlap for a `fill_with_ai` output, matching a field written as a slug on one side against the same field written as an internal id on the other. Only outputs in the agent's own pipe count: an output written into another pipe (`metadata.pipeId`) or a database table (`create_table_record`) cannot retrigger this pipe, so it is not reported.

### AI Agent read & delete

Use `get_ai_agents` with the pipe's `uuid` (same as `repo_uuid`) before `create_ai_agent` to avoid duplicates.

| Tool | Read-only | Role |
|------|-----------|------|
| `get_ai_agent` | Yes | Loads one agent by UUID: name, instruction, behaviors. |
| `get_ai_agents` | Yes | Lists agents for a pipe (`repo_uuid` = pipe UUID). |
| `validate_ai_agent_behaviors` | Yes | Dry-runs behaviors against a pipe (fields, phases, relations); use before create/update. Holds the same 1-5 behavior bound the saves enforce, so a list length they would reject does not pass here. |
| `delete_ai_agent` | No | Permanently deletes an agent (`destructiveHint=True`; [two-step](cross-cutting.md#destructive-operations) with `confirmation_token`). |

---

## Execution logs & usage

For **AI agent run history**, **traditional automation logs**, **org-level usage**, and **credit / export** tooling, use the observability tools. See [Observability](observability.md) for how `repo_uuid`, `repo_id`, and `automation_id` differ and for recommended call order (`get_automation_logs_by_repo` vs `get_automation_logs`).
