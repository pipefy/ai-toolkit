"""Unit tests for portal Pydantic input models."""

from __future__ import annotations

import datetime
import json
from typing import get_args

import pytest
from _shared.fixture_ids import EXAMPLE_PIPE_REPO_ID
from pydantic import ValidationError

from pipefy_sdk.models.portal import (
    INTERFACE_ACTION_KINDS,
    CreatePortalElementInput,
    DeletePortalElementInput,
    InterfaceActions,
    InterfaceDataSource,
    InterfaceDataSources,
    InterfaceMeasures,
    OpenCardAction,
    OpenRecordAction,
    OpenStartFormAction,
    PortalElementType,
    TriggerAutomationAction,
    UpdatePortalElementInput,
    UpdatePortalInput,
)

_PORTAL_UUID = "portal-created-uuid"
_PAGE_ID = "page-uuid-1"
_ELEMENT_ID = "el-uuid-1"

_VALID_FORMS_METADATA = {"name": "Request form", "defaultValues": {}}
_VALID_FORMS_DATA_SOURCES = [{"repoId": EXAMPLE_PIPE_REPO_ID}]
_VALID_LINK_METADATA = {
    "linkName": "Open Pipefy",
    "linkUrl": "https://example.com/pipefy",
}
_VALID_LINK_METADATA_NAME_ONLY = {
    "linkName": "Open Pipefy",
    "gridMap": {"height": 64, "columns": 4, "minColumns": 4},
}
_VALID_SUB_PORTAL_METADATA: dict[str, str] = {}


@pytest.mark.unit
def test_create_portal_element_input_accepts_forms_with_data_sources() -> None:
    """forms elements require name; optional data_sources mirrors createElement input."""
    element_input = CreatePortalElementInput(
        page_id=_PAGE_ID,
        type="forms",
        metadata=_VALID_FORMS_METADATA,
        data_sources=_VALID_FORMS_DATA_SOURCES,
    )
    assert element_input.type == "forms"
    assert element_input.metadata["name"] == "Request form"
    assert element_input.data_sources == _VALID_FORMS_DATA_SOURCES


@pytest.mark.unit
def test_create_portal_element_input_accepts_sub_portal_type() -> None:
    """subPortal create validates metadata shape (empty until wired via the Internal API)."""
    element_input = CreatePortalElementInput(
        page_id=_PAGE_ID,
        type="subPortal",
        metadata=_VALID_SUB_PORTAL_METADATA,
    )
    assert element_input.type == "subPortal"
    assert element_input.metadata == {}


@pytest.mark.unit
def test_create_portal_element_input_accepts_link_metadata() -> None:
    """link elements require linkName; linkUrl is optional (live stored shape)."""
    element_input = CreatePortalElementInput(
        page_id=_PAGE_ID,
        type="link",
        metadata=_VALID_LINK_METADATA,
    )
    assert element_input.metadata["linkName"] == "Open Pipefy"
    assert element_input.metadata["linkUrl"] == "https://example.com/pipefy"


@pytest.mark.unit
def test_create_portal_element_input_accepts_link_metadata_with_name_only() -> None:
    """Template links often expose only linkName + gridMap on read."""
    element_input = CreatePortalElementInput(
        page_id=_PAGE_ID,
        type="link",
        metadata=_VALID_LINK_METADATA_NAME_ONLY,
    )
    assert element_input.metadata["linkName"] == "Open Pipefy"


@pytest.mark.unit
@pytest.mark.parametrize(
    "element_type",
    [
        "text",
        "table",
        "field",
        "embedLink",
        "embedVideo",
        "embedImage",
        "button",
        "divider",
        "pages",
        "subPortal",
        "automationButton",
        "contentBlock",
        "document",
        "customCode",
    ],
)
def test_create_portal_element_input_accepts_all_interface_page_element_types(
    element_type: str,
) -> None:
    """Every element type that accepts empty metadata validates."""
    element_input = CreatePortalElementInput(
        page_id=_PAGE_ID,
        type=element_type,  # type: ignore[arg-type]
        metadata={},
    )
    assert element_input.type == element_type


@pytest.mark.unit
def test_portal_element_type_lists_every_interface_page_element_type() -> None:
    assert set(get_args(PortalElementType)) == {
        "text",
        "table",
        "field",
        "embedLink",
        "embedVideo",
        "embedImage",
        "button",
        "divider",
        "link",
        "forms",
        "pages",
        "subPortal",
        "automationButton",
        "contentBlock",
        "document",
        "customCode",
    }


