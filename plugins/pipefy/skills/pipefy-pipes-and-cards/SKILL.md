---
name: pipefy-pipes-and-cards
description: >
  Use this skill when the user wants to read, create, update, or delete
  pipes, phases, phase fields, labels, cards, comments, or field conditions,
  or to tag a pipe.
  Use the
  seed-pipe-across-phases workflow when populating empty phases for demos or QA.
tags: [pipefy, pipes, cards, phases, fields, labels, comments, field-conditions]
---

# Pipes & Cards

Read only the reference for your active surface: [MCP](references/mcp.md) or [CLI](references/cli.md). The workflows below use shared operation names and arguments.

Read, create, update, and delete pipes, phases, phase fields, labels, cards, attachments, and field conditions.

---

## Cross-cutting patterns

- **Field types** for `create_phase_field` are the API's `FieldTypeId` enum values (lower case, e.g. `short_text`, not `SHORT_TEXT`). The tool's input schema lists them.

- **Phase connections.** A card moves only to a phase that its current phase connects to. A move rule in an automation or an AI agent has the same limit. `create_phase`, and `create_pipe` with `phases`, connect each new phase to the phases beside it. A new connection applies at once to every card in the source phase. Add only the connections that the user or the specification asks for, with `add_phase_move_targets`. If neither names the phases to connect, ask the user. The tool keeps the current connections. It does not remove a connection. Ask a pipe admin to remove it in the Pipefy UI. The API has no atomic add. Send all new destinations of one phase in one call. If you need more than one call on the same phase, wait for each call to finish before you start the next one. Call `get_phase_allowed_move_targets` before moves.
- **Verify-after-write.** After create/update, re-read with the matching get tool (`get_pipe`, `get_card`, `get_phase_fields`, etc.) before reporting success. Do not treat the write response alone as proof.

---

## Pipe operations

| Operation | Read-only | Purpose |
| ------------ | ----------- | --------- |
| `get_pipe` | Yes | Fetch pipe metadata including phases and fields. |
| `search_pipes` | Yes | Search by name pattern. |
| `create_pipe` | No | Create a new pipe in the org, with its phases, start form fields and labels. |
| `update_pipe` | No | Rename or change pipe settings. |
| `delete_pipe` | No | **Destructive; review and approve first.** |
| `clone_pipe` | No | Clone an existing pipe. |
| `get_pipe_members` | Yes | List members of a pipe. |

### Steps — create a pipe with phases

1. **Create the pipe with its phases and start form fields in one call.** Pass the phases in order, mark the final one `done`, and give each a name no other phase in the pipe has.

   `create_pipe name="Customer Onboarding" organization_id=300123456 phases=[{"name": "Kickoff"}, {"name": "Setup"}, {"name": "Live", "done": true}] start_form_fields=[{"label": "Customer name", "type_id": "short_text", "required": true}]`

   With `phases`, the pipe gets exactly those phases, in that order, instead of Inbox, Doing and Done, and each phase is connected to the phases beside it so cards can move between them. Without `phases`, the pipe keeps Inbox, Doing and Done. Pass `labels` (`name` and a hex `color`) in the same call when the process needs them. Do not create the pipe first and then rename or add phases.

   The result lists the new phases, start form fields and labels with their ids. Use those ids in the next calls.

   When the call fails with `PIPE_PHASE_SETUP_FAILED`, the pipe exists but its phases are incomplete: `error.details` holds `pipe_id` and the phases created so far. Read the pipe with `get_pipe`, then add the missing phases with `create_phase`, or delete the pipe. `delete_pipe` is destructive; review and approve first.

2. **Add fields to the other phases** with `create_phase_field`, using the phase ids from the result.

3. Call `get_pipe` and confirm the phases and fields.

### Steps — add a phase to an existing pipe

