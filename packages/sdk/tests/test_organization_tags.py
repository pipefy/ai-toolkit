import pytest

from pipefy_sdk.organization_tags import (
    ResourceTagsChange,
    ResourceTagsNotUpdatedError,
    TaggedResource,
    TagOperation,
    TagResourceType,
    TagUpdate,
    ensure_resource_tags_updated,
    parse_tag_name,
)

PIPE_UUID = "11111111-2222-4333-8444-555555555555"
TAG_UUID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def _change(operation="ADD"):
    return ResourceTagsChange.parse(
        resource_type="pipe",
        resource_uuid=PIPE_UUID,
        operation=operation,
        tag_uuids=[TAG_UUID],
    )


@pytest.mark.unit
def test_tagged_resource_parse_normalizes_type_and_uuid():
    resource = TaggedResource.parse(" Database ", f" {PIPE_UUID} ")
    assert resource == TaggedResource(TagResourceType.DATABASE, PIPE_UUID)


@pytest.mark.unit
def test_tagged_resource_parse_rejects_unknown_type():
    with pytest.raises(ValueError, match=r"'pipe' or 'database'.*'table'"):
        TaggedResource.parse("table", PIPE_UUID)


@pytest.mark.unit
def test_tagged_resource_parse_rejects_numeric_pipe_id():
    with pytest.raises(ValueError, match=r"UUID.*'301234567'"):
        TaggedResource.parse("pipe", "301234567")


@pytest.mark.unit
def test_change_parse_normalizes_operation_and_tag_uuids():
    change = ResourceTagsChange.parse(
        resource_type="PIPE",
        resource_uuid=PIPE_UUID,
        operation=" remove ",
        tag_uuids=[f" {TAG_UUID} "],
    )
    assert change.operation is TagOperation.REMOVE
    assert change.to_graphql_input() == {
        "resourceType": "pipe",
        "resourceUuid": PIPE_UUID,
        "tagsUuids": [TAG_UUID],
    }


@pytest.mark.unit
def test_change_parse_rejects_unknown_operation():
    with pytest.raises(ValueError, match=r"'ADD' or 'REMOVE'.*'replace'"):
        ResourceTagsChange.parse(
            resource_type="pipe",
            resource_uuid=PIPE_UUID,
            operation="replace",
            tag_uuids=[TAG_UUID],
        )


@pytest.mark.unit
def test_change_parse_rejects_empty_tag_uuids():
    with pytest.raises(ValueError, match=r"tag_uuids is empty.*\[\]"):
        ResourceTagsChange.parse(
            resource_type="pipe",
            resource_uuid=PIPE_UUID,
            operation="ADD",
            tag_uuids=[],
        )


@pytest.mark.unit
def test_change_parse_rejects_blank_tag_uuid():
    with pytest.raises(ValueError, match=r"tag_uuids\[1\] is blank"):
        ResourceTagsChange.parse(
            resource_type="pipe",
            resource_uuid=PIPE_UUID,
            operation="ADD",
            tag_uuids=[TAG_UUID, "  "],
        )


@pytest.mark.unit
def test_tag_update_sends_only_the_given_fields():
    update = TagUpdate.parse(
        f" {TAG_UUID} ", name=" Finance ", visible_to_members=False
    )
    assert update.to_graphql_input() == {
        "uuid": TAG_UUID,
        "name": "Finance",
        "visibleToMembers": False,
    }


@pytest.mark.unit
def test_tag_update_rejects_a_call_with_nothing_to_change():
    with pytest.raises(ValueError, match=r"nothing to change.*" + TAG_UUID):
        TagUpdate(TAG_UUID)


@pytest.mark.unit
def test_parse_tag_name_rejects_blank_name():
    with pytest.raises(ValueError, match=r"name is blank: received '  '"):
        parse_tag_name("  ")


@pytest.mark.unit
def test_ensure_resource_tags_updated_accepts_a_full_success():
    payload = {"success": True, "errors": [], "tags": [{"uuid": TAG_UUID}]}
    assert ensure_resource_tags_updated(_change(), payload) is None


@pytest.mark.unit
def test_ensure_resource_tags_updated_raises_on_success_false():
    payload = {"success": False, "errors": ["Tag is invalid"], "tags": []}
    with pytest.raises(ResourceTagsNotUpdatedError) as caught:
        ensure_resource_tags_updated(_change("REMOVE"), payload)
    assert caught.value.errors == ("Tag is invalid",)
    assert "did not remove every tag" in str(caught.value)
    assert "Tag is invalid" in str(caught.value)


@pytest.mark.unit
def test_ensure_resource_tags_updated_raises_when_errors_come_with_success():
    payload = {
        "success": True,
        "errors": ["One tag was skipped"],
        "tags": [{"uuid": TAG_UUID}],
    }
    with pytest.raises(ResourceTagsNotUpdatedError) as caught:
        ensure_resource_tags_updated(_change(), payload)
    assert caught.value.tags == ({"uuid": TAG_UUID},)