@pytest.mark.unit
def test_create_portal_element_input_rejects_unknown_element_type() -> None:
    with pytest.raises(ValidationError, match="type"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="pipe",  # type: ignore[arg-type]
            metadata={},
        )


@pytest.mark.unit
def test_create_portal_element_input_rejects_forms_metadata_missing_name() -> None:
    with pytest.raises(ValidationError, match="name"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="forms",
            metadata={},
        )


@pytest.mark.unit
@pytest.mark.parametrize("name", ["", "   "])
def test_create_portal_element_input_rejects_blank_forms_name(name: str) -> None:
    with pytest.raises(ValidationError, match="name"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="forms",
            metadata={"name": name},
        )


@pytest.mark.unit
def test_create_portal_element_input_rejects_link_metadata_missing_link_name() -> None:
    with pytest.raises(ValidationError, match="linkName"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata={"linkUrl": "https://example.com"},
        )


@pytest.mark.unit
@pytest.mark.parametrize("link_url", ["", "   "])
def test_create_portal_element_input_rejects_blank_link_url(link_url: str) -> None:
    with pytest.raises(ValidationError, match="linkUrl"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata={"linkUrl": link_url, "linkName": "Label"},
        )


@pytest.mark.unit
@pytest.mark.parametrize("link_name", ["", "   "])
def test_create_portal_element_input_rejects_blank_link_name(link_name: str) -> None:
    with pytest.raises(ValidationError, match="linkName"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata={"linkUrl": "https://example.com", "linkName": link_name},
        )


@pytest.mark.unit
def test_create_portal_element_input_rejects_blank_page_id() -> None:
    with pytest.raises(ValidationError, match="page_id"):
        CreatePortalElementInput(
            page_id="   ",
            type="text",
            metadata={},
        )


@pytest.mark.unit
def test_update_portal_element_input_accepts_forms_metadata() -> None:
    element_input = UpdatePortalElementInput(
        element_id=_ELEMENT_ID,
        page_id=_PAGE_ID,
        type="forms",
        metadata=_VALID_FORMS_METADATA,
        data_sources=_VALID_FORMS_DATA_SOURCES,
    )
    assert element_input.metadata["name"] == "Request form"


@pytest.mark.unit
def test_update_portal_element_input_accepts_link_metadata() -> None:
    element_input = UpdatePortalElementInput(
        element_id=_ELEMENT_ID,
        page_id=_PAGE_ID,
        type="link",
        metadata=_VALID_LINK_METADATA,
        data_sources=[],
    )
    assert element_input.metadata["linkUrl"] == "https://example.com/pipefy"


@pytest.mark.unit
def test_update_portal_element_input_accepts_portal_uuid_without_data_sources() -> None:
    """Omitted data_sources with portal_uuid means: keep the element's current ones."""
    element_input = UpdatePortalElementInput(
        element_id=_ELEMENT_ID,
        page_id=_PAGE_ID,
        type="forms",
        metadata=_VALID_FORMS_METADATA,
        portal_uuid=_PORTAL_UUID,
    )
    assert element_input.data_sources is None
    assert element_input.portal_uuid == _PORTAL_UUID


@pytest.mark.unit
def test_update_portal_element_input_rejects_missing_data_sources_and_portal_uuid() -> (
    None
):
    """Without either one, an update would unlink the element's data sources."""
    with pytest.raises(ValidationError, match="portal_uuid"):
        UpdatePortalElementInput(
            element_id=_ELEMENT_ID,
            page_id=_PAGE_ID,
            type="forms",
            metadata=_VALID_FORMS_METADATA,
        )


@pytest.mark.unit
def test_update_portal_element_input_rejects_blank_portal_uuid() -> None:
    with pytest.raises(ValidationError, match="portal_uuid"):
        UpdatePortalElementInput(
            element_id=_ELEMENT_ID,
            page_id=_PAGE_ID,
            type="forms",
            metadata=_VALID_FORMS_METADATA,
            portal_uuid="   ",
        )


@pytest.mark.unit
def test_update_portal_element_input_rejects_blank_element_id() -> None:
    with pytest.raises(ValidationError, match="element_id"):
        UpdatePortalElementInput(
            element_id="   ",
            page_id=_PAGE_ID,
            type="link",
            metadata=_VALID_LINK_METADATA,
        )


@pytest.mark.unit
def test_update_portal_element_input_rejects_invalid_link_metadata() -> None:
    with pytest.raises(ValidationError, match="linkName"):
        UpdatePortalElementInput(
            element_id=_ELEMENT_ID,
            page_id=_PAGE_ID,
            type="link",
            metadata={},
        )


