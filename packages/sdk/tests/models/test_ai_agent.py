"""Tests for AI Agent Pydantic input validation models."""

import pytest
from _shared.ai_agent_test_payloads import behavior_with_action, minimal_behavior_dict
from _shared.fixture_ids import EXAMPLE_FIELD_INTERNAL_ID, EXAMPLE_PIPE_ID
from pydantic import ValidationError

from pipefy_sdk.models.ai_agent import (
    ACTION_ID_AI_BEHAVIOR,
    MAX_BEHAVIORS,
    AiBehaviorMetadataInput,
    BehaviorInput,
    CreateAiAgentInput,
    UpdateAiAgentInput,
)


@pytest.mark.unit
def test_behavior_metadata_input_round_trips_known_and_grown_tail_fields():
    """Typed fields carry camel aliases; undeclared tail keys ride extra verbatim."""
    wire = {
        "pipeId": "1",
        "fieldsAttributes": [
            {"fieldId": "900", "inputMode": "fill_with_ai", "value": ""}
        ],
        # Fields added to the schema after this model was written must survive.
        "mcpServerId": "srv-1",
        "toolName": "search",
        "emails": ["a@b.com"],
        "title": "Review task",
    }
    meta = AiBehaviorMetadataInput.model_validate(wire)
    assert meta.pipe_id == "1"
    assert meta.fields_attributes[0].field_id == "900"
    assert meta.model_dump(by_alias=True, exclude_none=True) == wire


@pytest.mark.unit
def test_behavior_metadata_input_does_not_coerce_allow_template_modifications():
    """allowTemplateModifications is stored verbatim (no lax bool coercion of 'yes')."""
    meta = AiBehaviorMetadataInput.model_validate({"allowTemplateModifications": "yes"})
    assert meta.allow_template_modifications == "yes"


def _make_behavior(name="Test Behavior", event_id="card_created"):
    return minimal_behavior_dict(name=name, event_id=event_id)


@pytest.mark.unit
def test_create_ai_agent_input_requires_name_repo_instruction_behaviors():
    inp = CreateAiAgentInput(
        name="My Agent",
        repo_uuid="repo-123",
        instruction="Purpose",
        behaviors=[_make_behavior()],
    )
    assert inp.name == "My Agent"
    assert inp.repo_uuid == "repo-123"
    assert inp.instruction == "Purpose"
    assert len(inp.behaviors) == 1
    assert inp.data_source_ids == []


@pytest.mark.unit
@pytest.mark.parametrize("name", ["", "   ", "\n\t  "])
def test_create_ai_agent_input_rejects_blank_name(name):
    with pytest.raises(ValidationError):
        CreateAiAgentInput(
            name=name,
            repo_uuid="repo-123",
            instruction="Purpose",
            behaviors=[_make_behavior()],
        )


@pytest.mark.unit
@pytest.mark.parametrize("repo_uuid", ["", "   "])
def test_create_ai_agent_input_rejects_blank_repo_uuid(repo_uuid):
    with pytest.raises(ValidationError):
        CreateAiAgentInput(
            name="My Agent",
            repo_uuid=repo_uuid,
            instruction="Purpose",
            behaviors=[_make_behavior()],
        )


@pytest.mark.unit
def test_create_ai_agent_input_strips_name():
    inp = CreateAiAgentInput(
        name="  My Agent  ",
        repo_uuid="repo-123",
        instruction="Purpose",
        behaviors=[_make_behavior()],
    )
    assert inp.name == "My Agent"


@pytest.mark.unit
def test_create_ai_agent_input_rejects_blank_instruction():
    with pytest.raises(ValidationError):
        CreateAiAgentInput(
            name="My Agent",
            repo_uuid="repo-123",
            instruction="   ",
            behaviors=[_make_behavior()],
        )


@pytest.mark.unit
def test_create_ai_agent_input_rejects_empty_behaviors():
    with pytest.raises(ValidationError):
        CreateAiAgentInput(
            name="My Agent",
            repo_uuid="repo-123",
            instruction="Purpose",
            behaviors=[],
        )


@pytest.mark.unit
def test_create_ai_agent_input_rejects_more_than_five_behaviors():
    behaviors = [_make_behavior(name=f"Behavior {i}") for i in range(MAX_BEHAVIORS + 1)]
    with pytest.raises(ValidationError):
        CreateAiAgentInput(
            name="My Agent",
            repo_uuid="repo-123",
            instruction="Purpose",
            behaviors=behaviors,
        )


@pytest.mark.unit
def test_create_ai_agent_input_accepts_data_source_ids():
    inp = CreateAiAgentInput(
        name="My Agent",
        repo_uuid="repo-123",
        instruction="Purpose",
        behaviors=[_make_behavior()],
        data_source_ids=["ds-1", "ds-2"],
    )
    assert inp.data_source_ids == ["ds-1", "ds-2"]


