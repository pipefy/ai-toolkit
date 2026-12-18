"""Tests for organization tag MCP tools (mocked PipefyClient)."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from _mcp_compat import (
    create_connected_server_and_client_session as create_client_session,
)
from pipefy_sdk import (
    NewTag,
    PipefyClient,
    PipefyGraphQLError,
    ResourceTagsChange,
    ResourceTagsNotUpdatedError,
    TagCategoryMismatchError,
    TaggedResource,
    TagUpdate,
)

from pipefy_mcp.core.tool_error_envelope import tool_error_message
from pipefy_mcp.tools.tag_tools import TagTools
from tools.conftest import assert_invalid_arguments_envelope, build_tool_test_server

ORG_UUID = "550e8400-e29b-41d4-a716-446655440100"
PIPE_UUID = "11111111-2222-4333-8444-555555555555"
TAG_UUID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CATEGORY_UUID = "cccccccc-1111-4222-8333-444444444444"
DEFAULT_CATEGORY_UUID = "dddddddd-5555-4666-8777-888888888888"


@pytest.fixture
def mock_tag_client():
    client = MagicMock(PipefyClient)
    client.get_tags = AsyncMock()
    client.get_resource_tags = AsyncMock()
    client.create_tag = AsyncMock()
    client.update_tag = AsyncMock()
    client.update_resource_tags = AsyncMock()
    return client


@pytest.fixture
def tag_session(mock_tag_client):
    server = build_tool_test_server(
        "Tag Tools Test", TagTools.register, mock_tag_client
    )
    return create_client_session(
        server, read_timeout_seconds=timedelta(seconds=10), raise_exceptions=True
    )


async def _call(session_cm, name, arguments):
    async with session_cm as session:
        return await session.call_tool(name, arguments)


@pytest.mark.anyio
async def test_get_tags_returns_categories(
    tag_session, mock_tag_client, extract_payload
):
    categories = [{"uuid": "c1", "name": "AI", "tags": []}]
    mock_tag_client.get_tags.return_value = categories

    result = await _call(tag_session, "get_tags", {"organization_id": ORG_UUID})

    mock_tag_client.get_tags.assert_awaited_once_with(ORG_UUID, search=None)
    payload = extract_payload(result)
    assert payload["success"] is True
    assert payload["data"] == {"tagsByCategory": categories}


@pytest.mark.anyio
async def test_get_resource_tags_reads_one_page(
    tag_session, mock_tag_client, extract_payload
):
    mock_tag_client.get_resource_tags.return_value = {
        "totalCount": 1,
        "pageInfo": {"hasNextPage": True, "endCursor": "MQ"},
        "nodes": [{"uuid": "c1", "name": "AI", "tags": []}],
    }

    result = await _call(
        tag_session,
        "get_resource_tags",
        {"resource_type": " Database ", "resource_uuid": PIPE_UUID, "first": 10},
    )

    mock_tag_client.get_resource_tags.assert_awaited_once_with(
        TaggedResource.parse("database", PIPE_UUID), search=None, first=10, after=None
    )
    payload = extract_payload(result)
    assert payload["data"]["tagsByCategoryOnResource"]["totalCount"] == 1
    assert payload["pagination"]["has_more"] is True
    assert payload["pagination"]["end_cursor"] == "MQ"


@pytest.mark.anyio
async def test_get_resource_tags_reads_fifty_categories_by_default(
    tag_session, mock_tag_client
):
    mock_tag_client.get_resource_tags.return_value = {
        "totalCount": 0,
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [],
    }

    await _call(
        tag_session,
        "get_resource_tags",
        {"resource_type": "pipe", "resource_uuid": PIPE_UUID},
    )

    mock_tag_client.get_resource_tags.assert_awaited_once_with(
        TaggedResource.parse("pipe", PIPE_UUID), search=None, first=50, after=None
    )


@pytest.mark.anyio
async def test_get_resource_tags_rejects_a_page_size_above_the_limit(
    tag_session, mock_tag_client
):
    result = await _call(
        tag_session,
        "get_resource_tags",
        {"resource_type": "pipe", "resource_uuid": PIPE_UUID, "first": 501},
    )

    assert_invalid_arguments_envelope(result)
    mock_tag_client.get_resource_tags.assert_not_awaited()


@pytest.mark.anyio
async def test_get_resource_tags_rejects_unknown_resource_type(
    tag_session, mock_tag_client, extract_payload
):
    result = await _call(
        tag_session,
        "get_resource_tags",
        {"resource_type": "table", "resource_uuid": PIPE_UUID},
    )

    assert_invalid_arguments_envelope(result)
    message = tool_error_message(extract_payload(result))
    assert "'pipe' or 'database': received 'table'" in message
    mock_tag_client.get_resource_tags.assert_not_awaited()


@pytest.mark.anyio
async def test_resource_tag_tools_list_the_allowed_values_in_the_schema(tag_session):
    async with tag_session as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}

    for name in ("get_resource_tags", "update_resource_tags"):
        resource_type = tools[name].input_schema["properties"]["resource_type"]
        assert resource_type["enum"] == ["pipe", "database"]
    operation = tools["update_resource_tags"].input_schema["properties"]["operation"]
    assert set(operation["enum"]) == {"add", "remove", "ADD", "REMOVE"}


@pytest.mark.anyio
async def test_update_resource_tags_ignores_case_and_surrounding_spaces(
    tag_session, mock_tag_client
):
    mock_tag_client.update_resource_tags.return_value = {
        "success": True,
        "errors": [],
        "tags": [{"uuid": TAG_UUID}],
    }

    await _call(
        tag_session,
        "update_resource_tags",
        {
            "resource_type": " PIPE ",
            "resource_uuid": PIPE_UUID,
            "operation": "add",
            "tag_uuids": [TAG_UUID],
        },
    )

    mock_tag_client.update_resource_tags.assert_awaited_once_with(
        ResourceTagsChange.parse(
            resource_type="pipe",
            resource_uuid=PIPE_UUID,
            operation="ADD",
            tag_uuids=[TAG_UUID],
        )
    )


@pytest.mark.anyio
async def test_get_resource_tags_permission_denied_keeps_a_message(
    tag_session, mock_tag_client, extract_payload
):
    mock_tag_client.get_resource_tags.side_effect = PipefyGraphQLError(
        [{"message": "Permission denied", "extensions": {"code": "PERMISSION_DENIED"}}]
    )

    result = await _call(
        tag_session,
        "get_resource_tags",
        {"resource_type": "pipe", "resource_uuid": PIPE_UUID},
    )

    payload = extract_payload(result)
    assert payload["success"] is False
    assert PIPE_UUID in tool_error_message(payload)
    assert payload["error"]["code"] == "PERMISSION_DENIED"


@pytest.mark.anyio
async def test_create_tag_sends_name_and_category(
    tag_session, mock_tag_client, extract_payload
):
    tag = {"uuid": TAG_UUID, "name": "Finance"}
    mock_tag_client.create_tag.return_value = tag

    result = await _call(
        tag_session,
        "create_tag",
        {
            "organization_id": ORG_UUID,
            "name": " Finance ",
            "tag_category_uuid": " c1 ",
        },
    )

    mock_tag_client.create_tag.assert_awaited_once_with(
        ORG_UUID, NewTag(name="Finance", tag_category_uuid="c1")
    )
    assert extract_payload(result)["data"] == {"createTag": tag}


@pytest.mark.anyio
async def test_create_tag_rejects_a_blank_category(tag_session, mock_tag_client):
    result = await _call(
        tag_session,
        "create_tag",
        {"organization_id": ORG_UUID, "name": "Finance", "tag_category_uuid": "  "},
    )

    assert_invalid_arguments_envelope(result)
    mock_tag_client.create_tag.assert_not_awaited()


@pytest.mark.anyio
async def test_create_tag_reports_a_tag_saved_in_another_category(
    tag_session, mock_tag_client, extract_payload
):
    tag = {
        "uuid": TAG_UUID,
        "name": "Finance",
        "tagCategory": {
            "uuid": DEFAULT_CATEGORY_UUID,
            "name": "Uncategorized",
            "default": True,
        },
    }
    mock_tag_client.create_tag.side_effect = TagCategoryMismatchError(
        tag, requested_category_uuid=CATEGORY_UUID
    )

    result = await _call(
        tag_session,
        "create_tag",
        {
            "organization_id": ORG_UUID,
            "name": "Finance",
            "tag_category_uuid": CATEGORY_UUID,
        },
    )

    payload = extract_payload(result)
    assert payload["success"] is False
    assert payload["error"]["code"] == "TAG_CATEGORY_MISMATCH"
    assert TAG_UUID in tool_error_message(payload)
    details = payload["error"]["details"]
    assert details["tag"]["uuid"] == TAG_UUID
    assert details["tag"]["tagCategory"]["uuid"] == DEFAULT_CATEGORY_UUID
    assert details["requested_tag_category_uuid"] == CATEGORY_UUID


@pytest.mark.anyio
async def test_update_tag_rejects_a_call_with_nothing_to_change(
    tag_session, mock_tag_client
):
    result = await _call(tag_session, "update_tag", {"tag_uuid": TAG_UUID})

    assert_invalid_arguments_envelope(result)
    mock_tag_client.update_tag.assert_not_awaited()


@pytest.mark.anyio
async def test_update_tag_sends_the_change(
    tag_session, mock_tag_client, extract_payload
):
    mock_tag_client.update_tag.return_value = {"uuid": TAG_UUID, "name": "Ops"}

    result = await _call(
        tag_session, "update_tag", {"tag_uuid": TAG_UUID, "name": "Ops"}
    )

    mock_tag_client.update_tag.assert_awaited_once_with(
        TagUpdate.parse(TAG_UUID, name="Ops")
    )
    assert extract_payload(result)["success"] is True


@pytest.mark.anyio
async def test_update_resource_tags_normalizes_the_operation(
    tag_session, mock_tag_client, extract_payload
):
    node = {"success": True, "errors": [], "tags": [{"uuid": TAG_UUID}]}
    mock_tag_client.update_resource_tags.return_value = node

    result = await _call(
        tag_session,
        "update_resource_tags",
        {
            "resource_type": "pipe",
            "resource_uuid": PIPE_UUID,
            "operation": " remove ",
            "tag_uuids": [TAG_UUID],
        },
    )

    mock_tag_client.update_resource_tags.assert_awaited_once_with(
        ResourceTagsChange.parse(
            resource_type="pipe",
            resource_uuid=PIPE_UUID,
            operation="REMOVE",
            tag_uuids=[TAG_UUID],
        )
    )
    assert extract_payload(result)["data"] == {"removeTagsFromResource": node}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("operation", "tag_uuids", "expected"),
    [
        pytest.param(
            "replace",
            [TAG_UUID],
            "'add' or 'remove': received 'replace'",
            id="unknown-operation",
        ),
        pytest.param("ADD", [], "tag_uuids is empty", id="empty-tag-uuids"),
    ],
)
async def test_update_resource_tags_rejects_bad_input(
    tag_session, mock_tag_client, extract_payload, operation, tag_uuids, expected
):
    result = await _call(
        tag_session,
        "update_resource_tags",
        {
            "resource_type": "pipe",
            "resource_uuid": PIPE_UUID,
            "operation": operation,
            "tag_uuids": tag_uuids,
        },
    )

    assert_invalid_arguments_envelope(result)
    assert expected in tool_error_message(extract_payload(result))
    mock_tag_client.update_resource_tags.assert_not_awaited()


@pytest.mark.anyio
async def test_update_resource_tags_keeps_the_api_not_found_message(
    tag_session, mock_tag_client, extract_payload
):
    mock_tag_client.update_resource_tags.side_effect = PipefyGraphQLError(
        [{"message": "Tag not found", "extensions": {"code": "NOT_FOUND"}}]
    )

    result = await _call(
        tag_session,
        "update_resource_tags",
        {
            "resource_type": "pipe",
            "resource_uuid": PIPE_UUID,
            "operation": "ADD",
            "tag_uuids": [TAG_UUID],
        },
    )

    payload = extract_payload(result)
    assert payload["success"] is False
    assert payload["error"]["code"] == "NOT_FOUND"
    assert tool_error_message(payload) == "Tag not found"


@pytest.mark.anyio
async def test_update_resource_tags_reports_an_api_failure(
    tag_session, mock_tag_client, extract_payload
):
    change = ResourceTagsChange.parse(
        resource_type="pipe",
        resource_uuid=PIPE_UUID,
        operation="ADD",
        tag_uuids=[TAG_UUID],
    )
    mock_tag_client.update_resource_tags.side_effect = ResourceTagsNotUpdatedError(
        change, errors=("Tag is invalid",), tags=({"uuid": TAG_UUID},)
    )

    result = await _call(
        tag_session,
        "update_resource_tags",
        {
            "resource_type": "pipe",
            "resource_uuid": PIPE_UUID,
            "operation": "ADD",
            "tag_uuids": [TAG_UUID],
        },
    )

    payload = extract_payload(result)
    assert payload["success"] is False
    assert payload["error"]["code"] == "RESOURCE_TAGS_NOT_UPDATED"
    assert "Tag is invalid" in tool_error_message(payload)
    assert payload["error"]["details"] == {
        "errors": ["Tag is invalid"],
        "tags": [{"uuid": TAG_UUID}],
    }
