import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
from _shared.mock_clients import mock_executor

from pipefy_sdk.client import PipefyClient
from pipefy_sdk.graphql_executor import PipefyGraphQLError
from pipefy_sdk.phase_transition import PhaseTransitionError
from pipefy_sdk.queries.card_queries import (
    GET_CARD_PHASE_AND_FIELD_VALUES_QUERY,
    MOVE_CARD_TO_PHASE_MUTATION,
)
from pipefy_sdk.queries.pipe_config_queries import GET_FIELD_CONDITIONS_QUERY
from pipefy_sdk.queries.pipe_queries import (
    GET_PHASE_ALLOWED_MOVES_QUERY,
    GET_PHASE_FIELDS_QUERY,
)
from pipefy_sdk.services.card_service import CardService
from pipefy_sdk.services.pipe_config_service import PipeConfigService
from pipefy_sdk.services.pipe_service import PipeService
from pipefy_sdk.services.schema_introspection_service import (
    SchemaIntrospectionService,
)


def _make_facade_client(execute_return_value: dict):
    """Create a PipefyClient with execute_query mocked on pipe, card, and introspection services.

    Returns (client, mock_execute_query) so tests can inspect call args.
    """
    executor = mock_executor(execute_return_value)

    client = PipefyClient.__new__(PipefyClient)
    client._pipe_service = PipeService(executor=executor)
    client._card_service = CardService(executor=executor)
    client._pipe_config_service = PipeConfigService(
        executor=executor, pipe_service=client._pipe_service
    )
    client._introspection_service = SchemaIntrospectionService(executor=executor)

    return client, executor.execute_query


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_card_with_dict_fields():
    """Test create_card converts dict fields to FieldValueInput array format."""
    pipe_id = 301234568
    fields_dict = {"title": "Teste-MCP", "description": "Test description"}

    client, mock_execute = _make_facade_client(
        {"createCard": {"card": {"id": "12345"}}}
    )
    result = await client.create_card(pipe_id, fields_dict)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables == {
        "input": {
            "pipe_id": str(pipe_id),
            "fields_attributes": [
                {
                    "field_id": "title",
                    "field_value": "Teste-MCP",
                    "generated_by_ai": True,
                },
                {
                    "field_id": "description",
                    "field_value": "Test description",
                    "generated_by_ai": True,
                },
            ],
        }
    }
    assert result == {"createCard": {"card": {"id": "12345"}}}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_card_with_array_fields():
    """Test create_card works with already formatted array fields."""
    pipe_id = 301234568
    fields_array = [
        {"field_id": "title", "field_value": "Teste-MCP"},
        {"field_id": "description", "field_value": "Test description"},
    ]

    client, mock_execute = _make_facade_client(
        {"createCard": {"card": {"id": "12345"}}}
    )
    result = await client.create_card(pipe_id, fields_array)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables == {
        "input": {
            "pipe_id": str(pipe_id),
            "fields_attributes": [
                {
                    "field_id": "title",
                    "field_value": "Teste-MCP",
                    "generated_by_ai": True,
                },
                {
                    "field_id": "description",
                    "field_value": "Test description",
                    "generated_by_ai": True,
                },
            ],
        }
    }
    assert result == {"createCard": {"card": {"id": "12345"}}}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_card_with_empty_dict():
    """Test create_card handles empty dict fields."""
    pipe_id = 301234568

    client, mock_execute = _make_facade_client(
        {"createCard": {"card": {"id": "12345"}}}
    )
    result = await client.create_card(pipe_id, {})

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables == {
        "input": {
            "pipe_id": str(pipe_id),
            "fields_attributes": [],
        }
    }
    assert result == {"createCard": {"card": {"id": "12345"}}}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_card_with_single_field():
    """Test create_card with a single field."""
    pipe_id = 301234568
    fields_dict = {"title": "Teste-MCP"}

    client, mock_execute = _make_facade_client(
        {"createCard": {"card": {"id": "12345"}}}
    )
    result = await client.create_card(pipe_id, fields_dict)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables == {
        "input": {
            "pipe_id": str(pipe_id),
            "fields_attributes": [
                {
                    "field_id": "title",
                    "field_value": "Teste-MCP",
                    "generated_by_ai": True,
                }
            ],
        }
    }
    assert result == {"createCard": {"card": {"id": "12345"}}}


