"""``PipefyClient.update_ai_agent`` when the update leaves ``data_source_ids`` out."""

import pytest
from _shared.ai_agent_test_payloads import minimal_behavior_dict
from _shared.mock_clients import mock_executor

from pipefy_sdk.client import Executors, PipefyClient
from pipefy_sdk.models.ai_agent import UpdateAiAgentInput
from pipefy_sdk.queries.ai_agent_queries import (
    GET_AI_AGENT_QUERY,
    UPDATE_AI_AGENT_MUTATION,
)
from pipefy_sdk.settings import PipefySettings

_DISABLED_AT = "2026-08-01T12:00:00Z"


def _agent_that_holds_kb_a():
    def respond(query, variables):
        if query is GET_AI_AGENT_QUERY:
            return {"aiAgent": {"uuid": "agent-1", "dataSourceIds": ["kb-a"]}}
        return {"updateAiAgent": {"agent": {"uuid": "agent-1", "disabledAt": None}}}

    return mock_executor(side_effect=respond)


async def _update(executor, behavior_source_ids, disabled_at=_DISABLED_AT):
    behavior = minimal_behavior_dict()
    behavior["active"] = False
    behavior["actionParams"]["aiBehaviorParams"]["dataSourceIds"] = behavior_source_ids
    client = PipefyClient.from_executors(
        Executors(public=executor, interfaces=executor, internal=executor),
        settings=PipefySettings(base_url="https://api.pipefy.com"),
    )
    await client.update_ai_agent(
        UpdateAiAgentInput(
            uuid="agent-1",
            name="Agent",
            repo_uuid="repo-1",
            behaviors=[behavior],
            disabled_at=disabled_at,
        )
    )


def _operations(executor):
    return [call.args[0] for call in executor.execute_query.await_args_list]


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "disabled_at", [None, _DISABLED_AT], ids=["preserved", "explicit"]
)
async def test_update_without_the_list_rejects_a_source_the_agent_does_not_hold(
    disabled_at,
):
    """A rejected save can delete the agent's behaviors, so the SDK sends no mutation."""
    executor = _agent_that_holds_kb_a()

    with pytest.raises(ValueError) as excinfo:
        await _update(executor, ["kb-b"], disabled_at)

    assert _operations(executor) == [GET_AI_AGENT_QUERY]
    message = str(excinfo.value)
    assert "behaviors[0].actionParams.aiBehaviorParams.dataSourceIds 'kb-b'" in message
    assert "['kb-a']" in message
    assert "with the ids of that list that you keep" in message


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_without_the_list_saves_a_source_the_agent_holds():
    executor = _agent_that_holds_kb_a()

    await _update(executor, ["kb-a"])

    assert _operations(executor) == [GET_AI_AGENT_QUERY, UPDATE_AI_AGENT_MUTATION]
    agent = executor.execute_query.await_args.args[1]["agent"]
    assert "dataSourceIds" not in agent
    params = agent["behaviors"][0]["actionParams"]["aiBehaviorParams"]
    assert params["dataSourceIds"] == ["kb-a"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_without_behavior_sources_does_not_read_the_agent():
    executor = _agent_that_holds_kb_a()

    await _update(executor, None)

    assert _operations(executor) == [UPDATE_AI_AGENT_MUTATION]
