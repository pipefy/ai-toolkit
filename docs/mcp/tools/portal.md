# Portal

Read and manage Pipefy portals (Interfaces schema): list org portals, fetch detail, create/update/delete portal metadata, manage pages (create, update, delete, sort, layout), manage page elements (create, update, delete, duplicate), manage sub-portals (create, attach, publish, unpublish, detach, delete), HTML interfaces (list, read, create, write, data sources, measures, actions), and fetch the HTML/CSS authoring rules for `customCode` content. **30 tools** — parity matrix rows in [`docs/parity.md`](../../parity.md).

Most portal tools call the **Interfaces** GraphQL endpoint (`interfaces_graphql_url`, default `https://app.pipefy.com/graphql/interfaces`), derived from `PIPEFY_BASE_URL`. Sub-portal **attach**, **publish**, **unpublish**, **detach**, and **delete** use **internal_api** (`<PIPEFY_BASE_URL>/internal_api`); only **`create_sub_portal`** uses Interfaces (`createSubPortal`).

---

## Endpoints

| Surface | URL (prod default) | Used by |
|---------|-------------------|---------|
| **Interfaces** | `https://app.pipefy.com/graphql/interfaces` | Portal/page/element CRUD, `list_portals`, `get_portal`, `create_sub_portal` |
| **internal_api** | `https://app.pipefy.com/internal_api` | `update_sub_portal_element`, `publish_sub_portal`, `unpublish_sub_portal`, `delete_sub_portal_element`, `delete_sub_portal` |
| **Public GraphQL** | `https://app.pipefy.com/graphql` | Org UUID resolution when `organization_uuid` is numeric (not a portal mutation) |

