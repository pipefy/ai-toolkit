# MCP reference — pipefy-pipes-and-cards

## Creation and error controls

Most write tools support `debug=true` on errors, returning GraphQL codes and `correlation_id`.

`extra_input` merges extra API keys (camelCase); keys that duplicate primary arguments are ignored.

Interactive clients may elicit start-form fields on `create_card`. For agent seeding, use `skip_elicitation=true`:

```
create_card pipe_id="301234567" phase_id="341234567" skip_elicitation=true title="Seeded"
```

With `skip_elicitation=true`, `create_card` filters `fields` to the editable fields of the phase and the start form before it sends them.

`get_pipe` returns phase metadata inside the pipe's phases, including `done` (`true` for a final phase) and each phase's fields with their `label` and `type`. A field's slug keeps the name it was created with, so match a field by its `label`; call `get_phase_fields` for details that `get_pipe` omits, such as `editable`, `uuid`, `options` or `required`. When Pipefy refuses a move, `move_card_to_phase` returns `success: false` with the API's message in `error`, `current_phase`, `valid_destinations` and `required_fields` (the required fields of that phase that are empty on the card, each with `hidden_by_condition`). If `valid_destinations` includes the requested phase, the move failed for another reason, usually `required_fields`: fix that and retry the same move. Suggest another route only when `valid_destinations` rules out the requested phase. If `valid_destinations` is `null`, read the connections with `get_phase_allowed_move_targets` first. If `current_phase` is `null`, read the card with `get_card` first. `hidden_by_condition: true` means a field condition can hide the field (the SDK reads the rules of the card's current phase and of the pipe's start form, where Pipefy stores a rule created for a phase); it does not check whether that rule applies to this card, so the field may be visible. `required_fields` can list a field that the move does not need, when a rule hides it on this card; the API's message names only the fields that block the move. `false` means no such rule was found, and `null` means the check did not run.

To add destinations to a phase, send only the new phase ids, all in one call. The tool keeps the current connections. After the write, it reads the list back and returns it in `data.allowed_phases`:

```
add_phase_move_targets phase_id="341234567" target_phase_ids=["341234570"]
```

The tool does not remove a connection. Ask a pipe admin to remove it in the Pipefy UI. A connection goes one way. The source phase as a destination returns `success: false` with `RECORD_INVALID`. A phase of another pipe or the start form phase returns `INVALID_INPUT`, and the message names the id. A rejected call saves no change.

The tool keeps the connections that it reads before the write. If another client adds a destination to the same phase between that read and the write, the write removes it. Wait for each call on a phase to return before you start the next one.

## Attachments

`upload_attachment_to_card` takes exactly one source: `file_path` on the MCP server's filesystem (local profile only), or `file_url` (SSRF-guarded download, any profile and required on hosted). The attachment `field_id` is a slug. See `pipefy-attachments`.

## Field-condition controls

`create_field_condition` verifies the rule on the requested phase. `verified: true` indicates verification succeeded. A missing rule or a rule on another phase returns `success: false` with `error.details.condition_id`. Find the stored phase in `error.details.actual_phase_id`, or read the rule with `get_field_condition` when that key is missing. If the stored phase is the start form phase of the same pipe, the rule exists. Do not delete it or create it again, also when the error tells you to. For a rule on any other phase, delete the condition before recreating. Use the condition ID (or the ID in the message) in the destructive preview flow. Do not blind-retry create. If verification reads are inconclusive, the tool may return success with a warning that verification was unavailable.

Capture `error.details.condition_id` before checking `success`: a failed verification can still leave a created condition. In test runners, place cleanup in `finally` so assertion failures cannot skip deletion.

Do not hide a required field. MCP rejects `hide` / `hidden` on `required=true`; clear `required` first. `update_field_condition` enforces this when top-level `actions` is set. Passing `actions` through `extra_input` returns `INVALID_ARGUMENTS`. See [parity](https://github.com/pipefy/ai-toolkit/blob/main/docs/parity.md).

## Destructive deletes

Deletes return a preview first, including `confirmation_token`. This is expected, not a failed deletion. Show the preview to the user and obtain approval, then repeat with `confirm=true` and that token.

## Tags

The hosted server at `mcp.pipefy.com` has only the tag reads, `get_tags` and `get_resource_tags`. It does not have `create_tag`, `update_tag`, or `update_resource_tags`. To write tags, use a local MCP server or the CLI.

```
update_resource_tags resource_type="pipe" resource_uuid="<pipe_uuid>" operation="remove" tag_uuids=["<tag_uuid>"]
```

The tag tools have no preview step. When the API answers `success: false` or a non-empty `errors` list, `update_resource_tags` returns a tool error with code `RESOURCE_TAGS_NOT_UPDATED`. `error.details` holds the API's `errors` and `tags`. The API can apply part of the list, so read `get_resource_tags` again before you retry. `get_resource_tags` pages over tag categories: read `pagination.has_more` and pass `after=end_cursor` for the next page.
