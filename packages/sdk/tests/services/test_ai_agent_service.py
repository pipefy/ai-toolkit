"""Unit tests for AiAgentService."""

import copy
import re
import uuid
from unittest.mock import patch

import pytest
from _shared.ai_agent_test_payloads import (
    HUMAN_VALIDATION_METADATA,
    MCP_TOOL_METADATA,
    agent_behavior_as_read,
    agent_read_response,
    minimal_behavior_dict,
    mock_agent_with_behaviors,
)
from _shared.mock_clients import mock_executor
from graphql import FieldNode, Visitor, print_ast, visit

from pipefy_sdk import PipefyGraphQLError
from pipefy_sdk.models.ai_agent import CreateAiAgentInput, UpdateAiAgentInput
from pipefy_sdk.queries.ai_agent_queries import (
    DELETE_AI_AGENT_MUTATION,
    GET_AI_AGENT_QUERY,
    GET_AI_AGENTS_QUERY,
    UPDATE_AI_AGENT_MUTATION,
)
from pipefy_sdk.services.ai_agent_service import (
    AiAgentService,
    fill_cleared_fields,
    inject_reference_ids,
    resolve_update_disabled_at,
)
from pipefy_sdk.utils.relay import unwrap_relay_connection_nodes

UUID_PATTERN = re.compile(r"%\{action:([a-f0-9-]{36})\}")


@pytest.mark.unit
def test_resolve_update_disabled_at_prefers_provided():
    assert (
        resolve_update_disabled_at(
            provided="2026-01-01T00:00:00Z",
            preserve=True,
            current="2026-02-01T00:00:00Z",
        )
        == "2026-01-01T00:00:00Z"
    )


@pytest.mark.unit
def test_resolve_update_disabled_at_preserves_current_when_omitted():
    assert (
        resolve_update_disabled_at(
            provided=None,
            preserve=True,
            current="2026-07-15T09:30:00Z",
        )
        == "2026-07-15T09:30:00Z"
    )


@pytest.mark.unit
def test_resolve_update_disabled_at_omits_when_not_preserving():
    assert (
        resolve_update_disabled_at(
            provided=None,
            preserve=False,
            current="2026-07-15T09:30:00Z",
        )
        is None
    )


@pytest.mark.unit
def test_get_ai_agent_query_includes_email_template_metadata_fields():
    printed = print_ast(GET_AI_AGENT_QUERY.document)
    assert "emailTemplateId" in printed
    assert "allowTemplateModifications" in printed


def _selected_under(document, field_name: str) -> set[str]:
    """Names of the fields selected directly under every ``field_name`` in ``document``."""
    names: set[str] = set()

    class _Collect(Visitor):
        def enter_field(self, node: FieldNode, *_args):
            if node.name.value == field_name and node.selection_set:
                names.update(s.name.value for s in node.selection_set.selections)

    visit(document, _Collect())
    return names


@pytest.mark.unit
def test_get_ai_agent_query_selects_human_validation_and_mcp_tool_metadata():
    """A read-merge-update needs every metadata field the write accepts, or the save fails."""
    assert {"emails", "title", "mcpServerId", "toolName", "toolInputs"} <= (
        _selected_under(GET_AI_AGENT_QUERY.document, "metadata")
    )
    assert _selected_under(GET_AI_AGENT_QUERY.document, "toolInputs") == {
        "fieldId",
        "name",
        "source",
        "value",
    }


@pytest.mark.unit
def test_update_ai_agent_mutation_includes_email_template_metadata_fields():
    printed = print_ast(UPDATE_AI_AGENT_MUTATION.document)
    assert "emailTemplateId" in printed
    assert "allowTemplateModifications" in printed


@pytest.mark.unit
@pytest.mark.parametrize(
    "document",
    [GET_AI_AGENT_QUERY.document, UPDATE_AI_AGENT_MUTATION.document],
    ids=["get", "update"],
)
def test_ai_agent_selection_round_trips_capabilities_and_provider_ids(document):
    printed = print_ast(document)
    assert "capabilitiesAttributes" in printed
    assert "capabilityType" in printed
    assert "enabled" in printed
    assert "providerId" in printed
    assert "systemProviderId" in printed


@pytest.mark.unit
@pytest.mark.parametrize(
    "document",
    [GET_AI_AGENT_QUERY.document, UPDATE_AI_AGENT_MUTATION.document],
    ids=["get", "update"],
)
def test_ai_agent_selection_preserves_sla_event_params(document):
    assert {
        "kindOfSla",
        "fromPhaseId",
        "inPhaseId",
        "to_phase_id",
        "triggerFieldIds",
        "triggerAutomationId",
    } <= _selected_under(document, "event_params")


