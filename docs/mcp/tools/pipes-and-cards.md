# Pipes & Cards

Read, create, update, and delete pipes, phases, phase fields, labels, cards, and field conditions. **43 tools.** (Card-to-card relation tools `get_card_relations` / `delete_card_relation` / `create_card_relation` are documented in [Connections & Relations](relations.md).)

## Cross-cutting patterns

- **Field types** for `create_phase_field` are the API's `FieldTypeId` enum values (lower case, e.g. `short_text`). The tool's input schema lists them, and other strings pass through for the API to validate. A `connector` field also needs `extra_input.connectedRepoId`: a pipe id, or a table id.
- Successful mutations return a structured `result` (GraphQL payload).
- Most write tools support optional `debug=true` on errors (GraphQL codes + `correlation_id`).
- `extra_input` merges extra API keys (camelCase); keys that would duplicate primary arguments are ignored.
- **Destructive deletes** (`delete_pipe`, `delete_card`, and the other deletes in this guide) follow [Destructive operations](cross-cutting.md#destructive-operations): echo `confirmation_token` from the preview with `confirm=true`.

### Pipefy IDs (type safety)

Which **form** each tool wants (slug vs `internal_id` vs uuid vs numeric id) is the canonical [Identifiers map](identifiers.md#field-references-slug-vs-internal_id); this section covers string-vs-int type safety and coercion.

Pipefy’s GraphQL API uses **string** IDs for pipes, phases, cards, and most other nodes.

- **Prefer string arguments** when calling tools (e.g. `card_id: "1312345678"`, `pipe_id: "301234567"`). This matches API responses (`get_pipe`, `get_card`, `create_card`, etc.).
- **Integer JSON values** (e.g. `1312345678` without quotes) are still accepted on many tools: they are **coerced to strings** before variables are sent to GraphQL, so behavior matches the API.
- **Validation:** empty strings, whitespace-only IDs, and non-positive numeric IDs are rejected with a clear tool error (no spurious `ValueError` from type mixing).
- **`delete_card`:** `card_id` follows the same rule — use a **string** (recommended) or a positive integer; the tool normalizes to a string for `getCard` / `deleteCard`. On success, `card_id` in the payload is a **string**.

---

## Pipe reads

| Tool | Role |
|------|------|
| `get_pipe` | Load pipe metadata (phases, fields, settings). Workflow `phases[]` include `index`, `cards_count` and `done`; start-form intake is via `start_form_fields` (start form is not in `phases[]`). |
| `get_start_form_fields` | Start-form fields for a pipe, each with its `id` (slug), `internal_id` and `uuid`. |
| `get_phase_fields` | Fields for a phase — each includes `id`, `internal_id`, `uuid`. |
| `get_pipe_members` | List pipe members. |
| `get_labels` | List labels configured on the pipe (`id`, `name`). |
| `search_pipes` | Search pipes by name. |
| `get_phase_cards_count` | Native `Phase.cards_count` for one phase (fast scalar). Start-form count may be **0** while cards exist — pair with `get_phase_cards`. |
| `get_phase_cards` | Paginated cards in a phase (`Phase.cards`). Prefer over `get_cards` for phase-local inventory. |

## Card reads

| Tool | Role |
|------|------|
| `get_cards` | List cards in a pipe. Use `include_fields` for custom field name/value on each card. |
| `get_records` | List, count and filter the cards of a pipe on the server: `where` filters by dates, phase, labels, assignees, creator, title and custom fields (`field`, in `where` and `order_by`, takes the field uuid; `like`/`ilike` ignore case and match each word of the value, in any order, with no wildcards; a `date` field takes the bare date), `totalCount` is exact, and pages hold up to 50 cards. |
| `get_card` | Load a single card by ID (title, phase, pipe; not labels or assignees). |
| `find_cards` | Search cards by title or field values. |

## Pipe building (structure & labels)

| Group | Tools | Notes |
|-------|-------|-------|
| Pipe | `create_pipe`, `update_pipe`, `delete_pipe`, `clone_pipe` | `create_pipe` takes optional `phases`, `start_form_fields` and `labels`. With `phases`, the pipe gets exactly those phases, in order, each connected to the phases beside it, instead of Inbox, Doing and Done; the result lists the new phases, start form fields and labels with their ids. A failure after the pipe exists returns `PIPE_PHASE_SETUP_FAILED` with `pipe_id` and the phases created so far in `error.details`. `delete_pipe`: [two-step](cross-cutting.md#destructive-operations) with `confirmation_token`. |
| Phase | `create_phase`, `update_phase`, `delete_phase` | `index` is a float sort key: a value between two existing keys inserts between those phases. Equal keys have no fixed order; use a key no other phase has. A new pipe's Inbox, Doing and Done keys are 1, 2 and 3, and 0 omits the phase from `get_pipe` phases. `get_pipe` returns each key as `phases[].index`, in ascending order. `update_phase` has no index field. To move a phase that has no cards, delete it and create it again with the sort key. `delete_phase`: [two-step](cross-cutting.md#destructive-operations) with `confirmation_token`. |
| Phase transitions | `get_phase_allowed_move_targets`, `add_phase_move_targets` | `get_phase_allowed_move_targets` is read-only and mirrors **Phase → Connections** (`cards_can_be_moved_to_phases`). Call it before `move_card_to_phase`. `create_phase`, and `create_pipe` with `phases`, connect each new phase to the phases beside it. `add_phase_move_targets` adds other connections and keeps the current ones. It does not remove a connection. Ask a pipe admin to remove it in the Pipefy UI. |
| Phase field | `create_phase_field`, `update_phase_field`, `delete_phase_field` | `field_type` maps to API `type`; `field_id` may be a slug or numeric ID. |
| Label | `create_label`, `update_label`, `delete_label` | `color` must be a hex string (e.g. `#FF0000`), not a name. |

## Cards (lifecycle & comments)

| Tool | Role |
|------|------|
| `create_card` | Create a card in the start form (default) or in a specific phase via optional `phase_id`; may use elicitation to ask the user for required fields mid-call. |
| `fill_card_phase_fields` | Fill phase-specific fields on a card; may use elicitation when available. |
| `add_card_comment` | Add a comment to a card. |
| `update_comment` | Update an existing comment. |
| `delete_comment` | Delete a comment ([two-step](cross-cutting.md#destructive-operations) with `confirmation_token`; `destructiveHint=True`). |
| `move_card_to_phase` | Move card to another phase. When Pipefy refuses the move, returns `success: false` with the API's message in `error`, `current_phase`, `valid_destinations` (the phases the card can move to from there) and `required_fields` (the required fields of that phase that are empty on the card, each with `id`, `label` and `hidden_by_condition`). `current_phase`, `valid_destinations`, `required_fields` and `hidden_by_condition` are `null` when they could not be read. `hidden_by_condition: true` means a field condition can hide the field (the SDK reads the rules of the card's current phase and of the pipe's start form, where Pipefy stores a rule created for a phase); it does not check whether that rule applies to this card, so the field may be visible. `required_fields` can list a field that the move does not need, when a rule hides it on this card; the API's message names only the fields that block the move. `false` means no such rule was found, and `null` means the check did not run. If `valid_destinations` includes the requested phase, the move failed for another reason, usually `required_fields`: fix that and retry the same move. Suggest another route only when `valid_destinations` rules out the requested phase. If `valid_destinations` is `null`, read the connections with `get_phase_allowed_move_targets` first. A phase several connections away takes one move per connection. |
| `update_card_field` | Single-field update (`updateCardField`). |
| `update_card` | Metadata (title, assignees, labels, due date) **or** custom fields via `field_updates` (the two modes are exclusive). |
| `delete_card` | [Two-step](cross-cutting.md#destructive-operations) with `confirmation_token`. `card_id` is a **string** in the API; pass `"…"` or a coerced positive integer (see [Pipefy IDs](#pipefy-ids-type-safety)). |
| `upload_attachment_to_card` | Presigned URL + S3 PUT + `updateCardField` for **attachment** fields. **One file per call**: to attach multiple files, call the tool once per file. Provide **exactly one source**: `file_path` (a local filesystem path the MCP server reads; supports `~` expansion; local profile only) or `file_url` (an HTTPS URL the server downloads under an SSRF guard — http only if the deployment enables insecure URLs; works on any profile). On the hosted server `file_path` is rejected — pass `file_url`. `file_name` is inferred from the source basename when omitted (supply it explicitly when a URL has none); optional `content_type` is inferred from `file_name`. Either source is rejected above **100 MiB** before the presigned request. **`field_id` must be the field slug** (e.g. `document_upload`), not the uuid: using the uuid returns `RESOURCE_NOT_FOUND`. |
| `create_attachment_presigned_url` | Mints an S3 upload target (`upload_url`, `storage_path` object key, `expires_in_seconds`) for an org + `file_name`, **without transferring bytes** — for attaching a file the server can't read (a local file on the hosted profile, or bytes too large to inline). The client PUTs the file to `upload_url` within the expiry, then sets an attachment field to `[storage_path]` via `update_card_field` / `set_table_record_field_value` (store the key, never the url). Remote-safe. |

**Choosing card updates:** `update_card` + `field_updates` = several custom fields at once (prefer `operation` ADD/REMOVE for list-valued fields: connections, attachments, checklists). Pipe labels and assignees are card attributes (`label_ids` / `assignee_ids`, replace-all), not fields — `field_updates` cannot address them. `update_card_field` = one field, full replacement of the entire list — for connectors that means related-card **ids**; `get_card` field `value` is display titles only, so do not rebuild from it (read ids via `get_card_relations`, or GraphQL `array_value`). `update_card` with attribute args = metadata. The two modes are exclusive: if `field_updates` is present, `title` / `assignee_ids` / `label_ids` / `due_date` are discarded.

### Partial writes in `update_card` field mode

`updateFieldsValues` validates each entry in `field_updates` on its own and reports one `success` flag for the whole batch, so a batch with one bad entry can come back `success: false` with the other entries already written. Retrying the whole batch is the wrong recovery: on `operation: "ADD"` it appends the applied values a second time.

When any entry is rejected, `update_card` and `fill_card_phase_fields` return:

| Key | Meaning |
| --- | --- |
| `error.code` | `CARD_UPDATE_PARTIALLY_APPLIED` |
| `applied_field_ids` | Requested field ids confirmed written |
| `rejected_fields` | `{field_id, message}` per rejected entry, carrying the API's own text |
| `verified` | Whether the confirming read ran |
| `skipped_field_ids` | `fill_card_phase_fields` only, when present: keys that were not sent because the phase does not expose them as editable |

`applied_field_ids` comes from re-reading the card, not from the mutation's `updatedNode`: that block has been observed omitting a field whose value a follow-up read showed had persisted, so it cannot be used to decide what landed. When `verified` is `false` the re-read did not run, `applied_field_ids` is empty for lack of evidence rather than because nothing was written; retry only the rejected fields and do not resend an ADD operation for any other requested id.

Retry only the entries named in `rejected_fields`.

`update_card` in attribute mode (`title`, `assignee_ids`, `label_ids`, `due_date`) uses `updateCard`, whose payload has no `userErrors` field, so it has no partial-failure case.

### Headless / agent clients

When elicitation is unavailable, `create_card` and `fill_card_phase_fields` still work but behave differently. That covers agents, CLIs, and SDK consumers, and also **the hosted server**, which serves `json_response=True` and so has no server-to-client back channel at any protocol revision:

1. The tool fetches the start-form or phase field definitions internally.
2. For `create_card`, provided `fields` are **filtered to editable field IDs only** — keys that do not match an editable field are silently discarded (no error). The filtered dict is sent directly to the Pipefy API.
3. For `fill_card_phase_fields`, keys the phase does not expose as editable are returned in `skipped_field_ids`. When nothing survives the filter, nothing is written.

Agents should discover fields first and pass all required values explicitly:

```
get_start_form_fields(pipe_id)   → learn field IDs, types, required flag
create_card(pipe_id, fields={…}) → supply every required field ID

get_pipe(pipe_id)                → phases[].id / cards_count for workflow inventory
create_card(
  pipe_id,
  phase_id="341234567",
  skip_elicitation=true,
  title="Seeded card",
  fields={…},
)                                → card created in that phase (fields via get_phase_fields + get_start_form_fields)

get_phase_fields(phase_id)                     → learn phase field IDs
fill_card_phase_fields(card_id, phase_id, fields={…}) → supply values
pipefy card fill <card_id> --phase <phase_id> --fields '{"…"}'  → CLI equivalent (non-interactive)
```

With `phase_id`, interactive clients may still elicit start-form fields when elicitation is supported; set `skip_elicitation=true` for agent workflows. When `fields` is non-empty, keys are filtered against both `get_phase_fields(phase_id)` and `get_start_form_fields(pipe_id)` so pipes that still require start-form values on `CreateCardInput` receive them alongside phase fields. Optional `title` is sent on `CreateCardInput` (no separate `update_card` on the happy path).

### `get_pipe` inventory fields

MCP tool results use the standard envelope; inventory fields live under the `pipe` object:

| JSON path | Meaning |
|-----------|---------|
| `pipe.start_form_fields` | Start-form field definitions (intake), each with `id` (slug), `internal_id` and `uuid` |
| `pipe.phases[].id` | Workflow phase IDs (start form excluded) |
| `pipe.phases[].name` | Phase display name |
| `pipe.phases[].index` | Float sort key; `phases[]` is in ascending key order (see `create_phase`) |
| `pipe.phases[].cards_count` | Native card count for that workflow phase |
| `pipe.phases[].done` | `true` when the phase is final. `create_phase` and `update_phase` set it |
| `pipe.phases[].fields` | That phase's fields, each with `id` (slug), `internal_id`, `label` and `type`. A slug keeps the name the field was created with, so match a field by its `label` |

CLI `pipefy pipe get <pipe_id> --json` returns the same GraphQL shape.

### Phase inventory (`get_phase_cards_count` / `get_phase_cards`)

Use these when you need per-phase totals or card lists without pipe-wide `CardSearch`:

| Tool | CLI | When to use |
|------|-----|-------------|
| `get_phase_cards_count` | `pipefy phase count <phase_id>` | Quick scalar; empty phases for seeding. |
| `get_phase_cards` | `pipefy phase cards <phase_id> --first 50 --after <cursor>` | Verify cards after create/move; paginate with `pageInfo.endCursor`. |

Discovery path: `get_pipe(pipe_id)` → `phases[].id` for workflow phases; omit `phase_id` on `create_card` for start-form intake.

```
get_phase_cards_count(phase_id="341234567")
get_phase_cards(phase_id="341234567", first=50, include_fields=true)
```

### Phase transitions (`get_phase_allowed_move_targets`, `add_phase_move_targets`)

A card moves only to a phase that its current phase connects to. Move rules in automations and AI agents have the same limit.

1. Resolve source phase: `get_card(card_id).current_phase.id` (or known `phase_id` before move).
2. `get_phase_allowed_move_targets(phase_id=<source>)` → `allowed_phases` (`{id, name}`).
3. `move_card_to_phase(card_id, destination_phase_id=<allowed id>)`.

To add a connection, call `add_phase_move_targets(phase_id=<source>, target_phase_ids=[<destination>])`. The API replaces the whole list on each write. The tool therefore reads the current connections, writes them with the new ones through `updatePhaseJumps`, and reads the list back. When every id is already connected, the tool makes no write and returns the list that it read. It does not remove a connection. Ask a pipe admin to remove it in the Pipefy UI. The write changes only the connections, not the phase name. A connection goes one way, from the source phase to the destination. Each destination must be a phase of the same pipe. The source phase and the start form phase are not valid destinations. Pipefy rejects the source phase with `RECORD_INVALID`. It rejects the start form phase or a phase of another pipe with `INVALID_INPUT` and names the id in the message. A rejected call saves no change. The result holds the list that the tool reads back after the write, in the shape of `get_phase_allowed_move_targets`.

The API has no atomic add. Two additions on the same phase can read the same list, and the later write removes the destination that the other one saved. A new connection applies to every card in the source phase, so add only the connections that the user or the process design asks for. Send all new destinations of one phase in one call. If you need more than one call on the same phase, wait for each call to finish before you start the next one. The read-back returns the saved state at that moment. It does not stop a later write by another client, such as the Pipefy UI.

CLI: `pipefy phase targets <phase_id> --json` lists the connections. `--add <id>` adds a destination. The option is repeatable.

Empty `allowed_phases` means the phase has no outgoing connections.

## Field condition tools

Five tools read and configure conditional visibility on phase fields.

| Tool | Read-only | Role |
|------|-----------|------|
| `get_field_conditions` | Yes | Lists conditions for a phase (expressions, actions). |
| `get_field_condition` | Yes | Loads one condition by ID. |
| `create_field_condition` | No | Creates a rule: `phase_id`, `condition` (dict), `actions` (list of dicts), optional `extra_input`. Re-reads after create: `verified: true` when the rule exists on the requested phase; missing/wrong phase → `success: false` with codes `FIELD_CONDITION_NOT_PERSISTED` / `FIELD_CONDITION_WRONG_PHASE` and `error.details` (`condition_id`, `phase_id`, optional `actual_phase_id`). Pipefy can store the rule on the pipe's start form, and the tool then returns `FIELD_CONDITION_WRONG_PHASE`. If the stored phase is the start form phase of the same pipe, the rule exists. Do not delete it or create it again. For a rule on any other phase, two-step delete (`confirmation_token`) before recreating. If verify reads are inconclusive, may return success with a warning (verification unavailable). Rejects `hide`/`hidden` on a `required=true` field before the mutation (matches `internal_id`, `id`, or `uuid`). |
| `update_field_condition` | No | Patches an existing rule: `condition_id` and at least one of `condition`, `actions`, or `extra_input`. `actions` must be top-level (`actions` in `extra_input` → `INVALID_ARGUMENTS`). When top-level `actions` is provided, rejects `hide`/`hidden` on a `required=true` field before the mutation (best-effort if phase fields cannot be loaded). |
| `delete_field_condition` | No | Deletes a rule (`destructiveHint=True`; [two-step](cross-cutting.md#destructive-operations) with `confirmation_token`). |

- `create_field_condition` maps to `createFieldConditionInput`: `phase_id`, `condition`, `actions`.
- Action entries use `phaseFieldId` with the target field's `internal_id` from `get_phase_fields` (not the slug `id`).
- The tool rejects an empty `condition`, an empty `expressions` list, and slug-like `phaseFieldId` values.
- A field slug in `field_address` is sent as the field `internal_id`. Pipefy saves a slug there as sent. Then a move fails for each card of the pipe that has an empty required field in its phase. A value that is no field slug of the pipe, such as `title`, is sent as is. Only the first segment of a connected-field path changes. A slug made only of digits is sent as is. For that field, copy the `internal_id` from `get_phase_fields` or `get_start_form_fields`.
- Use `introspect_type('createFieldConditionInput')` / `UpdateFieldConditionInput` for optional keys in `extra_input`.