# ============================================================================
# Tests for get_start_form_fields
# ============================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_start_form_fields_returns_all_fields():
    """Test get_start_form_fields returns all fields correctly."""
    pipe_id = 301234568
    mock_fields = [
        {
            "id": "title",
            "label": "Title",
            "type": "short_text",
            "required": True,
            "editable": True,
            "options": None,
            "description": "Enter the card title",
            "help": None,
        },
        {
            "id": "priority",
            "label": "Priority",
            "type": "select",
            "required": False,
            "editable": True,
            "options": ["Low", "Medium", "High"],
            "description": None,
            "help": "Select the priority level",
        },
    ]

    client, mock_execute = _make_facade_client(
        {"pipe": {"start_form_fields": mock_fields}}
    )
    result = await client.get_start_form_fields(pipe_id)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["pipe_id"] == str(pipe_id)
    assert "start_form_fields" in result
    assert len(result["start_form_fields"]) == 2
    assert result["start_form_fields"][0]["id"] == "title"
    assert result["start_form_fields"][1]["id"] == "priority"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_start_form_fields_required_only_filter():
    """Test get_start_form_fields with required_only=True filters correctly."""
    pipe_id = 301234568
    mock_fields = [
        {
            "id": "title",
            "label": "Title",
            "type": "short_text",
            "required": True,
            "editable": True,
            "options": None,
            "description": None,
            "help": None,
        },
        {
            "id": "priority",
            "label": "Priority",
            "type": "select",
            "required": False,
            "editable": True,
            "options": ["Low", "Medium", "High"],
            "description": None,
            "help": None,
        },
        {
            "id": "due_date",
            "label": "Due Date",
            "type": "date",
            "required": True,
            "editable": True,
            "options": None,
            "description": None,
            "help": None,
        },
    ]

    client, _ = _make_facade_client({"pipe": {"start_form_fields": mock_fields}})
    result = await client.get_start_form_fields(pipe_id, required_only=True)

    assert "start_form_fields" in result
    assert len(result["start_form_fields"]) == 2
    assert all(field["required"] for field in result["start_form_fields"])
    assert result["start_form_fields"][0]["id"] == "title"
    assert result["start_form_fields"][1]["id"] == "due_date"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_start_form_fields_empty_returns_friendly_message():
    """Test get_start_form_fields returns user-friendly message when no fields configured."""
    pipe_id = 301234568

    client, _ = _make_facade_client({"pipe": {"start_form_fields": []}})
    result = await client.get_start_form_fields(pipe_id)

    assert "message" in result
    assert result["message"] == "This pipe has no start form fields configured."
    assert "start_form_fields" in result
    assert result["start_form_fields"] == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_start_form_fields_required_only_no_required_fields():
    """Test get_start_form_fields with required_only=True when all fields are optional."""
    pipe_id = 301234568
    mock_fields = [
        {
            "id": "priority",
            "label": "Priority",
            "type": "select",
            "required": False,
            "editable": True,
            "options": ["Low", "Medium", "High"],
            "description": None,
            "help": None,
        },
        {
            "id": "notes",
            "label": "Notes",
            "type": "long_text",
            "required": False,
            "editable": True,
            "options": None,
            "description": None,
            "help": None,
        },
    ]

    client, _ = _make_facade_client({"pipe": {"start_form_fields": mock_fields}})
    result = await client.get_start_form_fields(pipe_id, required_only=True)

    assert "message" in result
    assert result["message"] == "This pipe has no required fields in the start form."
    assert "start_form_fields" in result
    assert result["start_form_fields"] == []


# ============================================================================
# Tests for update_card_field
# ============================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_card_field_success():
    """Test update_card_field updates a single field successfully."""
    card_id = 12345
    field_id = "status"
    new_value = "In Progress"

    mock_response = {
        "updateCardField": {
            "card": {
                "id": "12345",
                "title": "Test Card",
                "fields": [
                    {
                        "field": {"id": "status", "label": "Status"},
                        "value": "In Progress",
                    }
                ],
                "updated_at": "2024-12-16T10:00:00Z",
            },
            "success": True,
            "clientMutationId": None,
        }
    }

    client, mock_execute = _make_facade_client(mock_response)
    result = await client.update_card_field(card_id, field_id, new_value)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["input"]["card_id"] == str(card_id)
    assert variables["input"]["field_id"] == field_id
    assert variables["input"]["new_value"] == new_value
    assert result == mock_response