Call `create_phase` with an `index`. `index` is a float sort key: a value between two existing keys inserts between those phases. Equal keys have no fixed order; use a key no other phase has. The default Inbox, Doing and Done keys are 1, 2 and 3, and 0 omits the phase from `get_pipe` phases. `get_pipe` returns each key as `phases[].index`, in ascending order. Between 2 and 3, use two decimal places (`2.01`, `2.02`, ..., `2.99`): `2.10` is the same float as `2.1`, so the tenth value ties with the first. Call `get_pipe` and confirm the phase names are in the intended order. The new phase is connected to the phases beside it; call `get_phase_allowed_move_targets` on it and on its neighbors to check the connections.

---

## Phase operations

| Operation | Read-only | Purpose |
| ------------ | ----------- | --------- |
| `get_pipe` | Yes | Read phase metadata from the pipe response. |
| `create_phase` | No | Add a phase to a pipe. |
| `update_phase` | No | Rename, set the done flag. `update_phase` has no index field. To move a phase that has no cards, delete it and create it again with the sort key. |
| `delete_phase` | No | **Destructive; review and approve first.** |
| `get_phase_allowed_move_targets` | Yes | Valid destination phases before `move_card_to_phase`. |
| `add_phase_move_targets` | No | Add destination phases to a phase. It does not remove a connection. Ask a pipe admin to remove it in the Pipefy UI. |
| `get_phase_cards_count` | Yes | Native per-phase card count via `get_phase`. |
| `get_phase_cards` | Yes | Paginated cards in a phase. |

---

## Seed pipe across phases

Use this workflow to place at least one card in each workflow phase (demos, QA checklists, chaos pipes) **without** `execute_graphql`. The phases must be connected. `get_phase_allowed_move_targets` shows the connections, and `add_phase_move_targets` adds a missing one.

### Tools needed

| Operation | Read-only |
| ------------ | ----------- |
| `get_pipe` | Yes |
| `get_phase_cards_count` | Yes |
| `create_card` | No |
| `get_phase_cards` | Yes |
| `get_phase_allowed_move_targets` | Yes |
| `move_card_to_phase` | No |

Before `move_card_to_phase`, call `get_phase_allowed_move_targets`. Required empty fields may prevent a move. When Pipefy refuses a move, the MCP tool and the CLI return `success: false` with the API's message, `current_phase`, `valid_destinations` and `required_fields` (the required fields of that phase that are empty on the card), and the SDK raises `PhaseTransitionError` with the same attributes. If `valid_destinations` includes the requested phase, the move failed for another reason, usually `required_fields`: fix that and retry the same move. Suggest another route only when `valid_destinations` rules out the requested phase. If `valid_destinations` is `null`, read the connections with `get_phase_allowed_move_targets` first. `hidden_by_condition: true` means a field condition can hide the field (the SDK reads the rules of the card's current phase and of the pipe's start form, where Pipefy stores a rule created for a phase); it does not check whether that rule applies to this card, so the field may be visible. `required_fields` can list a field that the move does not need, when a rule hides it on this card; the API's message names only the fields that block the move. `false` means no such rule was found, and `null` means the check did not run. Reaching a phase several connections away takes one move per connection, and each move can run automations or stop on required fields. Confirm such a route with the user before you run it.

### Steps

1. **Load phase IDs** — `get_pipe(pipe_id)` → collect `phases[].id` for workflow phases. Omit `phase_id` on `create_card` for start-form intake.

   `get_pipe pipe_id="301234567"`

2. **Find empty phases** — for each candidate `phase_id`, call `get_phase_cards_count`. Target phases where `cards_count` is 0 (if the start form shows 0 but you suspect cards, call `get_phase_cards` before creating duplicates).

   `get_phase_cards_count phase_id="341234567"`

3. **Create cards in empty phases** — loop `create_card` with `phase_id`. Send only keys from `get_phase_fields(phase_id)` and `get_start_form_fields(pipe_id)` in `fields`.

   ```
   create_card pipe_id="301234567" phase_id="341234567" title="Seeded" fields={}
   ```

