"""Field ids that ``PipefyClient`` writes for the actions and instructions of an AI agent."""

import pytest
from _shared.mock_clients import mock_executor

from pipefy_sdk.ai_pipe_validation import resolve_field_slugs_to_numeric
from pipefy_sdk.client import Executors, PipefyClient
from pipefy_sdk.models.ai_agent import CreateAiAgentInput, UpdateAiAgentInput
from pipefy_sdk.settings import PipefySettings

_AGENT_PIPE_UUID = "repo"
_FIELDS_BY_PIPE = {
    _AGENT_PIPE_UUID: {"email": "101", "company_name": "103"},
    "1": {"email": "101", "company_name": "103"},
    "2": {"email": "202", "onboarding_status": "204"},
}


class _AgentApi:
    """Executor stand-in that serves pipe fields and keeps the last saved behaviors."""

    def __init__(self, *, unreadable_pipe=None):
        self.unreadable_pipe = unreadable_pipe
        self.phase_reads = []
        self.saved_behaviors = None

    def respond(self, request, variables):
        field = request.document.definitions[0].selection_set.selections[0].name.value
        if field == "pipe":
            return self._pipe(str(variables["pipe_id"]))
        if field == "phase":
            self.phase_reads.append(variables["phase_id"])
            return {"phase": {"id": variables["phase_id"], "fields": []}}
        if field == "aiAgent":
            return {"aiAgent": {"uuid": "agent", "behaviors": []}}
        if field == "createAiAgent":
            return {"createAiAgent": {"agent": {"uuid": "agent"}}}
        if field == "updateAiAgent":
            self.saved_behaviors = variables["agent"]["behaviors"]
            return {"updateAiAgent": {"agent": {"uuid": "agent"}}}
        raise AssertionError(f"unexpected operation: {field}")

    def _pipe(self, pipe_id):
        if pipe_id == self.unreadable_pipe:
            raise RuntimeError("pipe read failed")
        fields = [
            {"id": slug, "internal_id": internal_id}
            for slug, internal_id in _FIELDS_BY_PIPE[pipe_id].items()
        ]
        phases = [{"id": "9", "fields": []}]
        return {"pipe": {"id": pipe_id, "phases": phases, "start_form_fields": fields}}

    def saved_field_ids(self):
        return _field_ids(self.saved_behaviors)

    def saved_ai_params(self):
        return self.saved_behaviors[0]["actionParams"]["aiBehaviorParams"]


def _field_ids(behaviors):
    """``(pipeId, fieldId)`` of each output field, in order."""
    return [
        (action["metadata"].get("pipeId"), field["fieldId"])
        for behavior in behaviors
        for action in behavior["actionParams"]["aiBehaviorParams"]["actionsAttributes"]
        for field in action["metadata"]["fieldsAttributes"]
    ]


def _client(api):
    executor = mock_executor(side_effect=api.respond)
    return PipefyClient.from_executors(
        Executors(public=executor, interfaces=executor, internal=executor),
        settings=PipefySettings(_env_file=None),
    )


def _action(action_type, field_id, **target):
    return {
        "name": action_type,
        "actionType": action_type,
        "metadata": {
            **target,
            "fieldsAttributes": [
                {"fieldId": field_id, "inputMode": "fill_with_ai", "value": ""}
            ],
        },
    }


def _behavior(*actions, instruction="Fill the destination fields."):
    return {
        "name": "Process lead",
        "eventId": "card_created",
        "actionParams": {
            "aiBehaviorParams": {
                "instruction": instruction,
                "actionsAttributes": list(actions),
            }
        },
    }


