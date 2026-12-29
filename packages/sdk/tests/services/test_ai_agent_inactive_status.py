"""An AI agent that ``PipefyClient`` saves as inactive does not run on its trigger events."""

import pytest
from _shared.ai_agent_test_payloads import behavior_with_action
from _shared.mock_clients import mock_executor

from pipefy_sdk import (
    AiAgentConfigureError,
    AiAgentDeactivateError,
    PipefyGraphQLError,
)
from pipefy_sdk.client import Executors, PipefyClient
from pipefy_sdk.models.ai_agent import CreateAiAgentInput, UpdateAiAgentInput
from pipefy_sdk.settings import PipefySettings

_DISABLED_AT = "2026-08-04T10:00:00Z"
_TOGGLED_AT = "2026-08-04T10:00:05Z"


class _AgentApi:
    """Executor stand-in for one agent. An active behavior starts its triggers, and only the toggle stops them."""

    def __init__(self, *, disabled_at=None, toggle_error=None, update_error=None):
        self.name = "Agent"
        self.disabled_at = disabled_at
        self.triggers_fire = disabled_at is None
        self.toggle_error = toggle_error
        self.update_error = update_error
        self.toggles = []

    def respond(self, request, variables):
        field = request.document.definitions[0].selection_set.selections[0].name.value
        if field == "aiAgent":
            return {"aiAgent": self._agent()}
        if field == "createAiAgent":
            self.disabled_at = variables["agent"].get("disabledAt", _DISABLED_AT)
            self.triggers_fire = False
            return {"createAiAgent": {"agent": self._agent()}}
        if field == "updateAiAgent":
            if any(b["active"] for b in variables["agent"]["behaviors"]):
                self.triggers_fire = True
            if self.update_error is not None:
                raise self.update_error
            self.name = variables["agent"]["name"]
            self.disabled_at = variables["agent"].get("disabledAt")
            return {"updateAiAgent": {"agent": self._agent()}}
        if field == "updateAiAgentStatus":
            self.toggles.append(variables["active"])
            if self.toggle_error is not None:
                raise self.toggle_error
            self.triggers_fire = variables["active"]
            self.disabled_at = None if variables["active"] else _TOGGLED_AT
            return {"updateAiAgentStatus": {"success": True}}
        raise AssertionError(f"unexpected operation: {field}")

    def _agent(self):
        return {
            "uuid": "agent",
            "disabledAt": self.disabled_at,
            "behaviors": [{"id": "1", "active": self.triggers_fire}],
        }

    def run_after_event(self):
        """Status of the run that the next trigger event starts, or None without a run."""
        if not self.triggers_fire:
            return None
        return "success" if self.disabled_at is None else "failed"


def _fields(**overrides):
    return {
        "name": "New name",
        "repo_uuid": "repo",
        "instruction": "Move leads.",
        "behaviors": [behavior_with_action("move_card", {"destinationPhaseId": "9"})],
        **overrides,
    }


def _client(api):
    executor = mock_executor(side_effect=api.respond)
    return PipefyClient.from_executors(
        Executors(public=executor, interfaces=executor, internal=executor),
        settings=PipefySettings(_env_file=None),
    )


async def _create(api, **overrides):
    return await _client(api).create_ai_agent(
        CreateAiAgentInput(**_fields(**overrides))
    )


async def _update(api, **overrides):
    return await _client(api).update_ai_agent(
        UpdateAiAgentInput(uuid="agent", **_fields(**overrides))
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_inactive_create_starts_no_run():
    api = _AgentApi()

    result = await _create(api, disabled_at=_DISABLED_AT)

    assert api.run_after_event() is None
    assert (result["disabled_at"], result["active"]) == (_DISABLED_AT, False)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("sent_disabled_at", [None, _DISABLED_AT])
async def test_update_of_a_disabled_agent_starts_no_run(sent_disabled_at):
    api = _AgentApi(disabled_at=_DISABLED_AT)
    active = _fields()["behaviors"][0]

    result = await _update(
        api,
        disabled_at=sent_disabled_at,
        behaviors=[active, {**active, "active": False}],
    )

    assert api.run_after_event() is None
    assert (result["disabled_at"], result["active"]) == (_DISABLED_AT, False)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_without_an_active_behavior_keeps_disabled_at():
    api = _AgentApi(disabled_at=_DISABLED_AT)
    inactive = {**_fields()["behaviors"][0], "active": False}

    await _update(api, behaviors=[inactive])

    assert api.run_after_event() is None
    assert api.disabled_at == _DISABLED_AT


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("save", [_create, _update])
async def test_active_agent_still_runs(save):
    api = _AgentApi()

    result = await save(api)

    assert api.run_after_event() == "success"
    assert result["active"] is True


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("save", [_create, _update])
async def test_failed_deactivation_says_the_agent_was_saved(save):
    cause = PipefyGraphQLError([{"message": "Status not changed."}])
    api = _AgentApi(toggle_error=cause)

    with pytest.raises(AiAgentDeactivateError) as excinfo:
        await save(api, disabled_at=_DISABLED_AT)

    assert api.name == "New name"
    assert excinfo.value.agent_uuid == "agent"
    assert excinfo.value.__cause__ is cause
    message = str(excinfo.value)
    assert "AI Agent agent was saved" in message
    assert "Status not changed" in message
    assert "shows disabledAt, but a trigger event can still start a run" in message
    assert "toggle_ai_agent_status with active=false" in message
    assert "pipefy agent toggle agent --inactive" in message


@pytest.mark.unit
@pytest.mark.asyncio
async def test_failed_deactivation_names_an_error_without_a_message():
    api = _AgentApi(disabled_at=_DISABLED_AT, toggle_error=ConnectionResetError())

    with pytest.raises(AiAgentDeactivateError, match="failed: ConnectionResetError"):
        await _update(api)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("sent_disabled_at", [None, _DISABLED_AT])
async def test_rejected_update_of_a_disabled_agent_starts_no_run(sent_disabled_at):
    rejected = PipefyGraphQLError([{"message": "Agent not saved."}])
    api = _AgentApi(disabled_at=_DISABLED_AT, update_error=rejected)

    with pytest.raises(PipefyGraphQLError) as excinfo:
        await _update(api, disabled_at=sent_disabled_at)

    assert excinfo.value is rejected
    assert api.run_after_event() is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rejected_inactive_create_starts_no_run():
    api = _AgentApi(update_error=PipefyGraphQLError([{"message": "Not saved."}]))

    with pytest.raises(AiAgentConfigureError):
        await _create(api, disabled_at=_DISABLED_AT)

    assert api.run_after_event() is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rejected_update_leaves_an_active_agent_on():
    api = _AgentApi(update_error=PipefyGraphQLError([{"message": "Not saved."}]))

    with pytest.raises(PipefyGraphQLError):
        await _update(api, disabled_at=_DISABLED_AT)

    assert api.run_after_event() == "success"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_failed_deactivation_after_a_rejected_update_keeps_the_update_error():
    rejected = PipefyGraphQLError([{"message": "Agent not saved."}])
    api = _AgentApi(
        disabled_at=_DISABLED_AT,
        update_error=rejected,
        toggle_error=PipefyGraphQLError([{"message": "Status not changed."}]),
    )

    with pytest.raises(PipefyGraphQLError) as excinfo:
        await _update(api)

    assert excinfo.value is rejected
    assert api.toggles == [False]