# ============================================================================
# Tests for update_card
# ============================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_card_replacement_mode_with_title():
    """Test update_card uses updateCard mutation when title is provided."""
    card_id = 12345
    new_title = "Updated Card Title"

    mock_response = {
        "updateCard": {
            "card": {
                "id": "12345",
                "title": "Updated Card Title",
                "current_phase": {"id": "1", "name": "In Progress"},
                "assignees": [],
                "labels": [],
                "due_date": None,
                "updated_at": "2024-12-16T10:00:00Z",
            },
            "clientMutationId": None,
        }
    }

    client, mock_execute = _make_facade_client(mock_response)
    result = await client.update_card(card_id, title=new_title)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["input"]["id"] == str(card_id)
    assert variables["input"]["title"] == new_title
    assert result == mock_response


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_card_with_fields_dict_uses_update_fields_values():
    """Test update_card with field_updates list uses updateFieldsValues mutation."""
    card_id = 12345
    field_updates = [
        {"field_id": "field_1", "value": "Value 1"},
        {"field_id": "field_2", "value": "Value 2"},
    ]

    mock_response = {
        "updateFieldsValues": {
            "success": True,
            "userErrors": [],
            "updatedNode": {"id": "12345", "title": "Test Card"},
        }
    }

    client, mock_execute = _make_facade_client(mock_response)
    result = await client.update_card(card_id, field_updates=field_updates)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["input"]["nodeId"] == str(card_id)
    assert "values" in variables["input"]
    values = variables["input"]["values"]
    assert len(values) == 2
    field_ids = [v["fieldId"] for v in values]
    assert "field_1" in field_ids
    assert "field_2" in field_ids
    assert all(v["generatedByAi"] is True for v in values)
    assert all(v["operation"] == "REPLACE" for v in values)
    assert result == mock_response


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_card_replacement_mode_with_assignees_and_labels():
    """Test update_card with assignee_ids and label_ids."""
    card_id = 12345
    assignee_ids = [100, 200]
    label_ids = [300, 400]

    mock_response = {
        "updateCard": {
            "card": {
                "id": "12345",
                "title": "Test Card",
                "assignees": [
                    {"id": "100", "name": "User 1"},
                    {"id": "200", "name": "User 2"},
                ],
                "labels": [
                    {"id": "300", "name": "Label 1"},
                    {"id": "400", "name": "Label 2"},
                ],
            },
            "clientMutationId": None,
        }
    }

    client, mock_execute = _make_facade_client(mock_response)
    result = await client.update_card(
        card_id, assignee_ids=assignee_ids, label_ids=label_ids
    )

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["input"]["id"] == str(card_id)
    assert variables["input"]["assignee_ids"] == assignee_ids
    assert variables["input"]["label_ids"] == label_ids
    assert result == mock_response


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_card_incremental_mode_with_add_operation():
    """Test update_card uses updateFieldsValues mutation when ADD operation is present."""
    card_id = 12345
    values = [{"field_id": "assignees", "value": [123], "operation": "ADD"}]

    mock_response = {
        "updateFieldsValues": {
            "success": True,
            "userErrors": [],
            "updatedNode": {
                "id": "12345",
                "title": "Test Card",
                "updated_at": "2024-12-16T10:00:00Z",
            },
        }
    }

    client, mock_execute = _make_facade_client(mock_response)
    result = await client.update_card(card_id, field_updates=values)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["input"]["nodeId"] == str(card_id)
    assert "values" in variables["input"]
    assert result == mock_response


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_card_incremental_mode_with_remove_operation():
    """Test update_card uses updateFieldsValues mutation when REMOVE operation is present."""
    card_id = 12345
    values = [{"field_id": "labels", "value": [456], "operation": "REMOVE"}]

    mock_response = {
        "updateFieldsValues": {
            "success": True,
            "userErrors": [],
            "updatedNode": {"id": "12345", "title": "Test Card", "labels": []},
        }
    }

    client, mock_execute = _make_facade_client(mock_response)
    result = await client.update_card(card_id, field_updates=values)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["input"]["nodeId"] == str(card_id)
    assert result == mock_response


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_card_incremental_mode_value_format_conversion():
    """Test update_card converts values to camelCase format with generatedByAi."""
    card_id = 12345
    values = [{"field_id": "field_1", "value": "New Value", "operation": "ADD"}]

    client, mock_execute = _make_facade_client(
        {"updateFieldsValues": {"success": True, "userErrors": []}}
    )
    await client.update_card(card_id, field_updates=values)

    variables = mock_execute.call_args[0][1]
    formatted_values = variables["input"]["values"]
    assert len(formatted_values) == 1
    assert formatted_values[0]["fieldId"] == "field_1"
    assert formatted_values[0]["value"] == "New Value"
    assert formatted_values[0]["operation"] == "ADD"
    assert formatted_values[0]["generatedByAi"] is True


# ============================================================================
# Regression tests for remaining Public API methods (lock compatibility)
# ============================================================================


@pytest.mark.unit
def test_public_import_path_exports_pipefy_client():
    """Test public import path stays stable: from pipefy_sdk import PipefyClient."""
    from pipefy_sdk import PipefyClient as PublicPipefyClient

    assert PublicPipefyClient is PipefyClient


