"""Facade-level tests: ``PipefyClient`` exposes the read-only AI pre-flight validators."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from _shared.ai_agent_test_payloads import minimal_behavior_dict
from _shared.fixture_ids import EXAMPLE_PIPE_ID

from pipefy_sdk import PipefyClient
from pipefy_sdk.ai_preflight import _needs_field_slug_map
from pipefy_sdk.models.ai_agent import MAX_BEHAVIORS

FIELD_ID = "900000001"


@pytest.fixture
def facade_client() -> PipefyClient:
    client = PipefyClient.__new__(PipefyClient)
    client.get_pipe = AsyncMock(
        return_value={
            "pipe": {
                "uuid": "pipe-uuid-1",
                "phases": [{"id": "100", "fields": []}],
                "start_form_fields": [{"id": "slug", "internal_id": FIELD_ID}],
            }
        }
    )
    client.get_pipe_relations = AsyncMock(
        return_value={"pipe": {"childrenRelations": [], "parentsRelations": []}}
    )
    client.get_phase_fields = AsyncMock(return_value={"fields": []})
    client.get_ai_knowledge_bases = AsyncMock(return_value=[{"id": "kb-known"}])
    client.get_pipe_with_preferences = AsyncMock(
        return_value={
            "pipe": {
                "phases": [],
                "start_form_fields": [
                    {"internal_id": FIELD_ID, "label": "Input", "editable": True},
                    {"internal_id": "900000002", "label": "Output", "editable": True},
                ],
                "preferences": {"aiAgentsEnabled": True},
            }
        }
    )
    client.get_automation_events = AsyncMock(return_value=[{"id": "card_created"}])
    client.get_ai_credit_usage = AsyncMock(
        return_value={"aiCreditUsageStats": {"active": True}}
    )
    return client


@pytest.mark.anyio
async def test_validate_ai_agent_behaviors_runs_pipe_checks(
    facade_client: PipefyClient,
):
    behavior = minimal_behavior_dict(pipe_id=EXAMPLE_PIPE_ID, field_id=FIELD_ID)

    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, [behavior], data_source_ids=["kb-missing"]
    )

    assert result["success"] is True
    assert result["valid"] is True
    assert any("kb-missing" in w for w in result["warnings"])
    facade_client.get_ai_knowledge_bases.assert_awaited_once_with("pipe-uuid-1")
    facade_client.get_phase_fields.assert_not_awaited()


@pytest.mark.anyio
async def test_validate_ai_agent_behaviors_reports_unknown_field(
    facade_client: PipefyClient,
):
    behavior = minimal_behavior_dict(pipe_id=EXAMPLE_PIPE_ID, field_id="999999999")

    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, [behavior]
    )

    assert result["success"] is True
    assert result["valid"] is False
    assert any("999999999" in p for p in result["problems"])


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("instruction", "source", "reported"),
    [
        pytest.param(
            "Read %{field:103}.", "%{field:101}", "%{field:101}", id="other-id"
        ),
        pytest.param(
            "Read %{field:notes}.", "%{field:email}", "%{field:email}", id="other-slug"
        ),
        pytest.param("Read %{field:101}.", "%{field:101}", None, id="source"),
        pytest.param(
            "Read %{field:103} and %{field:101}.",
            "%{field:101}",
            None,
            id="other-and-source",
        ),
        pytest.param(
            "Read %{field:101}.",
            "%{field:101} %{field:102}",
            "%{field:102}",
            id="one-of-two-sources",
        ),
        pytest.param(
            "Read %{field:slug}.",
            f"%{{field:{FIELD_ID}}}",
            None,
            id="slug-can-be-the-source-id",
        ),
        pytest.param("Copy the value.", "%{field:101}", None, id="no-token"),
    ],
)
async def test_validate_ai_agent_behaviors_warns_when_instruction_omits_copy_from_source(
    facade_client: PipefyClient, instruction, source, reported
):
    behavior = minimal_behavior_dict(pipe_id=EXAMPLE_PIPE_ID, field_id=FIELD_ID)
    params = behavior["actionParams"]["aiBehaviorParams"]
    params["instruction"] = instruction
    target = params["actionsAttributes"][0]["metadata"]["fieldsAttributes"][0]
    target.update(inputMode="copy_from", value=source)

    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, [behavior]
    )

    assert result["valid"] is True
    assert len(result["warnings"]) == (1 if reported else 0)
    assert all(f"does not name {reported}," in w for w in result["warnings"])


@pytest.mark.anyio
async def test_validate_ai_automation_prompt_runs_pipe_checks(
    facade_client: PipefyClient,
):
    result = await facade_client.validate_ai_automation_prompt(
        "1", f"Summarize %{{{FIELD_ID}}}", ["900000002"], event_id="card_created"
    )

    assert result == {
        "success": True,
        "valid": True,
        "problems": [],
        "warnings": [],
        "field_map": {FIELD_ID: "Input", "900000002": "Output"},
    }
    facade_client.get_automation_events.assert_awaited_once_with("1")


@pytest.mark.anyio
async def test_validate_ai_automation_prompt_rejects_unknown_event(
    facade_client: PipefyClient,
):
    result = await facade_client.validate_ai_automation_prompt(
        "1", f"Summarize %{{{FIELD_ID}}}", ["900000002"], event_id="card_moved"
    )

    assert result["valid"] is False
    assert any("card_moved" in p for p in result["problems"])


@pytest.mark.anyio
async def test_validate_ai_agent_behaviors_pipe_read_failure_reports_in_problems(
    facade_client: PipefyClient,
):
    facade_client.get_pipe.side_effect = RuntimeError("denied")
    behavior = minimal_behavior_dict(pipe_id=EXAMPLE_PIPE_ID, field_id=FIELD_ID)

    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, [behavior]
    )

    assert result == {
        "success": False,
        "valid": False,
        "problems": [f"Failed to fetch pipe {EXAMPLE_PIPE_ID}: denied"],
        "warnings": [],
        "message": "Pipe fetch failed.",
    }


@pytest.mark.anyio
async def test_validate_ai_automation_prompt_pipe_read_failure_returns_error_only(
    facade_client: PipefyClient,
):
    facade_client.get_pipe_with_preferences.side_effect = RuntimeError("denied")

    result = await facade_client.validate_ai_automation_prompt(
        "1", f"Summarize %{{{FIELD_ID}}}", ["900000002"]
    )

    assert result == {
        "success": False,
        "valid": False,
        "error": "Failed to fetch pipe 1: denied",
    }


def _save_models_accept(behaviors: list[dict]) -> bool:
    """True when both agent save models accept this behavior list."""
    from pydantic import ValidationError

    from pipefy_sdk.models.ai_agent import CreateAiAgentInput, UpdateAiAgentInput

    for model, extra in (
        (CreateAiAgentInput, {}),
        (UpdateAiAgentInput, {"uuid": "agent-uuid-1"}),
    ):
        try:
            model.model_validate(
                {
                    "name": "Agent",
                    "repo_uuid": "pipe-uuid-1",
                    "instruction": "Do the thing.",
                    "behaviors": behaviors,
                    **extra,
                }
            )
        except ValidationError:
            return False
    return True


def _behaviors(count: int) -> list[dict]:
    return [
        minimal_behavior_dict(name=f"B{i}", pipe_id=EXAMPLE_PIPE_ID, field_id=FIELD_ID)
        for i in range(count)
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("count", [0, 1, 5, 6])
async def test_validate_ai_agent_behaviors_agrees_with_the_save_bounds(
    facade_client: PipefyClient, count: int
):
    """Pre-flight must not approve a list length that create/update then reject."""
    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, _behaviors(count)
    )

    assert result["valid"] is _save_models_accept(_behaviors(count))


@pytest.mark.anyio
async def test_validate_ai_agent_behaviors_reports_an_empty_behavior_list(
    facade_client: PipefyClient,
):
    result = await facade_client.validate_ai_agent_behaviors(EXAMPLE_PIPE_ID, [])

    assert result["success"] is True
    assert result["valid"] is False
    assert any("at least 1 behavior" in p for p in result["problems"])


@pytest.mark.anyio
async def test_validate_ai_agent_behaviors_reports_too_many_behaviors(
    facade_client: PipefyClient,
):
    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, _behaviors(MAX_BEHAVIORS + 1)
    )

    assert result["success"] is True
    assert result["valid"] is False
    assert any(str(MAX_BEHAVIORS) in p for p in result["problems"])


def _field_updated_behavior(trigger_field_ids: list[str], output_field_id: str) -> dict:
    behavior = minimal_behavior_dict(pipe_id=EXAMPLE_PIPE_ID, field_id=output_field_id)
    behavior["event_id"] = "field_updated"
    behavior["eventParams"] = {"triggerFieldIds": trigger_field_ids}
    return behavior


@pytest.mark.anyio
async def test_validate_ai_agent_behaviors_resolves_a_trigger_slug_to_the_filled_field(
    facade_client: PipefyClient,
):
    """A trigger written as a slug and an output written as its internal id are one field."""
    facade_client.get_automation_events.return_value = [{"id": "field_updated"}]

    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, [_field_updated_behavior(["slug"], FIELD_ID)]
    )

    assert result["valid"] is False
    assert any("slug" in p and FIELD_ID in p for p in result["problems"])


@pytest.mark.anyio
async def test_validate_ai_agent_behaviors_warns_when_the_slug_map_cannot_be_read(
    facade_client: PipefyClient,
):
    """A failed slug read downgrades the check to as-written, and says so."""
    facade_client.get_automation_events.return_value = [{"id": "field_updated"}]
    calls = {"n": 0}
    pipe_payload = facade_client.get_pipe.return_value

    async def fail_second_read(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("denied")
        return pipe_payload

    facade_client.get_pipe = AsyncMock(side_effect=fail_second_read)

    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, [_field_updated_behavior(["slug"], FIELD_ID)]
    )

    assert result["success"] is True
    assert any("field slugs" in w for w in result["warnings"])


@pytest.mark.anyio
async def test_validate_ai_agent_behaviors_skips_the_slug_read_when_ids_match_as_written(
    facade_client: PipefyClient,
):
    """The extra read only runs when a slug and an internal id could be the same field."""
    facade_client.get_automation_events.return_value = [{"id": "field_updated"}]

    result = await facade_client.validate_ai_agent_behaviors(
        EXAMPLE_PIPE_ID, [_field_updated_behavior([FIELD_ID], FIELD_ID)]
    )

    assert result["valid"] is False
    assert facade_client.get_pipe.await_count == 1


OTHER_PIPE_ID = "111111111"
SLUG_TRIGGER = "status"


def _field_updated_raw(
    trigger_field_ids: list[str],
    outputs: list[tuple[str | None, str]],
) -> dict:
    """A raw ``field_updated`` behavior with one ``fill_with_ai`` output per ``outputs`` entry.

    Each entry is ``(pipe_id, field_id)``. A ``None`` pipe_id stands for an output that
    targets a database table (``tableId`` set, ``pipeId`` absent) rather than a card field
    in a pipe. Shaped for a direct unit test of ``_needs_field_slug_map``.
    """
    actions = []
    for pipe_id, field_id in outputs:
        metadata: dict = {
            "destinationPhaseId": "",
            "fieldsAttributes": [
                {"fieldId": field_id, "inputMode": "fill_with_ai", "value": ""}
            ],
        }
        if pipe_id is None:
            metadata["tableId"] = "301300200"
            action_type = "create_table_record"
        else:
            metadata["pipeId"] = pipe_id
            action_type = "update_card"
        actions.append(
            {"name": "Write fields", "actionType": action_type, "metadata": metadata}
        )
    return {
        "name": "On field update",
        "event_id": "field_updated",
        "eventParams": {"triggerFieldIds": trigger_field_ids},
        "actionParams": {
            "aiBehaviorParams": {"instruction": "x", "actionsAttributes": actions}
        },
    }


def test_needs_slug_map_ignores_a_same_spelling_output_in_another_pipe():
    """A same-spelling output in another pipe must not mask a real source-pipe slug/id overlap.

    The other-pipe output shares the trigger's spelling, which would read as an
    already-matched pair and skip the slug read; scoping to the source pipe drops it
    and leaves the real slug-vs-internal-id output that does need the map.
    """
    behavior = _field_updated_raw(
        [SLUG_TRIGGER],
        [(OTHER_PIPE_ID, SLUG_TRIGGER), (EXAMPLE_PIPE_ID, FIELD_ID)],
    )
    assert _needs_field_slug_map([behavior], pipe_id=EXAMPLE_PIPE_ID) is True


def test_needs_slug_map_true_for_a_source_pipe_slug_against_internal_id():
    """A slug trigger and an internal-id output on the source pipe could be one field."""
    behavior = _field_updated_raw([SLUG_TRIGGER], [(EXAMPLE_PIPE_ID, FIELD_ID)])
    assert _needs_field_slug_map([behavior], pipe_id=EXAMPLE_PIPE_ID) is True


def test_needs_slug_map_false_when_the_only_output_targets_a_table():
    """A table output carries no source-pipe card field, so no slug map is read for it."""
    behavior = _field_updated_raw([SLUG_TRIGGER], [(None, FIELD_ID)])
    assert _needs_field_slug_map([behavior], pipe_id=EXAMPLE_PIPE_ID) is False