4. **Verify inventory** — `get_phase_cards(phase_id, first=50)` and confirm expected card IDs/titles.

5. **Before moves** — on the card's current phase, `get_phase_allowed_move_targets` then `move_card_to_phase` only to an `allowed_phases[].id`.

   `get_phase_allowed_move_targets phase_id="<current_phase_id>"`

### Success criteria

- Every targeted phase reports `cards_count >= 1` (or `get_phase_cards` lists the seeded cards).
- Moves use only phases returned in `allowed_phases`.

### Failure modes

- **Empty `allowed_phases`:** the phase has no outgoing connections. Ask the user which phases to connect, unless the user or the specification already names them. Add those connections with `add_phase_move_targets`.
- **Unexpected empty count:** use `get_phase_cards` to list cards before creating duplicates.

---

## Phase field operations

| Operation | Read-only | Purpose |
| ------------ | ----------- | --------- |
| `get_phase_fields` | Yes | List fields on a phase. |
| `get_start_form_fields` | Yes | List start-form fields for card creation. |
| `create_phase_field` | No | Add field to a phase. |
| `update_phase_field` | No | Rename, reorder, change required flag. |
| `delete_phase_field` | No | **Destructive; review and approve first.** |

**Field types:** `field_type` takes a `FieldTypeId` value, which the `create_phase_field` input schema lists (or `introspect_type type_name="FieldTypeId"`). Set `options` for select, radio, and checklist types. A `connector` field also needs `connectedRepoId`, a pipe id or a table id, as an extra input key: a keyword argument in the SDK, `extra_input` on MCP, `--extra` on the CLI.

---

## Card operations

| Operation | Read-only | Purpose |
| ------------ | ----------- | --------- |
| `get_card` | Yes | Title, phase, pipe, optional fields. Does not return labels or assignees. |
| `get_cards` | Yes | Paginated card list by pipe. |
| `get_records` | Yes | List, count and filter the cards of a pipe by dates, phase, labels, assignees, creator, title or custom fields; exact `totalCount`. |
| `find_cards` | Yes | Filter by a single field value. |
| `create_card` | No | Default: start form. Optional `phase_id` creates in that phase. |
| `fill_card_phase_fields` | No | Fill phase fields; filters to editable IDs. |
| `update_card` | No | Update title, assignees, labels, due date, or fields. For list-valued **fields** (connections, attachments, checklists), prefer `field_updates` with `operation` ADD/REMOVE. Pipe labels and assignees are card attributes (`label_ids` / `assignee_ids`, replace-all), not fields — see Label operations. If `field_updates` is set, attribute args are discarded. For connectors, send related **card ids**. |
| `update_card_field` | No | Single-field `updateCardField`; list-valued fields are **replace-all**. For connectors, values are related **card ids** (not display titles). Do not rebuild from `get_card` `value` (titles only); read ids via `get_card_relations`. Prefer `update_card` + ADD/REMOVE for fields. Pipe labels use `label_ids`, not this tool. |
| `move_card_to_phase` | No | Call `get_phase_allowed_move_targets` first; required empty fields may block the move. A refused move reports `valid_destinations` and `required_fields` (SDK: `PhaseTransitionError`). |
| `delete_card` | No | **Destructive; review and approve first.** |
| `add_card_comment` | No | Add a text comment to a card. |
| `update_comment` | No | Update an existing card comment. |
| `delete_comment` | No | **Destructive; review and approve first.** |

### Steps — create a card

1. **Get start form fields** (required — never skip):

   `get_start_form_fields pipe_id=301234567`

2. **Create the card with fields:**

   ```
   create_card pipe_id=301234567 title="My Card" fields={"field_slug":"value"}
   ```

3. **Report result** with card ID and link: `https://app.pipefy.com/open-cards/<CARD_ID>`

### Count and filter cards