@pytest.mark.unit
def test_table_service_is_submodule_only_not_root_reexport():
    """``TableService`` is composed by ``PipefyClient``; import from ``pipefy_sdk.services.table_service``."""
    import pipefy_sdk
    from pipefy_sdk.services.table_service import TableService

    assert not hasattr(pipefy_sdk, "TableService")
    assert TableService.__module__ == "pipefy_sdk.services.table_service"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_pipe_passes_pipe_id_variable():
    """Test get_pipe passes pipe_id under variable_values unchanged."""
    pipe_id = 301234568

    client, mock_execute = _make_facade_client({"pipe": {"id": str(pipe_id)}})
    result = await client.get_pipe(pipe_id)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables == {"pipe_id": str(pipe_id)}
    assert result == {"pipe": {"id": str(pipe_id)}}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_pipe_members_calls_service():
    """Test get_pipe_members calls the pipe service with the correct pipe_id."""
    pipe_id = 123
    mock_members = [{"user": {"id": "1", "name": "Test User"}}]

    mock_pipe_service = MagicMock(spec=PipeService)
    mock_pipe_service.get_pipe_members = AsyncMock(return_value=mock_members)

    client = PipefyClient.__new__(PipefyClient)
    client._pipe_service = mock_pipe_service
    client._card_service = MagicMock(spec=CardService)

    result = await client.get_pipe_members(pipe_id)

    mock_pipe_service.get_pipe_members.assert_called_once_with(pipe_id)
    assert result == mock_members


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_card_passes_card_id_variable():
    """Test get_card passes card_id under variable_values unchanged."""
    card_id = 12345
    mock_response = {
        "card": {
            "id": str(card_id),
            "title": "Test Card",
            "current_phase": {"id": "1", "name": "Test Phase"},
            "pipe": {"id": "123", "name": "Test Pipe"},
        }
    }

    client, mock_execute = _make_facade_client(mock_response)
    result = await client.get_card(card_id)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables == {"card_id": str(card_id), "includeFields": False}
    assert result == mock_response


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_cards_with_none_search_sends_empty_search_dict():
    """Test get_cards sends an empty search object when search is None."""
    pipe_id = 301234568

    client, mock_execute = _make_facade_client({"cards": {"edges": []}})
    result = await client.get_cards(pipe_id, None)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["pipe_id"] == str(pipe_id)
    assert variables["search"] == {}
    assert result == {"cards": {"edges": []}}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_cards_with_search_dict_passes_search_as_is():
    """Test get_cards passes search dict unchanged when provided."""
    pipe_id = 301234568
    search = {"title": "Test"}

    client, mock_execute = _make_facade_client({"cards": {"edges": []}})
    result = await client.get_cards(pipe_id, search)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables["pipe_id"] == str(pipe_id)
    assert variables["search"] == search
    assert result == {"cards": {"edges": []}}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_cards_with_include_fields_true_passes_include_fields_to_service():
    """Test get_cards facade passes include_fields=True to CardService.get_cards."""
    pipe_id = 301234568
    expected = {"cards": {"edges": []}}

    card_service = AsyncMock()
    card_service.get_cards = AsyncMock(return_value=expected)

    client = PipefyClient.__new__(PipefyClient)
    client._card_service = card_service
    client._pipe_service = MagicMock(spec=PipeService)

    result = await client.get_cards(pipe_id, search=None, include_fields=True)

    card_service.get_cards.assert_awaited_once_with(
        pipe_id, None, include_fields=True, first=None, after=None
    )
    assert result == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_cards_with_include_fields_false_passes_include_fields_to_service():
    """Test get_cards facade passes include_fields=False to CardService.get_cards."""
    pipe_id = 301234568
    expected = {"cards": {"edges": []}}

    card_service = AsyncMock()
    card_service.get_cards = AsyncMock(return_value=expected)

    client = PipefyClient.__new__(PipefyClient)
    client._card_service = card_service
    client._pipe_service = MagicMock(spec=PipeService)

    result = await client.get_cards(pipe_id, search=None, include_fields=False)

    card_service.get_cards.assert_awaited_once_with(
        pipe_id, None, include_fields=False, first=None, after=None
    )
    assert result == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_find_cards_delegates_to_card_service_with_include_fields_true():
    """Test find_cards facade delegates to CardService.find_cards with include_fields=True."""
    pipe_id = 301234568
    field_id = "status"
    field_value = "In Progress"
    expected = {"findCards": {"edges": []}}

    card_service = AsyncMock()
    card_service.find_cards = AsyncMock(return_value=expected)

    client = PipefyClient.__new__(PipefyClient)
    client._card_service = card_service
    client._pipe_service = MagicMock(spec=PipeService)

    result = await client.find_cards(
        pipe_id, field_id, field_value, include_fields=True
    )

    card_service.find_cards.assert_awaited_once_with(
        pipe_id,
        field_id,
        field_value,
        include_fields=True,
        first=None,
        after=None,
    )
    assert result == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_find_cards_delegates_to_card_service_with_include_fields_false():
    """Test find_cards facade delegates to CardService.find_cards with include_fields=False."""
    pipe_id = 1
    field_id = "field_1"
    field_value = "Value 1"
    expected = {"findCards": {"edges": [{"node": {"id": "1", "title": "Card"}}]}}

    card_service = AsyncMock()
    card_service.find_cards = AsyncMock(return_value=expected)

    client = PipefyClient.__new__(PipefyClient)
    client._card_service = card_service
    client._pipe_service = MagicMock(spec=PipeService)

    result = await client.find_cards(
        pipe_id, field_id, field_value, include_fields=False
    )

    card_service.find_cards.assert_awaited_once_with(
        pipe_id,
        field_id,
        field_value,
        include_fields=False,
        first=None,
        after=None,
    )
    assert result == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_card_comment_delegates_to_card_service_create_comment():
    """Test add_card_comment delegates unchanged to CardService.create_comment."""
    card_id = 12345
    text = "This is a comment"
    expected = {"createComment": {"comment": {"id": "c_987"}}}

    card_service = AsyncMock()
    card_service.create_comment = AsyncMock(return_value=expected)

    client = PipefyClient.__new__(PipefyClient)
    client._card_service = card_service

    result = await client.add_card_comment(card_id, text)

    assert result == expected
    card_service.create_comment.assert_awaited_once_with(card_id, text)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_comment_delegates_to_card_service_update_comment():
    """Test update_comment delegates unchanged to CardService.update_comment."""
    comment_id = 12345
    text = "Updated comment text"
    expected = {"updateComment": {"comment": {"id": "c_999"}}}

    card_service = AsyncMock()
    card_service.update_comment = AsyncMock(return_value=expected)

    client = PipefyClient.__new__(PipefyClient)
    client._card_service = card_service

    result = await client.update_comment(comment_id, text)

    assert result == expected
    card_service.update_comment.assert_awaited_once_with(comment_id, text)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_comment_delegates_to_card_service_delete_comment():
    """Test delete_comment delegates unchanged to CardService.delete_comment."""
    comment_id = 12345
    expected = {"deleteComment": {"success": True}}

    card_service = AsyncMock()
    card_service.delete_comment = AsyncMock(return_value=expected)

    client = PipefyClient.__new__(PipefyClient)
    client._card_service = card_service

    result = await client.delete_comment(comment_id)

    assert result == expected
    card_service.delete_comment.assert_awaited_once_with(comment_id)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_variable_shape():
    """Test move_card_to_phase sends input with card_id and destination_phase_id."""
    card_id = 12345
    destination_phase_id = 678

    client, mock_execute = _make_facade_client(
        {"moveCardToPhase": {"clientMutationId": None}}
    )
    result = await client.move_card_to_phase(card_id, destination_phase_id)

    mock_execute.assert_called_once()
    variables = mock_execute.call_args[0][1]
    assert variables == {
        "input": {
            "card_id": str(card_id),
            "destination_phase_id": str(destination_phase_id),
        }
    }
    assert result == {"moveCardToPhase": {"clientMutationId": None}}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_phase_allowed_move_targets_delegates_to_pipe_service():
    expected = {
        "phase": {
            "id": "5",
            "name": "Backlog",
            "cards_can_be_moved_to_phases": [{"id": "6", "name": "Doing"}],
        }
    }
    client, mock_execute = _make_facade_client(expected)
    result = await client.get_phase_allowed_move_targets(5)

    mock_execute.assert_awaited()
    assert mock_execute.call_args[0][1] == {"phase_id": "5"}
    assert result == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_phase_delegates_to_pipe_service():
    expected = {"phase_id": "5", "phase_name": "Doing", "cards_count": 3}
    pipe_service = AsyncMock()
    pipe_service.get_phase = AsyncMock(return_value=expected)
    client = PipefyClient.__new__(PipefyClient)
    client._pipe_service = pipe_service

    result = await client.get_phase(5)

    pipe_service.get_phase.assert_awaited_once_with(5)
    assert result == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_phase_cards_delegates_to_pipe_service():
    expected = {"phase": {"id": "5", "cards": {"edges": []}}}
    pipe_service = AsyncMock()
    pipe_service.get_phase_cards = AsyncMock(return_value=expected)
    client = PipefyClient.__new__(PipefyClient)
    client._pipe_service = pipe_service

    result = await client.get_phase_cards(
        5,
        first=50,
        after="c1",
        include_fields=True,
    )

    pipe_service.get_phase_cards.assert_awaited_once_with(
        5,
        first=50,
        after="c1",
        include_fields=True,
    )
    assert result == expected


