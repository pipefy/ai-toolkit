# MCP controls and examples

- **CLI users:** read [cli.md](cli.md) for the command equivalents.
- **Response shape.** Every tool here returns both `result` (a pretty-printed JSON string) and `data` (the parsed dict). Read `data`: `data.repos`, `data.fields`, `data.interfaces`, and for an interface `data.uuid` and `data.pages`.
- **Sources are checked before any network call.** `create_html_interface` and `set_interface_sources` reject a malformed `data_sources` list (duplicate `id` or `name`, an empty or over-long `fieldKeys`, more than 10 sources) with `INVALID_ARGUMENTS` and change nothing.
- **Actions are checked before the update.** `set_interface_actions` rejects a malformed `actions` list (unknown `kind`, a bad or repeated `actionId`, `display: "page"` without `pageId`, no `automationIds`, a `defaultValues` item that is not `{fieldId, fieldType, value}`, whose `fieldId` is not a uuid or repeats another one, or that is on `openRecord` or `triggerAutomation`, more than 50 actions) with `INVALID_ARGUMENTS` naming `actions[index].key` (`actions[index].defaultValues[index].key` for a default value), and an action whose `sourceId`, `repoId` or `fieldKeys` the element's sources lack with an error listing each one; neither changes anything.
- **Measures are checked by the API.** `set_interface_measures` rejects only a list with more than 20 items, an item that is not an object, or a repeated `id`, with `INVALID_ARGUMENTS`. Every other rule (operation, operands, `filter`) comes back as the API's own message naming the measure; nothing changes. Removing or renaming a measure the published HTML still binds returns a message listing those measures.
- **Create-then-write failure.** When `create_html_interface` creates the interface but the write fails, the error's `details` carries `uuid`, `page_id`, and `element_id`. Pass `page_id` and `element_id` to `write_interface_html`. When the create returns no page, `details` carries only `uuid`; pass it to `get_interface_html`.
- **Deleting a duplicate.** `delete_portal` is a two-step call: the first returns a preview with a `confirmation_token`. Show the preview to the user, and only after their approval call again with `confirm=true` and that token.

```text
get_interface_html_guidelines organization_uuid=<org_id>
list_interface_repos organization_id=<org_id> interface_uuid=<interface_uuid>
write_interface_html page_id=<page_id> element_id=<element_id> content=<document>
delete_portal portal_uuid=<interface_uuid>
```
