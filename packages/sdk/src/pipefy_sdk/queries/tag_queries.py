"""GraphQL operations for organization tags on pipes and database tables."""

from __future__ import annotations

from gql import gql

GET_TAGS_QUERY = gql(
    """
    query GetTags($organizationUuid: ID!, $search: String) {
        tagsByCategory(organizationUuid: $organizationUuid, search: $search) {
            uuid
            name
            default
            total
            visibleToMembers
            tags {
                uuid
                name
                description
                visibleToMembers
                taggedResources {
                    total
                }
            }
        }
    }
    """
)

GET_RESOURCE_TAGS_QUERY = gql(
    """
    query GetResourceTags(
        $resourceType: TagResourceTypeEnum!
        $resourceUuid: ID!
        $search: String
        $first: Int
        $after: String
    ) {
        tagsByCategoryOnResource(
            resourceType: $resourceType
            resourceUuid: $resourceUuid
            search: $search
            first: $first
            after: $after
        ) {
            totalCount
            pageInfo {
                hasNextPage
                endCursor
            }
            nodes {
                uuid
                name
                tags {
                    onResource
                    tag {
                        uuid
                        name
                        description
                        visibleToMembers
                    }
                }
            }
        }
    }
    """
)

CREATE_TAG_MUTATION = gql(
    """
    mutation CreateTag($input: CreateInput!) {
        createTag(input: $input) {
            uuid
            name
            description
            visibleToMembers
            tagCategory {
                uuid
                name
                default
            }
        }
    }
    """
)

UPDATE_TAG_MUTATION = gql(
    """
    mutation UpdateTag($input: UpdateTagInput!) {
        updateTag(input: $input) {
            uuid
            name
            description
            visibleToMembers
            tagCategory {
                uuid
                name
                default
            }
        }
    }
    """
)

ADD_TAGS_TO_RESOURCE_MUTATION = gql(
    """
    mutation AddTagsToResource($input: AddTagsResourceInput!) {
        addTagsToResource(input: $input) {
            success
            errors
            tags {
                uuid
                name
            }
        }
    }
    """
)

REMOVE_TAGS_FROM_RESOURCE_MUTATION = gql(
    """
    mutation RemoveTagsFromResource($input: RemoveTagsResourceInput!) {
        removeTagsFromResource(input: $input) {
            success
            errors
            tags {
                uuid
                name
            }
        }
    }
    """
)

__all__ = [
    "ADD_TAGS_TO_RESOURCE_MUTATION",
    "CREATE_TAG_MUTATION",
    "GET_RESOURCE_TAGS_QUERY",
    "GET_TAGS_QUERY",
    "REMOVE_TAGS_FROM_RESOURCE_MUTATION",
    "UPDATE_TAG_MUTATION",
]
