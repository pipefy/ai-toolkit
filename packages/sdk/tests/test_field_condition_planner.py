"""Unit tests for field_condition_planner (pure persistence + required/hide lint)."""

import pytest

from pipefy_sdk.field_condition_planner import (
    evaluate_condition_persistence,
    field_condition_actions_from_payload,
    find_required_hidden_fields,
    phase_fields_from_payload,
)


@pytest.mark.unit
def test_evaluate_condition_persistence_verified_when_fetched_phase_matches():
    result = evaluate_condition_persistence(
        requested_phase_id="10",
        condition_id="fc-1",
        fetched={"id": "fc-1", "phase": {"id": "10", "name": "Inbox"}},
        listed_ids=None,
    )
    assert result.status == "verified"
    assert result.actual_phase_id is None


@pytest.mark.unit
def test_evaluate_condition_persistence_wrong_phase_when_fetched_phase_differs():
    result = evaluate_condition_persistence(
        requested_phase_id="10",
        condition_id="fc-1",
        fetched={"id": "fc-1", "phase": {"id": "99", "name": "Start form"}},
        listed_ids=None,
    )
    assert result.status == "wrong_phase"
    assert result.actual_phase_id == "99"


@pytest.mark.unit
def test_evaluate_condition_persistence_incomplete_phase_uses_list_fallback():
    result = evaluate_condition_persistence(
        requested_phase_id="10",
        condition_id="fc-1",
        fetched={"id": "fc-1", "phase": None},
        listed_ids=["fc-other", "fc-1"],
    )
    assert result.status == "verified"
    assert result.actual_phase_id is None


@pytest.mark.unit
def test_evaluate_condition_persistence_incomplete_phase_missing_when_list_lacks_id():
    result = evaluate_condition_persistence(
        requested_phase_id="10",
        condition_id="fc-1",
        fetched={"id": "fc-1", "phase": {}},
        listed_ids=["fc-other"],
    )
    assert result.status == "missing"


@pytest.mark.unit
def test_evaluate_condition_persistence_missing_when_not_in_list():
    result = evaluate_condition_persistence(
        requested_phase_id="10",
        condition_id="fc-1",
        fetched=None,
        listed_ids=["fc-other", "fc-2"],
    )
    assert result.status == "missing"
    assert result.actual_phase_id is None


@pytest.mark.unit
def test_evaluate_condition_persistence_verified_via_list_fallback():
    result = evaluate_condition_persistence(
        requested_phase_id="10",
        condition_id="fc-1",
        fetched=None,
        listed_ids=["fc-other", "fc-1"],
    )
    assert result.status == "verified"
    assert result.actual_phase_id is None


@pytest.mark.unit
def test_evaluate_condition_persistence_compares_phase_ids_as_strings():
    result = evaluate_condition_persistence(
        requested_phase_id=10,
        condition_id="fc-1",
        fetched={"id": "fc-1", "phase": {"id": 10}},
        listed_ids=None,
    )
    assert result.status == "verified"


@pytest.mark.unit
def test_find_required_hidden_fields_lists_required_hide_target():
    fields = [
        {"id": "slug-a", "internal_id": "123", "required": True},
        {"id": "slug-b", "internal_id": "456", "required": False},
    ]
    actions = [{"phaseFieldId": "123", "actionId": "hide"}]
    assert find_required_hidden_fields(fields, actions) == ["123"]


@pytest.mark.unit
def test_find_required_hidden_fields_treats_legacy_hidden_as_hide():
    fields = [
        {"id": "slug-a", "internal_id": "123", "required": True},
    ]
    actions = [{"phaseFieldId": "123", "actionId": "hidden"}]
    assert find_required_hidden_fields(fields, actions) == ["123"]


@pytest.mark.unit
def test_find_required_hidden_fields_treats_whitespace_case_hidden_alias():
    fields = [
        {"id": "slug-a", "internal_id": "123", "required": True},
    ]
    actions = [{"phaseFieldId": "123", "actionId": "  HIDDEN "}]
    assert find_required_hidden_fields(fields, actions) == ["123"]


@pytest.mark.unit
def test_find_required_hidden_fields_skips_show_and_optional():
    fields = [
        {"id": "slug-a", "internal_id": "123", "required": True},
        {"id": "slug-b", "internal_id": "456", "required": False},
    ]
    actions = [
        {"phaseFieldId": "123", "actionId": "show"},
        {"phaseFieldId": "456", "actionId": "hide"},
    ]
    assert find_required_hidden_fields(fields, actions) == []


@pytest.mark.unit
def test_find_required_hidden_fields_ignores_non_dict_defs():
    fields = [
        "skip-me",
        None,
        {"id": "slug-a", "internal_id": "123", "required": True},
    ]
    actions = [{"phaseFieldId": "123", "actionId": "hide"}]
    assert find_required_hidden_fields(fields, actions) == ["123"]


@pytest.mark.unit
def test_find_required_hidden_fields_matches_phase_field_id_against_id():
    fields = [
        {"id": "789", "internal_id": "111", "required": True},
    ]
    actions = [{"phaseFieldId": "789", "actionId": "hide"}]
    assert find_required_hidden_fields(fields, actions) == ["789"]


@pytest.mark.unit
def test_find_required_hidden_fields_matches_phase_field_id_against_uuid():
    field_uuid = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
    fields = [
        {
            "id": "slug-a",
            "internal_id": "123",
            "uuid": field_uuid,
            "required": True,
        },
    ]
    actions = [{"phaseFieldId": field_uuid, "actionId": "hide"}]
    assert find_required_hidden_fields(fields, actions) == [field_uuid]


@pytest.mark.unit
def test_find_required_hidden_fields_dedupes_stable_action_order():
    fields = [
        {"internal_id": "123", "required": True},
        {"internal_id": "456", "required": True},
    ]
    actions = [
        {"phaseFieldId": "456", "actionId": "hide"},
        {"phaseFieldId": "123", "actionId": "hide"},
        {"phaseFieldId": "456", "actionId": "hide"},
    ]
    assert find_required_hidden_fields(fields, actions) == ["456", "123"]


@pytest.mark.unit
def test_phase_fields_from_payload_unwraps_fields_list():
    assert phase_fields_from_payload({"fields": [{"id": "a"}]}) == [{"id": "a"}]
    assert phase_fields_from_payload({"fields": "bad"}) == []
    assert phase_fields_from_payload(None) == []
    assert phase_fields_from_payload([]) == []


@pytest.mark.unit
def test_field_condition_actions_from_payload_flattens_every_rule():
    payload = {
        "phase": {
            "fieldConditions": [
                {"id": "fc-1", "actions": [{"phaseFieldId": "1", "actionId": "hide"}]},
                {"id": "fc-2", "actions": None},
                {"id": "fc-3", "actions": [{"phaseFieldId": "2", "actionId": "show"}]},
            ]
        }
    }
    assert field_condition_actions_from_payload(payload) == [
        {"phaseFieldId": "1", "actionId": "hide"},
        {"phaseFieldId": "2", "actionId": "show"},
    ]
    assert field_condition_actions_from_payload({"phase": None}) == []
