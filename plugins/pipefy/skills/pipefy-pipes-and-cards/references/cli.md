# CLI reference — pipefy-pipes-and-cards

Use the shared domain workflow in `SKILL.md`; apply the following controls only on this surface.

| Operation | CLI |
|---|---|
| `get_pipe` | `pipefy pipe get <id>` |
| `search_pipes` | `pipefy pipe list` |
| `create_pipe` | `pipefy pipe create` |
| `update_pipe` | `pipefy pipe update <id>` |
| `delete_pipe` | `pipefy pipe delete <id>` |
| `clone_pipe` | `pipefy pipe clone <id>` |
| `get_pipe_members` | `pipefy member list --pipe <id>` |

CLI: `pipefy pipe create "Customer Onboarding" --org 300123456 --phases '[{"name": "Kickoff"}, {"name": "Setup"}, {"name": "Live", "done": true}]' --start-form-fields '[{"label": "Customer name", "type_id": "short_text", "required": true}]'`

| Operation | CLI |
|---|---|
| `get_pipe` | `pipefy pipe get <pipe_id> --json` |
| `create_phase` | `pipefy phase create` |
| `update_phase` | `pipefy phase update <id>` |
| `delete_phase` | `pipefy phase delete <id>` |
| `get_phase_allowed_move_targets` | `pipefy phase targets <id>` |
| `add_phase_move_targets` | `pipefy phase targets <id> --add <phase_id>` |
| `get_phase_cards_count` | `pipefy phase count <id>` |
| `get_phase_cards` | `pipefy phase cards <id>` |

| Operation | CLI |
|---|---|
| `get_pipe` | `pipefy pipe get <pipe_id>` |
| `get_phase_cards_count` | `pipefy phase count <phase_id>` |
| `create_card` | `pipefy card create <pipe_id> --phase-id <id>` |
| `get_phase_cards` | `pipefy phase cards <phase_id>` |
| `get_phase_allowed_move_targets` | `pipefy phase targets <phase_id>` |
| `move_card_to_phase` | `pipefy card move <card_id> --phase <id>` |

CLI: `pipefy pipe get 301234567 --json`

CLI: `pipefy phase count 341234567 --json`

CLI:
   ```bash
   pipefy card create 301234567 --phase-id 341234567 --title "Seeded"
   ```

CLI: `pipefy phase cards 341234567 --json`

CLI: `pipefy phase targets <current_phase_id> --json`

| Operation | CLI |
|---|---|
| `get_phase_fields` | `pipefy field list --phase <id>` |
| `get_start_form_fields` | `pipefy pipe start-form <pipe_id>` |
| `create_phase_field` | `pipefy field create --phase <id>` |
| `update_phase_field` | `pipefy field update <id>` |
| `delete_phase_field` | `pipefy field delete <id>` |

| Operation | CLI |
|---|---|
| `get_card` | `pipefy card get <id>` |
| `get_cards` | `pipefy card list --pipe <id>` |
| `get_records` | `pipefy card records --pipe <id>` (`--where` JSON, `--first`, `--after`) |
| `find_cards` | `pipefy card find --pipe <id>` |
| `create_card` | `pipefy card create <pipe_id>` |
| `fill_card_phase_fields` | `pipefy card fill <id> --phase <id>` |
| `update_card` | `pipefy card update <id>` (`--field-updates` = `updateFieldsValues`) |
| `update_card_field` | *(MCP only; no direct CLI twin — use `card update --field-updates`)* |
| `move_card_to_phase` | `pipefy card move <card_id> --phase <id>` |
| `delete_card` | `pipefy card delete <id>` |
| `add_card_comment` | `pipefy card comment add <id>` |
| `update_comment` | `pipefy card comment update` |
| `delete_comment` | `pipefy card comment delete` |
| `upload_attachment_to_card` | `pipefy attachment upload --card` |

Attachment uploads accept `--file` only. See `pipefy-attachments`.

CLI: `pipefy pipe start-form 301234567 --json`

CLI:
   ```bash
   pipefy card create 301234567 --title "My Card" --fields '{"field_slug":"value"}'
   ```

| Operation | CLI |
|---|---|
| `get_pipe` | `pipefy label list --pipe <id>` |
| `create_label` | `pipefy label create` |
| `update_label` | `pipefy label update <id>` |
| `delete_label` | `pipefy label delete <id>` |

| Operation | CLI |
|---|---|
| `get_field_conditions` | `pipefy field-condition list --phase <id>` |
| `get_field_condition` | `pipefy field-condition get` |
| `create_field_condition` | `pipefy field-condition create` |
| `update_field_condition` | `pipefy field-condition update` |
| `delete_field_condition` | `pipefy field-condition delete` |

| Operation | CLI |
|---|---|
| `get_tags` | `pipefy tag list --org <id>` |
| `get_resource_tags` | `pipefy tag resource --type pipe --resource <pipe_uuid>` |
| `create_tag` | `pipefy tag create --org <id> --name <name>` |
| `update_tag` | `pipefy tag update --tag <tag_uuid>` |
| `update_resource_tags` | `pipefy tag add` or `pipefy tag remove` |

CLI: `pipefy tag add --type pipe --resource <pipe_uuid> --tag <tag_uuid> --json`

## Controls and argument shapes

Destructive delete commands use `--yes`.

`pipefy phase get <id>` reads one phase. `pipefy phase cards <id>` accepts `--first`, `--after`, and optional `--include-fields`.

`pipefy card update --field-updates` accepts a JSON array for `updateFieldsValues`. `pipefy card fill --fields` takes a JSON object, filters editable IDs, and is non-interactive. Prefer `card update --field-updates` for ad-hoc updates and incremental ADD/REMOVE on list-valued fields; `update_card_field` has no direct CLI twin.

When Pipefy refuses a move, `pipefy card move` prints the API's error with `(PHASE_TRANSITION_ERROR)` on stderr and `success: false` with the API's message, `current_phase`, `valid_destinations` and `required_fields` (the required fields of that phase that are empty on the card, each with `hidden_by_condition`) on stdout, then exits 1, in text and `--json` alike. If `valid_destinations` includes the requested phase, fix the other reason (usually `required_fields`) and retry the same move. Suggest another route only when `valid_destinations` rules out the requested phase; if it is `null`, read the connections with `pipefy phase targets` first. `hidden_by_condition: true` means a field condition can hide the field (the SDK reads the rules of the card's current phase and of the pipe's start form, where Pipefy stores a rule created for a phase); it does not check whether that rule applies to this card, so the field may be visible. `required_fields` can list a field that the move does not need, when a rule hides it on this card; the API's message names only the fields that block the move. `false` means no such rule was found, and `null` means the check did not run.

Field-condition writes return raw GraphQL/SDK results. They do not carry the MCP required+hide rejection or the field-condition verification envelope. Check the resulting rule yourself; do not hide required fields.