def _make_behavior_dict(instruction="", actions=None):
    result = {
        "name": "Test Behavior",
        "actionId": "ai_behavior",
        "active": True,
        "eventId": "card_created",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": instruction,
                "actionsAttributes": actions or [],
                "referencedFieldIds": [],
                "dataSourceIds": [],
            }
        },
    }
    return result


def _make_action_dict(name="Move card", action_type="move_card"):
    return {"name": name, "actionType": action_type, "metadata": {}}


def _create_mock_service(execute_return=None, *, side_effect=None):
    """Create an AiAgentService with a mocked GraphQL executor."""
    executor = mock_executor(
        execute_return or {"createAiAgent": {"agent": {"uuid": "abc-123"}}},
        side_effect=side_effect,
    )
    service = AiAgentService(executor=executor)
    return service, executor


@pytest.mark.unit
def test_inject_reference_ids_single_behavior_single_action():
    """1 behavior with 1 action: output has exactly 1 UUID in referenceId and 1 %{action:...} in instruction."""
    action = _make_action_dict()
    behavior = _make_behavior_dict(instruction="Do something", actions=[action])
    behaviors = [behavior]

    result = inject_reference_ids(behaviors)

    assert len(result) == 1
    out_behavior = result[0]
    out_actions = out_behavior["actionParams"]["aiBehaviorParams"]["actionsAttributes"]
    assert len(out_actions) == 1
    ref_id = out_actions[0]["referenceId"]
    assert ref_id is not None
    instruction = out_behavior["actionParams"]["aiBehaviorParams"]["instruction"]
    placeholders = UUID_PATTERN.findall(instruction)
    assert len(placeholders) == 1
    assert placeholders[0] == ref_id


@pytest.mark.unit
def test_inject_reference_ids_two_behaviors_two_actions_each():
    """2 behaviors with 2 actions each: output has 4 unique UUIDs total."""
    action1 = _make_action_dict(name="Move", action_type="move_card")
    action2 = _make_action_dict(name="Comment", action_type="add_comment")
    behavior1 = _make_behavior_dict(instruction="First", actions=[action1, action2])
    behavior2 = _make_behavior_dict(instruction="Second", actions=[action1, action2])
    behaviors = [behavior1, behavior2]

    result = inject_reference_ids(behaviors)

    all_ref_ids = []
    for b in result:
        for a in b["actionParams"]["aiBehaviorParams"]["actionsAttributes"]:
            all_ref_ids.append(a["referenceId"])
        placeholders = UUID_PATTERN.findall(
            b["actionParams"]["aiBehaviorParams"]["instruction"]
        )
        all_ref_ids.extend(placeholders)
    assert len(set(all_ref_ids)) == 4
    for b in result:
        ref_ids = [
            a["referenceId"]
            for a in b["actionParams"]["aiBehaviorParams"]["actionsAttributes"]
        ]
        instruction = b["actionParams"]["aiBehaviorParams"]["instruction"]
        placeholders = UUID_PATTERN.findall(instruction)
        for rid in ref_ids:
            assert rid in placeholders


@pytest.mark.unit
def test_inject_reference_ids_generates_valid_uuid_v4():
    """Generated referenceId is a valid UUID v4 string."""
    action = _make_action_dict()
    behavior = _make_behavior_dict(actions=[action])

    result = inject_reference_ids([behavior])

    ref_id = result[0]["actionParams"]["aiBehaviorParams"]["actionsAttributes"][0][
        "referenceId"
    ]
    uuid.UUID(ref_id, version=4)


@pytest.mark.unit
def test_inject_reference_ids_preserves_existing_instruction():
    """Output instruction contains original text plus %{action:...} placeholder(s)."""
    action = _make_action_dict()
    behavior = _make_behavior_dict(
        instruction="Do something important", actions=[action]
    )

    result = inject_reference_ids([behavior])

    instruction = result[0]["actionParams"]["aiBehaviorParams"]["instruction"]
    assert "Do something important" in instruction
    assert UUID_PATTERN.search(instruction) is not None


@pytest.mark.unit
def test_inject_reference_ids_does_not_mutate_input():
    """Original input list is unchanged; returned list is a deep copy."""
    action = _make_action_dict()
    behavior = _make_behavior_dict(instruction="Test", actions=[action])
    input_list = [behavior]
    input_copy = copy.deepcopy(input_list)

    result = inject_reference_ids(input_list)

    assert input_list == input_copy
    assert result is not input_list