@pytest.mark.unit
@pytest.mark.parametrize("disabled_at", ["", "   ", "\n\t  "])
def test_create_ai_agent_input_rejects_blank_disabled_at(disabled_at):
    with pytest.raises(ValidationError):
        CreateAiAgentInput(
            name="My Agent",
            repo_uuid="repo-123",
            instruction="Purpose",
            behaviors=[_make_behavior()],
            disabled_at=disabled_at,
        )


@pytest.mark.unit
def test_create_ai_agent_input_accepts_iso_disabled_at():
    stamp = "2026-08-04T12:00:00+00:00"
    inp = CreateAiAgentInput(
        name="My Agent",
        repo_uuid="repo-123",
        instruction="Purpose",
        behaviors=[_make_behavior()],
        disabled_at=stamp,
    )
    assert inp.disabled_at == stamp


@pytest.mark.unit
def test_behavior_input_requires_name_and_event_id():
    inp = BehaviorInput.model_validate(minimal_behavior_dict())
    assert inp.name == "Test Behavior"
    assert inp.event_id == "card_created"
    assert inp.action_id == ACTION_ID_AI_BEHAVIOR
    assert inp.active is True


@pytest.mark.unit
@pytest.mark.parametrize("name", ["", "   ", "\n\t  "])
def test_behavior_input_rejects_blank_name(name):
    payload = minimal_behavior_dict()
    payload["name"] = name
    with pytest.raises(ValidationError):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_behavior_input_rejects_missing_action_params():
    with pytest.raises(ValidationError, match="actionParams"):
        BehaviorInput(name="Test", event_id="card_created")


@pytest.mark.unit
def test_behavior_input_rejects_empty_actions_attributes():
    payload = minimal_behavior_dict()
    payload["actionParams"]["aiBehaviorParams"]["actionsAttributes"] = []
    with pytest.raises(ValidationError, match="at least one action"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize("event_id", ["scheduler", " scheduler "])
def test_behavior_input_rejects_scheduler_event(event_id):
    with pytest.raises(
        ValidationError,
        match='eventId "scheduler" is not available for AI agent behaviors',
    ):
        BehaviorInput.model_validate(minimal_behavior_dict(event_id=event_id))


@pytest.mark.unit
@pytest.mark.parametrize(
    "event_id",
    [
        "card_created",
        "card_moved",
        "field_updated",
        "sla_based",
        "card_left_phase",
        "card_inbox_received_email",
        "all_children_in_phase",
        "http_response_received",
        "manually_triggered",
    ],
)
def test_behavior_input_accepts_events_the_agent_ui_offers(event_id):
    behavior = BehaviorInput.model_validate(minimal_behavior_dict(event_id=event_id))
    assert behavior.event_id == event_id


@pytest.mark.unit
def test_behavior_input_accepts_condition_and_action_params():
    condition = {"expressions": []}
    payload = minimal_behavior_dict()
    payload["condition"] = condition
    inp = BehaviorInput.model_validate(payload)
    assert inp.condition == condition
    assert inp.action_params is not None
    assert inp.action_params.ai_behavior_params is not None


@pytest.mark.unit
def test_update_ai_agent_input_requires_uuid_name_repo_uuid_behaviors():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_make_behavior()],
    )
    assert inp.uuid == "agent-123"
    assert inp.name == "My Agent"
    assert inp.repo_uuid == "repo-456"
    assert len(inp.behaviors) == 1


@pytest.mark.unit
def test_update_ai_agent_input_rejects_one_behavior_id_on_two_behaviors():
    """A copy that keeps the original's id would overwrite the original."""
    with pytest.raises(ValidationError, match="308"):
        UpdateAiAgentInput(
            uuid="agent-123",
            name="My Agent",
            repo_uuid="repo-456",
            behaviors=[
                minimal_behavior_dict(name="Original", behavior_id="308"),
                minimal_behavior_dict(name="Copy", behavior_id="308"),
            ],
        )


@pytest.mark.unit
def test_behavior_input_turns_a_numeric_id_into_a_string():
    """Some MCP clients send ids as numbers; the id read back is a string."""
    behavior = minimal_behavior_dict()
    behavior["id"] = 308123456

    assert BehaviorInput.model_validate(behavior).id == "308123456"


def _behavior_with_copied_action(
    behavior_id: str | None, action_id: str = "701"
) -> dict:
    """A behavior whose second action copies the first one, ``id`` included."""
    behavior = minimal_behavior_dict(behavior_id=behavior_id)
    actions = behavior["actionParams"]["aiBehaviorParams"]["actionsAttributes"]
    actions[0]["id"] = action_id
    copied = {**actions[0], "name": "Copy"}
    actions.append(copied)
    return behavior


