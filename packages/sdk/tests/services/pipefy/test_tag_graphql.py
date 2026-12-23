"""Unit tests for TagGraphQL (organization tags on pipes and database tables)."""

import pytest
from _shared.mock_clients import mock_executor

from pipefy_sdk.organization_tags import (
    NewTag,
    ResourceTagsChange,
    ResourceTagsNotUpdatedError,
    TagCategoryMismatchError,
    TaggedResource,
    TagUpdate,
)
from pipefy_sdk.queries.observability_queries import RESOLVE_ORGANIZATION_UUID_QUERY
from pipefy_sdk.queries.tag_queries import (
    ADD_TAGS_TO_RESOURCE_MUTATION,
    CREATE_TAG_MUTATION,
    GET_RESOURCE_TAGS_QUERY,
    GET_TAGS_QUERY,
    REMOVE_TAGS_FROM_RESOURCE_MUTATION,
    UPDATE_TAG_MUTATION,
)
from pipefy_sdk.services.tag_graphql import TagGraphQL

ORG_UUID = "550e8400-e29b-41d4-a716-446655440100"
PIPE_UUID = "11111111-2222-4333-8444-555555555555"
TAG_UUID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CATEGORY_UUID = "cccccccc-1111-4222-8333-444444444444"
DEFAULT_CATEGORY = {
    "uuid": "dddddddd-5555-4666-8777-888888888888",
    "name": "Uncategorized",
    "default": True,
}


def _change(operation):
    return ResourceTagsChange.parse(
        resource_type="pipe",
        resource_uuid=PIPE_UUID,
        operation=operation,
        tag_uuids=[TAG_UUID],
    )


@pytest.mark.unit
async def test_get_tags_sends_the_organization_uuid_and_search():
    categories = [{"uuid": "c1", "name": "AI", "tags": []}]
    executor = mock_executor({"tagsByCategory": categories})

    result = await TagGraphQL(executor=executor).get_tags(ORG_UUID, search="AI")

    query, variables = executor.execute_query.call_args[0]
    assert query is GET_TAGS_QUERY
    assert variables == {"organizationUuid": ORG_UUID, "search": "AI"}
    assert result == categories


@pytest.mark.unit
async def test_get_tags_resolves_a_numeric_organization_id():
    executor = mock_executor(
        side_effect=[{"organization": {"uuid": ORG_UUID}}, {"tagsByCategory": []}]
    )

    await TagGraphQL(executor=executor).get_tags("300123456")

    calls = executor.execute_query.call_args_list
    assert calls[0][0][0] is RESOLVE_ORGANIZATION_UUID_QUERY
    assert calls[1][0][1] == {"organizationUuid": ORG_UUID}


@pytest.mark.unit
async def test_get_resource_tags_sends_type_uuid_and_page():
    page = {"nodes": [], "totalCount": 0}
    executor = mock_executor({"tagsByCategoryOnResource": page})
    resource = TaggedResource.parse("database", PIPE_UUID)

    result = await TagGraphQL(executor=executor).get_resource_tags(
        resource, first=10, after="MQ"
    )

    query, variables = executor.execute_query.call_args[0]
    assert query is GET_RESOURCE_TAGS_QUERY
    assert variables == {
        "resourceType": "database",
        "resourceUuid": PIPE_UUID,
        "first": 10,
        "after": "MQ",
    }
    assert result == page


@pytest.mark.unit
async def test_create_tag_sends_the_given_fields_only():
    tag = {
        "uuid": TAG_UUID,
        "name": "Finance",
        "tagCategory": {"uuid": "c1", "name": "AI", "default": False},
    }
    executor = mock_executor({"createTag": tag})

    result = await TagGraphQL(executor=executor).create_tag(
        ORG_UUID, NewTag.parse(" Finance ", tag_category_uuid="c1")
    )

    query, variables = executor.execute_query.call_args[0]
    assert query is CREATE_TAG_MUTATION
    assert variables == {
        "input": {
            "organizationUuid": ORG_UUID,
            "name": "Finance",
            "tagCategoryUuid": "c1",
        }
    }
    assert result == tag


@pytest.mark.unit
async def test_create_tag_raises_when_the_api_saves_the_tag_in_another_category():
    tag = {"uuid": TAG_UUID, "name": "Finance", "tagCategory": DEFAULT_CATEGORY}
    executor = mock_executor({"createTag": tag})

    with pytest.raises(TagCategoryMismatchError) as caught:
        await TagGraphQL(executor=executor).create_tag(
            ORG_UUID, NewTag(name="Finance", tag_category_uuid=CATEGORY_UUID)
        )

    executor.execute_query.assert_awaited_once()
    assert caught.value.tag == tag
    assert caught.value.requested_category_uuid == CATEGORY_UUID
    assert TAG_UUID in str(caught.value)
    assert DEFAULT_CATEGORY["uuid"] in str(caught.value)


@pytest.mark.unit
async def test_create_tag_without_a_category_returns_the_tag_in_the_default_category():
    tag = {"uuid": TAG_UUID, "name": "Finance", "tagCategory": DEFAULT_CATEGORY}
    executor = mock_executor({"createTag": tag})

    result = await TagGraphQL(executor=executor).create_tag(
        ORG_UUID, NewTag(name="Finance")
    )

    assert result == tag


@pytest.mark.unit
async def test_update_tag_sends_the_update_input():
    executor = mock_executor({"updateTag": {"uuid": TAG_UUID}})

    await TagGraphQL(executor=executor).update_tag(
        TagUpdate.parse(TAG_UUID, description="")
    )

    query, variables = executor.execute_query.call_args[0]
    assert query is UPDATE_TAG_MUTATION
    assert variables == {"input": {"uuid": TAG_UUID, "description": ""}}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("operation", "mutation", "root"),
    [
        ("ADD", ADD_TAGS_TO_RESOURCE_MUTATION, "addTagsToResource"),
        ("REMOVE", REMOVE_TAGS_FROM_RESOURCE_MUTATION, "removeTagsFromResource"),
    ],
)
async def test_update_resource_tags_runs_the_operation_mutation(
    operation, mutation, root
):
    node = {"success": True, "errors": [], "tags": [{"uuid": TAG_UUID}]}
    executor = mock_executor({root: node})

    result = await TagGraphQL(executor=executor).update_resource_tags(
        _change(operation)
    )

    query, variables = executor.execute_query.call_args[0]
    assert query is mutation
    assert variables["input"]["tagsUuids"] == [TAG_UUID]
    assert result == node


@pytest.mark.unit
async def test_update_resource_tags_raises_when_the_api_reports_failure():
    executor = mock_executor(
        {"addTagsToResource": {"success": False, "errors": ["Not allowed"]}}
    )

    with pytest.raises(ResourceTagsNotUpdatedError, match="Not allowed"):
        await TagGraphQL(executor=executor).update_resource_tags(_change("ADD"))