@pytest.mark.unit
def test_inject_reference_ids_no_actions_returns_behavior_unchanged():
    """Behavior with actionsAttributes: [] or missing returns unchanged."""
    behavior_empty = _make_behavior_dict(instruction="Empty", actions=[])
    behavior_missing = {
        "name": "Test",
        "actionId": "ai_behavior",
        "active": True,
        "eventId": "card_created",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "No actions",
                "referencedFieldIds": [],
                "dataSourceIds": [],
            }
        },
    }

    result_empty = inject_reference_ids([behavior_empty])
    result_missing = inject_reference_ids([behavior_missing])

    assert (
        result_empty[0]["actionParams"]["aiBehaviorParams"]["actionsAttributes"] == []
    )
    assert result_empty[0]["actionParams"]["aiBehaviorParams"]["instruction"] == "Empty"
    assert (
        "actionsAttributes" not in behavior_missing["actionParams"]["aiBehaviorParams"]
    )
    assert (
        result_missing[0]["actionParams"]["aiBehaviorParams"]["instruction"]
        == "No actions"
    )


@pytest.mark.unit
def test_inject_reference_ids_no_ai_behavior_params_returns_behavior_unchanged():
    """Behavior with action_params but no aiBehaviorParams passes through unchanged."""
    behavior = {
        "name": "Test",
        "actionId": "ai_behavior",
        "active": True,
        "eventId": "card_created",
        "actionParams": {},
    }

    result = inject_reference_ids([behavior])

    assert result[0]["actionParams"] == {}
    assert "aiBehaviorParams" not in result[0]["actionParams"]


@pytest.mark.unit
def test_inject_reference_ids_instruction_with_existing_placeholders():
    """An action token inside text stays in place; current actions still get new placeholder lines."""
    action = _make_action_dict()
    behavior = _make_behavior_dict(
        instruction="Old %{action:00000000-0000-4000-8000-000000000001}",
        actions=[action],
    )

    result = inject_reference_ids([behavior])

    instruction = result[0]["actionParams"]["aiBehaviorParams"]["instruction"]
    ref_id = result[0]["actionParams"]["aiBehaviorParams"]["actionsAttributes"][0][
        "referenceId"
    ]
    assert ref_id != "00000000-0000-4000-8000-000000000001"
    assert instruction == (
        f"Old %{{action:00000000-0000-4000-8000-000000000001}}\n%{{action:{ref_id}}}"
    )


@pytest.mark.unit
def test_inject_reference_ids_replaces_placeholder_lines_from_a_previous_update():
    """Placeholder-only lines read back from an earlier update are replaced, not kept beside the new ones."""
    behavior = _make_behavior_dict(
        instruction=(
            "Review the card.\n"
            "%{action:00000000-0000-4000-8000-000000000001}\n"
            "%{action:00000000-0000-4000-8000-000000000002}"
        ),
        actions=[
            _make_action_dict(),
            _make_action_dict(name="Review", action_type="human_validation"),
        ],
    )

    params = inject_reference_ids([behavior])[0]["actionParams"]["aiBehaviorParams"]

    ref_ids = [a["referenceId"] for a in params["actionsAttributes"]]
    assert params["instruction"] == "Review the card.\n" + "\n".join(
        f"%{{action:{r}}}" for r in ref_ids
    )


@pytest.mark.unit
def test_inject_reference_ids_drops_the_persisted_action_id():
    """A read action ``id`` is dropped: under a new behavior it fails the save (RECORD_NOT_SAVED)."""
    action = {**_make_action_dict(), "id": "550e8400-e29b-41d4-a716-446655440107"}
    behavior = _make_behavior_dict(instruction="Move it.", actions=[action])

    result = inject_reference_ids([behavior])

    out_action = result[0]["actionParams"]["aiBehaviorParams"]["actionsAttributes"][0]
    assert "id" not in out_action


