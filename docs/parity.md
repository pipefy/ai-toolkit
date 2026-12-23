# MCP tools and CLI parity

This matrix is the source of truth for **MCP tool ↔ `pipefy` CLI** coverage. Update it whenever MCP tools or CLI commands are added, renamed, or removed.

**Registry source:** `PIPEFY_TOOL_NAMES` in `packages/mcp/src/pipefy_mcp/tools/registry.py` (must stay in sync with this table: **205** tools).

**Later CLI coverage:** areas such as attachments, field conditions, email, audit export, traditional automations, exports/usage, introspection, and raw GraphQL appear as **shipped** below when the matching Typer commands exist in `packages/cli`.

## Response shape (MCP envelope vs CLI JSON)

Many read-only MCP tools return a unified envelope (`success`, `data`, optional `message` / `pagination`) when `PIPEFY_MCP_UNIFIED_ENVELOPE` is true (default). The CLI prints the **underlying SDK/GraphQL payload** with `--json` — there is no `success` wrapper. When comparing the same capability on both surfaces, diff the **core fields** (`pipe`, `card`, `organizations`, …); on MCP they usually live under **`data`**.

For **database records**, `find_records` result nodes may use **`fields`** while list/get table record responses may use **`record_fields`** — that follows Pipefy’s GraphQL shape per operation, not an MCP vs CLI inconsistency.

## Status legend

| Status | Meaning |
| --- | --- |
| **shipped** | CLI command exists in `packages/cli` today. |
| **pending** | Planned CLI coverage not shipped yet (see matrix). |
| **deferred** | Not targeted for the initial CLI parity wave; see **Notes**. |
| **N/A** | MCP- or IDE-oriented surface with no first-class CLI twin planned. |