@pytest.mark.unit
def test_update_ai_agent_input_rejects_one_action_id_on_two_actions_of_a_behavior():
    """A copied action that keeps the original's id would overwrite the original."""
    with pytest.raises(ValidationError, match="701"):
        UpdateAiAgentInput(
            uuid="agent-123",
            name="My Agent",
            repo_uuid="repo-456",
            behaviors=[_behavior_with_copied_action(behavior_id="308")],
        )


@pytest.mark.unit
def test_update_ai_agent_input_accepts_a_copied_action_id_on_a_new_behavior():
    """A behavior without id is created again, so its action ids are not kept."""
    agent = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_behavior_with_copied_action(behavior_id=None)],
    )

    actions = agent.behaviors[0].action_params.ai_behavior_params.actions_attributes
    assert [a.id for a in actions] == ["701", "701"]


@pytest.mark.unit
def test_update_ai_agent_input_accepts_two_blank_action_ids_on_a_behavior():
    """A blank action id is never kept, so two of them overwrite nothing."""
    agent = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_behavior_with_copied_action(behavior_id="308", action_id="")],
    )

    actions = agent.behaviors[0].action_params.ai_behavior_params.actions_attributes
    assert [a.id for a in actions] == ["", ""]


@pytest.mark.unit
@pytest.mark.parametrize("uuid_val", ["", "   ", "\n\t  "])
def test_update_ai_agent_input_rejects_blank_uuid(uuid_val):
    with pytest.raises(ValidationError):
        UpdateAiAgentInput(
            uuid=uuid_val,
            name="My Agent",
            repo_uuid="repo-456",
            behaviors=[_make_behavior()],
        )


@pytest.mark.unit
@pytest.mark.parametrize("name", ["", "   ", "\n\t  "])
def test_update_ai_agent_input_rejects_blank_name(name):
    with pytest.raises(ValidationError):
        UpdateAiAgentInput(
            uuid="agent-123",
            name=name,
            repo_uuid="repo-456",
            behaviors=[_make_behavior()],
        )


@pytest.mark.unit
@pytest.mark.parametrize("repo_uuid", ["", "   ", "\n\t  "])
def test_update_ai_agent_input_rejects_blank_repo_uuid(repo_uuid):
    with pytest.raises(ValidationError):
        UpdateAiAgentInput(
            uuid="agent-123",
            name="My Agent",
            repo_uuid=repo_uuid,
            behaviors=[_make_behavior()],
        )


@pytest.mark.unit
def test_update_ai_agent_input_rejects_empty_behaviors():
    with pytest.raises(ValidationError):
        UpdateAiAgentInput(
            uuid="agent-123",
            name="My Agent",
            repo_uuid="repo-456",
            behaviors=[],
        )


@pytest.mark.unit
def test_update_ai_agent_input_rejects_more_than_five_behaviors():
    behaviors = [_make_behavior(name=f"Behavior {i}") for i in range(MAX_BEHAVIORS + 1)]
    with pytest.raises(ValidationError):
        UpdateAiAgentInput(
            uuid="agent-123",
            name="My Agent",
            repo_uuid="repo-456",
            behaviors=behaviors,
        )


@pytest.mark.unit
def test_update_ai_agent_input_accepts_one_behavior():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_make_behavior()],
    )
    assert len(inp.behaviors) == 1


@pytest.mark.unit
def test_update_ai_agent_input_accepts_three_behaviors():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[
            _make_behavior(name="B1"),
            _make_behavior(name="B2"),
            _make_behavior(name="B3"),
        ],
    )
    assert len(inp.behaviors) == 3


@pytest.mark.unit
def test_update_ai_agent_input_accepts_five_behaviors():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_make_behavior(name=f"B{i}") for i in range(MAX_BEHAVIORS)],
    )
    assert len(inp.behaviors) == MAX_BEHAVIORS


@pytest.mark.unit
def test_update_ai_agent_input_optional_instruction_defaults_none():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_make_behavior()],
    )
    assert inp.instruction is None


@pytest.mark.unit
@pytest.mark.parametrize("disabled_at", ["", "   ", "\n\t  "])
def test_update_ai_agent_input_rejects_blank_disabled_at(disabled_at):
    with pytest.raises(ValidationError):
        UpdateAiAgentInput(
            uuid="agent-123",
            name="My Agent",
            repo_uuid="repo-456",
            behaviors=[_make_behavior()],
            disabled_at=disabled_at,
        )


