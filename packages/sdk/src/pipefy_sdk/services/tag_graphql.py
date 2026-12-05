"""GraphQL adapter for organization tags on pipes and database tables."""

from __future__ import annotations

from typing import Any

from typing_extensions import TypedDict

from pipefy_sdk.graphql_executor import GraphQLExecutor
from pipefy_sdk.organization_tags import (
    ResourceTagsChange,
    TaggedResource,
    TagOperation,
    TagUpdate,
    ensure_resource_tags_updated,
    ensure_tag_category_applied,
    parse_tag_name,
)
from pipefy_sdk.queries.tag_queries import (
    ADD_TAGS_TO_RESOURCE_MUTATION,
    CREATE_TAG_MUTATION,
    GET_RESOURCE_TAGS_QUERY,
    GET_TAGS_QUERY,
    REMOVE_TAGS_FROM_RESOURCE_MUTATION,
    UPDATE_TAG_MUTATION,
)
from pipefy_sdk.utils.organization_identifiers import resolve_organization_uuid


class TagCategoryRef(TypedDict):
    uuid: str
    name: str
    default: bool


class TaggedResourcesCount(TypedDict):
    total: int


class TagDetails(TypedDict):
    uuid: str
    name: str
    description: str | None
    visibleToMembers: bool


class OrganizationTag(TagDetails):
    taggedResources: TaggedResourcesCount | None


class TagCategoryWithTags(TagCategoryRef):
    """One ``tagsByCategory`` entry: a category and its tags."""

    total: int
    visibleToMembers: bool
    tags: list[OrganizationTag]


class ResourceTagFlag(TypedDict):
    onResource: bool
    tag: TagDetails


class ResourceTagCategory(TypedDict):
    uuid: str
    name: str
    tags: list[ResourceTagFlag]


class ResourceTagsPageInfo(TypedDict):
    hasNextPage: bool
    endCursor: str | None


class ResourceTagsPage(TypedDict):
    """One page of ``tagsByCategoryOnResource``."""

    totalCount: int
    pageInfo: ResourceTagsPageInfo
    nodes: list[ResourceTagCategory]


class TagRecord(TagDetails):
    """A tag as ``createTag`` and ``updateTag`` return it."""

    tagCategory: TagCategoryRef


class TagRef(TypedDict):
    uuid: str
    name: str


class ResourceTagsUpdate(TypedDict):
    """The ``addTagsToResource`` or ``removeTagsFromResource`` payload.

    ``tags`` lists the tags that the call added or removed, not the tags that
    stay on the resource.
    """

    success: bool
    errors: list[str] | None
    tags: list[TagRef] | None


_RESOURCE_TAGS_MUTATIONS = {
    TagOperation.ADD: ADD_TAGS_TO_RESOURCE_MUTATION,
    TagOperation.REMOVE: REMOVE_TAGS_FROM_RESOURCE_MUTATION,
}


def _without_none(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


class TagGraphQL:
    """Read and write organization tags, and the tags on a pipe or a database table."""

    def __init__(self, *, executor: GraphQLExecutor) -> None:
        self._executor = executor

    async def get_tags(
        self, organization_uuid: str | int, *, search: str | None = None
    ) -> list[TagCategoryWithTags]:
        """List the tag categories of an organization, each with its tags.

        Args:
            organization_uuid: Organization UUID or numeric organization id. A
                numeric id costs one extra query to resolve the UUID.
            search: Text to filter tags by.
        """
        resolved = await resolve_organization_uuid(
            self._executor.execute_query, organization_uuid
        )
        variables = _without_none({"organizationUuid": resolved, "search": search})
        data = await self._executor.execute_query(GET_TAGS_QUERY, variables)
        return data["tagsByCategory"]

    async def get_resource_tags(
        self,
        resource: TaggedResource,
        *,
        search: str | None = None,
        first: int | None = None,
        after: str | None = None,
    ) -> ResourceTagsPage:
        """List every organization tag by category, with ``onResource`` for ``resource``."""
        variables = _without_none(
            {
                "resourceType": resource.resource_type.value,
                "resourceUuid": resource.resource_uuid,
                "search": search,
                "first": first,
                "after": after,
            }
        )
        data = await self._executor.execute_query(GET_RESOURCE_TAGS_QUERY, variables)
        return data["tagsByCategoryOnResource"]

    async def create_tag(
        self,
        organization_uuid: str | int,
        name: str,
        *,
        description: str | None = None,
        tag_category_uuid: str | None = None,
        visible_to_members: bool | None = None,
    ) -> TagRecord:
        """Create a tag in an organization.

        Args:
            organization_uuid: Organization UUID or numeric organization id.
            name: Tag name. Surrounding spaces are removed.

        Raises:
            TagCategoryMismatchError: The API created the tag in a category
                other than ``tag_category_uuid``. The tag exists, so do not
                create it again.
        """
        tag_name = parse_tag_name(name)
        resolved = await resolve_organization_uuid(
            self._executor.execute_query, organization_uuid
        )
        tag_input = _without_none(
            {
                "organizationUuid": resolved,
                "name": tag_name,
                "description": description,
                "tagCategoryUuid": tag_category_uuid,
                "visibleToMembers": visible_to_members,
            }
        )
        data = await self._executor.execute_query(
            CREATE_TAG_MUTATION, {"input": tag_input}
        )
        tag = data["createTag"]
        ensure_tag_category_applied(tag_category_uuid, tag)
        return tag

    async def update_tag(self, update: TagUpdate) -> TagRecord:
        """Change the name, description, category, or visibility of a tag."""
        data = await self._executor.execute_query(
            UPDATE_TAG_MUTATION, {"input": update.to_graphql_input()}
        )
        return data["updateTag"]

    async def update_resource_tags(
        self, change: ResourceTagsChange
    ) -> ResourceTagsUpdate:
        """Add tags to a resource or remove them. Other tags on the resource stay.

        Raises:
            ResourceTagsNotUpdatedError: The API reports ``success: false`` or
                returns errors.
        """
        data = await self._executor.execute_query(
            _RESOURCE_TAGS_MUTATIONS[change.operation],
            {"input": change.to_graphql_input()},
        )
        payload = data.get(change.operation.mutation_name)
        ensure_resource_tags_updated(change, payload)
        return payload