@pytest.mark.asyncio
async def test_search_pipes_delegates_to_pipe_service():
    """Test search_pipes delegates unchanged to PipeService.search_pipes."""
    pipe_name = "test pipe"
    expected = {"pipes": []}

    pipe_service = AsyncMock()
    pipe_service.search_pipes = AsyncMock(return_value=expected)

    client = PipefyClient.__new__(PipefyClient)
    client._pipe_service = pipe_service

    result = await client.search_pipes(pipe_name)

    pipe_service.search_pipes.assert_called_once_with(
        pipe_name,
        max_pipes_per_org=500,
    )
    assert result == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_records_delegates_every_argument_to_service():
    expected = {"records": {"totalCount": 0, "pageInfo": {}, "edges": []}}
    card_service = AsyncMock()
    card_service.get_records = AsyncMock(return_value=expected)
    client = PipefyClient.__new__(PipefyClient)
    client._card_service = card_service
    where = {"attribute": "TITLE", "ilike": "acme"}
    order_by = [{"attribute": "CREATED_AT", "direction": "ASC"}]

    result = await client.get_records(
        "1", where, "term", "2", order_by, True, first=10, after="c"
    )

    card_service.get_records.assert_awaited_once_with(
        "1", where, "term", "2", order_by, True, first=10, after="c"
    )
    assert result == expected


