# CLI reference

| Command | Read-only | Purpose |
| ----- | ----------- | --------- |
| `pipefy agent logs list` | Yes | Execution history for a specific AI agent. |
| `pipefy agent logs get` | Yes | Single execution detail for an AI agent log entry. |
| `pipefy automation logs --automation` | Yes | Execution history for an automation (by automation ID). |
| `pipefy automation logs --repo` | Yes | Automation logs filtered by pipe. |
| `pipefy usage agents` | Yes | AI credits that the AI agents of an org consumed in a date range. Returns a total and a row for each agent. The unit is AI credits, not executions. `--filters` takes a JSON object with the keys `action`, `event`, `pipes` (pipe UUIDs), and `status`, each a list. The `--sort` JSON takes `by` and `order`. Prints the first page of rows. |
| `pipefy usage automations` | Yes | Execution count of the automations of an org in a date range. Returns a total and a row for each automation. It takes the same `--filters` and `--sort` as `pipefy usage agents`. Each row lists its `tags`, which are the tags of the automation's pipe. To filter or group by tag, read those `tags`. The schema also accepts `tagsUuids`, but in tests the API failed with a server error or ignored it. Prints the first page of rows. |
| `pipefy usage execution-metrics` | Yes | Per-automation execution metrics (totalRuns, success/failure rate, avg duration, lastRun) over a rolling window; partial success returns `partial_errors` for denied ids. |
| `pipefy usage credits` | Yes | AI credit consumption and remaining balance. |
| `pipefy export automation-jobs` | Yes | Trigger async export of automation job history. |
| `pipefy automation export status` | Yes | Poll export job status (after `export_automation_jobs`). |
| `pipefy export automation-jobs-csv` | Yes | Download finished automation-jobs export as CSV text. |

## Total usage by tag

`pipefy usage agents` and `pipefy usage automations` print the first page of rows and take no cursor. When `pageInfo.hasNextPage` is true in the `--json` output, a total by tag from these rows is incomplete. Read each page with the AutomationsUsagePage document in the skill. For `pipefy usage agents`, replace `automationsUsageDetails` with `agentsUsageDetails` and `automations` with `agents` in that document.

```bash
pipefy graphql exec -q '<AutomationsUsagePage document in the skill>' --vars '{"organizationUuid": "<ORG_UUID>", "filterDate": {"from": "2026-01-01T00:00:00Z", "to": "2026-01-31T23:59:59Z"}, "first": 50, "after": null}' --json
```

The variables must select the same rows as the `pipefy usage` command. The example is for a command with no `--filters`, `--search` or `--sort`. If the command has one of them, send its value as `filters`, `search` or `sort` on each page. `organizationUuid` takes the organization UUID. The numeric id is not valid in this query. The page with `after: null` holds the rows that the command printed, so count only the rows of the query. On each page, change only `after`, which takes the `pageInfo.endCursor` of the page before it. Stop when `pageInfo.hasNextPage` is false.
