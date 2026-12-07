"""MCP tools for organization tags on pipes and database tables."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pipefy_sdk import (
    RESOURCE_TAGS_DEFAULT_PAGE_SIZE,
    RESOURCE_TAGS_MAX_PAGE_SIZE,
    NewTag,
    ResourceTagsChange,
    ResourceTagsNotUpdatedError,
    TagCategoryMismatchError,
    TaggedResource,
    TagUpdate,
    parse_tag_operation,
    parse_tag_resource_type,
)
from pydantic import BeforeValidator

from pipefy_mcp.core.tool_error_envelope import tool_error, tool_success
from pipefy_mcp.tools.graphql_error_helpers import handle_tool_graphql_error
from pipefy_mcp.tools.pagination_helpers import (
    build_pagination_info,
    validate_page_size,
)
from pipefy_mcp.tools.remote_profile import REMOTE
from pipefy_mcp.tools.tool_context import get_pipefy_client

_ERROR_RESOURCE_KINDS = {"pipe": "pipe", "database": "table"}


def _canonical_resource_type(raw: object) -> object:
    if not isinstance(raw, str):
        return raw
    return parse_tag_resource_type(raw).value


def _canonical_operation(raw: object) -> object:
    if not isinstance(raw, str):
        return raw
    return parse_tag_operation(raw).name


# Literal lists the values in the schema. The validator first strips spaces and fixes case.
_TagResourceTypeArg = Annotated[
    Literal["pipe", "database"], BeforeValidator(_canonical_resource_type)
]
_TagOperationArg = Annotated[
    Literal["ADD", "REMOVE"], BeforeValidator(_canonical_operation)
]


def _invalid_arguments(exc: ValueError) -> dict[str, Any]:
    return tool_error(str(exc), code="INVALID_ARGUMENTS")


def _resource_error(
    exc: BaseException,
    fallback: str,
    resource: TaggedResource,
    *,
    not_found_enrichment: bool = True,
) -> dict[str, Any]:
    return handle_tool_graphql_error(
        exc,
        fallback,
        resource_kind=_ERROR_RESOURCE_KINDS[resource.resource_type.value],
        resource_id=resource.resource_uuid,
        not_found_enrichment=not_found_enrichment,
    )


class TagTools:
    """MCP tools that read and write organization tags."""

    @staticmethod
    def register(mcp: MCPServer) -> None:
        """Register the tag tools on the MCP server."""

        @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True), meta=REMOTE)
        async def get_tags(
            organization_id: str | int,
            ctx: Context,
            search: str | None = None,
        ) -> dict[str, Any]:
            """List the tags of an organization, grouped by tag category.

            Tags label pipes and database tables only. Each tag has
            `taggedResources.total`, the number of resources that have the tag.
            To see the tags of one pipe or table, use `get_resource_tags`.

            Args:
                organization_id: Organization UUID or numeric organization ID.
                    Discover via: `list_organizations` or `get_organization`.
                search: Optional text that the API uses to filter the tags.
            """
            client = get_pipefy_client(ctx)
            try:
                categories = await client.get_tags(organization_id, search=search)
            except ValueError as exc:
                return _invalid_arguments(exc)
            except Exception as exc:  # noqa: BLE001
                return handle_tool_graphql_error(
                    exc,
                    "Get tags failed.",
                    resource_kind="organization",
                    resource_id=str(organization_id),
                )
            return tool_success(
                data={"tagsByCategory": categories}, message="Tags retrieved."
            )

        @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True), meta=REMOTE)
        async def get_resource_tags(
            resource_type: _TagResourceTypeArg,
            resource_uuid: str,
            ctx: Context,
            search: str | None = None,
            first: int | None = None,
            after: str | None = None,
        ) -> dict[str, Any]:
            """List every tag of the organization by category, with `onResource` for one pipe or database table.

            The result also holds the tags that the resource does not have.
            The tags on the resource are the ones with `onResource: true`.
            Pages go over tag categories. The API can return `Permission
            denied` to a caller that has no role on the pipe, also when the
            caller is an organization admin.

            Args:
                resource_type: `pipe`, or `database` for a database table.
                    Case and surrounding spaces do not matter.
                resource_uuid: UUID of the pipe or table, not its numeric ID.
                    Discover via: `get_pipe` (field `uuid`) for a pipe, or
                    `get_table` (field `uuid`) for a table (`search_tables`
                    gives the table ID).
                search: Optional text that the API uses to filter the tags.
                first: Number of categories per page, 1 to 500 (default 50).
                after: Cursor from the `end_cursor` of the previous page.
            """
            client = get_pipefy_client(ctx)
            page_size, page_err = validate_page_size(
                RESOURCE_TAGS_DEFAULT_PAGE_SIZE if first is None else first,
                max_size=RESOURCE_TAGS_MAX_PAGE_SIZE,
            )
            if page_err is not None:
                return page_err
            try:
                resource = TaggedResource.parse(resource_type, resource_uuid)
            except ValueError as exc:
                return _invalid_arguments(exc)
            try:
                page = await client.get_resource_tags(
                    resource, search=search, first=page_size, after=after
                )
            except Exception as exc:  # noqa: BLE001
                return _resource_error(exc, "Get resource tags failed.", resource)
            return tool_success(
                data={"tagsByCategoryOnResource": page},
                message="Resource tags retrieved.",
                pagination=build_pagination_info(
                    page_info=page.get("pageInfo"), page_size=page_size
                ),
            )

        # Tag writes stay off the remote profile until their API permission
        # checks are verified for every resource type and for tag create/update.
        @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
        async def create_tag(
            organization_id: str | int,
            name: str,
            ctx: Context,
            description: str | None = None,
            tag_category_uuid: str | None = None,
            visible_to_members: bool | None = None,
        ) -> dict[str, Any]:
            """Create a tag in an organization.

            This toolkit has no tool to delete a tag or to create a tag
            category. Call `get_tags` first and reuse a tag that exists. To put
            the new tag on a pipe or database table, call `update_resource_tags`.

            When the API saves the tag in a category other than
            `tag_category_uuid`, the tool returns an error with code
            `TAG_CATEGORY_MISMATCH`. The tag exists: `error.details.tag` holds
            its UUID and the category that the API used. Do not call
            `create_tag` again. Call `update_tag` with that tag UUID and a
            category UUID from `get_tags`.

            Args:
                organization_id: Organization UUID or numeric organization ID.
                    Discover via: `list_organizations` or `get_organization`.
                name: Tag name.
                description: Optional tag description.
                tag_category_uuid: Optional category of the tag. Omit it to use
                    the default category of the organization. A blank value is
                    an error. Discover via: `get_tags` (category `uuid`).
                visible_to_members: Optional value of `visibleToMembers`.
            """
            client = get_pipefy_client(ctx)
            try:
                new_tag = NewTag.parse(
                    name,
                    description=description,
                    tag_category_uuid=tag_category_uuid,
                    visible_to_members=visible_to_members,
                )
            except ValueError as exc:
                return _invalid_arguments(exc)
            try:
                tag = await client.create_tag(organization_id, new_tag)
            except ValueError as exc:
                return _invalid_arguments(exc)
            except TagCategoryMismatchError as exc:
                return tool_error(str(exc), code=exc.code, details=exc.details())
            except Exception as exc:  # noqa: BLE001
                return handle_tool_graphql_error(exc, "Create tag failed.")
            return tool_success(data={"createTag": tag}, message="Tag created.")

        @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
        async def update_tag(
            tag_uuid: str,
            ctx: Context,
            name: str | None = None,
            description: str | None = None,
            tag_category_uuid: str | None = None,
            visible_to_members: bool | None = None,
        ) -> dict[str, Any]:
            """Change the name, description, category, or visibility of a tag.

            The tool sends only the fields that you give. Give at least one.

            Args:
                tag_uuid: UUID of the tag. Discover via: `get_tags`.
                name: New tag name.
                description: New description.
                tag_category_uuid: New category. Discover via: `get_tags`
                    (category `uuid`).
                visible_to_members: New value of `visibleToMembers`.
            """
            client = get_pipefy_client(ctx)
            try:
                update = TagUpdate.parse(
                    tag_uuid,
                    name=name,
                    description=description,
                    tag_category_uuid=tag_category_uuid,
                    visible_to_members=visible_to_members,
                )
            except ValueError as exc:
                return _invalid_arguments(exc)
            try:
                tag = await client.update_tag(update)
            except Exception as exc:  # noqa: BLE001
                return handle_tool_graphql_error(exc, "Update tag failed.")
            return tool_success(data={"updateTag": tag}, message="Tag updated.")

        @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
        async def update_resource_tags(
            resource_type: _TagResourceTypeArg,
            resource_uuid: str,
            operation: _TagOperationArg,
            tag_uuids: list[str],
            ctx: Context,
        ) -> dict[str, Any]:
            """Add tags to a pipe or database table, or remove tags from it.

            `ADD` and `REMOVE` change only the tags in `tag_uuids`. Other tags
            on the resource stay. `REMOVE` takes a tag off the resource and does
            not delete the tag. In the result, `tags` lists the tags that the
            call added or removed, not the tags that stay on the resource: read
            those with `get_resource_tags`.

            When the API reports `success: false` or errors, the tool returns
            an error with code `RESOURCE_TAGS_NOT_UPDATED`. `error.details`
            holds the API `errors` and the `tags` that changed. The API can
            apply part of the list, so read the tags again before you retry.
            The API can return `Permission denied` to a caller that has no role
            on the pipe, also when the caller is an organization admin.

            Args:
                resource_type: `pipe`, or `database` for a database table.
                    Case and surrounding spaces do not matter.
                resource_uuid: UUID of the pipe or table, not its numeric ID.
                    Discover via: `get_pipe` (field `uuid`) for a pipe, or
                    `get_table` (field `uuid`) for a table.
                operation: `ADD` or `REMOVE`. Case and surrounding spaces do
                    not matter.
                tag_uuids: UUIDs of the tags, at least one. Discover via:
                    `get_tags`.
            """
            client = get_pipefy_client(ctx)
            try:
                change = ResourceTagsChange.parse(
                    resource_type=resource_type,
                    resource_uuid=resource_uuid,
                    operation=operation,
                    tag_uuids=tag_uuids,
                )
            except ValueError as exc:
                return _invalid_arguments(exc)
            try:
                result = await client.update_resource_tags(change)
            except ResourceTagsNotUpdatedError as exc:
                return tool_error(str(exc), code=exc.code, details=exc.details())
            except Exception as exc:  # noqa: BLE001
                # A not-found here can name a tag, not the resource.
                return _resource_error(
                    exc,
                    "Update resource tags failed.",
                    change.resource,
                    not_found_enrichment=False,
                )
            return tool_success(
                data={change.operation.mutation_name: result},
                message="Resource tags updated.",
            )
