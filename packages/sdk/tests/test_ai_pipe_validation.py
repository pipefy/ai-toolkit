"""Unit tests for AI pipe validation field-id collection."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from _shared.fixture_ids import (
    EXAMPLE_FIELD_INTERNAL_ID,
    EXAMPLE_FIELD_INTERNAL_ID_2,
    EXAMPLE_FIELD_INTERNAL_ID_4,
    EXAMPLE_FIELD_SLUG,
    EXAMPLE_FIELD_SLUG_2,
    EXAMPLE_FIELD_SLUG_3,
    EXAMPLE_PHASE_ID,
    EXAMPLE_PIPE_ID,
    EXAMPLE_PIPE_ID_2,
)

from pipefy_sdk.ai_pipe_validation import (
    add_field_identifiers,
    collect_field_ids_for_pipe,
    fetch_pipe_validation_context,
    validate_behaviors_against_pipe,
)


@pytest.mark.unit
def test_add_field_identifiers_includes_slug_and_internal_id() -> None:
    field_ids: set[str] = set()
    add_field_identifiers(
        field_ids,
        {"id": EXAMPLE_FIELD_SLUG, "internal_id": EXAMPLE_FIELD_INTERNAL_ID},
    )
    assert field_ids == {EXAMPLE_FIELD_SLUG, EXAMPLE_FIELD_INTERNAL_ID}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_collect_field_ids_for_pipe_fetches_phase_fields() -> None:
    client = AsyncMock()
    client.get_phase_fields = AsyncMock(
        side_effect=[
            {
                "fields": [
                    {
                        "id": EXAMPLE_FIELD_SLUG_3,
                        "internal_id": EXAMPLE_FIELD_INTERNAL_ID_4,
                    }
                ]
            },
            {"fields": []},
        ]
    )
    pipe_info = {
        "start_form_fields": [
            {
                "id": EXAMPLE_FIELD_SLUG_2,
                "internal_id": EXAMPLE_FIELD_INTERNAL_ID_2,
            },
        ],
        "phases": [{"id": "100"}, {"id": "200"}],
    }

    field_ids, failed_phase_ids = await collect_field_ids_for_pipe(
        client, pipe_info, timeout=5
    )

    assert EXAMPLE_FIELD_SLUG_2 in field_ids
    assert EXAMPLE_FIELD_INTERNAL_ID_2 in field_ids
    assert EXAMPLE_FIELD_SLUG_3 in field_ids
    assert EXAMPLE_FIELD_INTERNAL_ID_4 in field_ids
    assert failed_phase_ids == []
    assert client.get_phase_fields.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_collect_field_ids_for_pipe_reports_failed_phases() -> None:
    client = AsyncMock()
    client.get_phase_fields = AsyncMock(side_effect=RuntimeError("upstream"))
    pipe_info = {"start_form_fields": [], "phases": [{"id": "100"}]}

    field_ids, failed_phase_ids = await collect_field_ids_for_pipe(
        client, pipe_info, timeout=5
    )

    assert field_ids == set()
    assert failed_phase_ids == ["100"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_pipe_validation_context_surfaces_phase_fetch_warning() -> None:
    client = AsyncMock()
    client.get_pipe = AsyncMock(
        return_value={"pipe": {"phases": [{"id": "100"}], "start_form_fields": []}}
    )
    client.get_pipe_relations = AsyncMock(
        return_value={"pipe": {"childrenRelations": [], "parentsRelations": []}}
    )
    client.get_phase_fields = AsyncMock(side_effect=RuntimeError("timeout"))

    (
        field_ids,
        phase_ids,
        related_pipe_ids,
        _pipe_event_ids,
        fetch_warnings,
    ) = await fetch_pipe_validation_context(client, EXAMPLE_PIPE_ID, timeout=5)

    assert field_ids == set()
    assert phase_ids == {"100"}
    assert related_pipe_ids == set()
    assert len(fetch_warnings) == 1
    assert "100" in fetch_warnings[0]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_pipe_validation_context_excludes_start_form_phase() -> None:
    # ``phases[]`` never includes the start form (private API); intake is via
    # ``start_form_fields``. phase_ids must reflect only workflow phases.
    client = AsyncMock()
    client.get_pipe = AsyncMock(
        return_value={
            "pipe": {
                "startFormPhaseId": "100",
                "phases": [
                    {"id": "200", "name": "Doing", "cards_count": 2},
                    {"id": "300", "name": "Done", "cards_count": 5},
                ],
                "start_form_fields": [],
            }
        }
    )
    client.get_pipe_relations = AsyncMock(
        return_value={"pipe": {"childrenRelations": [], "parentsRelations": []}}
    )
    client.get_phase_fields = AsyncMock(return_value={"fields": []})

    _, phase_ids, _, _, _ = await fetch_pipe_validation_context(
        client, EXAMPLE_PIPE_ID, timeout=5
    )

    assert phase_ids == {"200", "300"}
    assert "100" not in phase_ids


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_pipe_validation_context_reads_get_pipe_relations_payload() -> None:
    # ``get_pipe_relations`` returns the raw GetPipeRelations result: relations live
    # under ``pipe.childrenRelations`` / ``pipe.parentsRelations``.
    client = AsyncMock()
    client.get_pipe = AsyncMock(
        return_value={"pipe": {"phases": [], "start_form_fields": []}}
    )
    client.get_pipe_relations = AsyncMock(
        return_value={
            "pipe": {
                "id": EXAMPLE_PIPE_ID,
                "parentsRelations": [
                    {
                        "id": "rel-1",
                        "parent": {"id": "parent-20", "name": "Parent"},
                        "child": {"id": EXAMPLE_PIPE_ID, "name": "Source"},
                    }
                ],
                "childrenRelations": [
                    {
                        "id": "rel-2",
                        "parent": {"id": EXAMPLE_PIPE_ID, "name": "Source"},
                        "child": {"id": "child-10", "name": "Child"},
                    }
                ],
            }
        }
    )

    _, _, related_pipe_ids, _, _ = await fetch_pipe_validation_context(
        client, EXAMPLE_PIPE_ID, timeout=5
    )

    assert related_pipe_ids == {"child-10", "parent-20"}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_pipe_validation_context_skips_null_relation_entries() -> None:
    # The schema types relation items and their ``child`` / ``parent`` as nullable.
    client = AsyncMock()
    client.get_pipe = AsyncMock(
        return_value={"pipe": {"phases": [], "start_form_fields": []}}
    )
    client.get_pipe_relations = AsyncMock(
        return_value={
            "pipe": {
                "id": EXAMPLE_PIPE_ID,
                "parentsRelations": [
                    None,
                    {"id": "rel-1", "parent": None},
                    {"id": "rel-2", "parent": {"id": "parent-20"}},
                ],
                "childrenRelations": [
                    None,
                    {"id": "rel-3", "child": None},
                    {"id": "rel-4", "child": {"id": "child-10"}},
                ],
            }
        }
    )

    _, _, related_pipe_ids, _, _ = await fetch_pipe_validation_context(
        client, EXAMPLE_PIPE_ID, timeout=5
    )

    assert related_pipe_ids == {"child-10", "parent-20"}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_pipe_validation_context_returns_none_when_relations_fail() -> None:
    client = AsyncMock()
    client.get_pipe = AsyncMock(
        return_value={"pipe": {"phases": [], "start_form_fields": []}}
    )
    client.get_pipe_relations = AsyncMock(side_effect=RuntimeError("denied"))

    _, _, related_pipe_ids, _, _ = await fetch_pipe_validation_context(
        client, EXAMPLE_PIPE_ID, timeout=5
    )

    assert related_pipe_ids is None


@pytest.mark.unit
def test_validate_behaviors_accepts_internal_id_when_in_pipe_field_set() -> None:
    behavior = {
        "name": "Update briefing",
        "event_id": "card_created",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Fill summary",
                "actionsAttributes": [
                    {
                        "name": "act",
                        "actionType": "update_card",
                        "metadata": {
                            "pipeId": EXAMPLE_PIPE_ID,
                            "fieldsAttributes": [
                                {
                                    "fieldId": EXAMPLE_FIELD_INTERNAL_ID,
                                    "inputMode": "fill_with_ai",
                                    "value": "",
                                }
                            ],
                        },
                    }
                ],
            }
        },
    }
    pipe_field_ids = {EXAMPLE_FIELD_SLUG, EXAMPLE_FIELD_INTERNAL_ID}

    problems, warnings = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=pipe_field_ids,
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"card_created"},
    )

    assert problems == []
    assert warnings == []


@pytest.mark.unit
def test_validate_behaviors_rejects_non_member_field_id() -> None:
    behavior = {
        "name": "Update briefing",
        "event_id": "card_created",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Fill summary",
                "actionsAttributes": [
                    {
                        "name": "act",
                        "actionType": "update_card",
                        "metadata": {
                            "pipeId": EXAMPLE_PIPE_ID,
                            "fieldsAttributes": [
                                {
                                    "fieldId": EXAMPLE_FIELD_INTERNAL_ID,
                                    "inputMode": "fill_with_ai",
                                    "value": "",
                                }
                            ],
                        },
                    }
                ],
            }
        },
    }

    problems, warnings = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_SLUG},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"card_created"},
    )

    assert warnings == []
    assert len(problems) == 1
    assert EXAMPLE_FIELD_INTERNAL_ID in problems[0]


@pytest.mark.unit
def test_validate_behaviors_rejects_unknown_move_card_destination_phase() -> None:
    behavior = {
        "name": "Move to review",
        "event_id": "card_created",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Move",
                "actionsAttributes": [
                    {
                        "name": "move",
                        "actionType": "move_card",
                        "metadata": {"destinationPhaseId": EXAMPLE_PHASE_ID},
                    }
                ],
            }
        },
    }

    problems, warnings = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids={"other-phase"},
        related_pipe_ids=set(),
        pipe_event_ids={"card_created"},
    )

    assert warnings == []
    assert len(problems) == 1
    assert EXAMPLE_PHASE_ID in problems[0]


@pytest.mark.unit
def test_validate_behaviors_flags_unknown_field_id_when_field_set_empty() -> None:
    behavior = {
        "name": "Update briefing",
        "event_id": "card_created",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Fill summary",
                "actionsAttributes": [
                    {
                        "name": "act",
                        "actionType": "update_card",
                        "metadata": {
                            "pipeId": EXAMPLE_PIPE_ID,
                            "fieldsAttributes": [
                                {
                                    "fieldId": EXAMPLE_FIELD_INTERNAL_ID,
                                    "inputMode": "fill_with_ai",
                                    "value": "",
                                }
                            ],
                        },
                    }
                ],
            }
        },
    }

    problems, _warnings = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
    )

    assert len(problems) == 1
    assert EXAMPLE_FIELD_INTERNAL_ID in problems[0]


def _behavior_with_event(event_id: str) -> dict:
    return {
        "name": "React to event",
        "event_id": event_id,
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Do something",
                "actionsAttributes": [
                    {"name": "act", "actionType": "update_card", "metadata": {}}
                ],
            }
        },
    }


def _behavior_with_action(action_type: str, metadata: dict) -> dict:
    return {
        "name": "Act",
        "event_id": "card_created",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Do something",
                "actionsAttributes": [
                    {"name": "act", "actionType": action_type, "metadata": metadata}
                ],
            }
        },
    }


@pytest.mark.unit
def test_validate_behaviors_rejects_event_id_not_offered_by_pipe() -> None:
    problems, warnings = validate_behaviors_against_pipe(
        [_behavior_with_event("not_a_real_event")],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"card_created", "card_moved"},
    )
    assert warnings == []
    assert len(problems) == 1
    assert "not_a_real_event" in problems[0]
    # the error lists the valid events to choose from
    assert "card_created" in problems[0]


@pytest.mark.unit
def test_validate_behaviors_unknown_event_message_omits_events_agents_reject() -> None:
    problems, _ = validate_behaviors_against_pipe(
        [_behavior_with_event("not_a_real_event")],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"card_created", "scheduler"},
    )
    assert len(problems) == 1
    assert "card_created" in problems[0]
    assert "scheduler" not in problems[0]


def _all_children_behavior(to_phase_id: str) -> dict:
    behavior = _behavior_with_event("all_children_in_phase")
    behavior["event_params"] = {"to_phase_id": to_phase_id}
    return behavior


@pytest.mark.unit
def test_all_children_in_phase_rejects_phase_outside_agent_pipe():
    problems, warnings = validate_behaviors_against_pipe(
        [_all_children_behavior("connected-pipe-phase")],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids={EXAMPLE_PHASE_ID},
        related_pipe_ids=set(),
        pipe_event_ids={"all_children_in_phase"},
    )
    assert len(problems) == 1
    assert "not found in pipe phases" in problems[0]
    assert warnings == []


@pytest.mark.unit
def test_all_children_in_phase_accepts_own_pipe_phase_without_warning():
    problems, warnings = validate_behaviors_against_pipe(
        [_all_children_behavior(EXAMPLE_PHASE_ID)],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids={EXAMPLE_PHASE_ID},
        related_pipe_ids=set(),
        pipe_event_ids={"all_children_in_phase"},
    )
    assert problems == []
    assert warnings == []


@pytest.mark.unit
def test_validate_behaviors_rejects_card_moved_phase_outside_pipe() -> None:
    behavior = _behavior_with_event("card_moved")
    behavior["event_params"] = {"to_phase_id": "connected-pipe-phase"}
    problems, _ = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids={EXAMPLE_PHASE_ID},
        related_pipe_ids=set(),
        pipe_event_ids={"card_moved"},
    )
    assert len(problems) == 1
    assert "not found in pipe phases" in problems[0]


@pytest.mark.unit
def test_validate_behaviors_accepts_event_id_offered_by_pipe() -> None:
    problems, _ = validate_behaviors_against_pipe(
        [_behavior_with_event("card_created")],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"card_created", "card_moved"},
    )
    assert problems == []


@pytest.mark.unit
def test_validate_behaviors_warns_when_event_id_cannot_be_verified() -> None:
    # None (catalog not loaded) and an empty set (none enumerated) both mean the
    # eventId could not be checked. A stale event_id is not hard-flagged (no false
    # positive), but a behavior that carries an eventId yields a warning rather than
    # passing silently, so the caller never reports a clean pass over an unverified
    # eventId.
    for events in (None, set()):
        problems, warnings = validate_behaviors_against_pipe(
            [_behavior_with_event("maybe_stale_event")],
            pipe_id=EXAMPLE_PIPE_ID,
            pipe_field_ids=set(),
            pipe_phase_ids=set(),
            related_pipe_ids=set(),
            pipe_event_ids=events,
        )
        assert problems == []
        assert len(warnings) == 1
        assert "maybe_stale_event" in warnings[0]
        assert "could not be verified" in warnings[0]


@pytest.mark.unit
def test_validate_behaviors_rejects_human_validation_without_emails_or_title() -> None:
    problems, _ = validate_behaviors_against_pipe(
        [_behavior_with_action("human_validation", {})],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
    )
    assert len(problems) == 1
    assert "human_validation" in problems[0]


@pytest.mark.unit
def test_validate_behaviors_accepts_human_validation_with_either_key() -> None:
    for metadata in ({"emails": ["a@b.com"]}, {"title": "Approve?"}):
        problems, _ = validate_behaviors_against_pipe(
            [_behavior_with_action("human_validation", metadata)],
            pipe_id=EXAMPLE_PIPE_ID,
            pipe_field_ids=set(),
            pipe_phase_ids=set(),
            related_pipe_ids=set(),
        )
        assert problems == []


@pytest.mark.unit
def test_validate_behaviors_rejects_mcp_tool_missing_keys() -> None:
    problems, _ = validate_behaviors_against_pipe(
        [_behavior_with_action("mcp_tool", {"mcpServerId": "srv1"})],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
    )
    assert len(problems) == 1
    assert "mcp_tool" in problems[0]
    assert "toolName" in problems[0]


@pytest.mark.unit
def test_validate_behaviors_accepts_mcp_tool_with_both_keys() -> None:
    problems, _ = validate_behaviors_against_pipe(
        [
            _behavior_with_action(
                "mcp_tool", {"mcpServerId": "srv1", "toolName": "search"}
            )
        ],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids=set(),
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
    )
    assert problems == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_pipe_validation_context_returns_automation_event_ids() -> None:
    client = AsyncMock()
    client.get_pipe = AsyncMock(
        return_value={"pipe": {"id": EXAMPLE_PIPE_ID, "phases": []}}
    )
    client.get_pipe_relations = AsyncMock(
        return_value={"pipe": {"childrenRelations": [], "parentsRelations": []}}
    )
    client.get_phase_fields = AsyncMock(return_value={"fields": []})
    client.get_automation_events = AsyncMock(
        return_value=[{"id": "card_created"}, {"id": "card_moved"}]
    )

    _, _, _, pipe_event_ids, _ = await fetch_pipe_validation_context(
        client, EXAMPLE_PIPE_ID, timeout=5
    )
    assert pipe_event_ids == {"card_created", "card_moved"}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_pipe_validation_context_returns_none_when_events_fail() -> None:
    client = AsyncMock()
    client.get_pipe = AsyncMock(
        return_value={"pipe": {"id": EXAMPLE_PIPE_ID, "phases": []}}
    )
    client.get_pipe_relations = AsyncMock(
        return_value={"pipe": {"childrenRelations": [], "parentsRelations": []}}
    )
    client.get_phase_fields = AsyncMock(return_value={"fields": []})
    client.get_automation_events = AsyncMock(side_effect=RuntimeError("denied"))

    _, _, _, pipe_event_ids, _ = await fetch_pipe_validation_context(
        client, EXAMPLE_PIPE_ID, timeout=5
    )
    assert pipe_event_ids is None


def _field_updated_behavior(
    *,
    trigger_field_ids: list[str],
    output_field_id: str,
    output_pipe_id: str = EXAMPLE_PIPE_ID,
    event_id: str = "field_updated",
    input_mode: str = "fill_with_ai",
) -> dict:
    """One behavior that fires on a field change and writes a field itself."""
    return {
        "name": "Summarize the briefing",
        "event_id": event_id,
        "eventParams": {"triggerFieldIds": trigger_field_ids},
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Fill summary",
                "actionsAttributes": [
                    {
                        "name": "act",
                        "actionType": "update_card",
                        "metadata": {
                            "pipeId": output_pipe_id,
                            "fieldsAttributes": [
                                {
                                    "fieldId": output_field_id,
                                    "inputMode": input_mode,
                                    "value": "",
                                }
                            ],
                        },
                    }
                ],
            }
        },
    }


@pytest.mark.unit
def test_validate_behaviors_flags_trigger_field_the_behavior_fills() -> None:
    behavior = _field_updated_behavior(
        trigger_field_ids=[EXAMPLE_FIELD_INTERNAL_ID],
        output_field_id=EXAMPLE_FIELD_INTERNAL_ID,
    )

    problems, warnings = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_SLUG, EXAMPLE_FIELD_INTERNAL_ID},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"field_updated"},
    )

    assert len(problems) == 1
    assert EXAMPLE_FIELD_INTERNAL_ID in problems[0]
    assert "fill_with_ai" in problems[0]
    assert warnings == []


@pytest.mark.unit
def test_validate_behaviors_matches_trigger_slug_to_the_filled_internal_id() -> None:
    behavior = _field_updated_behavior(
        trigger_field_ids=[EXAMPLE_FIELD_SLUG],
        output_field_id=EXAMPLE_FIELD_INTERNAL_ID,
    )

    problems, _ = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_SLUG, EXAMPLE_FIELD_INTERNAL_ID},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"field_updated"},
        field_slug_map={EXAMPLE_FIELD_SLUG: EXAMPLE_FIELD_INTERNAL_ID},
    )

    assert len(problems) == 1
    assert EXAMPLE_FIELD_SLUG in problems[0]
    assert EXAMPLE_FIELD_INTERNAL_ID in problems[0]


@pytest.mark.unit
def test_validate_behaviors_compares_trigger_fields_as_written_without_slug_map() -> (
    None
):
    """Without the map the two spellings are not resolved to one field (documented)."""
    behavior = _field_updated_behavior(
        trigger_field_ids=[EXAMPLE_FIELD_SLUG],
        output_field_id=EXAMPLE_FIELD_INTERNAL_ID,
    )

    problems, _ = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_SLUG, EXAMPLE_FIELD_INTERNAL_ID},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"field_updated"},
    )

    assert problems == []


@pytest.mark.unit
def test_validate_behaviors_accepts_an_unrelated_output_field() -> None:
    behavior = _field_updated_behavior(
        trigger_field_ids=[EXAMPLE_FIELD_INTERNAL_ID],
        output_field_id=EXAMPLE_FIELD_INTERNAL_ID_2,
    )

    problems, warnings = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_INTERNAL_ID, EXAMPLE_FIELD_INTERNAL_ID_2},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"field_updated"},
        field_slug_map={EXAMPLE_FIELD_SLUG: EXAMPLE_FIELD_INTERNAL_ID},
    )

    assert problems == []
    assert warnings == []


@pytest.mark.unit
def test_validate_behaviors_skips_the_trigger_check_for_other_events() -> None:
    """Only ``field_updated`` carries ``triggerFieldIds``, so other events are left alone."""
    behavior = _field_updated_behavior(
        trigger_field_ids=[EXAMPLE_FIELD_INTERNAL_ID],
        output_field_id=EXAMPLE_FIELD_INTERNAL_ID,
        event_id="card_created",
    )

    problems, _ = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_INTERNAL_ID},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"card_created"},
    )

    assert problems == []


@pytest.mark.unit
def test_validate_behaviors_ignores_a_field_filled_in_another_pipe() -> None:
    """A field written in a target pipe cannot retrigger this pipe's trigger field."""
    behavior = _field_updated_behavior(
        trigger_field_ids=[EXAMPLE_FIELD_INTERNAL_ID],
        output_field_id=EXAMPLE_FIELD_INTERNAL_ID,
        output_pipe_id=EXAMPLE_PIPE_ID_2,
    )

    problems, _ = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_INTERNAL_ID},
        pipe_phase_ids=set(),
        related_pipe_ids={EXAMPLE_PIPE_ID_2},
        cross_pipe_field_ids={EXAMPLE_PIPE_ID_2: {EXAMPLE_FIELD_INTERNAL_ID}},
        pipe_event_ids={"field_updated"},
    )

    assert problems == []


