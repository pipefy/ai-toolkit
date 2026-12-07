# MCP controls and examples

- Same conventions as pipe building: `introspect_type` on inputs such as `CreateTableFieldInput` / `UpdateTableFieldInput`, `debug=true` on mutations.

- **Pagination:** `get_table_records` and `find_records` support `first` / `after`. With the unified MCP envelope, read top-level `pagination.has_more` and `pagination.end_cursor` (and `pagination.page_size`) and pass `after=end_cursor` for the next page (default page size is 50).

- **Legacy mutation envelope.** Several table mutation tools still return the GraphQL operation name as a nested key under `result` (for example `result.createTableRecord`). Read the payload inside that key; shape may differ from tools that already use the unified envelope.

Always call without `confirm=true` first, surface the preview (including `confirmation_token`) to the user, then call again with `confirm=true` and that token after explicit approval.

```text
search_tables table_name="Customers"
```

```text
find_records table_id=456 field_id="email" field_value="user@example.com"
```

```text
set_table_record_field_value record_id=789 field_id="status" value="Active"
```

```text
update_table_record record_id=789 fields={"title":"Updated title"}
```

Attachment uploads: exactly one source, `file_path` (local profile only) or `file_url` (downloaded, SSRF-guarded; any profile — required on the hosted server). See `pipefy-attachments`.

Never delete in a single call.

## Tags

The hosted server at `mcp.pipefy.com` has only the tag reads, `get_tags` and `get_resource_tags`. It does not have `create_tag`, `update_tag`, or `update_resource_tags`. To write tags, use a local MCP server or the CLI.

```text
update_resource_tags resource_type="database" resource_uuid="<table_uuid>" operation="REMOVE" tag_uuids=["<tag_uuid>"]
```

The tag tools have no preview step. When the API answers `success: false` or a non-empty `errors` list, `update_resource_tags` returns a tool error with code `RESOURCE_TAGS_NOT_UPDATED`. `error.details` holds the API's `errors` and `tags`. The API can apply part of the list, so read `get_resource_tags` again before you retry. `get_resource_tags` pages over tag categories: read `pagination.has_more` and pass `after=end_cursor` for the next page.
