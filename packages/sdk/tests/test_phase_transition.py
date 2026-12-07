"""Tests for ``pipefy_sdk.phase_transition``."""

from __future__ import annotations

import pytest

from pipefy_sdk.phase_transition import (
    PhaseRef,
    PhaseTransitionError,
    RequiredField,
    empty_required_fields,
    filled_field_ids_from_card_payload,
    move_targets_from_payload,
)


@pytest.mark.unit
def test_move_targets_from_payload_tells_unread_from_no_connections():
    assert move_targets_from_payload({"phase": None}) is None
    assert (
        move_targets_from_payload(
            {"phase": {"id": "10", "cards_can_be_moved_to_phases": []}}
        )
        == ()
    )
    assert move_targets_from_payload(
        {"phase": {"cards_can_be_moved_to_phases": [{"id": 11, "name": ""}]}}
    ) == (PhaseRef(id="11", name=None),)


@pytest.mark.unit
def test_phase_transition_error_says_when_the_phase_has_no_connections():
    exc = PhaseTransitionError(
        [{"message": "Not a valid target phase."}],
        card_id="1",
        destination_phase_id="13",
        current_phase=PhaseRef(id="10", name=None),
        valid_destinations=(),
        required_fields=(),
    )

    assert exc.destination_allowed is False
    assert (
        "Card 1 is in phase 10, which cannot move cards to phase 13. "
        "Valid destinations from that phase: (none configured)." in str(exc)
    )


@pytest.mark.unit
def test_phase_transition_error_keeps_the_api_message_as_written():
    api_message = 'Field "Foo" is required! Please fill it and you\'ll be ready to go!'
    exc = PhaseTransitionError(
        [{"message": api_message}],
        card_id="1",
        destination_phase_id="12",
        current_phase=PhaseRef(id="11", name="B"),
        valid_destinations=(PhaseRef(id="12", name="C"),),
        required_fields=(),
    )

    assert str(exc) == api_message


@pytest.mark.unit
def test_filled_field_ids_from_card_payload_skips_empty_values():
    payload = {
        "card": {
            "fields": [
                {"field": {"id": "notes"}, "value": "hello"},
                {"field": {"id": "blank"}, "value": "  "},
                {"field": {"id": "tags"}, "value": "[]"},
                {"field": {"id": "none"}, "value": None},
            ]
        }
    }

    assert filled_field_ids_from_card_payload(payload) == frozenset({"notes"})


@pytest.mark.unit
def test_empty_required_fields_flags_a_hide_target_by_any_id_in_field_order():
    fields = [
        {
            "id": "notes",
            "internal_id": "7",
            "uuid": "u-7",
            "label": "",
            "required": True,
        },
        {"id": "size", "internal_id": "8", "label": "Size", "required": True},
        {"id": "filled", "internal_id": "9", "label": "Filled", "required": True},
        {"id": "optional", "internal_id": "10", "label": "Opt", "required": False},
    ]
    # A hide action can name a field by internal_id, id or uuid.
    actions = [
        {"phaseFieldId": "u-7", "actionId": "hide"},
        {"phaseFieldId": "9", "actionId": "hide"},
        {"phaseFieldId": "8", "actionId": "show"},
    ]

    assert empty_required_fields(fields, frozenset({"filled"}), actions) == (
        RequiredField(id="notes", label=None, hidden_by_condition=True),
        RequiredField(id="size", label="Size", hidden_by_condition=False),
    )
    assert empty_required_fields(fields, frozenset({"filled"}), None) == (
        RequiredField(id="notes", label=None, hidden_by_condition=None),
        RequiredField(id="size", label="Size", hidden_by_condition=None),
    )
