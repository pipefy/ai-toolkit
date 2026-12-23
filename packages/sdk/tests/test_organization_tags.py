import pytest
from pydantic import ValidationError

from pipefy_sdk.organization_tags import (
    NewTag,
    ResourceTagsChange,
    ResourceTagsNotUpdatedError,
    TagCategoryMismatchError,
    TaggedResource,
    TagOperation,
    TagResourceType,
    TagUpdate,
    ensure_resource_tags_updated,
    ensure_tag_category_applied,
    parse_tag_name,
)

PIPE_UUID = "11111111-2222-4333-8444-555555555555"
TAG_UUID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CATEGORY_UUID = "cccccccc-1111-4222-8333-444444444444"
DEFAULT_CATEGORY_UUID = "dddddddd-5555-4666-8777-888888888888"


def _change(operation="ADD"):
    return ResourceTagsChange.parse(
        resource_type="pipe",
        resource_uuid=PIPE_UUID,
        operation=operation,
        tag_uuids=[TAG_UUID],
    )


def _created_tag(category_uuid, category_name="Finance"):
    return {
        "uuid": TAG_UUID,
        "name": "Invoices",
        "tagCategory": {"uuid": category_uuid, "name": category_name, "default": False},
    }


@pytest.mark.unit
def test_tag_enums_ignore_case_and_spaces():
    assert TagOperation(" ADD ") is TagOperation.ADD
    assert TagResourceType(" Database ") is TagResourceType.DATABASE


@pytest.mark.unit
def test_tagged_resource_parse_normalizes_type_and_uuid():
    resource = TaggedResource.parse(" Database ", f" {PIPE_UUID} ")
    assert resource == TaggedResource(
        resource_type=TagResourceType.DATABASE, resource_uuid=PIPE_UUID
    )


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
    with pytest.raises(ValueError, match=r"'add' or 'remove'.*'replace'"):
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
def test_change_built_directly_rejects_a_blank_tag_uuid():
    resource = TaggedResource(
        resource_type=TagResourceType.PIPE, resource_uuid=PIPE_UUID
    )

    with pytest.raises(ValueError, match=r"tag_uuids\[0\] is blank: received ''"):
        ResourceTagsChange(
            resource=resource, operation=TagOperation.ADD, tag_uuids=("", "  ")
        )


@pytest.mark.unit
@pytest.mark.parametrize("build", [TagUpdate.parse, TagUpdate])
@pytest.mark.parametrize("category", ["", "  "])
def test_tag_update_rejects_a_blank_category(build, category):
    with pytest.raises(
        ValueError, match=r"tag_category_uuid is blank.*keep the current category"
    ):
        build(tag_uuid="t", tag_category_uuid=category)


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
        TagUpdate(tag_uuid=TAG_UUID)


@pytest.mark.unit
def test_new_tag_parse_strips_the_name_and_the_category():
    new_tag = NewTag.parse(" Finance ", tag_category_uuid=f" {CATEGORY_UUID} ")

    assert new_tag == NewTag(name="Finance", tag_category_uuid=CATEGORY_UUID)


@pytest.mark.unit
@pytest.mark.parametrize("build", [NewTag.parse, NewTag])
@pytest.mark.parametrize("category", ["", "  "])
def test_new_tag_rejects_a_blank_category(build, category):
    with pytest.raises(
        ValueError, match=r"tag_category_uuid is blank.*default category"
    ):
        build(name="Finance", tag_category_uuid=category)


@pytest.mark.unit
def test_new_tag_built_directly_rejects_a_blank_name():
    with pytest.raises(ValueError, match=r"name is blank: received '  '"):
        NewTag(name="  ")


@pytest.mark.unit
def test_parse_tag_name_rejects_blank_name():
    with pytest.raises(ValueError, match=r"name is blank: received '  '"):
        parse_tag_name("  ")


@pytest.mark.unit
@pytest.mark.parametrize(
    "parse_blank",
    [
        lambda: TaggedResource.parse("pipe", "  "),
        lambda: ResourceTagsChange.parse(
            resource_type="pipe",
            resource_uuid=PIPE_UUID,
            operation="ADD",
            tag_uuids=["  "],
        ),
        lambda: NewTag.parse("  "),
        lambda: NewTag.parse("Finance", tag_category_uuid="  "),
        lambda: TagUpdate.parse("  ", name="Finance"),
        lambda: TagUpdate.parse(TAG_UUID, name="  "),
        lambda: TagUpdate.parse(TAG_UUID, tag_category_uuid="  "),
    ],
)
def test_parse_error_shows_the_blank_value_as_received(parse_blank):
    with pytest.raises(ValueError, match=r"received '  '") as caught:
        parse_blank()
    assert type(caught.value) is ValueError