_NOT_CONNECTED = (
    "This card can't be moved to this phase, because it's not a valid target "
    "phase defined in the phase settings."
)
_REQUIRED_NOTE = (
    'Field "Required note" is required! Please fill it and you\'ll be ready to go!'
)
_SECOND_REQ = (
    'Field "Second req" is required! Please fill it and you\'ll be ready to go!'
)


def _api_error(message: str, code: str = "PHASE_TRANSITION_ERROR") -> dict:
    return {
        "message": message,
        "path": ["moveCardToPhase"],
        "extensions": {"code": code, "correlation_id": "abc-IAD"},
    }


def _move_client(move_error: dict, reads: dict | None = None):
    """A client over real services whose executor refuses the move with ``move_error``.

    ``reads`` maps each read query to its payload, to an exception to raise, or
    to a function of the query's variables that returns one of those.
    The phase's fields and field conditions default to none. Returns
    (client, executor) so a test can count the calls.
    """
    responses = {
        GET_PHASE_FIELDS_QUERY: {"phase": {"id": "0", "name": "", "fields": []}},
        GET_FIELD_CONDITIONS_QUERY: {"phase": {"fieldConditions": []}},
        **(reads or {}),
    }

    async def execute_query(query, variables):
        if query is MOVE_CARD_TO_PHASE_MUTATION:
            raise PipefyGraphQLError([move_error])
        response = responses[query]
        if callable(response):
            response = response(variables)
        if isinstance(response, Exception):
            raise response
        return response

    executor = mock_executor(side_effect=execute_query)
    client = PipefyClient.__new__(PipefyClient)
    client._pipe_service = PipeService(executor=executor)
    client._card_service = CardService(executor=executor)
    client._pipe_config_service = PipeConfigService(
        executor=executor, pipe_service=client._pipe_service
    )
    return client, executor


def _card_in(phase_id: str, name: str, **values: str) -> dict:
    return {
        "card": {
            "id": "1",
            "pipe": {"id": "7", "startFormPhaseId": "9"},
            "current_phase": {"id": phase_id, "name": name},
            "fields": [
                {"field": {"id": field_id}, "value": value}
                for field_id, value in values.items()
            ],
        }
    }


def _targets(phase_id: str, *targets: tuple[str, str]) -> dict:
    return {
        "phase": {
            "id": phase_id,
            "cards_can_be_moved_to_phases": [
                {"id": tid, "name": tname} for tid, tname in targets
            ],
        }
    }


def _phase_b_fields() -> dict:
    return {
        "phase": {
            "id": "11",
            "name": "B",
            "fields": [
                {
                    "id": "required_note",
                    "internal_id": "501",
                    "label": "Required note",
                    "type": "short_text",
                    "required": True,
                },
                {
                    "id": "second_req",
                    "internal_id": "502",
                    "label": "Second req",
                    "type": "short_text",
                    "required": True,
                },
                {
                    "id": "optional_note",
                    "internal_id": "503",
                    "label": "Optional note",
                    "type": "short_text",
                    "required": False,
                },
            ],
        }
    }


def _hide_second_req() -> dict:
    return {
        "phase": {
            "fieldConditions": [
                {"id": "fc-1", "actions": [{"phaseFieldId": "502", "actionId": "hide"}]}
            ]
        }
    }


