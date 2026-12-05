---
name: pipefy-observability
description: >
  Use this skill when the user wants to check AI agent logs, automation
  execution logs, org-level usage stats, AI credit consumption, or export
  automation job history.
tags: [pipefy, observability, logs, usage, credits, exports]
---

# Observability

Read the [MCP reference](references/mcp.md) or [CLI reference](references/cli.md) for the surface you are using. Load only the relevant reference.

Monitor AI agent and automation execution, usage stats, credit consumption, and export job history.

---

## Identifiers reference

Full identifier map: [observability identifiers](https://github.com/pipefy/ai-toolkit/blob/main/docs/mcp/tools/identifiers.md#observability).

| Concept | What tools expect | How to obtain |
|---------|-------------------|---------------|
| **Pipe for AI agent logs** | `repo_uuid` — the pipe **UUID** | `get_pipe` with numeric `pipe_id`; use `pipe.uuid`. |
| **Automation for logs** | `automation_id` — numeric | `get_automations pipe_id=...` |
| **Org for usage stats** | `organization_uuid` — UUID **or** numeric org id | `get_organization` returns the `uuid`; a numeric id also works (resolved server-side). Execution-metrics / export take numeric `organization_id`. |

---

## Tools

| Operation | Read-only | Purpose |
| ------------ | ----------- | --------- |
| `get_ai_agent_logs` | Yes | Execution history for a specific AI agent. |
| `get_ai_agent_log_details` | Yes | Single execution detail for an AI agent log entry. |
| `get_automation_logs` | Yes | Execution history for an automation (by automation ID). |
| `get_automation_logs_by_repo` | Yes | Automation logs filtered by pipe. |
| `get_agents_usage` | Yes | AI credits that the AI agents of an org consumed in a date range. Returns a total and a row for each agent. The unit is AI credits, not executions. Optional `filters` take the keys `action`, `event`, `pipes` (pipe UUIDs), and `status`, each a list. Optional `sort` takes `by` and `order`. Each row lists its `tags`. Returns the first page of rows (see "Steps: total usage by tag"). |
| `get_automations_usage` | Yes | Execution count of the automations of an org in a date range. Returns a total and a row for each automation. It takes the same `filters` and `sort` as `get_agents_usage`. Each row lists its `tags`, which are the tags of the automation's pipe. To filter or group by tag, read the `tags` on each row. The schema also accepts a `tagsUuids` filter key, but in tests the API failed with a server error or ignored it. Returns the first page of rows (see "Steps: total usage by tag"). |
| `get_automation_execution_metrics` | Yes | Per-automation execution metrics over `FIFTEEN_MINUTES`, `SIXTY_MINUTES`, `TWELVE_HOURS`, or `TWENTY_FOUR_HOURS`; partial success returns `partial_errors` for denied ids. |
| `get_ai_credit_usage` | Yes | AI credit consumption and remaining balance. |
| `export_automation_jobs` | No | Trigger async export of automation job history. |
| `get_automation_jobs_export` | Yes | Poll export job status (after `export_automation_jobs`). |
| `get_automation_jobs_export_csv` | Yes | Download finished automation-jobs export as CSV text. |

---

## Steps — diagnose a failing AI agent

1. **Get the pipe UUID** (not the numeric pipe ID):

   Operation: `get_pipe pipe_id=67890`

   Capture `pipe.uuid` from the response.

2. **Fetch recent agent logs:**

   Operation: `get_ai_agent_logs repo_uuid=<UUID> first=30`

3. **Identify the failed execution** — look for `status: failed` entries.

4. **Check credit usage** if the agent stopped unexpectedly:

   Operation: `get_ai_credit_usage organization_uuid=123 period="current_month"`

5. **Fix and re-enable** — update the agent config (see `pipefy-ai-agents`) and toggle status:

   Operation: `toggle_ai_agent_status` with the agent UUID and `active=true` (SDK: `agent_uuid`; MCP: `uuid`).

---

## Steps — export automation history as CSV

1. **Trigger the export:**

   Operation: `export_automation_jobs organization_id=123 period="current_month"`

2. **Poll for completion:**

   Operation: `get_automation_jobs_export export_id=<EXPORT_ID>`

   Repeat until `status` is `finished` or `failed`.

   A finished export also carries `fileUrl`, a signed link to the xlsx. It expires 1 hour after the read that returned it, and anyone holding it can download the file until then. When you hand it to the user, say that it expires in 1 hour; for a fresh link, poll again.

3. **Fetch CSV text** (when finished):

   Operation: `get_automation_jobs_export_csv export_id=<EXPORT_ID>`

---

## Steps: total usage by tag

`get_agents_usage` and `get_automations_usage` return the first page of rows and take no cursor. When `pageInfo.hasNextPage` is true, a total by tag from these rows is incomplete.

1. **Read the first page:**

   Operation: `get_automations_usage organization_uuid=<ORG_UUID> filter_date_from=<ISO8601> filter_date_to=<ISO8601>`

   If `automations.pageInfo.hasNextPage` is false, add the `usage` of the rows by tag and stop.

2. **Read each page** when `hasNextPage` is true. Run this query through `execute_graphql`. It sends `first` and `after` on the `automations` connection:

   ```graphql
   query AutomationsUsagePage(
     $organizationUuid: ID!
     $filterDate: DateRange!
     $filters: FilterParams
     $search: String
     $sort: SortCriteria
     $first: Int
     $after: String
   ) {
     automationsUsageDetails(
       organizationUuid: $organizationUuid
       filterDate: $filterDate
       filters: $filters
       search: $search
       sort: $sort
     ) {
       automations(first: $first, after: $after) {
         totalCount
         pageInfo { hasNextPage endCursor }
         nodes { id name usage tags { uuid name category { uuid name } } }
       }
     }
   }
   ```

   Variables for the first page of the call in step 1, which has no filter:

   ```json
   {
     "organizationUuid": "<ORG_UUID>",
     "filterDate": { "from": "2026-01-01T00:00:00Z", "to": "2026-01-31T23:59:59Z" },
     "first": 50,
     "after": null
   }
   ```

   The query must count the same rows as the call in step 1. Send the organization, the date range, and each `filters`, `search`, and `sort` value of that call. Do not add a filter that the call did not have. If the user asked for a filter, send it on each page. `organizationUuid` takes the organization UUID. The numeric id is not valid in this query.

   Start with `after: null`. That page holds the same rows as step 1, so count only the rows of the query. Count each page one time. For each subsequent page, send the `pageInfo.endCursor` of the page before it as `after`.

3. **Add the usage by tag** when `pageInfo.hasNextPage` is false. `totalCount` gives the number of rows to expect.

For AI agents, start with `get_agents_usage` and read `agents.pageInfo.hasNextPage`. In the query, replace `automationsUsageDetails` with `agentsUsageDetails` and `automations` with `agents`. If `execute_graphql` is not available, tell the user that the totals cover only the first page.

---

## Success criteria

- Agent logs show execution timestamps and statuses.
- Credit usage shows remaining balance; no unexpected drops.
- CSV export downloads successfully and contains expected automation history.

## Failure modes

- **`get_ai_agent_logs` returns empty:** use the pipe **UUID** (e.g., `abc123-...`), not the numeric pipe ID. Get UUID from `get_pipe`.
- **`get_automation_jobs_export` stays in `processing`:** large exports take time. Wait at least 60 seconds between polls. If still `processing` after several minutes, retry the export trigger.
- **Credit usage shows 0 remaining:** alert the user — AI features will stop working until credits are replenished. Escalate to the Pipefy admin.

## See also

- `pipefy-ai-agents` — create and configure AI agents.
- `pipefy-automations` — create and debug automation rules.