@pytest.mark.unit
@pytest.mark.parametrize(
    ("model", "data", "expected"),
    [
        (
            TaggedResource,
            {"resource_type": "Database", "resource_uuid": PIPE_UUID},
            TaggedResource.parse("database", PIPE_UUID),
        ),
        (
            ResourceTagsChange,
            {
                "resource": {"resource_type": "pipe", "resource_uuid": PIPE_UUID},
                "operation": "remove",
                "tag_uuids": [TAG_UUID],
            },
            _change("REMOVE"),
        ),
        (
            NewTag,
            {"name": "Finance", "tag_category_uuid": CATEGORY_UUID},
            NewTag.parse("Finance", tag_category_uuid=CATEGORY_UUID),
        ),
        (
            TagUpdate,
            {"tag_uuid": TAG_UUID, "visible_to_members": False},
            TagUpdate.parse(TAG_UUID, visible_to_members=False),
        ),
    ],
)
def test_tag_input_builds_from_json_data(model, data, expected):
    assert model.model_validate(data) == expected
    assert model.model_json_schema()["additionalProperties"] is False


@pytest.mark.unit
def test_tag_models_ignore_case_and_spaces_in_json_enum_values():
    change = ResourceTagsChange.model_validate(
        {
            "resource": {"resource_type": " Database ", "resource_uuid": PIPE_UUID},
            "operation": " ADD ",
            "tag_uuids": [TAG_UUID],
        }
    )

    assert change.resource.resource_type is TagResourceType.DATABASE
    assert change.operation is TagOperation.ADD


@pytest.mark.unit
def test_resource_tags_schema_lists_only_lowercase_enum_values():
    definitions = ResourceTagsChange.model_json_schema()["$defs"]

    assert set(definitions["TagOperation"]["enum"]) == {"add", "remove"}
    assert set(definitions["TagResourceType"]["enum"]) == {"pipe", "database"}


@pytest.mark.unit
def test_tag_input_from_json_data_keeps_its_rule():
    data = {
        "resource": {"resource_type": "pipe", "resource_uuid": PIPE_UUID},
        "operation": "add",
        "tag_uuids": [],
    }

    with pytest.raises(ValidationError, match=r"tag_uuids is empty"):
        ResourceTagsChange.model_validate(data)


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


@pytest.mark.unit
@pytest.mark.parametrize(
    "requested",
    [
        pytest.param(CATEGORY_UUID, id="another-uuid"),
        pytest.param(f"{{{CATEGORY_UUID}}}", id="another-uuid-in-braces"),
        pytest.param("not-a-uuid", id="not-a-uuid"),
    ],
)
def test_ensure_tag_category_applied_raises_when_the_api_used_another_category(
    requested,
):
    tag = _created_tag(DEFAULT_CATEGORY_UUID, "Uncategorized")

    with pytest.raises(TagCategoryMismatchError) as caught:
        ensure_tag_category_applied(requested, tag)

    message = str(caught.value)
    assert TAG_UUID in message
    assert DEFAULT_CATEGORY_UUID in message
    assert "Uncategorized" in message
    assert requested in message
    assert "Do not create the tag again" in message
    assert caught.value.tag == tag
    assert caught.value.requested_category_uuid == requested


@pytest.mark.unit
@pytest.mark.parametrize(
    "requested",
    [
        pytest.param(CATEGORY_UUID, id="same-uuid"),
        pytest.param(CATEGORY_UUID.upper(), id="upper-case"),
        pytest.param(f" {CATEGORY_UUID} ", id="surrounding-spaces"),
        pytest.param(f"{{{CATEGORY_UUID}}}", id="braces"),
        pytest.param(None, id="no-category-requested"),
    ],
)
def test_ensure_tag_category_applied_accepts_the_tag(requested):
    assert ensure_tag_category_applied(requested, _created_tag(CATEGORY_UUID)) is None