Set **`PIPEFY_BASE_URL`** once for non-prod hosts; all three paths above follow. Per-URL env vars such as `PIPEFY_INTERFACES_GRAPHQL_URL` are **ignored** (legacy); see [`docs/config.md`](../../config.md#environment-variables).

---

## Permissions

Portal **write** tools require Pipefy permissions on the target organization:

| Permission | Typical use |
|------------|-------------|
| **`create_portal`** | Bootstrap the org main portal (`create_portal`), read paths when the token can manage portals |
| **`manage_portals`** | Page/element CRUD, sub-portal publish/unpublish, destructive deletes |

`PERMISSION_DENIED` on Interfaces or internal_api returns MCP `{ success: false }` with a message naming **`create_portal`** or **`manage_portals`**. Tokens scoped only to pipes/cards (default org on many service accounts) often fail portal writes — use an org where the token has portal admin scope.

Integration tests (`pytest -m integration -k portal`) need **`PIPEFY_PORTAL_ORG_UUID`** pointing at such an org; see [Testing](#testing).

---

## Identifiers

> Full cross-tool map: [identifiers.md](identifiers.md#organization-portal-relations-reports).

| Concept | Tool parameter | Notes |
|--------|----------------|-------|
| **Organization for list/create** | `organization_uuid` on `list_portals`, `create_portal` | Organization **UUID** or **numeric org id** (string or unquoted integer via MCP). Numeric ids resolve to UUID via public GraphQL before the Interfaces call. |
| **Portal for detail/writes** | `portal_uuid` on `get_portal`, `update_portal`, `delete_portal` | Portal interface UUID from `list_portals` (`uuid`) or Pipefy UI. |
| **GraphQL `id` vs agent `uuid`** | Responses | Interfaces returns field **`id`**; SDK/MCP normalize to **`uuid`** in payloads (same value). |

See [Pipefy IDs in pipes & cards](pipes-and-cards.md#pipefy-ids-type-safety) for MCP integer coercion.

### Wire naming (maintainers)

| Layer | Convention | Examples |
|-------|------------|----------|
| Interfaces mutations | snake_case input fields; `data_sources` entries nest camelCase `repoId` / `fieldKeys` | `interface_uuid`, `page_id`, `element_id`, `page_ids`, `data_sources` |
| Interfaces exceptions | camelCase | `duplicateElement`: `elementUuid`, `interfaceUuid`, `pageUuid`; `createSubPortal`: `mainPortalUuid` |
| internal_api | camelCase variables | `portalUuid`, `elementId`, `subPortalUuid` |

---

## Main vs sub-portals (publish semantics)

Each organization has **at most one main portal** (`subType: portal`). Additional `list_portals` rows may be **sub-portals**. Use `get_portal` for pages, elements, and nested `subPortals`.

| Surface | `published` meaning |
|---------|---------------------|
| **Main portal** | Always `true` on `get_portal` (Interfaces invariant). **Public** hub access is **`update_portal(visibility="public")`**, not the `published` flag. |
| **Sub-portal** | `get_portal` → `subPortals[].published` after attach/publish on a `forms` element in `pages[0]`. |

Do **not** publish via `createElement(type: subPortal)` — live API expects an existing **`forms`** slot wired with **`updateSubPortalElement`** (internal_api). Sub-portals may also appear under **`pages[].elements[]`** with `type: subPortal` while top-level `subPortals[]` is empty.

**`list_portals`** does not return `published` or page detail — call **`get_portal`**.

Attach, publish, and unpublish require an element from the first portal page, `get_portal` → `pages[0].elements`. The API rejects elements on later pages. If the first page has no suitable forms slot, create a forms element on that page. Place the element in the page layout when visitors need a visible tile.

The SDK requires `updateSubPortalElement.success` to be `true`. A false or missing success value raises `PipefyAPIError` with the target IDs and the API's reasons. For example, the reason is `Page already added` when the sub-portal is already on another element of the portal. The API can send a reason in the caller's language. To move a sub-portal, unpublish it from its current element first. MCP returns a failure result. CLI prints the error and exits with code 1.

---

## Page element types (`InterfacePageElementType`)

Sixteen values accepted by `create_portal_element` / `update_portal_element` (SDK `PortalElementType`):

| `type` | Metadata expectations (SDK) | Agent notes |
|--------|----------------------------|-------------|
| `text` | Opaque JSON | Rich text / static content |
| `table` | Opaque JSON | Table widget |
| `field` | Opaque JSON | Single field display |
| `embedLink` | Opaque JSON | Embedded link |
| `embedVideo` | Opaque JSON | Embedded video |
| `embedImage` | Opaque JSON | Embedded image |
| `button` | Opaque JSON | Action button |
| `divider` | Opaque JSON | Visual separator |
| `link` | **`linkName`** required; optional **`linkUrl`** | Not `url` / `label` |
| `forms` | **`name`** required (non-empty) | Pipe linkage via `data_sources` (`repoId`); **sub-portal publish targets `forms` elements** |
| `pages` | Opaque JSON | Page navigation widget |
| `subPortal` | Optional **`subPortalUuid`** | Prefer internal_api attach/publish; do not rely on `createElement` alone |
| `automationButton` | Opaque JSON | Automation trigger |
| `contentBlock` | Opaque JSON | Content block |
| `document` | Opaque JSON | Document widget |
| `customCode` | Opaque JSON | HTML interfaces only (`contentModeHtml`): the element whose HTML is written with `writeHtmlDocument`. Read it back with `get_interface_html`. |

**`update_portal_element`:** `metadata` is **replace-all** on the wire (`updateElement.metadata` required every time). Send the full blob, not a patch. `data_sources` is replace-all too, and the API rejects an update without it: `[]` unlinks the element from its pipe or table. To keep the current data sources, omit `data_sources` and pass `portal_uuid`; the SDK reads them from `get_portal` (`pages[].elements[].dataSources`) and sends them back, together with the element's stored `editable` unless you pass one (the API rejects an update whose data source lists `fieldKeys` without `editable`). Every update passes one of the two; omitting both is rejected before any call. An element with no bindings (`link`, `text`) can pass `data_sources: []`, which skips the read.

**`data_sources`:** Each entry needs a pipe repo id as `repoId` (the declared Interfaces field, plus optional `fieldKeys` / `field_keys`). A source's `id`, `name` and `filters` are sent when set; a `customCode` element needs an `id` and a `name` on every source. Unknown keys are skipped with an SDK warning. For an HTML interface, use `set_interface_sources`, which checks the sources before the call.

---

## Tools

| Tool | Read-only | Role |
|------|-----------|------|
| `list_portals` | Yes | Flat list: `uuid`, `name`, `visibility`, `subType`. Optional `search_term`. |
| `list_interfaces` | Yes | An organization's HTML interfaces (`contentModeHtml`). Optional `search_term`. Grid portals and sub-portals are not returned here (use `list_portals`). |
| `get_interface_html` | Yes | HTML interface with each `customCode` element's live document. Raises on a grid-layout interface (use `get_portal`). |
| `create_html_interface` | No | Creates an interface with one `customCode` page and writes its HTML in one call; optional `data_sources`, `color` (defaults to `blue`). |
| `write_interface_html` | No | Writes and publishes a `customCode` element's whole HTML document; raises on invalid HTML (every violation listed), stores nothing. |
| `get_interface_html_guidelines` | Yes | Optional `organization_uuid` (UUID or numeric id) returns that organization's rules, which may allow more than the defaults, for example `<iframe>` embeds: when `allowedTags` lists `iframe`, `embedRule` says how to write one. Without it the rules are the defaults. A uuid that names no organization, or one the caller cannot see, gets the default rules with `embedRule` null and no error. A numeric id that is not one of the caller's organizations is refused with an error. So if embeds were expected but `allowedTags` does not list `iframe`, check the organization id. Optional `include_design_system` (default false) also returns the `designSystem` component catalog, which is most of the response; HTML/CSS authoring rules, the `data-pfy-*` vocabulary (`dataPfyVocabulary`: what each attribute does, for most which element it goes on, and the value it takes), `customElements` (custom elements a page may use beyond `allowedTags`; returned even without `include_design_system`), and the data-source filter format for `customCode` content. |
| `list_interface_repos` | Yes | Numeric `organization_id`, optional `interface_uuid` and `repo_name`; the pipes and tables an HTML interface can take as data sources. |
| `get_interface_repo_fields` | Yes | `repo_uuid`, optional `interface_uuid`; the repo's custom fields, each keyed by `uuid`. |
| `set_interface_sources` | No | `interface_uuid`, `page_id`, `element_id`, `data_sources`; replaces a `customCode` element's sources. |
| `set_interface_actions` | No | `interface_uuid`, `page_id`, `element_id`, `actions`, optional `editable`; replaces a `customCode` element's `metadata.actions`. |
| `set_interface_measures` | No | `interface_uuid`, `page_id`, `element_id`, `measures`; replaces a `customCode` element's `metadata.measures`. |
| `get_portal` | Yes | Full portal: `published`, `pages[]`, `elements[]`, `subPortals[]`. |
| `create_portal` | No | Idempotent main portal (`findOrCreateInterfaceByTemplate`). |
| `update_portal` | No | `name`, `visibility` (`internal` \| `private` \| `public`), `color`, `icon`, `display_pipefy_header`. |
| `delete_portal` | No | Irreversible; MCP two-step with `confirmation_token`; CLI `--yes`. |
| `create_portal_page` | No | `interface_uuid` + `title`; optional `description`, `index`, `elements`. |
| `update_portal_page` | No | Page metadata; at least one field. |
| `delete_portal_page` | No | Irreversible; MCP two-step with `confirmation_token`; CLI `--yes`. |
| `sort_portal_pages` | No | `page_ids` ordered list. |
| `update_portal_page_layout` | No | `page_id` + `layout` JSON only (no portal UUID on wire). |
| `create_portal_element` | No | `page_id`, `type`, `metadata`; optional `data_sources`, `element_id`, `layout` (full row array with a row listing `element_id`: creates and places in one call). |
| `update_portal_element` | No | Full `metadata` replace; `data_sources` replaces the bindings, or omit it and pass `portal_uuid` to keep them. |
| `delete_portal_element` | No | Irreversible. Optional `layout` (full row array with `element_id` removed from every row) prunes the grid in the same call; a row still listing `element_id` is rejected. MCP: send the same `layout` on the preview and the confirm call, since the token covers those rows. |
| `duplicate_portal_element` | No | Same page; `element_id`, `portal_uuid`, `page_id`. |
| `create_sub_portal` | No | Interfaces `createSubPortal`; `main_portal_uuid`, optional `name`. |
| `update_sub_portal_element` | No | Attach (internal_api `updateSubPortalElement`). |
| `publish_sub_portal` | No | Same mutation with `subPortalUuid` on a **`forms`** element. |
| `unpublish_sub_portal` | No | `updateSubPortalElement(subPortalUuid: null)`. |
| `delete_sub_portal_element` | No | Detach wiring (`deleteSubPortalElement`). |
| `delete_sub_portal` | No | Delete interface (`deleteSubPortalInterface`). |

**`create_html_interface`:** runs `createInterface` then `writeHtmlDocument` under one call. A write failure after a successful create returns the new interface's `uuid`, `page_id` and `element_id`, so retry with `write_interface_html` using those ids instead of calling `create_html_interface` again, which would create a second, orphaned interface. `color` is optional (defaults to `blue`); pick one of the 12 accepted values for a specific one.

**HTML interface data sources:** declare sources before writing the HTML that reads them. `list_interface_repos` lists the repos the interface can read: for an interface that is not a portal, the published pipes and tables you administer. A successful listing does not show that the interface exists: an unknown `interface_uuid` is listed like an interface that is not a portal, and an organization you cannot see lists nothing, both without an error, so confirm the interface with `get_interface_html`. `get_interface_repo_fields` lists a repo's custom fields; a field's key is its `uuid`, and built-in keys such as `title` come from `get_interface_html_guidelines` (`filters.fixedColumnNames`). `set_interface_sources` replaces the element's sources and returns them as sent, once the update reports success; they are not read back, so call `get_interface_html` for the stored sources. Each source needs a unique `id` (the handle the HTML reads it by) and `name`, a `repoId` from `list_interface_repos`, 1 to 30 `fieldKeys`, and `filters` as a filter tree or null; at most 10 sources. The tool reads the element and sends its `metadata` and `editable` back, so they are kept. A source on a repo you cannot bind returns "Permission denied for a data source". The API refuses the update while an action in `metadata.actions` fails its checks, because it names a source the list drops or a page or automation that was deleted; change or drop that action with `set_interface_actions` first.

**HTML interface measures:** declare measures after the sources they read and before writing the HTML that binds them, as `get_interface_html_guidelines` describes. The API refuses a write that binds an undeclared id (`UNKNOWN_MEASURE`) and stores nothing, so a new page with charts is created without the bindings, then the measures are declared, then the HTML is written with `write_interface_html`. `set_interface_measures` replaces the list (`[]` removes them all) and returns it as sent once the update reports success; call `get_interface_html` for the stored `metadata.measures`. The measure rules (id format, operations and what each takes, filters) are in the tool's description. The tool checks only the list's shape (20 items, objects, unique `id`); the API checks every measure against the sources sent in the same call and answers a refused measure with a message naming it. The API refuses to drop or rename a measure the published HTML still binds, and the tool says which ones: write the HTML without their bindings first. The tool reads the element and sends its `metadata` (actions included), sources and `editable` back, so they are kept.

**HTML interface actions:** declare actions after the sources they name and before writing the HTML that runs them. A `<button data-pfy-action="<actionId>">` runs the action of that id from the element's `metadata.actions`; an undeclared id runs no action. `set_interface_actions` replaces the list (`[]` removes them all) and returns it as sent, with the `editable` flag sent, once the update reports success; call `get_interface_html` for the stored `metadata.actions`. Each action needs an `actionId` of 1 to 64 letters, digits, underscores or hyphens, unique within the element, and a `kind`; at most 50 actions:

- `openStartForm` with `repoId`, the `repoId` of one of the element's sources: opens that repo's start form. Optional `defaultValues` fills start form fields when the form opens: a list of `{fieldId, fieldType, value}`. `fieldId` is the field's `uuid` in lower case and `fieldType` its `type`, from `get_interface_repo_fields`; keep the fields whose `phaseId` is the `startFormPhaseId` that `get_pipe` returns and whose `archived` is false. `value` is one `{{...}}` marker for `short_text`, `long_text`, `email` and `number` (the API refuses a fixed value there), one of the field's options for select and radio fields, a list of options for a checklist, and a list of card or record ids (strings of digits) for a connector. The tool checks only that shape: `fieldId` a lower case uuid that no other item repeats, no other key, and a `value` that is not null. `openRecord` and `triggerAutomation` refuse `defaultValues`, and `openCard` drops it like any other key; the API refuses a field that is not on the start form, a `fieldType` that is not the field's and an option the field does not offer, and checks the markers, as `dataPfyVocabulary` describes them once it describes `defaultValues`.
- `openRecord` with `sourceId`, the `id` of one of the element's sources, and optional `display` (`modal`, the default, or `page`), `fieldKeys` (keys of that source for the modal to show) and `pageId` (required with `page`: a record layout page of the interface for the source's repo).
- `triggerAutomation` with `sourceId`, `automationIds` (one or more manually triggered automations of the source's repo, each a string of digits) and optional `label`.
- `openCard` with no other key: turns an `<a data-pfy-action>` into a link to its record's card, from any source. The runtime sets the link's `href`, `target` and `rel`.

`openRecord`, `triggerAutomation` and `openCard` act on a record, so their triggers go inside a `data-pfy-row` clone or a source container with `data-pfy-record`. The tool reads the element, checks every `sourceId`, `repoId` and `openRecord` `fieldKeys` against its sources before the update, and sends its other metadata keys and its sources back unchanged. `editable` is kept unless passed; it turns on viewer edits for the element's `data-pfy-editable` fields, and `dataPfyVocabulary` in `get_interface_html_guidelines` says which edits the API then accepts. Each problem in the list comes back as `INVALID_ARGUMENTS` naming `actions[index].key` (`actions[index].defaultValues[index].key` for a default value).

**Read before editing layout:** `get_portal` returns the full `pages[].layout` row array. Each row needs a non-empty `id`, `type: "row"`, and `children` as non-empty strings; array order defines placement. Pass the complete array to `update_portal_page_layout` (CLI `--layout '[...]'`), preserving unaffected rows, IDs, and children. Do not wrap it in `{ "rows": [...] }` and do not send an incomplete row: the API does not validate this field and stores that JSON verbatim, replacing the grid. The toolkit rejects a non-array and any incomplete row before the call. An empty array is a valid empty page. To add an element at a known position, pass `element_id` and `layout` (existing rows plus a row listing the new id) to `create_portal_element` instead of creating first and rewriting the grid afterwards. Element `metadata.gridMap` holds dimensions (`height`, `columns`, `minColumns`), not row order or grouping; retain it when replacing element metadata. Re-read the page and compare layout and element metadata after writing. If the layout cannot be read, stop the positional edit instead of reconstructing it from dimensions.

**Layout caveat:** `createElement` leaves the page grid untouched unless you pass `layout`; `duplicateElement` appends layout rows; `deleteElement` leaves any row reference to the deleted element unless you pass `layout`. Orphan layout references can break the portal viewer (HTTP 500), so pass `delete_portal_element` the read layout with `element_id` removed from every row's `children` instead of deleting first and rewriting the grid afterwards. Prefer disposable pages in smoke tests.

---

## Destructive operations

Portal deletes follow the [cross-cutting two-step contract](cross-cutting.md#destructive-operations): the MCP preview includes `confirmation_token`; the second call sets `confirm=true` and echoes that token. CLI uses **`--yes`** (`confirm_destructive`). `unpublish_sub_portal` stays ungated.

Applies to: `delete_portal`, `delete_portal_page`, `delete_portal_element`, `delete_sub_portal`, `delete_sub_portal_element`.

Nested GraphQL/internal_api `success: false` → MCP top-level `{ success: false }`, not a false success envelope.

---

## Sub-portals

### Endpoint map

| MCP tool | GraphQL / API | Endpoint |
|----------|---------------|----------|
| `create_sub_portal` | `createSubPortal` | Interfaces |
| `update_sub_portal_element` | `updateSubPortalElement` | internal_api |
| `publish_sub_portal` | `updateSubPortalElement` (with `subPortalUuid`) | internal_api |
| `unpublish_sub_portal` | `updateSubPortalElement` (`subPortalUuid: null`) | internal_api |
| `delete_sub_portal_element` | `deleteSubPortalElement` | internal_api |
| `delete_sub_portal` | `deleteSubPortalInterface` | internal_api |

### Publish workflow

1. `create_sub_portal(main_portal_uuid, name=…)` → sub-portal UUID.
2. `get_portal(portal_uuid=…)` → pick a `forms` element from `pages[0].elements`.
3. `publish_sub_portal` or `update_sub_portal_element` (both set `subPortalUuid` on the element).
4. `get_portal` → assert **`subPortals[].published`** is `true`.

**Unpublish:** `unpublish_sub_portal` clears the published link; entity remains.

**Detach:** `delete_sub_portal_element` / CLI `sub-portal detach` removes element wiring entirely.

---

## Input validation

| Parameter | Rule |
|-----------|------|
| `portal_uuid` on read/write portal tools | Non-empty string |
| `name`, `color`, `icon` on `update_portal` | Non-empty when provided |
| `update_portal` | At least one updatable field |
| `page_id`, `page_ids[*]` | Non-empty string or positive integer |
| `page_ids` on `sort_portal_pages` | Non-empty list; no duplicates |
| `index` on page create/update | Non-negative integer when set |

---

## Response shape notes

**`list_portals`:** `{ portals: [...] }` inside the MCP envelope (Relay `edges` flattened).

**Permission errors:** `{ success: false }` with `create_portal` / `manage_portals` hints when `PERMISSION_DENIED`.

**`update_portal_element`:** Success echoes submitted `metadata`; use `get_portal` for read-after-write.

---

## CLI parity

| MCP tool | CLI command |
|----------|-------------|
| `list_portals` | `pipefy portal list --organization-uuid <id>` |
| `get_portal` | `pipefy portal get <uuid>` |
| `create_portal` | `pipefy portal create --organization-uuid <id>` |
| `update_portal` | `pipefy portal update <uuid> [--name …] [--visibility …]` |
| `delete_portal` | `pipefy portal delete <uuid> --yes` |
| `create_portal_page` | `pipefy portal page create --portal-uuid <uuid> --title <title>` |
| `update_portal_page` | `pipefy portal page update <portal-uuid> <page-uuid> [--title …]` |
| `delete_portal_page` | `pipefy portal page delete <portal-uuid> <page-uuid> --yes` |
| `sort_portal_pages` | `pipefy portal page sort --portal-uuid <uuid> --page-ids id1,id2` |
| `update_portal_page_layout` | `pipefy portal page layout update --page-id <uuid> --layout '[…]'` |
| `create_portal_element` | `pipefy portal element create --page-id <uuid> --type forms --metadata '{…}' [--element-id <uuid> --layout '[…]']` |
| `update_portal_element` | `pipefy portal element update <element-uuid> <page-uuid> --type forms --metadata '{…}' --portal-uuid <uuid>` (or `--data-sources '[…]'`) |
| `delete_portal_element` | `pipefy portal element delete <element-uuid> <page-uuid> [--layout '[…]'] --yes` |
| `duplicate_portal_element` | `pipefy portal element duplicate --element-id <uuid> --portal-uuid <uuid> --page-id <uuid>` |
| `create_sub_portal` | `pipefy portal sub-portal create --main-portal-uuid <uuid> [--name …]` |
| `update_sub_portal_element` | `pipefy portal sub-portal attach <portal-uuid> <element-id> <sub-portal-uuid>` |
| `publish_sub_portal` | `pipefy portal sub-portal publish <portal-uuid> <element-id> <sub-portal-uuid>` |
| `unpublish_sub_portal` | `pipefy portal sub-portal unpublish <portal-uuid> <element-id>` |
| `delete_sub_portal_element` | `pipefy portal sub-portal detach <portal-uuid> <element-id> --yes` |
| `delete_sub_portal` | `pipefy portal sub-portal delete <sub-portal-uuid> --yes` |
| `get_interface_html_guidelines` | `pipefy portal html-interface guidelines [--organization-uuid <id>] [--include-design-system]` |
| `list_interfaces` | `pipefy portal html-interface list --organization-uuid <id> [--search-term <name>]` |
| `get_interface_html` | `pipefy portal html-interface get <interface-uuid>` |
| `write_interface_html` | `pipefy portal html-interface write --page-id <id> --element-id <id> --content <html>` (or `--content-file <path>`) |
| `create_html_interface` | `pipefy portal html-interface create --organization-uuid <id> --name <name> --html <html>` (or `--html-file <path>`) `[--color <color>] [--data-sources '[…]']` |
| `list_interface_repos` | `pipefy portal html-interface repos --organization-id <id> [--interface-uuid <uuid>] [--repo-name <name>]` |
| `get_interface_repo_fields` | `pipefy portal html-interface repo-fields --repo-uuid <uuid> [--interface-uuid <uuid>]` |
| `set_interface_sources` | `pipefy portal html-interface set-sources --interface-uuid <uuid> --page-id <id> --element-id <id> --data-sources '[…]'` |
| `set_interface_actions` | `pipefy portal html-interface set-actions --interface-uuid <uuid> --page-id <id> --element-id <id> --actions '[…]' [--editable/--no-editable]` |
| `set_interface_measures` | `pipefy portal html-interface set-measures --interface-uuid <uuid> --page-id <id> --element-id <id> --measures '[…]'` |

---

## Testing

| Mode | Setup |
|------|--------|
| **Unit** | `uv run pytest -m "not integration" -k portal` — fictional IDs in [`fixture_ids.py`](../../../packages/sdk/tests/_shared/fixture_ids.py). |
| **Integration** | `PIPEFY_TOKEN` or service account + **`PIPEFY_PORTAL_ORG_UUID`** in local [`.env`](../../../.env.example) (org where the token has **`manage_portals`**). **`PIPEFY_BASE_URL`** for non-prod. Install: [`docs/install.md`](../../install.md); env reference: [`docs/config.md`](../../config.md#environment-variables). |

---

## Recommended workflow

1. `list_portals(organization_uuid=…)` — portal UUIDs (numeric org id OK).
2. `get_portal(portal_uuid=…)` — pages, elements, publish state.
3. `create_portal(organization_uuid=…)` — bootstrap main portal (idempotent).
4. `update_portal(…, visibility="public")` when the hub should be public.
5. Sub-portals: `create_sub_portal` → **`forms`** element → `publish_sub_portal` → `get_portal` → `unpublish_sub_portal` / delete with confirmation when removing.

---

## Maintainers (TDD and introspection)

When changing portal SDK/MCP/CLI behavior:

1. **TDD loop:** SDK unit tests → MCP tool tests → CLI tests; `uv run pytest -m "not integration" -k portal`; update [`docs/parity.md`](../../parity.md) in the same PR.
2. **Live schema:** Portal mutations may live on Interfaces or internal_api (see [Endpoints](#endpoints) above), not the main GraphQL URL. Before adding SDK queries, verify shapes with [`plugins/pipefy/skills/pipefy-introspection/SKILL.md`](../../../plugins/pipefy/skills/pipefy-introspection/SKILL.md) (`introspect_mutation` / `pipefy introspect mutation`) or call the derived URLs with `httpx`. Export `PIPEFY_BASE_URL` (see [`docs/config.md`](../../config.md)) and a bearer token as `PIPEFY_ACCESS_TOKEN` first. The commands read both from the environment, so the token stays out of the command arguments:

   ```bash
   uv run python -c 'import os, httpx; print(httpx.post(
     os.environ["PIPEFY_BASE_URL"] + "/graphql/interfaces",
     headers={"Authorization": "Bearer " + os.environ["PIPEFY_ACCESS_TOKEN"]},
     json={"query": "query { __schema { mutationType { fields { name } } } }"},
   ).text)'
   ```

   ```bash
   uv run python -c 'import os, httpx; print(httpx.post(
     os.environ["PIPEFY_BASE_URL"] + "/internal_api",
     headers={"Authorization": "Bearer " + os.environ["PIPEFY_ACCESS_TOKEN"]},
     json={"query": "query { __schema { mutationType { fields { name } } } }"},
   ).text)'
   ```

3. **Registry:** add tool names to `PIPEFY_TOOL_NAMES` in `packages/mcp/src/pipefy_mcp/tools/registry.py` and keep the count in [`docs/parity.md`](../../parity.md) in sync.
