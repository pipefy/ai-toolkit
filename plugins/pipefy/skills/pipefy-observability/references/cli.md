# CLI reference

| Command | Read-only | Purpose |
| ----- | ----------- | --------- |
| `pipefy agent logs list` | Yes | Execution history for a specific AI agent. |
| `pipefy agent logs get` | Yes | Single execution detail for an AI agent log entry. |
| `pipefy automation logs --automation` | Yes | Execution history for an automation (by automation ID). |
| `pipefy automation logs --repo` | Yes | Automation logs filtered by pipe. |
| `pipefy usage agents` | Yes | Org-level AI agent execution count and trends. `--filters` takes a JSON object with the keys `action`, `event`, `pipes` (pipe UUIDs), and `status`, each a list. The `--sort` JSON takes `by` and `order`. |
| `pipefy usage automations` | Yes | Org-level automation execution stats, with the same `--filters` and `--sort` as `pipefy usage agents`. Each row lists its `tags`, which are the tags of the automation's pipe. To filter or group by tag, read those `tags`. The schema also accepts `tagsUuids`, but in tests the API failed with a server error or ignored it. |
| `pipefy usage execution-metrics` | Yes | Per-automation execution metrics (totalRuns, success/failure rate, avg duration, lastRun) over a rolling window; partial success returns `partial_errors` for denied ids. |
| `pipefy usage credits` | Yes | AI credit consumption and remaining balance. |
| `pipefy export automation-jobs` | Yes | Trigger async export of automation job history. |
| `pipefy automation export status` | Yes | Poll export job status (after `export_automation_jobs`). |
| `pipefy export automation-jobs-csv` | Yes | Download finished automation-jobs export as CSV text. |