@pytest.mark.unit
def test_update_portal_input_dump_uses_camel_case_for_display_pipefy_header() -> None:
    """Interfaces schema expects displayPipefyHeader, not display_pipefy_header."""
    portal_input = UpdatePortalInput(
        interface_uuid=_PORTAL_UUID,
        name="Renamed",
        visibility="public",
        color="#112233",
        icon="star",
        display_pipefy_header=False,
    )
    dumped = portal_input.model_dump(
        exclude_unset=True,
        exclude_none=True,
        by_alias=True,
    )
    assert dumped == {
        "interface_uuid": _PORTAL_UUID,
        "name": "Renamed",
        "visibility": "public",
        "color": "#112233",
        "icon": "star",
        "displayPipefyHeader": False,
    }
    assert "display_pipefy_header" not in dumped


@pytest.mark.unit
def test_update_portal_input_rejects_invalid_visibility() -> None:
    """visibility is validated by Pydantic Literal before GraphQL."""
    with pytest.raises(ValidationError):
        UpdatePortalInput(
            interface_uuid=_PORTAL_UUID,
            visibility="public_visibility",  # type: ignore[arg-type]
        )


_LAYOUT_ROWS = [
    {"id": "row-1", "type": "row", "children": ["el-existing"]},
    {"id": "row-2", "type": "row", "children": [_ELEMENT_ID]},
]


@pytest.mark.unit
def test_create_portal_element_input_accepts_layout_rows_placing_element() -> None:
    """layout is the page row array; the row listing element_id is what places it."""
    element_input = CreatePortalElementInput(
        page_id=_PAGE_ID,
        type="link",
        metadata=_VALID_LINK_METADATA,
        element_id=_ELEMENT_ID,
        layout=_LAYOUT_ROWS,
    )
    assert [row.model_dump() for row in element_input.layout] == _LAYOUT_ROWS


@pytest.mark.unit
def test_create_portal_element_input_rejects_object_layout() -> None:
    """The API stores an object wrapper verbatim, so it has to be rejected locally."""
    with pytest.raises(ValidationError):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata=_VALID_LINK_METADATA,
            element_id=_ELEMENT_ID,
            layout={"rows": _LAYOUT_ROWS},
        )


@pytest.mark.unit
def test_create_portal_element_input_rejects_layout_without_element_id() -> None:
    with pytest.raises(ValidationError, match="element_id"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata=_VALID_LINK_METADATA,
            layout=_LAYOUT_ROWS,
        )


@pytest.mark.unit
def test_create_portal_element_input_rejects_layout_that_omits_the_element() -> None:
    with pytest.raises(ValidationError, match="children include element_id"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata=_VALID_LINK_METADATA,
            element_id="el-not-in-layout",
            layout=_LAYOUT_ROWS,
        )


@pytest.mark.unit
def test_create_portal_element_input_rejects_empty_layout_array() -> None:
    """An empty array places nothing, so create still requires a row for element_id."""
    with pytest.raises(ValidationError, match="children include element_id"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata=_VALID_LINK_METADATA,
            element_id=_ELEMENT_ID,
            layout=[],
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "layout",
    [
        [{"children": [_ELEMENT_ID]}],
        [{"id": "row-1", "children": [_ELEMENT_ID]}],
        [{"id": "row-1", "type": "column", "children": [_ELEMENT_ID]}],
        [{"id": "row-1", "type": "row", "children": [1]}],
        [{"id": " ", "type": "row", "children": [_ELEMENT_ID]}],
        [{"id": "row-1", "type": "row", "children": [" "]}],
    ],
)
def test_create_portal_element_input_rejects_malformed_layout_rows(
    layout: list[dict[str, object]],
) -> None:
    """A complete write replaces the grid, so a partial row must not be stored."""
    with pytest.raises(ValidationError, match="type 'row'"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata=_VALID_LINK_METADATA,
            element_id=_ELEMENT_ID,
            layout=layout,
        )


@pytest.mark.unit
def test_create_portal_element_input_keeps_unknown_layout_keys() -> None:
    """Rows copied from get_portal may carry keys besides id, type, and children."""
    row = {
        "id": "row-1",
        "type": "row",
        "children": [_ELEMENT_ID],
        "minHeight": 2,
    }
    element_input = CreatePortalElementInput(
        page_id=_PAGE_ID,
        type="link",
        metadata=_VALID_LINK_METADATA,
        element_id=_ELEMENT_ID,
        layout=[dict(row)],
    )
    assert [row.model_dump() for row in element_input.layout] == [row]


