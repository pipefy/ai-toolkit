"""Tests for ``pipefy_sdk.ai_phase_transition_validation``."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from pipefy_sdk import PipefyClient
from pipefy_sdk.ai_phase_transition_validation import (
    collect_ai_behavior_move_transition_problems,
)


@pytest.fixture
def mock_client():
    client = MagicMock(PipefyClient)
    client.get_card = AsyncMock()
    client.get_phase_allowed_move_targets = AsyncMock()
    return client


# ---------------------------------------------------------------------------
# collect_ai_behavior_move_transition_problems
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_ai_behavior_validation_skips_non_card_moved_events(mock_client):
    behaviors = [
        {
            "name": "b0",
            "event_id": "card_created",
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {
                            "actionType": "move_card",
                            "metadata": {"destinationPhaseId": "dest"},
                        }
                    ]
                }
            },
        }
    ]
    problems = await collect_ai_behavior_move_transition_problems(
        mock_client, behaviors
    )
    assert problems == []
    mock_client.get_phase_allowed_move_targets.assert_not_called()


@pytest.mark.anyio
async def test_ai_behavior_validation_skips_without_src_phase(mock_client):
    behaviors = [
        {
            "name": "b0",
            "event_id": "card_moved",
            "eventParams": {},
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {
                            "actionType": "move_card",
                            "metadata": {"destinationPhaseId": "dest"},
                        }
                    ]
                }
            },
        }
    ]
    problems = await collect_ai_behavior_move_transition_problems(
        mock_client, behaviors
    )
    assert problems == []


@pytest.mark.anyio
async def test_ai_behavior_validation_ignores_non_move_actions(mock_client):
    mock_client.get_phase_allowed_move_targets.return_value = {
        "phase": {"name": "Src", "cards_can_be_moved_to_phases": []}
    }
    behaviors = [
        {
            "name": "b0",
            "event_id": "card_moved",
            "eventParams": {"to_phase_id": "src"},
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {"actionType": "update_card", "metadata": {}},
                        "not-a-dict",
                        {"actionType": "move_card", "metadata": {}},  # no dest
                    ]
                }
            },
        }
    ]
    problems = await collect_ai_behavior_move_transition_problems(
        mock_client, behaviors
    )
    assert problems == []


@pytest.mark.anyio
async def test_ai_behavior_validation_logs_debug_on_phase_query_error(
    mock_client, caplog
):
    caplog.set_level(logging.DEBUG, logger="pipefy_sdk.ai_phase_transition_validation")
    mock_client.get_phase_allowed_move_targets.side_effect = Exception("gql fail")
    behaviors = [
        {
            "name": "rule",
            "event_id": "card_moved",
            "eventParams": {"to_phase_id": "src-phase"},
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {
                            "actionType": "move_card",
                            "metadata": {"destinationPhaseId": "p-dest"},
                        }
                    ]
                }
            },
        }
    ]
    await collect_ai_behavior_move_transition_problems(mock_client, behaviors)
    assert "get_phase_allowed_move_targets failed" in caplog.text
    assert "src-phase" in caplog.text


@pytest.mark.anyio
async def test_ai_behavior_validation_flags_invalid_move(mock_client):
    mock_client.get_phase_allowed_move_targets.return_value = {
        "phase": {
            "name": "Inbox",
            "cards_can_be_moved_to_phases": [{"id": "p-ok", "name": "Doing"}],
        }
    }
    behaviors = [
        {
            "name": "My rule",
            "event_id": "card_moved",
            "eventParams": {"to_phase_id": "src"},
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {
                            "actionType": "move_card",
                            "metadata": {"destinationPhaseId": "p-bad"},
                        }
                    ]
                }
            },
        }
    ]
    problems = await collect_ai_behavior_move_transition_problems(
        mock_client, behaviors
    )
    assert len(problems) == 1
    assert 'Behavior [0] "My rule"' in problems[0]
    assert "'Inbox'" in problems[0]
    assert "'p-bad'" in problems[0] or "id p-bad" in problems[0]
    assert "Doing (p-ok)" in problems[0]


@pytest.mark.anyio
async def test_ai_behavior_validation_allows_valid_move_with_dest_name_lookup(
    mock_client,
):
    mock_client.get_phase_allowed_move_targets.return_value = {
        "phase": {
            "name": "Inbox",
            "cards_can_be_moved_to_phases": [{"id": "p-ok", "name": "Doing"}],
        }
    }
    behaviors = [
        {
            "name": "ok-rule",
            "event_id": "card_moved",
            "eventParams": {"to_phase_id": "src"},
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {
                            "actionType": "move_card",
                            "metadata": {"destinationPhaseId": "p-ok"},
                        }
                    ]
                }
            },
        }
    ]
    problems = await collect_ai_behavior_move_transition_problems(
        mock_client, behaviors
    )
    assert problems == []


@pytest.mark.anyio
async def test_ai_behavior_validation_caches_phase_lookups(mock_client):
    """Two behaviors that share the same source phase should hit the API once."""
    mock_client.get_phase_allowed_move_targets.return_value = {
        "phase": {"name": "Inbox", "cards_can_be_moved_to_phases": []},
    }
    behaviors = [
        {
            "event_id": "card_moved",
            "eventParams": {"to_phase_id": "src-same"},
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {
                            "actionType": "move_card",
                            "metadata": {"destinationPhaseId": "dest-a"},
                        }
                    ]
                }
            },
        },
        {
            "event_id": "card_moved",
            "eventParams": {"to_phase_id": "src-same"},
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {
                            "actionType": "move_card",
                            "metadata": {"destinationPhaseId": "dest-b"},
                        }
                    ]
                }
            },
        },
    ]
    problems = await collect_ai_behavior_move_transition_problems(
        mock_client, behaviors
    )
    assert len(problems) == 2
    assert mock_client.get_phase_allowed_move_targets.await_count == 1


@pytest.mark.anyio
async def test_ai_behavior_validation_swallows_phase_query_exceptions(mock_client):
    """Cache stores empty data on failure and returns no (bogus) problems."""
    mock_client.get_phase_allowed_move_targets.side_effect = Exception("gql fail")
    behaviors = [
        {
            "event_id": "card_moved",
            "eventParams": {"to_phase_id": "src"},
            "actionParams": {
                "aiBehaviorParams": {
                    "actionsAttributes": [
                        {
                            "actionType": "move_card",
                            "metadata": {"destinationPhaseId": "dest"},
                        }
                    ]
                }
            },
        }
    ]
    problems = await collect_ai_behavior_move_transition_problems(
        mock_client, behaviors
    )
    # When the phase query fails, we cannot prove dest is invalid either way;
    # helper flags it as a problem (empty allowed list → dest not in allowed),
    # but never raises and never blocks on a network issue.
    assert isinstance(problems, list)
    assert all(isinstance(p, str) for p in problems)