@pytest.mark.unit
def test_validate_behaviors_ignores_a_statically_written_trigger_field() -> None:
    """A static value does not come from the agent, so it is not a retrigger loop."""
    behavior = _field_updated_behavior(
        trigger_field_ids=[EXAMPLE_FIELD_INTERNAL_ID],
        output_field_id=EXAMPLE_FIELD_INTERNAL_ID,
        input_mode="static",
    )

    problems, _ = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_INTERNAL_ID},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"field_updated"},
    )

    assert problems == []


@pytest.mark.unit
def test_validate_behaviors_ignores_a_trigger_field_written_into_a_table() -> None:
    """A create_table_record writes a database table row, not a card in this pipe.

    Its fieldsAttributes are table field ids, so even when one equals the
    trigger field id it cannot retrigger the pipe's field_updated trigger and
    must not be reported as a self-trigger loop.
    """
    behavior = {
        "name": "Log the briefing to a table",
        "event_id": "field_updated",
        "eventParams": {"triggerFieldIds": [EXAMPLE_FIELD_INTERNAL_ID]},
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": "Fill the table row",
                "actionsAttributes": [
                    {
                        "name": "act",
                        "actionType": "create_table_record",
                        "metadata": {
                            "tableId": "table-abc-123",
                            "fieldsAttributes": [
                                {
                                    "fieldId": EXAMPLE_FIELD_INTERNAL_ID,
                                    "inputMode": "fill_with_ai",
                                    "value": "",
                                }
                            ],
                        },
                    }
                ],
            }
        },
    }

    problems, _ = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_INTERNAL_ID},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"field_updated"},
    )

    assert not any("trigger the next one" in p for p in problems)


@pytest.mark.unit
def test_validate_behaviors_loop_message_points_to_a_different_field() -> None:
    """The remedy is a different trigger/output field, never a static value."""
    behavior = _field_updated_behavior(
        trigger_field_ids=[EXAMPLE_FIELD_INTERNAL_ID],
        output_field_id=EXAMPLE_FIELD_INTERNAL_ID,
    )

    problems, _ = validate_behaviors_against_pipe(
        [behavior],
        pipe_id=EXAMPLE_PIPE_ID,
        pipe_field_ids={EXAMPLE_FIELD_INTERNAL_ID},
        pipe_phase_ids=set(),
        related_pipe_ids=set(),
        pipe_event_ids={"field_updated"},
    )

    assert len(problems) == 1
    assert "different trigger or output field" in problems[0]
    assert "static value" in problems[0] and "does not break" in problems[0]
    assert "write that field with a static value" not in problems[0]