@pytest.mark.unit
def test_create_portal_element_input_strips_padded_layout_ids() -> None:
    """A padded id still places the element, and id and row match once stripped."""
    element_input = CreatePortalElementInput(
        page_id=_PAGE_ID,
        type="link",
        metadata=_VALID_LINK_METADATA,
        element_id=f" {_ELEMENT_ID} ",
        layout=[{"id": " row-1 ", "type": "row", "children": [f" {_ELEMENT_ID} "]}],
    )
    assert element_input.element_id == _ELEMENT_ID
    assert [row.model_dump() for row in element_input.layout] == [
        {"id": "row-1", "type": "row", "children": [_ELEMENT_ID]}
    ]


@pytest.mark.unit
def test_create_portal_element_input_rejects_blank_element_id() -> None:
    with pytest.raises(ValidationError, match="element_id"):
        CreatePortalElementInput(
            page_id=_PAGE_ID,
            type="link",
            metadata=_VALID_LINK_METADATA,
            element_id="   ",
        )


_PRUNED_LAYOUT = [
    {"id": "row-1", "type": "row", "children": ["el-existing"]},
    {"id": "row-2", "type": "row", "children": []},
]


@pytest.mark.unit
def test_delete_portal_element_input_accepts_layout_without_the_element() -> None:
    delete_input = DeletePortalElementInput(
        element_id=_ELEMENT_ID, page_id=_PAGE_ID, layout=_PRUNED_LAYOUT
    )
    assert [row.model_dump() for row in delete_input.layout] == _PRUNED_LAYOUT


@pytest.mark.unit
def test_delete_portal_element_input_leaves_layout_unset_by_default() -> None:
    assert (
        DeletePortalElementInput(element_id=_ELEMENT_ID, page_id=_PAGE_ID).layout
        is None
    )


@pytest.mark.unit
def test_delete_portal_element_input_rejects_layout_still_listing_the_element() -> None:
    """The layout is stored with the delete, so a leftover child is an orphan ref."""
    with pytest.raises(ValidationError, match=r"layout\[1\] still lists element_id"):
        DeletePortalElementInput(
            element_id=_ELEMENT_ID, page_id=_PAGE_ID, layout=_LAYOUT_ROWS
        )


@pytest.mark.unit
def test_delete_portal_element_input_rejects_padded_leftover_child() -> None:
    with pytest.raises(ValidationError, match="still lists element_id"):
        DeletePortalElementInput(
            element_id=_ELEMENT_ID,
            page_id=_PAGE_ID,
            layout=[{"id": "row-1", "type": "row", "children": [f" {_ELEMENT_ID} "]}],
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "layout",
    [
        [{"children": []}],
        [{"id": "row-1", "type": "column", "children": []}],
        [{"id": "row-1", "type": "row", "children": [1]}],
    ],
)
def test_delete_portal_element_input_rejects_malformed_layout_rows(
    layout: list[dict[str, object]],
) -> None:
    with pytest.raises(ValidationError, match="type 'row'"):
        DeletePortalElementInput(
            element_id=_ELEMENT_ID, page_id=_PAGE_ID, layout=layout
        )


@pytest.mark.unit
def test_delete_portal_element_input_rejects_object_layout() -> None:
    with pytest.raises(ValidationError):
        DeletePortalElementInput(
            element_id=_ELEMENT_ID,
            page_id=_PAGE_ID,
            layout={"rows": _PRUNED_LAYOUT},
        )


_FIELD_UUID = "6a850d1c-0000-4000-8000-000000000016"
_OPEN_FILTER = {
    "id": "root",
    "type": "root",
    "conjunction": "and",
    "filterSet": [
        {"id": "leaf", "columnName": "title", "operator": "not_empty", "value": None}
    ],
}


def _source(**overrides: object) -> dict[str, object]:
    return {
        "id": "open-requests",
        "name": "Open requests",
        "repoId": EXAMPLE_PIPE_REPO_ID,
        "fieldKeys": ["title", _FIELD_UUID],
        **overrides,
    }