`get_records` answers "how many" in one call: set `first=1` and read `records.totalCount`, not the length of a page. A count per group (per assignee, per label) is one call per group.
In `where` and `order_by`, `field` must be the custom field uuid from `get_phase_fields` (for a start-form field, `get_start_form_fields` or `get_pipe` → `start_form_fields` returns it too); a slug is rejected.
Dates are ISO 8601: date-time attributes such as `CREATED_AT` and `FINISHED_AT` take an offset, but a `date` custom field takes the bare date (`"2026-07-03"`), because a non-UTC offset makes `eq` return 0 and shifts a `between` window. `between` takes `{"min": ..., "max": ...}`.
`like` and `ilike` both ignore case and match each word of the value as a substring, in any order: `%` and `_` are literal, so `ilike: "acme"`, not `"%acme%"`. To find a card by id, use `where={"attribute": "ID", "eq": "<id>"}`.
With `where` or `search_term`, pages stop at 10,000 cards.
To list every card, page with `after` set to the previous `pageInfo.endCursor` until `hasNextPage` is false, and check that the rows add up to `totalCount`.

```
get_records pipe_id=67890 where={"attribute":"FINISHED_AT","between":{"min":"2026-01-01T00:00:00-03:00","max":"2026-01-31T23:59:59-03:00"}}
```

### Pagination for get_cards

```
get_cards pipe_id=301234567 first=50 after=<endCursor>
```

Read `pageInfo.hasNextPage` and `pageInfo.endCursor` from the response; set `after=<endCursor>` for the next page.

---

## Label operations

| Operation | Read-only | Purpose |
| ------------ | ----------- | --------- |
| `get_pipe` | Yes | List pipe labels from `labels` in the pipe response. |
| `create_label` | No | Create a label with a color. |
| `update_label` | No | Rename or recolor. |
| `delete_label` | No | **Destructive; review and approve first.** |

These tools manage label definitions on the pipe. Applying a pipe label to a card is `update_card(label_ids=[...])`, which **replaces** the card's whole label list: include every id that should remain; do not send only the new one. `get_card` does not return labels — read current ids via `execute_graphql` (`card(id: ...) { labels { id } }`), merge, then write. `field_updates` with `operation` ADD/REMOVE is for list-valued **fields**, not for card-attribute labels. When the user wants a label applied **automatically** ("mark it late when it goes past the due date"), stop and read `pipefy-automations` (applying a label has no automation action): no automation action does it, and driving `update_card` over a set of cards makes the agent the runtime instead of the process.

---

## Tag operations

Organization tags mark a whole pipe or database table. A label marks a card. Each tag belongs to a tag category of the organization.

| Operation | Read-only | Purpose |
| ------------ | ----------- | --------- |
| `get_tags` | Yes | List the tags of an organization by category, with the UUID of each tag. |
| `get_resource_tags` | Yes | List every tag of the organization for one pipe. The tags on the pipe have `onResource: true`. |
| `create_tag` | No | Create a tag in the organization. |
| `update_tag` | No | Change the name, description, category, or member visibility of a tag. |
| `update_resource_tags` | No | Add tags to a pipe or remove tags from it. Use `add` or `remove` for `operation`. |

Address a pipe with `resource_type="pipe"` and its UUID: the `uuid` field of `get_pipe`, not the numeric `id`. Tag UUIDs come from `get_tags`.

Operation: `update_resource_tags(resource_type="pipe", resource_uuid="<pipe_uuid>", operation="add", tag_uuids=["<tag_uuid>"])`

In the SDK, put `resource_type` and `resource_uuid` under `resource` for `ResourceTagsChange.model_validate()`.

`add` and `remove` change only the tags in `tag_uuids`. Other tags stay on the pipe. `remove` keeps the tag in the organization. In the result, `tags` lists the tags that the call added or removed. Read `get_resource_tags` to see which tags remain on the pipe.

No operation deletes a tag or creates a tag category. Before `create_tag`, look in `get_tags` for a tag with the same name. If `create_tag` fails with code `TAG_CATEGORY_MISMATCH`, the API created the tag in another category. Do not create the tag again: change its category with `update_tag`. The API can return `Permission denied` to a caller that has no role on the pipe, also when the caller is an organization admin.