MCP destructive tools use a two-step `confirmation_token` (see [Destructive operations](mcp/tools/cross-cutting.md#destructive-operations)). A one-shot MCP `confirm=true` without that token still previews. CLI deletes confirm with `--yes` (or an interactive prompt). `unpublish_sub_portal` is ungated.

## Parity matrix

| MCP tool name | CLI command (or target) | Status | Notes |
| --- | --- | --- | --- |
| `add_card_comment` | `pipefy card comment add` | shipped | — |
| `add_service_account_to_pipe` | `pipefy member add-service-account` | shipped | Attaches an existing org service account to a pipe by email (iPaaS setup); role defaults to `admin`; wraps `inviteMembers`. The MCP tool verifies membership afterwards (errors if absent); the CLI returns the raw invite result (inspect `inviteMembers.errors`). |
| `call_ipaas_tool` | — | deferred | iPaaS (Advanced Automations) tool invocation; MCP-first. Destructive catalog calls use the same `confirmation_token` two-step; mixed `ADD`/`UPDATE` stay one-shot. CLI twin considered once agent usage settles. |
| `clone_pipe` | `pipefy pipe clone` | shipped | optional `--org`. |
| `create_ai_agent` | `pipefy agent create` | shipped | AI Agents domain; `--active/--inactive` (default active) mirrors MCP `active`; inactive sets `disabled_at` on create + chained update. |
| `create_ai_automation` | `pipefy ai-automation create` | shipped | AI Automations domain. `--active/--no-active` (default active) mirrors MCP `active`. |
| `create_ai_knowledge_base_data_lookup` | `pipefy kb data-lookup create` | shipped | Knowledge bases; pipe-scoped (`--pipe-uuid`, `--name` <=80, `--description` <=300, `--source-repo-id` numeric pipe ID or table `internal_id`, `--output-fields` JSON array 1-30, `--conditions` JSON array). Conditions are typed client-side (static needs a string value; AI-filled needs the input trio), and each gets `fieldUuid` or `attribute` from its `field` for the records search. CLI gates on the read-access probe. |
| `create_ai_knowledge_base_document` | `pipefy kb document create` | shipped | Knowledge bases; one-shot PDF upload (presigned URL, S3 PUT, create mutation). Pipe-scoped (`--pipe-uuid`, `--file`, `--name` <=80, `--description` <=300, all required). `.pdf` and 20 MiB cap enforced client-side; step-tagged errors (`file_read`/`presigned_url`/`s3_upload`/`kb_create`). CLI gates on the read-access probe. Indexing is asynchronous. |
| `create_ai_knowledge_base_plain_text` | `pipefy kb plain-text create` | shipped | Knowledge bases; pipe-scoped (`--pipe-uuid`, `--name` <=80, `--content` <=3500, `--description` <=300, all required). CLI gates on the read-access probe; limits fail fast client-side. |
| `create_attachment_presigned_url` | `pipefy attachment presign` | shipped | Mints an S3 upload target (`upload_url` + `storage_path` object key + `expires_in_seconds`) without transferring bytes — the client PUTs the file to `upload_url`, then stores `storage_path` on the attachment field. Remote-safe (no filesystem, no bytes through the server). For attaching a file the server cannot read (a local file on the hosted profile, or large bytes). |
| `create_automation` | `pipefy automation create` | shipped | (`--pipe`, `--name`, `--trigger-id`, `--action-id`, optional `--condition` / `--extra` JSON). First-class typed `condition` (expressions + OR-of-ANDs `expressions_structure`; `field_address` = internal_id). |
| `create_card` | `pipefy card create` | shipped | (`--fields` JSON, optional `--title`, optional `--phase-id` for `CreateCardInput.phase_id`). |
| `create_card_relation` | `pipefy relation card create` | shipped | — |
| `create_field_condition` | `pipefy field-condition create` | shipped | (`--phase`, `--name`, `--condition`, `--actions` JSON). MCP create re-reads the condition and reports success with `verified: true` when it exists on the requested phase; missing/wrong phase → `success: false`. If the stored phase is the start form phase of the same pipe, the rule exists. Do not delete it or create it again. For a rule on any other phase, delete the condition before recreating. If both post-create verify reads fail, MCP may still return success with a warning (verification unavailable). Also rejects `hide`/`hidden` on a `required=true` field before the mutation. CLI still returns the raw SDK response without those honesty checks (known MCP-ahead behavior). On both surfaces, a field slug in `field_address` is sent as the field `internal_id`. A slug made only of digits is sent as is. For that field, copy the `internal_id` from `get_phase_fields` or `get_start_form_fields`. |
| `create_html_interface` | `pipefy portal html-interface create` | shipped | Interfaces schema; creates an interface with one `customCode` page and writes its HTML in one call (two API calls under the hood); optional `data_sources`, `color` (defaults to `blue`). Remote-safe. |
| `create_ipaas_connection` | — | deferred | iPaaS (Advanced Automations) connection creation; MCP-first surface, CLI twin considered with the other iPaaS tools. |
| `create_label` | `pipefy label create` | shipped | `color` must be hex `#RGB` or `#RRGGBB` (validated before GraphQL). |
| `create_llm_provider` | `pipefy ai-provider create` | shipped | Custom (BYOM) provider; configuration via local JSON file only (`--config-file`), never returned; probe-gated. |
| `create_organization_report` | `pipefy report-org create` | shipped | Organization reports; `filter` preflight validates ReportCardsFilter shape (nested `operator` + `queries`). |
| `create_phase` | `pipefy phase create` | shipped | — |
| `create_phase_field` | `pipefy field create` | shipped | (phase fields). |
| `create_pipe` | `pipefy pipe create` | shipped | (`--org`); `phases`, `start_form_fields` and `labels` are the JSON array options `--phases`, `--start-form-fields` and `--labels`. |
| `create_pipe_relation` | `pipefy relation pipe create` | shipped | — |
| `create_pipe_report` | `pipefy report-pipe create` | shipped | Reports domain; `filter` preflight validates ReportCardsFilter shape (nested `operator` + `queries`). |
| `create_portal` | `pipefy portal create` | shipped | `--organization-uuid`; idempotent (find-or-create main portal). |
| `create_portal_page` | `pipefy portal page create` | shipped | `--portal-uuid`, `--title`; optional `--description`, `--index`. Empty main portal may bootstrap a templated page when the API omits `elements`. |
| `create_portal_element` | `pipefy portal element create` | shipped | `--page-id`, `--type`, `--metadata` JSON; optional `--data-sources` JSON array, `--element-id` + `--layout` row array (create and place). Each row needs a non-empty id, type "row", and children as non-empty strings. SDK validates metadata, row shape, and layout placement before GraphQL. |
| `create_sub_portal` | `pipefy portal sub-portal create` | shipped | `--main-portal-uuid`; optional `--name`. Interfaces `createSubPortal`. |
| `create_send_task_automation` | `pipefy automation send-task create` | shipped | (task title + recipients; optional `--event-params` / `--condition` JSON). |
| `create_service_account` | `pipefy service-account create` | shipped | Org service account (`--org` uuid, `--name` <=20, `--role`, optional `--description` / `--expiration-unit` + `--expiration-value`; optional `--pipe-ids` + `--pipe-role` default admin to add it to pipes immediately). Returns the OAuth2 client secret + token endpoint once (never logged); remote-safe. |
| `create_table` | `pipefy table create` | shipped | — |
| `create_table_field` | `pipefy table field create` | shipped | — |
| `create_table_record` | `pipefy record create` | shipped | — |
| `create_tag` | `pipefy tag create` | shipped | Organization tag (`--org` UUID or numeric id, `--name`, optional `--description` / `--category` / `--visible-to-members`). When the API saves the tag in a category other than the requested one, the call fails with code `TAG_CATEGORY_MISMATCH`. The error gives the tag UUID and that category. With `--json`, the CLI prints the same `success: false` and `error` object on stdout. No MCP tool or CLI command deletes a tag. Not on the hosted profile. |
| `create_webhook` | `pipefy webhook create` | shipped | — |
| `delete_ai_agent` | `pipefy agent delete` | shipped | AI Agents domain. MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_ai_automation` | `pipefy ai-automation delete` | shipped | AI Automations domain. MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_ai_knowledge_base_data_lookup` | `pipefy kb data-lookup delete` | shipped | Knowledge bases; pipe-scoped (`--id`, `--pipe-uuid`). MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_ai_knowledge_base_document` | `pipefy kb document delete` | shipped | Knowledge bases; pipe-scoped (`--id`, `--pipe-uuid`). MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_ai_knowledge_base_plain_text` | `pipefy kb plain-text delete` | shipped | Knowledge bases; pipe-scoped (`--id`, `--pipe-uuid`). MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_automation` | `pipefy automation delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_card` | `pipefy card delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_card_relation` | `pipefy relation card delete` | shipped | requires OAuth (internal API); MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_comment` | `pipefy card comment delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_field_condition` | `pipefy field-condition delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_label` | `pipefy label delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_llm_provider` | `pipefy ai-provider delete` | shipped | Custom (BYOM) provider; MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_organization_report` | `pipefy report-org delete` | shipped | Organization reports. MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_phase` | `pipefy phase delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_phase_field` | `pipefy field delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_pipe` | `pipefy pipe delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_pipe_relation` | `pipefy relation pipe delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_pipe_report` | `pipefy report-pipe delete` | shipped | Reports domain. MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_portal` | `pipefy portal delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_portal_page` | `pipefy portal page delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt; positional portal + page UUIDs. |
| `delete_portal_element` | `pipefy portal element delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt; positional element + page UUIDs. Optional `--layout` row array with the element removed prunes the grid in the same call; a row still listing the element is rejected before the call. |
| `delete_service_account` | `pipefy service-account delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt; org + service account UUIDs; revokes the account's credentials. |
| `delete_sub_portal` | `pipefy portal sub-portal delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt; internal_api `deleteSubPortalInterface` (irreversible). |
| `delete_sub_portal_element` | `pipefy portal sub-portal detach` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt; internal_api `deleteSubPortalElement` (removes element wiring). |
| `delete_table` | `pipefy table delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_table_field` | `pipefy table field delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt; `--table` required. |
| `delete_table_record` | `pipefy record delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `delete_webhook` | `pipefy webhook delete` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. |
| `duplicate_portal_element` | `pipefy portal element duplicate` | shipped | `--element-id`, `--portal-uuid` (portal that owns the page), `--page-id` (page containing the element). |
| `execute_graphql` | `pipefy graphql exec` | shipped | MCP mutations two-step with `confirmation_token` (queries ungated). CLI mutations require `--yes` (exit 2 without). |
| `export_automation_jobs` | `pipefy export automation-jobs` (also `pipefy automation export jobs`) | shipped | (`--organization`, `--period`). |
| `export_organization_report` | `pipefy report-org export` | shipped | Exports + organization reports. |
| `export_pipe_audit_logs` | `pipefy audit export` | shipped | (`--pipe`); API queues export (JSON payload only). |
| `export_pipe_report` | `pipefy report-pipe export` | shipped | Exports + reports; `filter` preflight validates ReportCardsFilter shape (nested `operator` + `queries`). |
| `fill_card_phase_fields` | `pipefy card fill` | shipped | (`--phase`, `--fields` JSON, optional `--required-only`). Non-interactive. Both surfaces filter to editable phase field IDs and skip the write when nothing survives; `skipped_field_ids` lists dropped keys. |
| `find_cards` | `pipefy card find` | shipped | (`--pipe`, `--field`, `--value`). |
| `find_records` | `pipefy record find` | shipped | (`--filter` JSON with `field_id` + `field_value`). Unified MCP envelope: top-level `pagination` uses `has_more` / `end_cursor` / `page_size` (same as `get_table_records`). |
| `get_agents_usage` | `pipefy usage agents` | shipped | (`--organization`, `--from`, `--to`, optional `--filters` / `--search` / `--sort` JSON). `--filters` takes the keys `action`, `event`, `pipes` (pipe UUIDs), and `status`, each a list. `--sort` takes `by` and `order`. Each row lists its `tags`. Returns the first page of rows and takes no cursor. When `pageInfo.hasNextPage` is true, a total by tag from these rows is incomplete. |
| `get_ai_agent` | `pipefy agent get` | shipped | AI Agents domain. |
| `get_ai_agent_log_details` | `pipefy agent logs get` | shipped | AI Agents domain. |
| `get_ai_agent_logs` | `pipefy agent logs list` | shipped | AI Agents domain. |
| `get_ai_agents` | `pipefy agent list` | shipped | AI Agents domain. |
| `get_ai_automation` | `pipefy ai-automation get` | shipped | AI Automations domain. |
| `get_ai_automations` | `pipefy ai-automation list` | shipped | AI Automations domain (`--pipe`; optional `--organization`; `--first` 1 to 50, `--after`). `pagination` is of the mixed `get_automations` page, then filtered to `generate_with_ai`. |
| `get_ai_credit_usage` | `pipefy usage credits` | shipped | (`--organization`, `--period`). |
| `get_ai_knowledge_base_data_lookup` | `pipefy kb data-lookup get` | shipped | Knowledge bases; pipe-scoped data lookup (`--id`, `--pipe-uuid`); the payload never includes `conditions` (the API does not expose them on reads). |
| `get_ai_knowledge_base_document` | `pipefy kb document get` | shipped | Knowledge bases; pipe-scoped document metadata (`--id`, `--pipe-uuid`); `content` is the stored document URL, not the extracted text. |
| `get_ai_knowledge_base_plain_text` | `pipefy kb plain-text get` | shipped | Knowledge bases; pipe-scoped plain text with content (`--id`, `--pipe-uuid`). |
| `get_ai_knowledge_bases` | `pipefy kb list` | shipped | Knowledge bases; all items on a pipe (plain text, documents, data lookups) with `id` for `data_source_ids` and `dataSourceIds` (`--pipe-uuid`; no pagination). |
| `get_automation` | `pipefy automation get` | shipped | Returns the scheduler fields (`schedulerCron`, `scheduler_frequency`, `searchFor`) and `responseSchema` under the same names that `create_automation` and `update_automation` accept, plus read-only `uuid`, `url`, `updatedAt`, `createdBy`, `updatedBy`, `runsOnlyInProduction`, and `action_repo_v2` (pipe or table). |
| `get_automation_actions` | `pipefy automation actions list` | shipped | (`--pipe`). |
| `get_automation_event_attributes` | `pipefy automation event-attributes` | shipped | Official ``field_map`` event-attribute token catalog. |
| `get_automation_execution_metrics` | `pipefy usage execution-metrics` | shipped | (`--organization`, optional repeatable `--automation`, optional `--repo`, `--period`; filters `--action`, `--event`, `--active/--inactive`, `--search`, `--sort-by`, `--sort-order`; paging `--first`, `--after`). Omit `--automation` to fetch metrics for all automations in the org. Partial success: returns metrics for permitted automations plus `partial_errors` for denied ids. |
| `get_automation_events` | `pipefy automation events list` | shipped | (`--pipe`). |
| `get_automation_jobs_export` | `pipefy automation export status` | shipped | (export id argument). |
| `get_automation_jobs_export_csv` | `pipefy export automation-jobs-csv` (also `pipefy automation export csv`) | shipped | (export id argument). |
| `get_automation_logs` | `pipefy automation logs --automation` | shipped | (mutually exclusive with `--repo`). |
| `get_automation_logs_by_repo` | `pipefy automation logs --repo` | shipped | — |
| `get_automation_simulation` | `pipefy automation simulation` | shipped | Reads `automationSimulation` every 2 seconds until `status` is not `processing` or the limit passes (`--timeout`, 0 to 45, default 30). It starts no simulation. The first read always runs, also with 0, and uses the client's request timeout (30 seconds). Each later wait and read ends by the limit, counted from the start of the call. So one call ends by the limit, unless the first read alone takes longer. `warnings` lists bracket placeholders and, with `--field-id` (MCP `field_ids`), each field with no output. Remote-safe. |
| `get_automations` | `pipefy automation list` | shipped | (`--organization` and/or `--pipe`; optional `--first` 1 to 50, `--after` cursor). Filters: `--action`, `--event`, `--active/--inactive`, `--search`, `--sort-by`, `--sort-order`. A call needs `--organization` or `--pipe`. Without one of them, the MCP tool returns an error and the CLI exits with a usage error. With a filter set, `totalCount` counts only the rules that match it. `--json` prints the whole page (`nodes`, `totalCount`, `pageInfo`); without `--json`, a table of each row's scalar columns plus `totalCount` / `hasNextPage`, with `event_params` and `condition` left to `--json`. |
| `get_automations_usage` | `pipefy usage automations` (also `pipefy automation usage`) | shipped | (`--organization`, `--from`, `--to` ISO range, optional `--filters` / `--search` / `--sort` JSON). `--filters` takes the keys `action`, `event`, `pipes` (pipe UUIDs), and `status`, each a list. The `tagsUuids` filter key is not supported. Each row lists its `tags`, which are the tags of the automation's pipe. Filter or group by tag with those row `tags`. Returns the first page of rows and takes no cursor. When `pageInfo.hasNextPage` is true, a total by tag from these rows is incomplete. |
| `get_available_ai_models` | `pipefy ai-provider models` | shipped | LLM provider discovery; vendor model list (`--provider-name`). |
| `get_card` | `pipefy card get` | shipped | Supports `--include-fields`. |
| `get_card_inbox_emails` | `pipefy email inbox list` | shipped | (`--card`). |
| `get_card_relations` | `pipefy relation card list` | shipped | (raw ``get_card_relations`` payload). |
| `get_cards` | `pipefy card list` | shipped | ``list`` maps to ``get_cards`` (``--pipe``, ``--title``, ``--search`` JSON / ``CardSearch``, ``--include-fields``, ``--first`` / ``--after``). Use ``pipefy card find`` for ``find_cards`` (single field equality). |
| `get_default_llm_provider` | `pipefy ai-provider default get` | shipped | LLM provider discovery; owner default (`--owner-id`, `--owner-type`, default `organization`). |
| `get_email_templates` | `pipefy email template list` | shipped | (`--repo`). |
| `get_ipaas_connection_auth_url` | — | deferred | iPaaS (Advanced Automations) OAuth consent URL for connecting an app; MCP-first surface. |
| `get_field_condition` | `pipefy field-condition get` | shipped | — |
| `get_field_conditions` | `pipefy field-condition list` | shipped | (`--phase`). |
| `get_ipaas_tools` | — | deferred | iPaaS (Advanced Automations) tool discovery; MCP-first surface, CLI twin considered alongside invocation's. |
| `get_labels` | `pipefy label list` | shipped | — |
| `get_llm_provider_dependencies` | `pipefy ai-provider dependencies` | shipped | LLM provider discovery; owners depending on a provider (`--provider-id`, `--org-uuid`). |
| `get_llm_providers` | `pipefy ai-provider list` | shipped | LLM provider discovery; custom + system providers in one union (`--org-uuid`, `--only-active`, `--first` / `--after`). |
| `get_organization` | `pipefy org get` | shipped | Organization-level read; out of v0.1 parity per spec. |
| `get_organization_report` | `pipefy report-org get` | shipped | Organization reports. |
| `get_organization_report_export` | (poll via `pipefy report-org export --format json`) | shipped | Organization reports + export-shaped. |
| `get_organization_reports` | `pipefy report-org list` | shipped | Organization reports. |
| `get_phase_allowed_move_targets` | `pipefy phase targets` | shipped | Read-only; mirrors Phase -> Connections (`cards_can_be_moved_to_phases`). `add_phase_move_targets` adds to them. |
| `get_phase_cards` | `pipefy phase cards` | shipped | ``Phase.cards`` pagination (``--first`` default 50, ``--after``, ``--include-fields``). Prefer over ``get_cards`` for phase-local inventory. |
| `get_phase_cards_count` | `pipefy phase count` | shipped | Native ``Phase.cards_count`` via ``get_phase``; pair with ``get_phase_cards`` to list. |
| `get_interface_html` | `pipefy portal html-interface get` | shipped | Interfaces schema; read-only; HTML interface with each `customCode` element's live document. Raises on a grid-layout interface (use `get_portal`). Remote-safe. |
| `get_phase_fields` | `pipefy field list --phase` | shipped | ``pipefy phase get`` returns the same shape. |
| `get_pipe` | `pipefy pipe get` | shipped | `phases[].index`, `phases[].cards_count`, `phases[].done` and `phases[].fields` (each with `id`, `internal_id`, `uuid`, `label` and `type`) on workflow phases; `start_form_fields` for start-form intake (start form not in `phases[]`). |
| `get_pipe_members` | `pipefy member list` | shipped | — |
| `get_pipe_relations` | `pipefy relation pipe list` | shipped | — |
| `get_pipe_report` | `pipefy report-pipe get` | shipped | Reports domain. |
| `get_pipe_report_columns` | `pipefy report-pipe columns` | shipped | Reports domain. |
| `get_pipe_report_export` | (poll via `pipefy report-pipe export --format json`) | shipped | Reports + exports. |
| `get_pipe_report_filterable_fields` | `pipefy report-pipe filterable-fields` | shipped | Reports domain. |
| `get_interface_repo_fields` | `pipefy portal html-interface repo-fields` | shipped | Interfaces `interfacesRepoStructure`; read-only; a repo's custom fields, each keyed by `uuid` for a data source's `fieldKeys`. Remote-safe. |
| `get_interface_html_guidelines` | `pipefy portal html-interface guidelines` | shipped | Interfaces schema; read-only; optional `organization_uuid` (UUID or numeric id; that organization's rules, embeds included where it allows them) and `include_design_system`; HTML/CSS authoring rules and data-source filter format for `customCode` content. Remote-safe. |
| `get_pipe_reports` | `pipefy report-pipe list` | shipped | Reports domain. |
| `get_portal` | `pipefy portal get` | shipped | Interfaces schema; read-only; includes `published`. |
| `get_records` | `pipefy card records` | shipped | Lists, counts and filters the cards of a pipe (``--pipe``, ``--where`` JSON filter, ``--search-term``, ``--phase``, ``--order-by`` JSON, ``--include-fields``, ``--first`` 1 to 50 / ``--after``). For a count, pass ``--first 1`` and read ``totalCount``. |
| `get_resource_tags` | `pipefy tag resource` | shipped | Every organization tag by category, with `onResource` for one pipe or database table (`--type pipe` or `database`, `--resource` UUID; `--first` / `--after` page over categories). `--first` takes 1 to 500 categories per page (default 50). Remote-safe. |
| `get_start_form_fields` | `pipefy pipe start-form` | shipped | optional ``--required-only``. |
| `get_table` | `pipefy table get` | shipped | — |
| `get_table_record` | `pipefy record get` | shipped | — |
| `get_table_records` | `pipefy record find` | shipped | (omit `field_id`/`field_value` in `--filter`; uses ``--first`` / ``--after``). |
| `get_table_relations` | `pipefy relation table list` | shipped | ``--ids`` CSV of table-relation IDs (not database ``table_id``). |
| `get_tables` | `pipefy table list --ids` | shipped | name search uses the same command without ``--ids``. |
| `get_tags` | `pipefy tag list` | shipped | Organization tags by category (`--org` UUID or numeric id, optional `--search`). Remote-safe. |
| `get_webhooks` | `pipefy webhook list` | shipped | — |
| `introspect_mutation` | `pipefy introspect mutation` | shipped | (JSON default; optional `--rich`). |
| `introspect_query` | `pipefy introspect query` | shipped | — |
| `introspect_type` | `pipefy introspect type` | shipped | — |
| `invite_members` | `pipefy member invite` | shipped | — |
| `list_interface_repos` | `pipefy portal html-interface repos` | shipped | Interfaces `interfaceRepos`; read-only; numeric `organization_id` only; the pipes and tables an interface can take as data sources, every page followed. Remote-safe. |
| `list_interfaces` | `pipefy portal html-interface list` | shipped | Interfaces schema; read-only; an organization's HTML interfaces (`contentModeHtml`). Grid portals and sub-portals are not returned here (use `list_portals`). Remote-safe. |
| `list_organizations` | `pipefy org list` | shipped | Lists organizations the caller can access; no id required. |
| `list_portals` | `pipefy portal list` | shipped | `--organization-uuid`; at most one main portal per org. |
| `move_card_to_phase` | `pipefy card move` | shipped | (`--phase`). When Pipefy refuses the move (`PHASE_TRANSITION_ERROR`), both return `success: false` with the API's message, `current_phase`, `valid_destinations` and `required_fields` (the empty required fields of the current phase, each with `hidden_by_condition`), `null` where a read failed. The MCP `error` is `{"message": ...}`, the CLI `error` a string; the CLI also prints the API's error with its code on stderr and exits 1. The SDK raises `PhaseTransitionError` with the same data. `hidden_by_condition` says a field condition on the current phase or the start form can hide the field, not that it is hidden now. `required_fields` can list a field that the move does not need, when a rule hides it on this card; the API's message names only the fields that block the move. |
| `publish_sub_portal` | `pipefy portal sub-portal publish` | shipped | internal_api `updateSubPortalElement` on a templated `forms` element; check `subPortals[].published` via `get_portal`. |
| `remove_member_from_pipe` | `pipefy member remove` | shipped | MCP two-step with `confirmation_token`; CLI `--yes` or interactive prompt. Both surfaces read the members back and return `warning` when a user is still present. |
| `reset_default_llm_provider` | `pipefy ai-provider default reset` | shipped | Organization-scoped; clears the org default (`--org-id`). |
| `search_pipes` | `pipefy pipe list` | shipped | (`--name`, `--max-per-org`). |
| `search_schema` | `pipefy introspect schema search` | shipped | (optional `--kind`). |
| `search_tables` | `pipefy table list` | shipped | (without ``--ids``). |
| `send_email_with_template` | `pipefy email template send` | shipped | (`--card`, `--template`). MCP two-step with `confirmation_token`: the preview returns the message resolved for the card, and a changed resolution returns a fresh preview. CLI prints the email and exits 2 unless `--yes`. |
| `send_inbox_email` | `pipefy email inbox send` | shipped | (`--from-email`, `--to`, `--subject`, `--body`). MCP two-step with `confirmation_token`: the preview returns the message, and the token binds to it. CLI prints the email and exits 2 unless `--yes`. |
| `set_default_llm_provider` | `pipefy ai-provider default set` | shipped | Organization-scoped; exactly one of `--provider-id` / `--system-provider-id`. |
| `set_interface_actions` | `pipefy portal html-interface set-actions` | shipped | Interfaces `updateElement` on an HTML interface's `customCode` element; replaces its `metadata.actions` (`[]` removes them), keeping its other metadata keys and data sources, and sets or keeps `editable` (`--editable/--no-editable`). Actions are checked before the call, and each `sourceId`/`repoId` against the element's sources. Remote-safe. |
| `set_interface_measures` | `pipefy portal html-interface set-measures` | shipped | Interfaces `updateElement` on an HTML interface's `customCode` element; replaces its `metadata.measures` (`[]` removes them), keeping its other metadata keys, data sources and `editable`. Only the list's shape is checked before the call; the API owns the measure rules, and a refusal exits 1 with the API's text, naming the measures of a `MEASURE_IN_USE`. Remote-safe. |
| `set_interface_sources` | `pipefy portal html-interface set-sources` | shipped | Interfaces `updateElement` on an HTML interface's `customCode` element; replaces its data sources (`[]` removes them), keeping its `metadata` and `editable`. Sources are checked before the call. Remote-safe. |
| `set_llm_provider_active_status` | `pipefy ai-provider set-active-status` | shipped | Custom (BYOM) provider; `--active/--inactive`; org from session. |
| `add_phase_move_targets` | `pipefy phase targets --add` | shipped | `updatePhaseJumps` (replace-all on the API, no atomic add). The call reads the current connections and adds to them, with no write when every id is already connected. It does not remove a connection. Ask a pipe admin to remove it in the Pipefy UI. Each write reads the list back. Remote-safe. |
| `set_role` | `pipefy member set-role` | shipped | — |
| `set_table_record_field_value` | `pipefy record update` | shipped | (``--field-id`` + ``--value``). |
| `simulate_automation` | `pipefy automation simulate` | shipped | (`--pipe`, `--action-id`, `--sample-card`, optional JSON fragments). |
| `sort_portal_pages` | `pipefy portal page sort` | shipped | `--portal-uuid` plus ordered ids via `--page-ids` or `--ids-json`. |
| `toggle_ai_agent_status` | `pipefy agent toggle` | shipped | AI Agents domain. |
| `unpublish_sub_portal` | `pipefy portal sub-portal unpublish` | shipped | internal_api `updateSubPortalElement(subPortalUuid: null)`; sets `subPortals[].published` to false. |
| `update_ai_agent` | `pipefy agent update` | shipped | AI Agents domain; preserves disabled state (optional `disabled_at` / `--disabled-at` pass-through); use `toggle` / `toggle_ai_agent_status` to change active. |
| `update_ai_automation` | `pipefy ai-automation update` | shipped | AI Automations domain. |
| `update_ai_knowledge_base_data_lookup` | `pipefy kb data-lookup update` | shipped | Knowledge bases; full-replacement update (`--id`, `--pipe-uuid`, required `--source-repo-id`/`--output-fields`/`--conditions` every call; only `--name`/`--description` are partial). CLI gates on the read-access probe. |
| `update_ai_knowledge_base_document` | `pipefy kb document update` | shipped | Knowledge bases; metadata-only partial update (`--id`, `--pipe-uuid`, optional `--name`/`--description`, at least one); no file replacement. CLI gates on the read-access probe. |
| `update_ai_knowledge_base_plain_text` | `pipefy kb plain-text update` | shipped | Knowledge bases; partial update (`--id`, `--pipe-uuid`, optional `--name`/`--content`/`--description`, at least one). CLI gates on the read-access probe; limits fail fast client-side. |
| `update_automation` | `pipefy automation update` | shipped | (`--condition` and/or `--extra` JSON; at least one required). First-class typed `condition` replaces the rule's condition. |
| `update_card` | `pipefy card update` | shipped | (`--field-updates` JSON, optional title/labels/assignees/due-date). |
| `update_card_field` | — | N/A | MCP-only `updateCardField`. Workaround: `card update --field-updates` (`updateFieldsValues`; optional `operation` ADD/REMOVE/REPLACE). |
| `update_comment` | `pipefy card comment update` | shipped | — |
| `update_field_condition` | `pipefy field-condition update` | shipped | (`--extra` JSON). When `actions` is provided (top-level; `actions` in `extra_input` → `INVALID_ARGUMENTS`), MCP rejects `hide`/`hidden` on a `required=true` field before the mutation (phase discovered via get-by-id; best-effort if phase fields cannot be loaded). CLI still returns the raw SDK response without that honesty check (known MCP-ahead behavior). On both surfaces, a field slug in `field_address` is sent as the field `internal_id`. A slug made only of digits is sent as is. For that field, copy the `internal_id` from `get_phase_fields` or `get_start_form_fields`. |
| `update_label` | `pipefy label update` | shipped | `color` must be hex `#RGB` or `#RRGGBB` (validated before GraphQL). |
| `update_llm_provider` | `pipefy ai-provider update` | shipped | Custom (BYOM) provider; full configuration replacement via local JSON file; redacted placeholders preserve stored secrets; probe-gated. |
| `update_organization_report` | `pipefy report-org update` | shipped | Organization reports; `filter` preflight validates ReportCardsFilter shape (nested `operator` + `queries`). |
| `update_phase` | `pipefy phase update` | shipped | — |
| `update_phase_field` | `pipefy field update` | shipped | (``--extra`` JSON). Optional ``phase_id`` / ``pipe_id`` in ``--extra`` resolve slug ``field_id`` to ``internal_id`` when ``uuid`` is omitted. |
| `update_pipe` | `pipefy pipe update` | shipped | (`--name`, `--icon`, `--color`, `--preferences` JSON). |
| `update_pipe_relation` | `pipefy relation pipe update` | shipped | — |
| `update_pipe_report` | `pipefy report-pipe update` | shipped | Reports domain; `filter` preflight validates ReportCardsFilter shape (nested `operator` + `queries`). |
| `update_portal` | `pipefy portal update` | shipped | (`--name`, `--visibility`, optional `--color`, `--icon`, header flags). |
| `update_portal_page` | `pipefy portal page update` | shipped | positional portal + page UUIDs; at least one of `--title`, `--description`, `--index`. |
| `update_portal_page_layout` | `pipefy portal page layout update` | shipped | `--page-id` + `--layout` JSON only (no portal UUID on the wire). Each row needs a non-empty id, type "row", and children as non-empty strings; `[]` is an empty page. Incomplete rows are rejected before the call. |
| `update_portal_element` | `pipefy portal element update` | shipped | positional element + page UUIDs; `--type` + full `--metadata` JSON (API replace-all); one of `--data-sources` (replace-all, `'[]'` unlinks) or `--portal-uuid` (keep current bindings). |
| `update_resource_tags` | `pipefy tag add` / `pipefy tag remove` | shipped | Use `add` or `remove` for the MCP `operation`. The CLI has one command for each (`--type`, `--resource` UUID, repeatable `--tag`). Only the given tags change. The result `tags` lists the tags that the call changed. `success: false` or API errors fail the call with code `RESOURCE_TAGS_NOT_UPDATED` and those errors. With `--json`, the CLI prints the same `success: false` and `error` object on stdout. Not on the hosted profile. |
| `update_sub_portal_element` | `pipefy portal sub-portal attach` | shipped | positional portal, element, and sub-portal UUIDs; internal_api `updateSubPortalElement`. |
| `update_table` | `pipefy table update` | shipped | — |
| `update_table_field` | `pipefy table field update` | shipped | `--table` recommended; `--label`/`--description`/`--required`/`--options` or `--extra`. |
| `update_table_record` | `pipefy record update` | shipped | (``--fields`` JSON). |
| `update_tag` | `pipefy tag update` | shipped | (`--tag` UUID; at least one of `--name`, `--description`, `--category`, `--visible-to-members/--no-visible-to-members`). Sends only the given fields. Not on the hosted profile. |
| `update_webhook` | `pipefy webhook update` | shipped | — |
| `upload_attachment_to_card` | `pipefy attachment upload --card` | shipped | (also needs `--organization`, `--field`, `--file`). MCP accepts `file_path` (local) or `file_url` (downloaded, SSRF-guarded); remote-safe via `file_url`, `file_path` rejected on the hosted profile. CLI is local `--file` only. |
| `upload_attachment_to_table_record` | `pipefy attachment upload --record` | shipped | (same supporting flags as card). |
| `validate_ai_agent_behaviors` | `pipefy agent validate-behaviors` | shipped | AI Agents validation tooling. |
| `validate_ai_automation_prompt` | `pipefy ai-automation validate-prompt` | shipped | AI Automations validation tooling. |
| `validate_knowledge_base_access` | `pipefy kb validate-access` | shipped | Knowledge base read-access probe (pipe-scoped, `--pipe-uuid`); green proves read access only (`read_ai_agents`), never write entitlement. |
| `validate_llm_provider_access` | `pipefy ai-provider validate-access` | shipped | LLM provider read-access probe; green proves read access only, never write entitlement. |
| `write_interface_html` | `pipefy portal html-interface write` | shipped | Interfaces schema; writes and publishes a `customCode` element's whole HTML document; raises `HtmlValidationError` (every violation listed) on `HTML_VALIDATION_FAILED`, stores nothing. Remote-safe. |

## Row count check

```bash
uv run python -c "import ast, pathlib; p=pathlib.Path('packages/mcp/src/pipefy_mcp/tools/registry.py'); m=ast.parse(p.read_text());
for n in m.body:
    if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id=='PIPEFY_TOOL_NAMES' for t in n.targets):
        v=n.value
        if isinstance(v, ast.Call) and getattr(v.func,'id',None)=='frozenset':
            print(len(v.args[0].elts))"
```

Expect **205** tool names in `PIPEFY_TOOL_NAMES` and **205** data rows in the parity table (excluding the header rows).

When adding or removing an MCP tool, update **this file** and `PIPEFY_TOOL_NAMES` in the same change set.