@pytest.mark.unit
def test_interface_data_source_reads_api_keys_and_snake_case_keys() -> None:
    camel = InterfaceDataSource.model_validate(_source())
    snake = InterfaceDataSource.model_validate(
        {
            "id": "open-requests",
            "name": "Open requests",
            "repo_id": EXAMPLE_PIPE_REPO_ID,
            "field_keys": ["title", _FIELD_UUID],
        }
    )

    assert camel == snake
    assert camel.repo_id == EXAMPLE_PIPE_REPO_ID
    assert camel.field_keys == ["title", _FIELD_UUID]
    assert camel.filters is None


@pytest.mark.unit
def test_interface_data_source_decodes_filters_read_back_as_json() -> None:
    """A source read from the API carries its filter tree as a JSON string."""
    source = InterfaceDataSource.model_validate(
        _source(filters=json.dumps(_OPEN_FILTER))
    )

    assert source.filters == _OPEN_FILTER


@pytest.mark.unit
def test_interface_data_source_drops_the_read_only_repo_name_and_type() -> None:
    """A source from get_html_interface can be sent back as it was read."""
    source = InterfaceDataSource.model_validate(
        _source(repoName="Requests", repoType="Pipe")
    )

    assert source == InterfaceDataSource.model_validate(_source())


@pytest.mark.unit
@pytest.mark.parametrize(
    "overrides",
    [
        {"id": "  "},
        {"name": ""},
        {"repoId": ""},
        {"fieldKeys": []},
        {"fieldKeys": [" "]},
        {"fieldKeys": [f"key-{index}" for index in range(31)]},
        {"filters": ["not", "an", "object"]},
        {"filters": "not json"},
        {"filter": _OPEN_FILTER},
    ],
)
def test_interface_data_source_rejects_what_the_api_would_reject(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        InterfaceDataSource.model_validate(_source(**overrides))


@pytest.mark.unit
def test_interface_data_source_takes_thirty_field_keys() -> None:
    keys = [f"key-{index}" for index in range(30)]

    assert (
        InterfaceDataSource.model_validate(_source(fieldKeys=keys)).field_keys == keys
    )


@pytest.mark.unit
@pytest.mark.parametrize("missing", ["id", "name", "repoId", "fieldKeys"])
def test_interface_data_source_requires_handle_label_repo_and_keys(
    missing: str,
) -> None:
    source = _source()
    del source[missing]

    with pytest.raises(ValidationError):
        InterfaceDataSource.model_validate(source)


@pytest.mark.unit
def test_interface_data_sources_takes_ten_sources() -> None:
    sources = [_source(id=f"s{index}", name=f"S {index}") for index in range(10)]

    assert len(InterfaceDataSources.model_validate(sources).root) == 10


@pytest.mark.unit
def test_interface_data_sources_takes_an_empty_list() -> None:
    assert InterfaceDataSources.model_validate([]).root == []


@pytest.mark.unit
def test_interface_data_sources_rejects_an_eleventh_source() -> None:
    sources = [_source(id=f"s{index}", name=f"S {index}") for index in range(11)]

    with pytest.raises(ValidationError, match="at most 10"):
        InterfaceDataSources.model_validate(sources)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("second", "message"),
    [
        ({"name": "Closed requests"}, "own id; repeated: open-requests"),
        ({"id": "closed-requests"}, "own name; repeated: Open requests"),
    ],
)
def test_interface_data_sources_rejects_a_repeated_id_or_name(
    second: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        InterfaceDataSources.model_validate([_source(), _source(**second)])


_OPEN_START_FORM = {
    "actionId": "new-request",
    "kind": "openStartForm",
    "repoId": EXAMPLE_PIPE_REPO_ID,
}
_OPEN_RECORD = {
    "actionId": "details",
    "kind": "openRecord",
    "sourceId": "open-requests",
    "fieldKeys": ["title"],
}
_TRIGGER_AUTOMATION = {
    "actionId": "approve",
    "kind": "triggerAutomation",
    "sourceId": "open-requests",
    "automationIds": ["301"],
    "label": "Approve",
}
_OPEN_CARD = {"actionId": "open-card", "kind": "openCard"}


@pytest.mark.unit
def test_interface_actions_parses_each_kind_by_its_kind_key() -> None:
    actions = InterfaceActions.model_validate(
        [_OPEN_START_FORM, _OPEN_RECORD, _TRIGGER_AUTOMATION, _OPEN_CARD]
    )

    assert [type(action) for action in actions.root] == [
        OpenStartFormAction,
        OpenRecordAction,
        TriggerAutomationAction,
        OpenCardAction,
    ]


@pytest.mark.unit
def test_interface_actions_dump_round_trips_the_api_keys_without_unset_options() -> (
    None
):
    actions = [_OPEN_START_FORM, _OPEN_RECORD, _TRIGGER_AUTOMATION, _OPEN_CARD]

    assert (
        InterfaceActions.model_validate(actions).model_dump(
            by_alias=True, exclude_none=True
        )
        == actions
    )


_FIELD_UUID = "00000000-0000-4000-8000-0000000000f1"
_DEFAULT_VALUES = [
    {
        "fieldId": _FIELD_UUID,
        "fieldType": "short_text",
        "value": "{{current_user.email}}",
    },
    {
        "fieldId": "00000000-0000-4000-8000-0000000000f2",
        "fieldType": "select",
        "value": "High",
    },
    {
        "fieldId": "00000000-0000-4000-8000-0000000000f3",
        "fieldType": "checklist_vertical",
        "value": ["Sales", "Ops"],
    },
    {
        "fieldId": "00000000-0000-4000-8000-0000000000f4",
        "fieldType": "connector",
        "value": ["1234567"],
    },
]


@pytest.mark.unit
def test_open_start_form_default_values_round_trip_as_written() -> None:
    action = {**_OPEN_START_FORM, "defaultValues": _DEFAULT_VALUES}

    parsed = InterfaceActions.model_validate([action])

    assert parsed.model_dump(by_alias=True, exclude_none=True) == [action]


@pytest.mark.unit
def test_open_start_form_reads_snake_case_default_values() -> None:
    parsed = InterfaceActions.model_validate(
        [
            {
                "action_id": "new-request",
                "kind": "openStartForm",
                "repo_id": EXAMPLE_PIPE_REPO_ID,
                "default_values": [
                    {"field_id": _FIELD_UUID, "field_type": "select", "value": "High"}
                ],
            }
        ]
    )

    assert parsed.model_dump(by_alias=True, exclude_none=True)[0]["defaultValues"] == [
        {"fieldId": _FIELD_UUID, "fieldType": "select", "value": "High"}
    ]


@pytest.mark.unit
def test_open_start_form_null_default_values_are_left_out() -> None:
    parsed = InterfaceActions.model_validate(
        [{**_OPEN_START_FORM, "defaultValues": None}]
    )

    assert parsed.model_dump(by_alias=True, exclude_none=True) == [_OPEN_START_FORM]


@pytest.mark.unit
@pytest.mark.parametrize("value", [0, "", False, []], ids=repr)
def test_open_start_form_leaves_empty_values_to_the_api(value: object) -> None:
    entry = {"fieldId": _FIELD_UUID, "fieldType": "short_text", "value": value}

    parsed = InterfaceActions.model_validate(
        [{**_OPEN_START_FORM, "defaultValues": [entry]}]
    )

    assert parsed.model_dump(by_alias=True, exclude_none=True)[0]["defaultValues"] == [
        entry
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("default_values", "location"),
    [
        ({"fieldId": _FIELD_UUID}, "defaultValues"),
        (["High"], "defaultValues.0"),
        ([{"fieldType": "select", "value": "High"}], "defaultValues.0.fieldId"),
        (
            [{"fieldId": " ", "fieldType": "select", "value": "High"}],
            "defaultValues.0.fieldId",
        ),
        (
            [{"fieldId": "priority", "fieldType": "select", "value": "High"}],
            "defaultValues.0.fieldId",
        ),
        (
            [{"fieldId": _FIELD_UUID.upper(), "fieldType": "select", "value": "High"}],
            "defaultValues.0.fieldId",
        ),
        (
            [{"fieldId": f" {_FIELD_UUID}", "fieldType": "select", "value": "High"}],
            "defaultValues.0.fieldId",
        ),
        (
            [{"fieldId": f"{_FIELD_UUID}0", "fieldType": "select", "value": "High"}],
            "defaultValues.0.fieldId",
        ),
        (
            [{"fieldId": _FIELD_UUID, "fieldType": " ", "value": "High"}],
            "defaultValues.0.fieldType",
        ),
        ([{"fieldId": _FIELD_UUID, "fieldType": "select"}], "defaultValues.0.value"),
        (
            [{"fieldId": _FIELD_UUID, "fieldType": "select", "value": None}],
            "defaultValues.0.value",
        ),
        (
            [
                {
                    "fieldId": _FIELD_UUID,
                    "fieldType": "date",
                    "value": datetime.date(2026, 12, 8),
                }
            ],
            "defaultValues.0.value",
        ),
        (
            [
                {
                    "fieldId": _FIELD_UUID,
                    "fieldType": "select",
                    "value": "High",
                    "label": "Priority",
                }
            ],
            "defaultValues.0.label",
        ),
    ],
    ids=[
        "not a list",
        "item not an object",
        "no field id",
        "blank field id",
        "slug field id",
        "upper case field id",
        "padded field id",
        "field id longer than a uuid",
        "blank field type",
        "no value",
        "null value",
        "value not json",
        "extra key",
    ],
)
def test_open_start_form_rejects_malformed_default_values(
    default_values: object, location: str
) -> None:
    with pytest.raises(ValidationError) as caught:
        InterfaceActions.model_validate(
            [{**_OPEN_START_FORM, "defaultValues": default_values}]
        )

    locations = [
        ".".join(str(part) for part in error["loc"]) for error in caught.value.errors()
    ]
    assert f"0.openStartForm.{location}" in locations


@pytest.mark.unit
def test_open_start_form_names_a_repeated_field_id() -> None:
    entry = {"fieldId": _FIELD_UUID, "fieldType": "select", "value": "High"}

    with pytest.raises(ValidationError) as caught:
        InterfaceActions.model_validate(
            [{**_OPEN_START_FORM, "defaultValues": [entry, {**entry, "value": "Low"}]}]
        )

    assert f"Each default value needs its own fieldId; repeated: {_FIELD_UUID}." in str(
        caught.value
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "action",
    [_OPEN_RECORD, _TRIGGER_AUTOMATION],
    ids=["openRecord", "triggerAutomation"],
)
def test_default_values_are_only_for_open_start_form(action: dict) -> None:
    with pytest.raises(ValidationError, match="defaultValues"):
        InterfaceActions.model_validate([{**action, "defaultValues": _DEFAULT_VALUES}])


@pytest.mark.unit
def test_interface_actions_open_card_drops_keys_the_api_ignores() -> None:
    actions = InterfaceActions.model_validate(
        [{**_OPEN_CARD, "sourceId": "open-requests"}]
    )

    assert actions.model_dump(by_alias=True, exclude_none=True) == [_OPEN_CARD]


@pytest.mark.unit
def test_interface_actions_reads_snake_case_keys() -> None:
    snake = InterfaceActions.model_validate(
        [
            {
                "action_id": "details",
                "kind": "openRecord",
                "source_id": "open-requests",
                "display": "page",
                "page_id": "record-page-uuid",
            }
        ]
    )

    assert snake.model_dump(by_alias=True, exclude_none=True) == [
        {
            "actionId": "details",
            "kind": "openRecord",
            "sourceId": "open-requests",
            "display": "page",
            "pageId": "record-page-uuid",
        }
    ]


@pytest.mark.unit
def test_interface_actions_takes_numeric_automation_ids_as_strings() -> None:
    action = InterfaceActions.model_validate(
        [{**_TRIGGER_AUTOMATION, "automationIds": [301, " 302 "]}]
    ).root[0]

    assert isinstance(action, TriggerAutomationAction)
    assert action.automation_ids == ["301", "302"]


@pytest.mark.unit
def test_interface_actions_takes_an_empty_list() -> None:
    assert InterfaceActions.model_validate([]).root == []


@pytest.mark.unit
def test_interface_actions_takes_fifty_actions() -> None:
    actions = [{**_OPEN_START_FORM, "actionId": f"a{index}"} for index in range(50)]

    assert len(InterfaceActions.model_validate(actions).root) == 50


@pytest.mark.unit
def test_interface_actions_rejects_a_fifty_first_action() -> None:
    actions = [{**_OPEN_START_FORM, "actionId": f"a{index}"} for index in range(51)]

    with pytest.raises(ValidationError, match="at most 50"):
        InterfaceActions.model_validate(actions)


@pytest.mark.unit
def test_interface_actions_rejects_a_repeated_action_id() -> None:
    with pytest.raises(ValidationError, match="own actionId; repeated: details"):
        InterfaceActions.model_validate(
            [_OPEN_RECORD, {**_TRIGGER_AUTOMATION, "actionId": "details"}]
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "action",
    [
        {**_OPEN_START_FORM, "kind": "openUrl"},
        {key: value for key, value in _OPEN_START_FORM.items() if key != "kind"},
        {**_OPEN_START_FORM, "actionId": ""},
        {**_OPEN_START_FORM, "actionId": "has space"},
        {**_OPEN_START_FORM, "actionId": "ação"},
        {**_OPEN_START_FORM, "actionId": "a" * 65},
        {key: value for key, value in _OPEN_START_FORM.items() if key != "actionId"},
        {**_OPEN_START_FORM, "repoId": " "},
        {**_OPEN_START_FORM, "sourceId": "open-requests"},
        {**_OPEN_RECORD, "sourceId": ""},
        {**_OPEN_RECORD, "display": "drawer"},
        {**_OPEN_RECORD, "display": "page"},
        {**_OPEN_RECORD, "fieldKeys": [" "]},
        {**_TRIGGER_AUTOMATION, "automationIds": []},
        {**_TRIGGER_AUTOMATION, "automationIds": [""]},
        {**_TRIGGER_AUTOMATION, "label": 3},
        {**_TRIGGER_AUTOMATION, "automationIds": ["abc"]},
        {**_TRIGGER_AUTOMATION, "automationIds": ["2abc"]},
        {**_TRIGGER_AUTOMATION, "automationIds": ["-301"]},
        {**_TRIGGER_AUTOMATION, "automation_id": "301"},
    ],
    ids=[
        "unknown kind",
        "no kind",
        "blank actionId",
        "actionId with a space",
        "actionId with non-ASCII letters",
        "actionId over 64 characters",
        "no actionId",
        "blank repoId",
        "key of another kind",
        "blank sourceId",
        "unknown display",
        "page display without pageId",
        "blank field key",
        "no automation ids",
        "blank automation id",
        "label not text",
        "automation id not digits",
        "automation id with a digit prefix",
        "negative automation id",
        "unknown key",
    ],
)
def test_interface_actions_rejects_what_the_api_would_reject(
    action: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        InterfaceActions.model_validate([action])


@pytest.mark.unit
def test_interface_actions_page_display_error_names_page_id() -> None:
    with pytest.raises(ValidationError) as excinfo:
        InterfaceActions.model_validate([{**_OPEN_RECORD, "display": "page"}])

    assert "pageId" in str(excinfo.value)


@pytest.mark.unit
def test_interface_actions_takes_a_64_character_action_id() -> None:
    action_id = "a" * 62 + "_-"

    assert (
        InterfaceActions.model_validate([{**_OPEN_START_FORM, "actionId": action_id}])
        .root[0]
        .action_id
        == action_id
    )


@pytest.mark.unit
def test_interface_action_kinds_lists_every_action_kind() -> None:
    assert INTERFACE_ACTION_KINDS == (
        "openStartForm",
        "openRecord",
        "triggerAutomation",
        "openCard",
    )


@pytest.mark.unit
def test_interface_measures_keeps_each_measure_as_given() -> None:
    measures = [
        {"id": "open-count", "op": "count", "filters": [], "extra": 1},
        {"op": "sum"},
    ]

    assert InterfaceMeasures.model_validate(measures).root == measures


@pytest.mark.unit
def test_interface_measures_accepts_an_empty_list_and_exactly_20() -> None:
    assert InterfaceMeasures.model_validate([]).root == []
    assert (
        len(InterfaceMeasures.model_validate([{"id": f"m{i}"} for i in range(20)]).root)
        == 20
    )


@pytest.mark.unit
def test_interface_measures_rejects_more_than_20() -> None:
    with pytest.raises(ValidationError):
        InterfaceMeasures.model_validate([{"id": f"m{i}"} for i in range(21)])


@pytest.mark.unit
def test_interface_measures_rejects_a_repeated_id() -> None:
    with pytest.raises(ValidationError, match="repeated: a"):
        InterfaceMeasures.model_validate([{"id": "a"}, {"id": "b"}, {"id": "a"}])


@pytest.mark.unit
def test_interface_measures_names_every_repeated_id_in_sorted_order() -> None:
    with pytest.raises(ValidationError, match="repeated: a, b, c"):
        InterfaceMeasures.model_validate(
            [{"id": i} for i in ("c", "b", "a", "c", "b", "a")]
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "measures",
    [
        [{"label": "A"}, {"label": "B"}],
        [{"id": 7}, {"id": 7}],
        [{"id": None}, {"id": None}],
    ],
    ids=["no id", "repeated non-string id", "repeated null id"],
)
def test_interface_measures_leaves_a_missing_or_non_string_id_to_the_api(
    measures: list[dict],
) -> None:
    assert InterfaceMeasures.model_validate(measures).root == measures


@pytest.mark.unit
def test_interface_measures_rejects_an_item_that_is_not_an_object() -> None:
    with pytest.raises(ValidationError):
        InterfaceMeasures.model_validate(["open-count"])