def _rules_on(phase_id: str, rules: dict):
    """Field conditions: ``rules`` on ``phase_id``, none on any other phase."""

    def respond(variables: dict) -> dict:
        if variables["phaseId"] == phase_id:
            return rules
        return {"phase": {"fieldConditions": []}}

    return respond


_CARD = GET_CARD_PHASE_AND_FIELD_VALUES_QUERY


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_names_valid_destinations_when_not_connected():
    error = _api_error(_NOT_CONNECTED)
    client, _ = _move_client(
        error,
        {
            _CARD: _card_in("10", "A"),
            GET_PHASE_ALLOWED_MOVES_QUERY: _targets("10", ("11", "B")),
        },
    )

    with pytest.raises(PhaseTransitionError) as caught:
        await client.move_card_to_phase(1, 13)

    exc = caught.value
    assert isinstance(exc, PipefyGraphQLError)
    assert exc.errors == [error]
    assert exc.destination_allowed is False
    assert exc.details() == {
        "current_phase": {"id": "10", "name": "A"},
        "valid_destinations": [{"id": "11", "name": "B"}],
        "required_fields": [],
    }
    message = str(exc)
    assert message.startswith(_NOT_CONNECTED)
    assert (
        "Card 1 is in phase 'A' (id 10), which cannot move cards to phase 13. "
        "Valid destinations from that phase: B (11)." in message
    )
    assert "get_phase_allowed_move_targets" in message


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rule_phase",
    [
        # The live API stores a rule created for phase B on the start form (9).
        "9",
        "11",
    ],
)
async def test_move_card_to_phase_lists_the_empty_required_fields_and_flags_a_hidden_one(
    rule_phase,
):
    api_text = f"{_REQUIRED_NOTE}, {_SECOND_REQ}"
    client, _ = _move_client(
        _api_error(api_text),
        {
            # The live API keeps a cleared field with value "" (or "[]" for a list).
            _CARD: _card_in("11", "B", required_note="", optional_note="x"),
            GET_PHASE_ALLOWED_MOVES_QUERY: _targets("11", ("10", "A"), ("12", "C")),
            GET_PHASE_FIELDS_QUERY: _phase_b_fields(),
            GET_FIELD_CONDITIONS_QUERY: _rules_on(rule_phase, _hide_second_req()),
        },
    )

    with pytest.raises(PhaseTransitionError) as caught:
        await client.move_card_to_phase("1", "12")

    exc = caught.value
    assert exc.destination_allowed is True
    assert exc.details()["required_fields"] == [
        {"id": "required_note", "label": "Required note", "hidden_by_condition": False},
        {"id": "second_req", "label": "Second req", "hidden_by_condition": True},
    ]
    message = str(exc)
    assert message.startswith(api_text)
    assert "Valid destinations" not in message
    assert 'Field "Second req" is required and empty, and a field condition' in message
    assert (
        'Field "Required note" is required and empty, and a field condition'
        not in message
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_leaves_out_a_filled_required_field():
    client, _ = _move_client(
        _api_error(_SECOND_REQ),
        {
            _CARD: _card_in("11", "B", required_note="done"),
            GET_PHASE_ALLOWED_MOVES_QUERY: _targets("11", ("12", "C")),
            GET_PHASE_FIELDS_QUERY: _phase_b_fields(),
        },
    )

    with pytest.raises(PhaseTransitionError) as caught:
        await client.move_card_to_phase("1", "12")

    assert caught.value.details()["required_fields"] == [
        {"id": "second_req", "label": "Second req", "hidden_by_condition": False}
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_reports_both_reasons_from_one_error():
    client, _ = _move_client(
        _api_error(f"{_REQUIRED_NOTE}, {_NOT_CONNECTED}"),
        {
            _CARD: _card_in("11", "B", second_req="done"),
            GET_PHASE_ALLOWED_MOVES_QUERY: _targets("11", ("10", "A"), ("12", "C")),
            GET_PHASE_FIELDS_QUERY: _phase_b_fields(),
        },
    )

    with pytest.raises(PhaseTransitionError) as caught:
        await client.move_card_to_phase("1", "13")

    assert caught.value.details() == {
        "current_phase": {"id": "11", "name": "B"},
        "valid_destinations": [{"id": "10", "name": "A"}, {"id": "12", "name": "C"}],
        "required_fields": [
            {
                "id": "required_note",
                "label": "Required note",
                "hidden_by_condition": False,
            }
        ],
    }
    message = str(caught.value)
    assert message.startswith(f"{_REQUIRED_NOTE}, {_NOT_CONNECTED}")
    assert "Valid destinations from that phase: A (10), C (12)." in message


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_keeps_the_api_error_when_the_reads_fail():
    error = _api_error(f"{_REQUIRED_NOTE}, {_NOT_CONNECTED}")
    client, _ = _move_client(error, {_CARD: PipefyGraphQLError([{"message": "boom"}])})

    with pytest.raises(PhaseTransitionError) as caught:
        await client.move_card_to_phase("1", "13")

    exc = caught.value
    assert exc.destination_allowed is None
    assert exc.details() == {
        "current_phase": None,
        "valid_destinations": None,
        "required_fields": None,
    }
    assert str(exc) == f"{_REQUIRED_NOTE}, {_NOT_CONNECTED}"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_logs_and_leaves_destinations_unknown_when_targets_fail(
    caplog,
):
    client, _ = _move_client(
        _api_error(_NOT_CONNECTED),
        {
            _CARD: _card_in("10", "A"),
            GET_PHASE_ALLOWED_MOVES_QUERY: PipefyGraphQLError([{"message": "boom"}]),
        },
    )

    with (
        caplog.at_level(logging.INFO, logger="pipefy_sdk.client"),
        pytest.raises(PhaseTransitionError) as caught,
    ):
        await client.move_card_to_phase("1", "13")

    exc = caught.value
    assert exc.details() == {
        "current_phase": {"id": "10", "name": "A"},
        "valid_destinations": None,
        "required_fields": [],
    }
    assert str(exc) == _NOT_CONNECTED
    assert [r.levelno for r in caplog.records] == [logging.INFO]
    assert "move targets of phase 10" in caplog.records[0].getMessage()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_leaves_required_fields_unknown_when_the_fields_fail(
    caplog,
):
    client, _ = _move_client(
        _api_error(_REQUIRED_NOTE),
        {
            _CARD: _card_in("11", "B"),
            GET_PHASE_ALLOWED_MOVES_QUERY: _targets("11", ("12", "C")),
            GET_PHASE_FIELDS_QUERY: PipefyGraphQLError([{"message": "boom"}]),
        },
    )

    with (
        caplog.at_level(logging.INFO, logger="pipefy_sdk.client"),
        pytest.raises(PhaseTransitionError) as caught,
    ):
        await client.move_card_to_phase("1", "12")

    assert caught.value.details()["required_fields"] is None
    assert [r.levelno for r in caplog.records] == [logging.INFO]
    assert "fields of phase 11" in caplog.records[0].getMessage()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_leaves_hidden_unknown_when_the_conditions_fail(
    caplog,
):
    client, _ = _move_client(
        _api_error(_REQUIRED_NOTE),
        {
            _CARD: _card_in("11", "B", second_req="done"),
            GET_PHASE_ALLOWED_MOVES_QUERY: _targets("11", ("12", "C")),
            GET_PHASE_FIELDS_QUERY: _phase_b_fields(),
            GET_FIELD_CONDITIONS_QUERY: PipefyGraphQLError([{"message": "boom"}]),
        },
    )

    with (
        caplog.at_level(logging.INFO, logger="pipefy_sdk.client"),
        pytest.raises(PhaseTransitionError) as caught,
    ):
        await client.move_card_to_phase("1", "12")

    assert caught.value.details()["required_fields"] == [
        {"id": "required_note", "label": "Required note", "hidden_by_condition": None}
    ]
    assert str(caught.value) == _REQUIRED_NOTE
    assert "field conditions of phase 11" in caplog.records[0].getMessage()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_leaves_phase_unknown_when_the_card_has_none():
    client, executor = _move_client(
        _api_error(_REQUIRED_NOTE),
        {_CARD: {"card": {"id": "1", "current_phase": None, "fields": []}}},
    )

    with pytest.raises(PhaseTransitionError) as caught:
        await client.move_card_to_phase("1", "12")

    assert caught.value.details() == {
        "current_phase": None,
        "valid_destinations": None,
        "required_fields": None,
    }
    assert executor.execute_query.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_keeps_the_api_text_when_already_in_the_phase():
    # The live API answers a move to the card's own phase with this text and code.
    already = "The card is already in the destination phase."
    client, _ = _move_client(
        _api_error(already),
        {
            _CARD: _card_in("11", "B"),
            GET_PHASE_ALLOWED_MOVES_QUERY: _targets("11", ("12", "C")),
        },
    )

    with pytest.raises(PhaseTransitionError) as caught:
        await client.move_card_to_phase("1", "11")

    exc = caught.value
    assert exc.already_in_destination is True
    assert str(exc) == already
    assert exc.details()["required_fields"] == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_move_card_to_phase_reraises_other_errors_without_reading():
    error = _api_error("Permission denied", code="PERMISSION_DENIED")
    client, executor = _move_client(error)

    with pytest.raises(PipefyGraphQLError) as caught:
        await client.move_card_to_phase("1", "13")

    assert type(caught.value) is PipefyGraphQLError
    assert caught.value.errors == [error]
    assert executor.execute_query.await_count == 1