@pytest.mark.unit
def test_update_ai_agent_input_strips_disabled_at_whitespace():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_make_behavior()],
        disabled_at="  2026-08-04T12:00:00+00:00  ",
    )
    assert inp.disabled_at == "2026-08-04T12:00:00+00:00"


@pytest.mark.unit
def test_update_ai_agent_input_optional_data_source_ids_defaults_none():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_make_behavior()],
    )
    assert inp.data_source_ids is None


@pytest.mark.unit
def test_update_ai_agent_input_accepts_instruction_and_data_source_ids():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_make_behavior()],
        instruction="Do something",
        data_source_ids=["ds1", "ds2"],
    )
    assert inp.instruction == "Do something"
    assert inp.data_source_ids == ["ds1", "ds2"]


@pytest.mark.unit
def test_behavior_input_accepts_event_params_with_trigger_field_ids():
    payload = minimal_behavior_dict(event_id="field_updated")
    payload["eventParams"] = {"triggerFieldIds": [EXAMPLE_FIELD_INTERNAL_ID]}
    inp = BehaviorInput.model_validate(payload)
    assert inp.event_params is not None
    assert inp.event_params.trigger_field_ids == [EXAMPLE_FIELD_INTERNAL_ID]


@pytest.mark.unit
def test_behavior_input_accepts_event_params_with_to_phase_id():
    payload = minimal_behavior_dict(event_id="card_moved")
    payload["eventParams"] = {"to_phase_id": "12345678"}
    inp = BehaviorInput.model_validate(payload)
    assert inp.event_params is not None
    assert inp.event_params.to_phase_id == "12345678"


@pytest.mark.unit
def test_behavior_input_event_params_included_in_alias_dump():
    payload = minimal_behavior_dict(event_id="field_updated")
    payload["eventParams"] = {"triggerFieldIds": [EXAMPLE_FIELD_INTERNAL_ID]}
    inp = BehaviorInput.model_validate(payload)
    dumped = inp.model_dump(by_alias=True, exclude_none=True)
    assert dumped["eventParams"] == {"triggerFieldIds": [EXAMPLE_FIELD_INTERNAL_ID]}
    assert "event_params" not in dumped


@pytest.mark.unit
def test_behavior_input_event_params_defaults_none():
    payload = minimal_behavior_dict()
    inp = BehaviorInput.model_validate(payload)
    assert inp.event_params is None
    dumped = inp.model_dump(by_alias=True, exclude_none=True)
    assert "eventParams" not in dumped


# --- metadata validation per actionType ---

VALID_FIELDS_ATTR = {
    "fieldId": EXAMPLE_FIELD_INTERNAL_ID,
    "inputMode": "fill_with_ai",
    "value": "",
}


@pytest.mark.unit
@pytest.mark.parametrize(
    "action_type", ["update_card", "create_card", "create_connected_card"]
)
def test_metadata_valid_for_card_field_actions(action_type):
    metadata = {
        "pipeId": EXAMPLE_PIPE_ID,
        "fieldsAttributes": [VALID_FIELDS_ATTR],
    }
    payload = behavior_with_action(action_type, metadata)
    inp = BehaviorInput.model_validate(payload)
    action = inp.action_params.ai_behavior_params.actions_attributes[0]
    assert action.metadata.pipe_id == EXAMPLE_PIPE_ID


@pytest.mark.unit
@pytest.mark.parametrize(
    "action_type", ["update_card", "create_card", "create_connected_card"]
)
def test_metadata_rejects_empty_dict_for_card_field_actions(action_type):
    payload = behavior_with_action(action_type, {})
    with pytest.raises(ValidationError, match="pipeId"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    "action_type", ["update_card", "create_card", "create_connected_card"]
)
def test_metadata_rejects_missing_fields_attributes(action_type):
    payload = behavior_with_action(action_type, {"pipeId": "123"})
    with pytest.raises(ValidationError, match="fieldsAttributes"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    "action_type", ["update_card", "create_card", "create_connected_card"]
)
def test_metadata_rejects_empty_fields_attributes(action_type):
    payload = behavior_with_action(
        action_type, {"pipeId": "123", "fieldsAttributes": []}
    )
    with pytest.raises(ValidationError, match="fieldsAttributes"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    "action_type", ["update_card", "create_card", "create_connected_card"]
)
def test_metadata_rejects_field_entry_missing_field_id(action_type):
    metadata = {
        "pipeId": "123",
        "fieldsAttributes": [{"inputMode": "fill_with_ai", "value": ""}],
    }
    payload = behavior_with_action(action_type, metadata)
    with pytest.raises(ValidationError, match="fieldId"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    "action_type", ["update_card", "create_card", "create_connected_card"]
)
def test_metadata_rejects_field_entry_missing_input_mode(action_type):
    metadata = {
        "pipeId": "123",
        "fieldsAttributes": [{"fieldId": EXAMPLE_FIELD_INTERNAL_ID, "value": ""}],
    }
    payload = behavior_with_action(action_type, metadata)
    with pytest.raises(ValidationError, match="inputMode"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    "action_type", ["update_card", "create_card", "create_connected_card"]
)
def test_metadata_allows_empty_value_in_fields_attributes(action_type):
    metadata = {
        "pipeId": "123",
        "fieldsAttributes": [
            {"fieldId": "1", "inputMode": "fill_with_ai", "value": ""}
        ],
    }
    payload = behavior_with_action(action_type, metadata)
    inp = BehaviorInput.model_validate(payload)
    assert inp.action_params is not None


