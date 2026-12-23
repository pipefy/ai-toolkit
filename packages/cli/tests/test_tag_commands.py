"""Tests for ``pipefy tag`` subcommands."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pipefy_sdk import (
    NewTag,
    ResourceTagsChange,
    ResourceTagsNotUpdatedError,
    TagCategoryMismatchError,
    TaggedResource,
    TagUpdate,
)

from pipefy_cli.main import app

ORG_UUID = "550e8400-e29b-41d4-a716-446655440100"
PIPE_UUID = "11111111-2222-4333-8444-555555555555"
TAG_UUID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CATEGORY_UUID = "cccccccc-1111-4222-8333-444444444444"
DEFAULT_CATEGORY_UUID = "dddddddd-5555-4666-8777-888888888888"


@pytest.fixture
def tag_client(clean_pipefy_env, saved_cwd, oauth_env):
    oauth_env("tag")
    client = MagicMock()
    for name in (
        "get_tags",
        "get_resource_tags",
        "create_tag",
        "update_tag",
        "update_resource_tags",
    ):
        setattr(client, name, AsyncMock())
    with patch(
        "pipefy_cli.commands._common.get_authenticated_client", return_value=client
    ):
        yield client


def _change(operation):
    return ResourceTagsChange.parse(
        resource_type="pipe",
        resource_uuid=PIPE_UUID,
        operation=operation,
        tag_uuids=[TAG_UUID],
    )


def test_tag_list_prints_categories(runner, tag_client):
    categories = [{"uuid": "c1", "name": "AI", "tags": []}]
    tag_client.get_tags.return_value = categories

    result = runner.invoke(app, ["tag", "list", "--org", ORG_UUID, "--json"])

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"tagsByCategory": categories}
    tag_client.get_tags.assert_awaited_once_with(ORG_UUID, search=None)


def test_tag_resource_reads_one_page_of_fifty_categories_by_default(runner, tag_client):
    page = {"totalCount": 0, "pageInfo": {"hasNextPage": False}, "nodes": []}
    tag_client.get_resource_tags.return_value = page

    result = runner.invoke(
        app,
        ["tag", "resource", "--type", "database", "--resource", PIPE_UUID, "--json"],
    )

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"tagsByCategoryOnResource": page}
    tag_client.get_resource_tags.assert_awaited_once_with(
        TaggedResource.parse("database", PIPE_UUID), search=None, first=50, after=None
    )


def test_tag_resource_rejects_unknown_type(runner, tag_client):
    result = runner.invoke(
        app, ["tag", "resource", "--type", "table", "--resource", PIPE_UUID]
    )

    assert result.exit_code == 2
    assert "'pipe' or 'database'" in result.stderr
    tag_client.get_resource_tags.assert_not_awaited()


def test_tag_resource_rejects_a_page_size_above_the_limit(runner, tag_client):
    result = runner.invoke(
        app,
        [
            "tag",
            "resource",
            "--type",
            "pipe",
            "--resource",
            PIPE_UUID,
            "--first",
            "501",
        ],
    )

    assert result.exit_code == 2
    tag_client.get_resource_tags.assert_not_awaited()


def test_tag_create_sends_visibility(runner, tag_client):
    tag_client.create_tag.return_value = {"uuid": TAG_UUID, "name": "Finance"}

    result = runner.invoke(
        app,
        [
            "tag",
            "create",
            "--org",
            ORG_UUID,
            "--name",
            "Finance",
            "--no-visible-to-members",
            "--json",
        ],
    )

    assert result.exit_code == 0, result.stderr
    tag_client.create_tag.assert_awaited_once_with(
        ORG_UUID, NewTag(name="Finance", visible_to_members=False)
    )


def test_tag_create_rejects_a_blank_category(runner, tag_client):
    result = runner.invoke(
        app,
        ["tag", "create", "--org", ORG_UUID, "--name", "Finance", "--category", " "],
    )

    assert result.exit_code == 2
    assert "tag_category_uuid is blank" in result.stderr
    tag_client.create_tag.assert_not_awaited()


_TAG_IN_DEFAULT_CATEGORY = {
    "uuid": TAG_UUID,
    "name": "Finance",
    "tagCategory": {
        "uuid": DEFAULT_CATEGORY_UUID,
        "name": "Uncategorized",
        "default": True,
    },
}


def _invoke_create_with_category(runner, *extra):
    return runner.invoke(
        app,
        [
            "tag",
            "create",
            "--org",
            ORG_UUID,
            "--name",
            "Finance",
            "--category",
            CATEGORY_UUID,
            *extra,
        ],
    )


def test_tag_create_reports_a_tag_saved_in_another_category(runner, tag_client):
    tag_client.create_tag.side_effect = TagCategoryMismatchError(
        _TAG_IN_DEFAULT_CATEGORY, requested_category_uuid=CATEGORY_UUID
    )

    result = _invoke_create_with_category(runner)

    assert result.exit_code == 1
    assert result.stdout == ""
    assert TAG_UUID in result.stderr
    assert DEFAULT_CATEGORY_UUID in result.stderr
    assert "Uncategorized" in result.stderr
    assert CATEGORY_UUID in result.stderr


def test_tag_create_json_prints_the_mismatch_with_its_code(runner, tag_client):
    tag_client.create_tag.side_effect = TagCategoryMismatchError(
        _TAG_IN_DEFAULT_CATEGORY, requested_category_uuid=CATEGORY_UUID
    )

    result = _invoke_create_with_category(runner, "--json")

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["success"] is False
    assert payload["error"]["code"] == "TAG_CATEGORY_MISMATCH"
    assert TAG_UUID in payload["error"]["message"]
    assert payload["error"]["details"] == {
        "tag": _TAG_IN_DEFAULT_CATEGORY,
        "requested_tag_category_uuid": CATEGORY_UUID,
    }


def test_tag_update_sends_the_change(runner, tag_client):
    tag_client.update_tag.return_value = {"uuid": TAG_UUID, "name": "Ops"}

    result = runner.invoke(
        app, ["tag", "update", "--tag", TAG_UUID, "--name", "Ops", "--json"]
    )

    assert result.exit_code == 0, result.stderr
    tag_client.update_tag.assert_awaited_once_with(
        TagUpdate.parse(TAG_UUID, name="Ops")
    )


def test_tag_update_rejects_nothing_to_change(runner, tag_client):
    result = runner.invoke(app, ["tag", "update", "--tag", TAG_UUID])

    assert result.exit_code == 2
    assert "nothing to change" in result.stderr
    tag_client.update_tag.assert_not_awaited()


@pytest.mark.parametrize(
    ("command", "operation", "root"),
    [
        ("add", "ADD", "addTagsToResource"),
        ("remove", "REMOVE", "removeTagsFromResource"),
    ],
)
def test_tag_add_and_remove_send_the_operation(
    runner, tag_client, command, operation, root
):
    node = {"success": True, "errors": [], "tags": [{"uuid": TAG_UUID}]}
    tag_client.update_resource_tags.return_value = node

    result = runner.invoke(
        app,
        [
            "tag",
            command,
            "--type",
            "pipe",
            "--resource",
            PIPE_UUID,
            "--tag",
            TAG_UUID,
            "--json",
        ],
    )

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {root: node}
    tag_client.update_resource_tags.assert_awaited_once_with(_change(operation))


def test_tag_add_reports_an_api_failure(runner, tag_client):
    tag_client.update_resource_tags.side_effect = ResourceTagsNotUpdatedError(
        _change("ADD"), errors=("Tag is invalid",), tags=()
    )

    result = runner.invoke(
        app,
        ["tag", "add", "--type", "pipe", "--resource", PIPE_UUID, "--tag", TAG_UUID],
    )

    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Tag is invalid" in result.stderr


@pytest.mark.parametrize(
    ("command", "operation"), [("add", "ADD"), ("remove", "REMOVE")]
)
def test_tag_add_and_remove_json_print_a_partial_failure_with_its_code(
    runner, tag_client, command, operation
):
    tag_client.update_resource_tags.side_effect = ResourceTagsNotUpdatedError(
        _change(operation), errors=("Tag is invalid",), tags=({"uuid": TAG_UUID},)
    )

    result = runner.invoke(
        app,
        [
            "tag",
            command,
            "--type",
            "pipe",
            "--resource",
            PIPE_UUID,
            "--tag",
            TAG_UUID,
            "--json",
        ],
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["success"] is False
    assert payload["error"]["code"] == "RESOURCE_TAGS_NOT_UPDATED"
    assert "Tag is invalid" in payload["error"]["message"]
    assert payload["error"]["details"] == {
        "errors": ["Tag is invalid"],
        "tags": [{"uuid": TAG_UUID}],
    }
