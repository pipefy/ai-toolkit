# CLI reference

The scorer lives in its own repository, [pipefy/process-benchmark](https://github.com/pipefy/process-benchmark), and runs with `uvx`. Use the same pinned source in each command. A tag always gives the same score to the same input, so do not replace it with a branch:

```bash
SOURCE="git+https://github.com/pipefy/process-benchmark@v0.1.0"
```

| Operation | Command |
|-----------|---------|
| `search_pipes` | `pipefy pipe list --name <text>` |
| Capture a pipe | `uvx --from "$SOURCE" process-benchmark capture <PIPE_ID> --out snapshot.json` |
| Score it | `uvx --from "$SOURCE" process-benchmark score snapshot.json --rubric v1 --out result.json` |
| Score it against a scenario | `uvx --from "$SOURCE" process-benchmark score snapshot.json --rubric v1 --scenario purchase-approval --out result.json` |
| List the scenarios | `uvx --from "$SOURCE" process-benchmark scenarios` |
| Compare repeated runs | `uvx --from "$SOURCE" process-benchmark compare <FOLDER>` |

The exit code is 0 for a complete score, 3 for a range and 2 for an error.

`score` prints a report and writes the full JSON to the `--out` file. Read the numbers from either of them.

When a role is unclear, write a bindings file and add `--bindings bindings.json`. The [README](https://github.com/pipefy/process-benchmark/blob/v0.1.0/README.md) shows the format, and also the `run.json` that the comparison needs.