async def _update(api, *behaviors):
    await _client(api).update_ai_agent(
        UpdateAiAgentInput(
            uuid="agent",
            name="Agent",
            repo_uuid=_AGENT_PIPE_UUID,
            behaviors=list(behaviors),
        )
    )


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("slug_in_pipe_1", "slug_in_pipe_2"),
    [
        ("email", "email"),
        ("email", "onboarding_status"),
        ("company_name", "email"),
    ],
)
async def test_update_resolves_each_card_action_in_its_own_pipe(
    slug_in_pipe_1, slug_in_pipe_2
):
    api = _AgentApi()

    await _update(
        api,
        _behavior(
            _action("update_card", slug_in_pipe_1, pipeId="1"),
            _action("create_connected_card", slug_in_pipe_2, pipeId="2"),
        ),
    )

    assert api.saved_field_ids() == [
        ("1", _FIELDS_BY_PIPE["1"][slug_in_pipe_1]),
        ("2", _FIELDS_BY_PIPE["2"][slug_in_pipe_2]),
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_resolves_the_same_slug_per_pipe_across_behaviors():
    api = _AgentApi()

    await _client(api).create_ai_agent(
        CreateAiAgentInput(
            name="Agent",
            repo_uuid=_AGENT_PIPE_UUID,
            instruction="Process leads.",
            behaviors=[
                _behavior(_action("create_connected_card", "email", pipeId="2")),
                _behavior(_action("update_card", "email", pipeId="1")),
            ],
        )
    )

    assert api.saved_field_ids() == [("2", "202"), ("1", "101")]


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("slug", "unreadable_pipe"),
    [
        pytest.param("email", "2", id="pipe-read-fails"),
        pytest.param("company_name", None, id="slug-only-in-the-other-pipe"),
    ],
)
async def test_update_keeps_a_slug_its_own_pipe_does_not_resolve(slug, unreadable_pipe):
    api = _AgentApi(unreadable_pipe=unreadable_pipe)

    await _update(
        api,
        _behavior(
            _action("update_card", slug, pipeId="1"),
            _action("create_connected_card", slug, pipeId="2"),
        ),
    )

    assert api.saved_field_ids() == [("1", _FIELDS_BY_PIPE["1"][slug]), ("2", slug)]


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("target", [{"tableId": "1"}, {"tableId": "3", "pipeId": "1"}])
async def test_slug_resolution_skips_the_fields_of_a_table_record(target):
    behavior = _behavior(
        _action("update_card", "email", pipeId="1"),
        _action("create_table_record", "email", **target),
    )

    resolved = await resolve_field_slugs_to_numeric(
        _client(_AgentApi()), [behavior], repo_uuid=_AGENT_PIPE_UUID
    )

    assert _field_ids(resolved) == [("1", "101"), (target.get("pipeId"), "email")]


_CARD_IN_PIPE_2 = _action("create_connected_card", "onboarding_status", pipeId="2")
_MOVE_CARD = {
    "name": "move_card",
    "actionType": "move_card",
    "metadata": {"destinationPhaseId": "9"},
}


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("slug", "action"),
    [
        pytest.param("email", _CARD_IN_PIPE_2, id="slug-also-in-the-action-pipe"),
        pytest.param("company_name", _CARD_IN_PIPE_2, id="slug-only-in-the-agent-pipe"),
        pytest.param("email", _MOVE_CARD, id="action-without-a-pipe"),
    ],
)
async def test_update_resolves_an_instruction_slug_in_the_agent_pipe(slug, action):
    api = _AgentApi()

    await _update(api, _behavior(action, instruction=f"Read %{{field:{slug}}}."))

    field_id = _FIELDS_BY_PIPE[_AGENT_PIPE_UUID][slug]
    saved = api.saved_ai_params()
    assert f"Read %{{field:{field_id}}}." in saved["instruction"]
    assert saved["referencedFieldIds"] == [field_id]
    assert api.phase_reads == []


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("slug", "unreadable_pipe"),
    [
        pytest.param("email", _AGENT_PIPE_UUID, id="agent-pipe-read-fails"),
        pytest.param("onboarding_status", None, id="slug-only-in-the-action-pipe"),
    ],
)
async def test_update_keeps_an_instruction_slug_the_agent_pipe_does_not_resolve(
    slug, unreadable_pipe
):
    api = _AgentApi(unreadable_pipe=unreadable_pipe)

    await _update(
        api, _behavior(_CARD_IN_PIPE_2, instruction=f"Read %{{field:{slug}}}.")
    )

    saved = api.saved_ai_params()
    assert f"Read %{{field:{slug}}}." in saved["instruction"]
    assert not saved.get("referencedFieldIds")
    assert api.saved_field_ids() == [("2", "204")]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_adds_a_token_field_to_a_supplied_referenced_list():
    api = _AgentApi()
    behavior = _behavior(_MOVE_CARD, instruction="Read %{field:company_name}.")
    behavior["actionParams"]["aiBehaviorParams"]["referencedFieldIds"] = ["101"]

    await _update(api, behavior)

    assert api.saved_ai_params()["referencedFieldIds"] == ["101", "103"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_resolves_a_copy_from_slug_in_the_agent_pipe():
    api = _AgentApi()
    action = _action("create_connected_card", "onboarding_status", pipeId="2")
    fields = action["metadata"]["fieldsAttributes"]
    fields[0].update(inputMode="copy_from", value="Lead %{field:email}")
    fields.append(
        {"fieldId": "email", "inputMode": "fixed_value", "value": "Lead %{field:email}"}
    )

    await _update(api, _behavior(action))

    saved = api.saved_ai_params()["actionsAttributes"][0]["metadata"]
    assert [(f["fieldId"], f["value"]) for f in saved["fieldsAttributes"]] == [
        ("204", "Lead %{field:101}"),
        ("202", "Lead %{field:email}"),
    ]