@pytest.mark.unit
@pytest.mark.parametrize(
    "instruction", ["Review the card.", "", "Review the card.\n"], ids=repr
)
def test_inject_reference_ids_round_trip_keeps_one_placeholder_per_action(instruction):
    """Feeding the output back in (read, merge, update) does not grow the instruction."""
    behavior = _make_behavior_dict(
        instruction=instruction, actions=[_make_action_dict()]
    )

    first = inject_reference_ids([behavior])
    second = inject_reference_ids(first)

    first_text = first[0]["actionParams"]["aiBehaviorParams"]["instruction"]
    params = second[0]["actionParams"]["aiBehaviorParams"]
    ref_id = params["actionsAttributes"][0]["referenceId"]
    assert UUID_PATTERN.findall(params["instruction"]) == [ref_id]
    assert UUID_PATTERN.sub("", params["instruction"]) == UUID_PATTERN.sub(
        "", first_text
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_sends_a_read_behavior_back_intact():
    """A read behavior sent back keeps its id, its action ids and its metadata."""
    read_behavior = agent_behavior_as_read()
    service, executor = _create_mock_service(
        side_effect=[
            agent_read_response([read_behavior]),
            {"updateAiAgent": {"agent": {"uuid": "agent-uuid", "disabledAt": None}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[read_behavior],
        preserve_disabled_at=False,
    )

    await service.update_agent(inp)

    sent = executor.execute_query.call_args[0][1]["agent"]["behaviors"][0]
    params = sent["actionParams"]["aiBehaviorParams"]
    review, lookup = params["actionsAttributes"]
    assert sent["id"] == read_behavior["id"]
    assert review["id"] == "action-1"
    assert lookup["id"] == "action-2"
    assert review["metadata"] == HUMAN_VALIDATION_METADATA
    assert lookup["metadata"] == MCP_TOOL_METADATA
    assert params["instruction"] == (
        "Ask for a review, then look the customer up.\n"
        f"%{{action:{review['referenceId']}}}\n%{{action:{lookup['referenceId']}}}"
    )


_CLEARED = {
    "condition": {"expressions": [], "expressions_structure": []},
    "eventParams": None,
    "providerId": None,
    "systemProviderId": None,
    "dataSourceIds": [],
}


def _clearable_fields(behavior: dict) -> dict:
    params = behavior["actionParams"]["aiBehaviorParams"]
    return {
        key: (behavior if key in ("condition", "eventParams") else params).get(
            key, "<missing>"
        )
        for key in _CLEARED
    }


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_clears_the_fields_a_kept_behavior_leaves_out():
    """A behavior with id is updated in place, so a field left out is sent empty."""
    read_behavior = agent_behavior_as_read()
    service, executor = _create_mock_service(
        side_effect=[
            agent_read_response([read_behavior]),
            {"updateAiAgent": {"agent": {"uuid": "agent-uuid", "disabledAt": None}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-456",
        behaviors=[read_behavior],
        preserve_disabled_at=False,
    )

    await service.update_agent(inp)

    sent = executor.execute_query.call_args[0][1]["agent"]["behaviors"][0]
    assert _clearable_fields(sent) == _CLEARED


@pytest.mark.unit
def test_fill_cleared_fields_keeps_the_values_a_behavior_sends():
    """A field the behavior sends is not replaced."""
    behavior = agent_behavior_as_read()
    condition = {
        "expressions": [{"field_address": "1", "operation": "present"}],
        "expressions_structure": [[0]],
    }
    behavior["condition"] = condition
    behavior["eventParams"] = {"to_phase_id": "9"}
    params = behavior["actionParams"]["aiBehaviorParams"]
    params.update(providerId="p-1", systemProviderId="s-1", dataSourceIds=["kb-1"])

    (filled,) = fill_cleared_fields([behavior])

    assert _clearable_fields(filled) == {
        "condition": condition,
        "eventParams": {"to_phase_id": "9"},
        "providerId": "p-1",
        "systemProviderId": "s-1",
        "dataSourceIds": ["kb-1"],
    }


@pytest.mark.unit
def test_fill_cleared_fields_leaves_a_new_behavior_as_it_is():
    """A behavior without id is created, so it already starts empty."""
    behavior = agent_behavior_as_read()
    del behavior["id"]

    (filled,) = fill_cleared_fields([behavior])

    assert filled == behavior


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_drops_an_action_id_the_behavior_no_longer_has():
    """An action id that the read shows under another id is dropped, so it is created again."""
    service, executor = _create_mock_service(
        side_effect=[
            agent_read_response(
                [agent_behavior_as_read(action_ids=("action-1", "action-9"))]
            ),
            {"updateAiAgent": {"agent": {"uuid": "agent-uuid", "disabledAt": None}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[agent_behavior_as_read()],
        preserve_disabled_at=False,
    )

    await service.update_agent(inp)

    sent = executor.execute_query.call_args[0][1]["agent"]["behaviors"][0]
    review, lookup = sent["actionParams"]["aiBehaviorParams"]["actionsAttributes"]
    assert review["id"] == "action-1"
    assert "id" not in lookup


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_with_a_known_behavior_id_reads_the_agent_once():
    """A known behavior id and the disabledAt preservation share one read."""
    known_id = agent_behavior_as_read()["id"]
    service, executor = _create_mock_service(
        side_effect=[
            agent_read_response([agent_behavior_as_read()]),
            {"updateAiAgent": {"agent": {"uuid": "agent-uuid", "disabledAt": None}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[minimal_behavior_dict(behavior_id=known_id)],
    )

    await service.update_agent(inp)

    assert executor.execute_query.await_count == 2
    update_query, update_vars = executor.execute_query.call_args_list[1][0]
    assert update_query is UPDATE_AI_AGENT_MUTATION
    assert update_vars["agent"]["behaviors"][0]["id"] == known_id


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_rejects_an_unknown_behavior_id_before_the_mutation():
    """A behavior id that is not on the agent fails before any write."""
    service, executor = _create_mock_service(
        side_effect=[agent_read_response([agent_behavior_as_read()])]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[minimal_behavior_dict(behavior_id="999")],
        preserve_disabled_at=False,
    )

    with pytest.raises(ValueError, match="999"):
        await service.update_agent(inp)

    assert executor.execute_query.await_count == 1
    assert executor.execute_query.call_args[0][0] is GET_AI_AGENT_QUERY


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_agent_calls_execute_query_with_correct_variables():
    """create_agent calls execute_query with createAiAgent mutation and correct variables."""
    service, executor = _create_mock_service(
        {"createAiAgent": {"agent": {"uuid": "new-uuid-123"}}}
    )
    inp = CreateAiAgentInput(
        name="My Agent",
        repo_uuid="repo-456",
        instruction="Purpose",
        behaviors=[minimal_behavior_dict(name="B")],
    )

    result = await service.create_agent(inp)

    executor.execute_query.assert_called_once()
    call_args = executor.execute_query.call_args
    variables = call_args[0][1]

    assert variables["agent"]["name"] == "My Agent"
    assert variables["agent"]["repoUuid"] == "repo-456"
    assert result["agent_uuid"] == "new-uuid-123"
    assert "AI Agent created successfully" in result["message"]
    assert "new-uuid-123" in result["message"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_agent_returns_success_format():
    """create_agent returns agent_uuid and message in success format."""
    service, _ = _create_mock_service({"createAiAgent": {"agent": {"uuid": "xyz-789"}}})
    inp = CreateAiAgentInput(
        name="Test",
        repo_uuid="repo-1",
        instruction="Purpose",
        behaviors=[minimal_behavior_dict(name="B")],
    )

    result = await service.create_agent(inp)

    assert result == {
        "agent_uuid": "xyz-789",
        "message": "AI Agent created successfully. UUID: xyz-789",
        "disabled_at": None,
        "active": True,
    }


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_calls_execute_query_with_correct_variables():
    """update_agent calls execute_query with updateAiAgent mutation and correct variables."""
    service, executor = _create_mock_service(
        side_effect=[
            {"aiAgent": {"uuid": "agent-uuid", "disabledAt": None}},
            {"updateAiAgent": {"agent": {"uuid": "agent-uuid", "disabledAt": None}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Updated Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        data_source_ids=["ds1"],
        behaviors=[minimal_behavior_dict(name="B1")],
    )

    result = await service.update_agent(inp)

    assert executor.execute_query.await_count == 2
    variables = executor.execute_query.call_args_list[1][0][1]

    assert variables["uuid"] == "agent-uuid"
    assert variables["agent"]["name"] == "Updated Agent"
    assert variables["agent"]["repoUuid"] == "repo-456"
    assert variables["agent"]["instruction"] == "Do things"
    assert variables["agent"]["dataSourceIds"] == ["ds1"]
    assert "disabledAt" not in variables["agent"]
    assert len(variables["agent"]["behaviors"]) == 1
    assert result["agent_uuid"] == "agent-uuid"
    assert result["disabled_at"] is None
    assert result["active"] is True
    assert "AI Agent updated successfully" in result["message"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_omits_data_source_ids_when_not_passed():
    """Without data_source_ids the update keeps the agent's knowledge bases."""
    service, executor = _create_mock_service(
        side_effect=[
            {"aiAgent": {"uuid": "agent-uuid", "disabledAt": None}},
            {"updateAiAgent": {"agent": {"uuid": "agent-uuid", "disabledAt": None}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Updated Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[minimal_behavior_dict(name="B1")],
    )

    await service.update_agent(inp)

    variables = executor.execute_query.call_args_list[1][0][1]
    assert "dataSourceIds" not in variables["agent"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_sends_empty_data_source_ids_when_passed_explicitly():
    """An explicit empty list still detaches every agent-level knowledge base."""
    service, executor = _create_mock_service(
        side_effect=[
            {"aiAgent": {"uuid": "agent-uuid", "disabledAt": None}},
            {"updateAiAgent": {"agent": {"uuid": "agent-uuid", "disabledAt": None}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Updated Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[minimal_behavior_dict(name="B1")],
        data_source_ids=[],
    )

    await service.update_agent(inp)

    variables = executor.execute_query.call_args_list[1][0][1]
    assert variables["agent"]["dataSourceIds"] == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_includes_disabled_at_when_provided():
    """update_agent sends disabledAt in the agent payload when input.disabled_at is set."""
    disabled_at = "2026-08-01T12:00:00Z"
    service, executor = _create_mock_service(
        side_effect=[
            {
                "updateAiAgent": {
                    "agent": {"uuid": "agent-uuid", "disabledAt": disabled_at}
                }
            },
            {"updateAiAgentStatus": {"success": True}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Updated Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[minimal_behavior_dict(name="B1")],
        disabled_at=disabled_at,
    )

    result = await service.update_agent(inp)

    variables = executor.execute_query.call_args_list[0][0][1]
    assert variables["agent"]["disabledAt"] == disabled_at
    assert result["disabled_at"] == disabled_at
    assert result["active"] is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_preserves_current_disabled_at_when_omitted():
    """When disabled_at is omitted, update_agent re-sends the current disabledAt."""
    disabled_at = "2026-07-15T09:30:00Z"
    service, executor = _create_mock_service(
        side_effect=[
            {"aiAgent": {"uuid": "agent-uuid", "disabledAt": disabled_at}},
            {
                "updateAiAgent": {
                    "agent": {"uuid": "agent-uuid", "disabledAt": disabled_at}
                }
            },
            {"updateAiAgentStatus": {"success": True}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Updated Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[minimal_behavior_dict(name="B1")],
    )

    result = await service.update_agent(inp)

    get_query, get_vars = executor.execute_query.call_args_list[0][0]
    assert get_query is GET_AI_AGENT_QUERY
    assert get_vars == {"uuid": "agent-uuid"}
    update_vars = executor.execute_query.call_args_list[1][0][1]
    assert update_vars["agent"]["disabledAt"] == disabled_at
    assert result["disabled_at"] == disabled_at
    assert result["active"] is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_omits_disabled_at_when_preserve_disabled_false():
    """preserve_disabled_at=False skips get and omits disabledAt so the API can activate."""
    service, executor = _create_mock_service(
        {"updateAiAgent": {"agent": {"uuid": "agent-uuid", "disabledAt": None}}}
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Updated Agent",
        repo_uuid="repo-456",
        instruction="Do things",
        behaviors=[minimal_behavior_dict(name="B1")],
        disabled_at=None,
        preserve_disabled_at=False,
    )

    result = await service.update_agent(inp)

    executor.execute_query.assert_called_once()
    variables = executor.execute_query.call_args[0][1]
    assert "disabledAt" not in variables["agent"]
    assert result["disabled_at"] is None
    assert result["active"] is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_agent_includes_disabled_at_when_provided():
    """create_agent sends disabledAt when input.disabled_at is set (inactive create)."""
    disabled_at = "2026-08-04T10:00:00Z"
    service, executor = _create_mock_service(
        {
            "createAiAgent": {
                "agent": {"uuid": "new-uuid-123", "disabledAt": disabled_at}
            }
        }
    )
    inp = CreateAiAgentInput(
        name="My Agent",
        repo_uuid="repo-456",
        instruction="Purpose",
        behaviors=[minimal_behavior_dict(name="B")],
        disabled_at=disabled_at,
    )

    result = await service.create_agent(inp)

    variables = executor.execute_query.call_args[0][1]
    assert variables["agent"]["disabledAt"] == disabled_at
    assert result["disabled_at"] == disabled_at
    assert result["active"] is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_agent_returns_disabled_at_from_response():
    """create_agent maps agent.disabledAt from the mutation response."""
    service, _ = _create_mock_service(
        {
            "createAiAgent": {
                "agent": {"uuid": "xyz-789", "disabledAt": "2026-01-01T00:00:00Z"}
            }
        }
    )
    inp = CreateAiAgentInput(
        name="Test",
        repo_uuid="repo-1",
        instruction="Purpose",
        behaviors=[minimal_behavior_dict(name="B")],
        disabled_at="2026-01-01T00:00:00Z",
    )

    result = await service.create_agent(inp)

    assert result["agent_uuid"] == "xyz-789"
    assert result["disabled_at"] == "2026-01-01T00:00:00Z"
    assert result["active"] is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_calls_inject_reference_ids():
    """update_agent calls inject_reference_ids before building the payload."""
    service, _ = _create_mock_service(
        side_effect=[
            {"aiAgent": {"uuid": "agent-uuid", "disabledAt": None}},
            {"updateAiAgent": {"agent": {"uuid": "agent-uuid"}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-1",
        behaviors=[minimal_behavior_dict(name="B1")],
    )

    with patch(
        "pipefy_sdk.services.ai_agent_service.inject_reference_ids",
        wraps=inject_reference_ids,
    ) as mock_inject:
        await service.update_agent(inp)
        mock_inject.assert_called_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_agent_propagates_execute_query_error():
    """create_agent propagates errors when execute_query raises."""
    service, _ = _create_mock_service(side_effect=ValueError("GraphQL error"))
    inp = CreateAiAgentInput(
        name="Test",
        repo_uuid="repo-1",
        instruction="Purpose",
        behaviors=[minimal_behavior_dict(name="B")],
    )

    with pytest.raises(ValueError, match="GraphQL error"):
        await service.create_agent(inp)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_propagates_execute_query_error():
    """update_agent propagates errors when execute_query raises."""
    service, _ = _create_mock_service(side_effect=RuntimeError("Network error"))
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-1",
        behaviors=[minimal_behavior_dict(name="B1")],
    )

    with pytest.raises(RuntimeError, match="Network error"):
        await service.update_agent(inp)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_agent_missing_uuid_returns_clear_error():
    """create_agent returns clear error when API response missing agent.uuid."""
    service, _ = _create_mock_service({"createAiAgent": {}})
    inp = CreateAiAgentInput(
        name="Test",
        repo_uuid="repo-1",
        instruction="Purpose",
        behaviors=[minimal_behavior_dict(name="B")],
    )

    with pytest.raises(ValueError, match="agent.*uuid|unexpected.*payload"):
        await service.create_agent(inp)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_missing_uuid_returns_clear_error():
    """update_agent returns clear error when API response missing agent.uuid."""
    service, _ = _create_mock_service(
        side_effect=[
            {"aiAgent": {"uuid": "agent-uuid", "disabledAt": None}},
            {"updateAiAgent": {"agent": {}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-1",
        behaviors=[minimal_behavior_dict(name="B1")],
    )

    with pytest.raises(ValueError, match="agent.*uuid|unexpected.*payload"):
        await service.update_agent(inp)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_agent_null_uuid_returns_clear_error():
    """create_agent rejects a null agent.uuid."""
    service, _ = _create_mock_service({"createAiAgent": {"agent": {"uuid": None}}})
    inp = CreateAiAgentInput(
        name="Test",
        repo_uuid="repo-1",
        instruction="Purpose",
        behaviors=[minimal_behavior_dict(name="B")],
    )

    with pytest.raises(ValueError, match="agent.*uuid|unexpected.*payload"):
        await service.create_agent(inp)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_agent_null_uuid_returns_clear_error():
    """update_agent rejects a null agent.uuid."""
    service, _ = _create_mock_service(
        side_effect=[
            {"aiAgent": {"uuid": "agent-uuid", "disabledAt": None}},
            {"updateAiAgent": {"agent": {"uuid": None}}},
        ]
    )
    inp = UpdateAiAgentInput(
        uuid="agent-uuid",
        name="Agent",
        repo_uuid="repo-1",
        behaviors=[minimal_behavior_dict(name="B1")],
    )

    with pytest.raises(ValueError, match="agent.*uuid|unexpected.*payload"):
        await service.update_agent(inp)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_toggle_agent_status_enable_calls_execute_query():
    """toggle_agent_status(active=True) calls execute_query with correct variables and returns activation message."""
    service, executor = _create_mock_service({"updateAiAgentStatus": {"success": True}})

    result = await service.toggle_agent_status("agent-uuid", True)

    executor.execute_query.assert_called_once()
    call_args = executor.execute_query.call_args
    variables = call_args[0][1]
    assert variables["uuid"] == "agent-uuid"
    assert variables["active"] is True
    assert result == {"success": True, "message": "AI Agent activated successfully."}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_toggle_agent_status_disable_returns_correct_message():
    """toggle_agent_status(active=False) returns deactivation message."""
    service, _ = _create_mock_service({"updateAiAgentStatus": {"success": True}})

    result = await service.toggle_agent_status("agent-uuid", False)

    assert result == {"success": True, "message": "AI Agent deactivated successfully."}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_toggle_agent_status_propagates_error():
    """toggle_agent_status propagates errors when execute_query raises."""
    service, _ = _create_mock_service(side_effect=RuntimeError("Network error"))

    with pytest.raises(RuntimeError, match="Network error"):
        await service.toggle_agent_status("agent-uuid", True)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_toggle_agent_status_api_returns_failure():
    """toggle_agent_status raises ValueError when API returns success=False."""
    service, _ = _create_mock_service({"updateAiAgentStatus": {"success": False}})

    with pytest.raises(ValueError, match="failed|unexpected"):
        await service.toggle_agent_status("agent-uuid", True)


@pytest.mark.unit
def test_unwrap_relay_connection_nodes_skips_invalid_edges():
    conn = {"edges": [{"node": {"id": "1"}}, {"x": 1}, {"node": "not-a-dict"}]}
    assert unwrap_relay_connection_nodes(conn) == [{"id": "1"}]
    assert unwrap_relay_connection_nodes({}) == []
    assert unwrap_relay_connection_nodes(None) == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_agent_success():
    agent_payload = {
        "uuid": "agent-1",
        "name": "Assistant",
        "instruction": "Help users",
        "disabledAt": None,
        "needReview": False,
    }
    service, executor = _create_mock_service({"aiAgent": agent_payload})

    result = await service.get_agent("agent-1")

    executor.execute_query.assert_awaited_once()
    query, variables = executor.execute_query.call_args[0]
    assert query is GET_AI_AGENT_QUERY
    assert variables == {"uuid": "agent-1"}
    assert result == agent_payload


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_agent_includes_behaviors_when_api_returns_them():
    """get_agent passes through the full behaviors list from the API response."""
    agent_payload = mock_agent_with_behaviors()
    service, _ = _create_mock_service({"aiAgent": agent_payload})

    result = await service.get_agent("agent-with-behaviors")

    assert result["behaviors"] is not None
    assert len(result["behaviors"]) == 1
    behavior = result["behaviors"][0]
    assert behavior["id"] == "123"
    assert behavior["eventId"] == "card_created"
    ai_params = behavior["actionParams"]["aiBehaviorParams"]
    assert ai_params["instruction"] == "Analyze the card and fill summary."
    assert len(ai_params["actionsAttributes"]) == 1
    assert ai_params["actionsAttributes"][0]["actionType"] == "update_card"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_agent_passes_through_null_behaviors():
    """When API returns behaviors: null, service passes it through unchanged.

    This documents the current behavior that leads to the bug: callers
    (e.g. update_ai_agent flow) cannot distinguish "no behaviors" from
    "behaviors could not be loaded" when the value is null.
    """
    agent_payload = {
        "uuid": "agent-1",
        "name": "Assistant",
        "instruction": "Help users",
        "disabledAt": None,
        "needReview": False,
        "behaviors": None,
    }
    service, _ = _create_mock_service({"aiAgent": agent_payload})

    result = await service.get_agent("agent-1")

    assert result["behaviors"] is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_agent_returns_empty_when_ai_agent_null():
    service, _ = _create_mock_service({"aiAgent": None})

    result = await service.get_agent("missing")

    assert result == {}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_agent_transport_error():
    executor = mock_executor(side_effect=PipefyGraphQLError([{"message": "denied"}]))
    service = AiAgentService(executor=executor)
    with pytest.raises(PipefyGraphQLError):
        await service.get_agent("agent-1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_agents_success():
    rows = [{"uuid": "a1", "name": "N1"}, {"uuid": "a2", "name": "N2"}]
    connection = {"edges": [{"node": row} for row in rows]}
    service, executor = _create_mock_service({"aiAgents": connection})

    result = await service.get_agents("repo-uuid-99")

    executor.execute_query.assert_awaited_once()
    query, variables = executor.execute_query.call_args[0]
    assert query is GET_AI_AGENTS_QUERY
    assert variables == {"repoUuid": "repo-uuid-99"}
    assert result == rows


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_agents_transport_error():
    executor = mock_executor(side_effect=PipefyGraphQLError([{"message": "missing"}]))
    service = AiAgentService(executor=executor)
    with pytest.raises(PipefyGraphQLError):
        await service.get_agents("repo-1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_agent_success():
    service, executor = _create_mock_service({"deleteAiAgent": {"success": True}})

    result = await service.delete_agent("agent-to-delete")

    executor.execute_query.assert_awaited_once()
    query, variables = executor.execute_query.call_args[0]
    assert query is DELETE_AI_AGENT_MUTATION
    assert variables == {"uuid": "agent-to-delete"}
    assert result == {"success": True}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_agent_transport_error():
    executor = mock_executor(side_effect=PipefyGraphQLError([{"message": "gone"}]))
    service = AiAgentService(executor=executor)
    with pytest.raises(PipefyGraphQLError):
        await service.delete_agent("agent-1")
