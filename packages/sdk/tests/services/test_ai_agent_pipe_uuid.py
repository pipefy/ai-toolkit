"""A numeric pipe id sent as ``repo_uuid`` to the AI agent calls of ``PipefyClient``."""

import pytest
from _shared.mock_clients import mock_executor
from pydantic import ValidationError

from pipefy_sdk.client import Executors, PipefyClient
from pipefy_sdk.models.ai_agent import CreateAiAgentInput, UpdateAiAgentInput
from pipefy_sdk.settings import PipefySettings

_NUMERIC_PIPE_ID = "306000001"
_REJECTION = "numeric pipe id '306000001', expected the pipe uuid"
_BEHAVIOR = {
    "name": "Move",
    "eventId": "card_created",
    "actionParams": {
        "aiBehaviorParams": {
            "instruction": "Move the card.",
            "actionsAttributes": [
                {
                    "name": "Move",
                    "actionType": "move_card",
                    "metadata": {"destinationPhaseId": "9"},
                }
            ],
        }
    },
}


def _unexpected_api_call(request, variables):
    raise AssertionError("the call must fail before any API request")


def _client():
    executor = mock_executor(side_effect=_unexpected_api_call)
    return PipefyClient.from_executors(
        Executors(public=executor, interfaces=executor, internal=executor),
        settings=PipefySettings(_env_file=None),
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("model", "identity"),
    [
        pytest.param(CreateAiAgentInput, {"instruction": "Help."}, id="create"),
        pytest.param(UpdateAiAgentInput, {"uuid": "agent"}, id="update"),
    ],
)
def test_agent_input_rejects_a_numeric_pipe_id(model, identity):
    with pytest.raises(ValidationError, match=_REJECTION):
        model(
            name="Agent", repo_uuid=_NUMERIC_PIPE_ID, behaviors=[_BEHAVIOR], **identity
        )


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("read", ["get_ai_agents", "get_ai_agent_logs"])
@pytest.mark.parametrize("pipe_id", [_NUMERIC_PIPE_ID, f" {_NUMERIC_PIPE_ID} "])
async def test_agent_read_rejects_a_numeric_pipe_id_before_the_api(read, pipe_id):
    with pytest.raises(ValueError, match="expected the pipe uuid"):
        await getattr(_client(), read)(pipe_id)
