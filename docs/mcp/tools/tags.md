# Organization tags

Tags label pipes and database tables in an organization. Each tag belongs to one tag category. These tools read the tags of an organization or of one resource. They also create and change a tag, and add tags to a resource or remove them.

---

## Tools

| Tool | Read-only | Hosted profile | Role |
|------|-----------|----------------|------|
| `get_tags` | Yes | Yes | The tags of an organization, grouped by category (`organization_id`, optional `search`). Each tag has `taggedResources.total`. |
| `get_resource_tags` | Yes | Yes | Every tag of the organization by category, with `onResource` for one pipe or database table (`resource_type`, `resource_uuid`, optional `search`, `first`, `after`). |
| `create_tag` | No | No | Create a tag (`organization_id`, `name`, optional `description`, `tag_category_uuid`, `visible_to_members`). |
| `update_tag` | No | No | Change a tag (`tag_uuid` and at least one of `name`, `description`, `tag_category_uuid`, `visible_to_members`). The tool sends only the fields that you give. The tool rejects a blank `tag_category_uuid` before it calls the API. |
| `update_resource_tags` | No | No | Add tags to a resource or remove them (`resource_type`, `resource_uuid`, `operation` `add` or `remove`, `tag_uuids`). |

The CLI twins are in the `pipefy tag` group: `list`, `resource`, `create`, `update`, `add`, and `remove`. See [parity.md](../../parity.md).

## Identifiers

- `organization_id` takes the organization UUID or the numeric organization id. A numeric id costs one more query to find the UUID.
- `resource_type` is `pipe`, or `database` for a database table. Case and surrounding spaces do not matter.
- `resource_uuid` is the UUID of the pipe or the table. The tools reject a numeric pipe id or a table id before the call. For a pipe, read the `uuid` field of `get_pipe`. For a table, read the `uuid` field of `get_table` or `get_tables`.
- `tag_uuid` and `tag_uuids` are tag UUIDs from `get_tags`. A category UUID is the `uuid` of a category in `get_tags`.

## Read the tags of a resource

`get_resource_tags` returns every tag of the organization, not only the tags on the resource. The tags on the resource have `onResource: true`. Pages go over tag categories, and each category lists its tags. `first` takes 1 to 500 categories per page (default 50).

## Create a tag

- Without `tag_category_uuid`, the API puts the tag in the default category of the organization. The tool rejects a blank `tag_category_uuid` before it calls the API.
- With `tag_category_uuid`, the tool compares the category of the new tag with that UUID. The API can save the tag in the default category when the UUID is not a category of the organization.
- When the two categories differ, the tool returns an error with `error.code` `TAG_CATEGORY_MISMATCH`, and the tag exists. `error.details.tag` holds the tag UUID and the category that the API used. `error.details.requested_tag_category_uuid` holds the UUID of the call.
- Do not call `create_tag` again. Call `update_tag` with that tag UUID and a category UUID from `get_tags`. The CLI prints the same message on stderr and exits 1. With `--json`, the CLI prints the same `success: false` and `error` object on stdout.

## Add and remove tags

- `add` and `remove` change only the tags in `tag_uuids`. Other tags stay on the resource. `remove` keeps the tag in the organization.
- In the result, `tags` lists the tags that the call added or removed. Read `get_resource_tags` to see which tags remain on the resource.
- The change shows in the next `get_resource_tags` (`onResource`) and `get_tags` (`taggedResources.total`) read.
- When the API returns `success: false` or a non-empty `errors` list, the tool returns an error with `error.code` `RESOURCE_TAGS_NOT_UPDATED`. `error.details` holds the API `errors` and the `tags` that changed. The API can apply part of the list, so read the tags again before you retry. The CLI prints the same message on stderr and exits 1. With `--json`, the CLI prints the same `success: false` and `error` object on stdout.

### Validate tag input in the SDK

The MCP tool and `ResourceTagsChange.parse()` take the same arguments. For `ResourceTagsChange.model_validate()`, put `resource_type` and `resource_uuid` under `resource`. The SDK and MCP ignore case and surrounding spaces in `operation` and `resource_type`. Use lowercase values for both fields to match both JSON schemas.

```json
{
  "resource": {
    "resource_type": "pipe",
    "resource_uuid": "11111111-2222-4333-8444-555555555555"
  },
  "operation": "add",
  "tag_uuids": [
    "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
  ]
}
```

## Permissions

The API can return `Permission denied` to a caller that has no role on the pipe, also when the caller is an organization admin. A caller with the admin role on the pipe can read the tags of that pipe and add or remove them.

## Limits

- No tool or CLI command deletes a tag or creates a tag category.
- `create_tag`, `update_tag`, and `update_resource_tags` are not on the hosted profile (`mcp.pipefy.com`). Use a local server or the CLI for them.