---

## Field condition operations

| Operation | Purpose |
| ------------ | --------- |
| `get_field_conditions` | List all field conditions on a phase. |
| `get_field_condition` | Load one field condition by ID. |
| `create_field_condition` | Create show/hide rule. Read the rule back before reporting success. Pipefy can store it on the pipe's start form (see Failure modes). |
| `update_field_condition` | Update condition action or rule. |
| `delete_field_condition` | **Destructive; review and approve first.** |

Do not hide a required field; clear `required` first.

Use the field `internal_id` in `field_address`. Pipefy saves a field slug there without an error. Then a move fails for each card of the pipe that has an empty required field in its phase.

---

## Success criteria

- Pipe and phases visible in Pipefy UI.
- `get_pipe` returns the new pipe ID and phases.
- Cards created via `create_card` appear in the pipe's first phase.

## Failure modes

- **Field condition on another phase:** after `create_field_condition`, read the rule back with `get_field_condition` and its id. Pipefy can store a field condition on the pipe's start form instead of the requested phase. `startFormPhaseId` from `get_pipe` names that phase. A rule on the requested phase or on that start form is in place. Do not delete it or create it again. If the rule is on any other phase, delete it before you create it again. If the read finds no rule, report the failure. Do not blind-retry create on the same requested phase.
- **`create_card` fails with missing required fields:** call `get_start_form_fields` first to discover required `field_id` values.
- **`create_card` / write reports failure (empty or unclear message):** do not blind-retry. Re-read `get_cards` / `get_phase_cards_count` (or pipe `cards_count`) before any retry — see `pipefy-api-fallback` (ambiguous write failure re read before retry).
- **`update_card` / `fill_card_phase_fields` report a partial write:** part of the batch was written and part was rejected. The MCP tools return `CARD_UPDATE_PARTIALLY_APPLIED` with `applied_field_ids`, `rejected_fields` and `verified`. The CLI exits 1 in text and `--json` alike. Its message on stderr names the rejected fields, and the written fields when the re-read ran. Do not resend the whole `field_updates` list: on `operation` ADD that appends the applied values twice. Retry only the rejected entries, each of which carries the API's own message. `applied_field_ids` is confirmed by a re-read of the card; when `verified` is `false` that read did not run, so retry only the rejected fields and do not resend an ADD for any other requested id.
- **Connections missing after a connector field update:** `update_card_field` is replace-all — writing one related card id drops the rest (same replace-all applies to other list-valued fields: attachments, checklists). Prefer `update_card` with `operation` ADD/REMOVE and related **card ids**. Do not rebuild a full list from `get_card` `value` (display titles only); for REMOVE or a safe full rewrite, get current related-card ids from `get_card_relations` (or GraphQL `array_value`). For *writes* via a pipe relation (not a connector field), use `create_card_relation` / `delete_card_relation` — see `pipefy-relations`. Pipe labels and assignees are not fields: use `update_card(label_ids=)` / `assignee_ids` (replace-all); `field_updates` ADD cannot address them.
- **`create_phase_field` rejects type** (`Field type not found with id: ...`): use a `FieldTypeId` value, in lower case (`short_text`, not `SHORT_TEXT`). `introspect_type type_name="FieldTypeId"` lists them.

## See also

- `pipefy-relations` — link pipes and cards across workflows.
- `pipefy-automations` — add automation rules to a pipe.
- `pipefy-introspection` — discover field types and mutation signatures.
- [docs/mcp/tools/identifiers.md#field-references-slug-vs-internal_id](https://github.com/pipefy/ai-toolkit/blob/main/docs/mcp/tools/identifiers.md#field-references-slug-vs-internal_id) — canonical map of which tool/argument expects slug vs `internal_id` vs uuid vs numeric id (e.g. `update_card_field` uses a field slug).