@pytest.mark.unit
def test_metadata_valid_for_move_card():
    payload = behavior_with_action("move_card", {"destinationPhaseId": "999"})
    inp = BehaviorInput.model_validate(payload)
    action = inp.action_params.ai_behavior_params.actions_attributes[0]
    assert action.metadata.destination_phase_id == "999"


@pytest.mark.unit
def test_metadata_rejects_empty_dict_for_move_card():
    payload = behavior_with_action("move_card", {})
    with pytest.raises(ValidationError, match="destinationPhaseId"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_metadata_rejects_blank_destination_phase_id_for_move_card():
    payload = behavior_with_action("move_card", {"destinationPhaseId": "  "})
    with pytest.raises(ValidationError, match="destinationPhaseId"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_metadata_passes_through_unknown_action_type():
    payload = behavior_with_action("send_email", {"to": "user@example.com"})
    inp = BehaviorInput.model_validate(payload)
    action = inp.action_params.ai_behavior_params.actions_attributes[0]
    # Unknown metadata keys ride extra="allow" and round-trip verbatim.
    assert action.metadata.model_extra["to"] == "user@example.com"


@pytest.mark.unit
def test_metadata_allows_empty_dict_for_unknown_action_type():
    payload = behavior_with_action("send_email", {})
    BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_metadata_valid_for_create_table_record():
    metadata = {
        "tableId": "900000501",
        "fieldsAttributes": [VALID_FIELDS_ATTR],
    }
    payload = behavior_with_action("create_table_record", metadata)
    inp = BehaviorInput.model_validate(payload)
    action = inp.action_params.ai_behavior_params.actions_attributes[0]
    assert action.metadata.table_id == "900000501"


@pytest.mark.unit
def test_metadata_rejects_missing_table_id_for_create_table_record():
    payload = behavior_with_action(
        "create_table_record",
        {"fieldsAttributes": [VALID_FIELDS_ATTR]},
    )
    with pytest.raises(ValidationError, match="tableId"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_metadata_rejects_missing_fields_attributes_for_create_table_record():
    payload = behavior_with_action("create_table_record", {"tableId": "900000501"})
    with pytest.raises(ValidationError, match="fieldsAttributes"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_metadata_create_table_record_does_not_require_pipe_id():
    metadata = {
        "tableId": "900000501",
        "fieldsAttributes": [VALID_FIELDS_ATTR],
    }
    payload = behavior_with_action("create_table_record", metadata)
    BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_metadata_rejects_field_entry_missing_field_id_for_create_table_record():
    metadata = {
        "tableId": "900000501",
        "fieldsAttributes": [{"inputMode": "fill_with_ai", "value": ""}],
    }
    payload = behavior_with_action("create_table_record", metadata)
    with pytest.raises(ValidationError, match="fieldId"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("table_id", "field_id", "rejected"),
    [
        ("Ab12CdEf", "900000101", "tableId 'Ab12CdEf'"),
        (
            "00000000-0000-4000-8000-000000000501",
            "900000101",
            "tableId '00000000-0000-4000-8000-000000000501'",
        ),
        ("900000501", "due_date", "fieldsAttributes[1].fieldId 'due_date'"),
        (
            "Ab12CdEf",
            "due_date",
            "tableId 'Ab12CdEf', fieldsAttributes[1].fieldId 'due_date'",
        ),
    ],
)
def test_metadata_rejects_non_numeric_ids_for_create_table_record(
    table_id, field_id, rejected
):
    metadata = {
        "tableId": table_id,
        "fieldsAttributes": [
            VALID_FIELDS_ATTR,
            {**VALID_FIELDS_ATTR, "fieldId": field_id},
        ],
    }
    payload = behavior_with_action("create_table_record", metadata)
    with pytest.raises(ValidationError) as exc_info:
        BehaviorInput.model_validate(payload)
    message = str(exc_info.value)
    assert f"'create_table_record': {rejected} must be" in message
    assert "table_fields[].internal_id from get_table" in message


@pytest.mark.unit
def test_metadata_valid_for_send_email_template():
    payload = behavior_with_action(
        "send_email_template",
        {"emailTemplateId": "tmpl-1"},
    )
    inp = BehaviorInput.model_validate(payload)
    meta = inp.action_params.ai_behavior_params.actions_attributes[0].metadata
    assert meta.email_template_id == "tmpl-1"


@pytest.mark.unit
def test_metadata_send_email_template_accepts_allow_template_modifications():
    payload = behavior_with_action(
        "send_email_template",
        {"emailTemplateId": "tmpl-1", "allowTemplateModifications": False},
    )
    inp = BehaviorInput.model_validate(payload)
    meta = inp.action_params.ai_behavior_params.actions_attributes[0].metadata
    assert meta.allow_template_modifications is False


@pytest.mark.unit
def test_metadata_rejects_missing_email_template_id():
    payload = behavior_with_action("send_email_template", {})
    with pytest.raises(ValidationError, match="emailTemplateId"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_metadata_rejects_blank_email_template_id():
    payload = behavior_with_action("send_email_template", {"emailTemplateId": "  "})
    with pytest.raises(ValidationError, match="emailTemplateId"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_metadata_rejects_non_bool_allow_template_modifications():
    payload = behavior_with_action(
        "send_email_template",
        {"emailTemplateId": "tmpl-1", "allowTemplateModifications": "yes"},
    )
    with pytest.raises(ValidationError, match="allowTemplateModifications"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_behavior_input_accepts_canonical_capabilities_attributes():
    payload = minimal_behavior_dict()
    abp = payload["actionParams"]["aiBehaviorParams"]
    abp["capabilitiesAttributes"] = [
        {"capabilityType": "advanced_ocr", "enabled": True},
        {"capabilityType": "web_search", "enabled": False},
    ]
    inp = BehaviorInput.model_validate(payload)
    caps = inp.action_params.ai_behavior_params.capabilities_attributes
    assert [c.model_dump(by_alias=True, exclude_none=True) for c in caps] == [
        {"capabilityType": "advanced_ocr", "enabled": True},
        {"capabilityType": "web_search", "enabled": False},
    ]


@pytest.mark.unit
def test_behavior_input_rejects_unknown_capability_keys():
    """The GraphQL capability input is closed; a typo'd key must fail clearly here."""
    payload = minimal_behavior_dict()
    abp = payload["actionParams"]["aiBehaviorParams"]
    abp["capabilitiesAttributes"] = [
        {"capabilityType": "advanced_ocr", "enabled": True, "enable": True}
    ]
    with pytest.raises(ValidationError, match="unknown key"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize("field", ["providerId", "systemProviderId"])
def test_behavior_input_rejects_blank_provider_id(field):
    """Blank provider ids would dodge the co-presence check yet reach the wire."""
    payload = minimal_behavior_dict()
    payload["actionParams"]["aiBehaviorParams"][field] = "   "
    with pytest.raises(ValidationError, match="non-empty"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_behavior_input_accepts_unknown_capability_type():
    """Unknown capabilityType values are not checked client-side; the API validates the enum on write."""
    payload = minimal_behavior_dict()
    abp = payload["actionParams"]["aiBehaviorParams"]
    abp["capabilitiesAttributes"] = [
        {"capabilityType": "future_capability", "enabled": True}
    ]
    inp = BehaviorInput.model_validate(payload)
    caps = inp.action_params.ai_behavior_params.capabilities_attributes
    assert caps[0].capability_type == "future_capability"


@pytest.mark.unit
def test_behavior_input_rejects_legacy_type_capability_shape():
    payload = minimal_behavior_dict()
    abp = payload["actionParams"]["aiBehaviorParams"]
    abp["capabilitiesAttributes"] = [{"type": "advanced_ocr"}]
    with pytest.raises(ValidationError, match="capabilityType"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_behavior_input_rejects_capability_string_list():
    payload = minimal_behavior_dict()
    abp = payload["actionParams"]["aiBehaviorParams"]
    abp["capabilitiesAttributes"] = ["advanced_ocr", "web_search"]
    with pytest.raises(ValidationError, match="must be an object, not str"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_behavior_input_rejects_capability_missing_enabled():
    payload = minimal_behavior_dict()
    abp = payload["actionParams"]["aiBehaviorParams"]
    abp["capabilitiesAttributes"] = [{"capabilityType": "advanced_ocr"}]
    with pytest.raises(ValidationError, match="enabled"):
        BehaviorInput.model_validate(payload)


@pytest.mark.unit
def test_behavior_input_accepts_provider_id_alone():
    payload = minimal_behavior_dict()
    payload["actionParams"]["aiBehaviorParams"]["providerId"] = "prov-1"
    inp = BehaviorInput.model_validate(payload)
    assert inp.action_params.ai_behavior_params.provider_id == "prov-1"
    assert inp.action_params.ai_behavior_params.system_provider_id is None


@pytest.mark.unit
def test_behavior_input_accepts_system_provider_id_alone():
    payload = minimal_behavior_dict()
    payload["actionParams"]["aiBehaviorParams"]["systemProviderId"] = "sys-1"
    inp = BehaviorInput.model_validate(payload)
    assert inp.action_params.ai_behavior_params.system_provider_id == "sys-1"
    assert inp.action_params.ai_behavior_params.provider_id is None


@pytest.mark.unit
def test_behavior_input_rejects_both_provider_ids():
    payload = minimal_behavior_dict()
    abp = payload["actionParams"]["aiBehaviorParams"]
    abp["providerId"] = "prov-1"
    abp["systemProviderId"] = "sys-1"
    with pytest.raises(ValidationError, match="at most one"):
        BehaviorInput.model_validate(payload)


# --- snake_case / camelCase normalization ---


@pytest.mark.unit
def test_behavior_input_accepts_snake_case_keys():
    payload = {
        "name": "Snake Behavior",
        "event_id": "card_created",
        "action_params": {
            "aiBehaviorParams": {
                "instruction": "Test instruction.",
                "actionsAttributes": [
                    {
                        "name": "Update card fields",
                        "actionType": "update_card",
                        "metadata": {
                            "pipeId": "123",
                            "fieldsAttributes": [
                                {
                                    "fieldId": "1",
                                    "inputMode": "fill_with_ai",
                                    "value": "",
                                },
                            ],
                        },
                    },
                ],
            }
        },
    }
    inp = BehaviorInput.model_validate(payload)
    assert inp.event_id == "card_created"
    assert inp.action_params is not None


@pytest.mark.unit
def test_behavior_input_accepts_camel_case_keys():
    payload = {
        "name": "Camel Behavior",
        "eventId": "card_moved",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Test instruction.",
                "actionsAttributes": [
                    {
                        "name": "Move",
                        "actionType": "move_card",
                        "metadata": {"destinationPhaseId": "999"},
                    },
                ],
            }
        },
    }
    inp = BehaviorInput.model_validate(payload)
    assert inp.event_id == "card_moved"


@pytest.mark.unit
def test_behavior_input_snake_case_dumps_to_camel_case():
    payload = {
        "name": "Mixed",
        "event_id": "field_updated",
        "event_params": {"triggerFieldIds": ["1"]},
        "action_params": {
            "aiBehaviorParams": {
                "instruction": "Go.",
                "actionsAttributes": [
                    {
                        "name": "Move",
                        "actionType": "move_card",
                        "metadata": {"destinationPhaseId": "5"},
                    },
                ],
            }
        },
    }
    inp = BehaviorInput.model_validate(payload)
    dumped = inp.model_dump(by_alias=True, exclude_none=True)
    assert "eventId" in dumped
    assert "event_id" not in dumped
    assert "eventParams" in dumped
    assert "event_params" not in dumped
    assert "actionParams" in dumped
    assert "action_params" not in dumped
    assert "actionId" in dumped
    assert "action_id" not in dumped
    assert inp.action_params is not None


def _templated_behavior() -> dict:
    behavior = _make_behavior()
    behavior["template_params"] = {"field": "123"}
    behavior["instruction_template"] = "Read %{field:{{field}}} and {456}."
    return behavior


@pytest.mark.unit
@pytest.mark.parametrize(
    "extra",
    [{}, {"uuid": "agent-1"}],
    ids=["create", "update"],
)
def test_agent_inputs_expand_placeholders_and_normalize_tokens(extra):
    model = UpdateAiAgentInput if extra else CreateAiAgentInput
    inp = model(
        name="A",
        repo_uuid="repo-1",
        instruction="Use {field:9} and %{10}.",
        behaviors=[_templated_behavior()],
        **extra,
    )
    assert inp.instruction == "Use %{field:9} and %{field:10}."
    abp = inp.behaviors[0].action_params.ai_behavior_params
    assert abp.instruction == "Read %{field:123} and %{field:456}."
    dumped = inp.behaviors[0].model_dump(by_alias=True)
    assert "template_params" not in dumped
    assert "instruction_template" not in dumped


@pytest.mark.unit
def test_agent_input_rejects_placeholder_without_template_params():
    behavior = _make_behavior()
    behavior["actionParams"]["aiBehaviorParams"]["instruction"] = "Read {{field}}."
    with pytest.raises(ValidationError, match="template_params"):
        CreateAiAgentInput(
            name="A", repo_uuid="repo-1", instruction="P", behaviors=[behavior]
        )


@pytest.mark.unit
def test_agent_input_does_not_expand_behavior_input_instances_again():
    """A validated BehaviorInput passes through, so its text is never re-interpolated."""
    behavior = _make_behavior()
    behavior["actionParams"]["aiBehaviorParams"]["instruction"] = "Keep {{literal}}."
    validated = BehaviorInput.model_validate(behavior)
    inp = UpdateAiAgentInput(
        uuid="agent-1", name="A", repo_uuid="repo-1", behaviors=[validated]
    )
    assert inp.behaviors[0] is validated


@pytest.mark.unit
@pytest.mark.parametrize(
    "wrap",
    [tuple, lambda items: (b for b in items)],
    ids=["tuple", "generator"],
)
def test_agent_input_expands_behaviors_from_any_iterable(wrap):
    inp = CreateAiAgentInput(
        name="A",
        repo_uuid="repo-1",
        instruction="P",
        behaviors=wrap([_templated_behavior()]),
    )
    abp = inp.behaviors[0].action_params.ai_behavior_params
    assert abp.instruction == "Read %{field:123} and %{field:456}."


def _behavior_with_sources(ids):
    behavior = _make_behavior()
    behavior["actionParams"]["aiBehaviorParams"]["dataSourceIds"] = ids
    return behavior


@pytest.mark.unit
def test_create_ai_agent_input_rejects_behavior_source_missing_from_agent():
    with pytest.raises(ValidationError) as excinfo:
        CreateAiAgentInput(
            name="My Agent",
            repo_uuid="repo-123",
            instruction="Purpose",
            behaviors=[_behavior_with_sources(["ds-1"])],
        )
    message = str(excinfo.value)
    assert "behaviors[0].actionParams.aiBehaviorParams.dataSourceIds 'ds-1'" in message
    assert "data_source_ids" in message


@pytest.mark.unit
def test_create_ai_agent_input_accepts_behavior_source_listed_on_agent():
    inp = CreateAiAgentInput(
        name="My Agent",
        repo_uuid="repo-123",
        instruction="Purpose",
        behaviors=[_behavior_with_sources(["ds-1"])],
        data_source_ids=["ds-1", "ds-2"],
    )
    assert inp.data_source_ids == ["ds-1", "ds-2"]


@pytest.mark.unit
def test_update_ai_agent_input_rejects_behavior_source_missing_from_given_agent_list():
    with pytest.raises(ValidationError) as excinfo:
        UpdateAiAgentInput(
            uuid="agent-123",
            name="My Agent",
            repo_uuid="repo-456",
            behaviors=[_make_behavior(), _behavior_with_sources(["ds-1", "ds-2"])],
            data_source_ids=["ds-1"],
        )
    message = str(excinfo.value)
    assert "behaviors[1].actionParams.aiBehaviorParams.dataSourceIds 'ds-2'" in message
    assert "dataSourceIds 'ds-1'" not in message


@pytest.mark.unit
def test_update_ai_agent_input_without_agent_list_keeps_behavior_sources():
    inp = UpdateAiAgentInput(
        uuid="agent-123",
        name="My Agent",
        repo_uuid="repo-456",
        behaviors=[_behavior_with_sources(["ds-1"])],
    )
    params = inp.behaviors[0].action_params.ai_behavior_params
    assert params.data_source_ids == ["ds-1"]


@pytest.mark.unit
@pytest.mark.parametrize("key", ["dataSourceIds", "data_source_ids"])
@pytest.mark.parametrize(
    "build",
    [
        lambda behaviors: CreateAiAgentInput(
            name="My Agent",
            repo_uuid="repo-456",
            instruction="Purpose",
            behaviors=behaviors,
            data_source_ids=["ds-1"],
        ),
        lambda behaviors: UpdateAiAgentInput(
            uuid="agent-123",
            name="My Agent",
            repo_uuid="repo-456",
            behaviors=behaviors,
            data_source_ids=["ds-1"],
        ),
    ],
    ids=["create", "update"],
)
def test_agent_input_rejects_data_source_ids_at_the_behavior_root(build, key):
    with pytest.raises(ValidationError) as excinfo:
        build([{**_make_behavior(), key: ["ds-1"]}])
    (error,) = excinfo.value.errors()
    assert error["loc"] == ("behaviors", 0)
    assert f"{key} ['ds-1']" in error["msg"]
    assert "actionParams.aiBehaviorParams.dataSourceIds" in error["msg"]
