"""Service for AI Agent create, read, update, and delete operations."""

from __future__ import annotations

import copy
import re
import uuid
from contextlib import suppress
from typing import Any

from pipefy_sdk.exceptions import AiAgentDeactivateError
from pipefy_sdk.graphql_executor import GraphQLExecutor, PipefyGraphQLError
from pipefy_sdk.models.ai_agent import CreateAiAgentInput, UpdateAiAgentInput
from pipefy_sdk.queries.ai_agent_queries import (
    CREATE_AI_AGENT_MUTATION,
    DELETE_AI_AGENT_MUTATION,
    GET_AI_AGENT_QUERY,
    GET_AI_AGENTS_QUERY,
    TOGGLE_AI_AGENT_STATUS_MUTATION,
    UPDATE_AI_AGENT_MUTATION,
)
from pipefy_sdk.services.types import (
    AgentServiceResult,
    AiAgentGraphPayload,
    ToggleAgentStatusResult,
)
from pipefy_sdk.utils.relay import unwrap_relay_connection_nodes

_ACTION_PLACEHOLDER_LINE = re.compile(r"[ \t]*(?:%\{action:[^}]+\}[ \t]*)+")


# The value a new behavior gets for each field that a caller can clear. A
# behavior that keeps its id is updated in place, so it keeps the saved value
# of a field left out of the request.
_CLEARED_BEHAVIOR_FIELDS: dict[str, Any] = {
    "condition": {"expressions": [], "expressions_structure": []},
    "eventParams": None,
}
_CLEARED_AI_BEHAVIOR_PARAMS: dict[str, Any] = {
    "providerId": None,
    "systemProviderId": None,
    "dataSourceIds": [],
}


def fill_cleared_fields(behaviors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deep-copy behaviors and give each one that keeps its ``id`` the empty value of each field it leaves out.

    The fields are ``condition``, ``eventParams``, and ``providerId``,
    ``systemProviderId`` and ``dataSourceIds`` in ``aiBehaviorParams``. Leaving
    one out then clears it, as it does on a new behavior.
    """
    result = [copy.deepcopy(b) for b in behaviors]
    for behavior in result:
        if behavior.get("id") is None:
            continue
        for key, value in _CLEARED_BEHAVIOR_FIELDS.items():
            behavior.setdefault(key, copy.deepcopy(value))
        ai_params = (behavior.get("actionParams") or {}).get("aiBehaviorParams")
        if ai_params is None:
            continue
        for key, value in _CLEARED_AI_BEHAVIOR_PARAMS.items():
            ai_params.setdefault(key, copy.deepcopy(value))
    return result


def _drop_action_placeholder_lines(instruction: str) -> str:
    return "\n".join(
        line
        for line in instruction.split("\n")
        if not _ACTION_PLACEHOLDER_LINE.fullmatch(line)
    )


def inject_reference_ids(
    behaviors: list[dict[str, Any]],
    *,
    current_action_ids: dict[str, set[str]] | None = None,
) -> list[dict[str, Any]]:
    """Deep-copy behaviors and assign a UUID ``referenceId`` per action; append ``%{action:<uuid>}`` lines to instruction.

    Lines that hold only ``%{action:…}`` tokens are dropped first: they point at the
    ``referenceId`` values of an earlier save, which this call replaces. Tokens
    inside other text stay where they are.

    An action keeps its ``id`` only when ``current_action_ids`` lists it under the
    behavior's ``id``; the API rejects any other action id (``RECORD_NOT_SAVED``).
    Every other action ``id`` is dropped, and the action is created again.

    Args:
        behaviors: Behavior dicts with ``actionParams.aiBehaviorParams.actionsAttributes``.
        current_action_ids: Action ids per behavior id, from a current read of the agent.
    """
    result = [copy.deepcopy(b) for b in behaviors]
    known_actions = current_action_ids or {}

    for behavior in result:
        ai_params = (behavior.get("actionParams") or {}).get("aiBehaviorParams")
        if not ai_params:
            continue

        actions = ai_params.get("actionsAttributes")
        if not actions:
            continue

        kept_ids = known_actions.get(str(behavior.get("id")), set())
        placeholders: list[str] = []
        for action in actions:
            if str(action.get("id")) not in kept_ids:
                action.pop("id", None)
            ref_id = str(uuid.uuid4())
            action["referenceId"] = ref_id
            placeholders.append(f"%{{action:{ref_id}}}")

        instruction = _drop_action_placeholder_lines(ai_params.get("instruction") or "")
        separator = "\n" if instruction else ""
        ai_params["instruction"] = instruction + separator + "\n".join(placeholders)

    return result


def resolve_update_disabled_at(
    *,
    provided: str | None,
    preserve: bool,
    current: str | None,
) -> str | None:
    """Choose ``disabledAt`` for updateAiAgent.

    Prefer an explicit ``provided`` value (pass-through). When omitted, re-send
    ``current`` only if ``preserve`` is True; otherwise omit so the API can clear
    a default disabled shell (create-active configure step). Activation remains
    toggle-only — this helper never invents a clear beyond omitting the key.
    """
    if provided is not None:
        return provided
    if preserve:
        return current
    return None


def find_unknown_behavior_ids(
    *,
    sent_ids: list[str],
    current_behaviors: list[dict[str, Any]],
) -> list[str]:
    """Return the ``sent_ids`` that are not behavior ids of the agent, in order.

    ``update_agent`` rejects these ids before it sends the update.
    """
    known = {str(behavior.get("id")) for behavior in current_behaviors}
    return [behavior_id for behavior_id in sent_ids if behavior_id not in known]


def current_action_ids_by_behavior(
    *,
    current_behaviors: list[dict[str, Any]],
) -> dict[str, set[str]]:
    """Map each behavior id from a read of the agent to the ids of its actions."""
    return {
        str(behavior.get("id")): {
            str(action.get("id"))
            for action in (
                (
                    (behavior.get("actionParams") or {}).get("aiBehaviorParams") or {}
                ).get("actionsAttributes")
                or []
            )
        }
        for behavior in current_behaviors
    }


class AiAgentService:
    """Service for AI Agent CRUD via GraphQL."""

    def __init__(self, *, executor: GraphQLExecutor) -> None:
        self._executor = executor

    async def create_agent(self, agent_input: CreateAiAgentInput) -> AgentServiceResult:
        """Create an AI Agent (empty, no behaviors).

        Args:
            agent_input: Validated create input with name and repo_uuid.

        Raises:
            ValueError: When API response is missing agent.uuid.
        """
        agent_payload: dict[str, Any] = {
            "name": agent_input.name,
            "repoUuid": agent_input.repo_uuid,
        }
        if agent_input.disabled_at is not None:
            agent_payload["disabledAt"] = agent_input.disabled_at

        variables = {"agent": agent_payload}

        response = await self._executor.execute_query(
            CREATE_AI_AGENT_MUTATION, variables
        )

        agent = response.get("createAiAgent", {}).get("agent")
        if not agent or not agent.get("uuid"):
            raise ValueError(
                "Unexpected API payload: agent.uuid missing from createAiAgent response"
            )

        agent_uuid = str(agent["uuid"])
        return {
            "agent_uuid": agent_uuid,
            "message": f"AI Agent created successfully. UUID: {agent_uuid}",
            "disabled_at": agent.get("disabledAt"),
            "active": agent.get("disabledAt") is None,
        }

    async def update_agent(self, agent_input: UpdateAiAgentInput) -> AgentServiceResult:
        """Update an AI Agent with instruction and behaviors.

        An update that sends ``disabledAt`` and an active behavior is followed by a
        status toggle. After the toggle, trigger events start no runs of the disabled
        agent. After a rejected update, the agent is read again and gets the same
        toggle if it is disabled and the API left a behavior active. If that read or
        toggle fails, the caller gets only the error of the update.

        Args:
            agent_input: Validated update input with uuid, name, repo_uuid, behaviors.

        Raises:
            ValueError: When a behavior id is not on the agent (before any write),
                or when API response is missing agent.uuid.
            AiAgentDeactivateError: The update was saved but the toggle failed.
        """
        behaviors_raw = [
            b.model_dump(by_alias=True, exclude_none=True)
            for b in agent_input.behaviors
        ]
        sent_ids = [b.id for b in agent_input.behaviors if b.id is not None]
        needs_disabled_at = (
            agent_input.disabled_at is None and agent_input.preserve_disabled_at
        )
        current: AiAgentGraphPayload = {}
        if sent_ids or needs_disabled_at:
            current = await self.get_agent(agent_input.uuid)
        current_behaviors = current.get("behaviors") or []
        unknown_ids = find_unknown_behavior_ids(
            sent_ids=sent_ids, current_behaviors=current_behaviors
        )
        if unknown_ids:
            raise ValueError(
                f"Behavior id(s) {', '.join(unknown_ids)} are not on agent "
                f"{agent_input.uuid}. Read the agent with get_ai_agent and keep its "
                "behavior ids, or leave id out to create a behavior."
            )

        behaviors_with_refs = inject_reference_ids(
            fill_cleared_fields(behaviors_raw),
            current_action_ids=current_action_ids_by_behavior(
                current_behaviors=current_behaviors
            ),
        )

        raw = current.get("disabledAt")
        current_disabled_at = raw if isinstance(raw, str) else None
        disabled_at = resolve_update_disabled_at(
            provided=agent_input.disabled_at,
            preserve=agent_input.preserve_disabled_at,
            current=current_disabled_at,
        )

        agent_payload: dict[str, Any] = {
            "name": agent_input.name,
            "repoUuid": agent_input.repo_uuid,
            "instruction": agent_input.instruction or "",
            "behaviors": behaviors_with_refs,
        }
        if agent_input.data_source_ids is not None:
            agent_payload["dataSourceIds"] = agent_input.data_source_ids
        if disabled_at is not None:
            agent_payload["disabledAt"] = disabled_at

        variables = {
            "uuid": agent_input.uuid,
            "agent": agent_payload,
        }

        try:
            response = await self._executor.execute_query(
                UPDATE_AI_AGENT_MUTATION, variables
            )
        except PipefyGraphQLError:
            with suppress(Exception):
                await self._stop_runs_if_disabled(agent_input.uuid)
            raise

        agent = response.get("updateAiAgent", {}).get("agent")
        if not agent or not agent.get("uuid"):
            raise ValueError(
                "Unexpected API payload: agent.uuid missing from updateAiAgent response"
            )

        agent_uuid = str(agent["uuid"])
        if disabled_at is not None and any(b.active for b in agent_input.behaviors):
            # An active behavior starts the triggers even when the update sends disabledAt.
            try:
                await self.toggle_agent_status(agent_uuid, active=False)
            except Exception as exc:
                raise AiAgentDeactivateError(
                    agent_uuid=agent_uuid, reason=str(exc) or type(exc).__name__
                ) from exc
        return {
            "agent_uuid": agent_uuid,
            "message": f"AI Agent updated successfully. UUID: {agent_uuid}",
            "disabled_at": agent.get("disabledAt"),
            "active": agent.get("disabledAt") is None,
        }

    async def _stop_runs_if_disabled(self, agent_uuid: str) -> None:
        """Turn a disabled agent off again when a behavior still reads as active."""
        agent = await self.get_agent(agent_uuid)
        if agent.get("disabledAt") and any(
            b.get("active") for b in agent.get("behaviors") or []
        ):
            await self.toggle_agent_status(agent_uuid, active=False)

    async def toggle_agent_status(
        self, agent_uuid: str, active: bool
    ) -> ToggleAgentStatusResult:
        """Enable or disable an AI Agent.

        Args:
            agent_uuid: Agent UUID.
            active: True to activate, False to deactivate.

        Raises:
            ValueError: When the API reports failure.
        """
        variables = {"uuid": agent_uuid, "active": active}
        response = await self._executor.execute_query(
            TOGGLE_AI_AGENT_STATUS_MUTATION, variables
        )

        result = response.get("updateAiAgentStatus", {})
        if not result.get("success"):
            raise ValueError("Toggle agent status failed: API returned success=false")

        action = "activated" if active else "deactivated"
        return {
            "success": True,
            "message": f"AI Agent {action} successfully.",
        }

    async def get_agent(self, agent_uuid: str) -> AiAgentGraphPayload:
        """Load a single AI Agent by UUID.

        Args:
            agent_uuid: Agent UUID.

        Returns:
            ``aiAgent`` fields when found; empty dict when the API returns null or a non-object.
        """
        response = await self._executor.execute_query(
            GET_AI_AGENT_QUERY, {"uuid": agent_uuid}
        )
        agent = response.get("aiAgent")
        return agent if isinstance(agent, dict) else {}

    async def get_agents(self, repo_uuid: str) -> list[AiAgentGraphPayload]:
        """List AI Agents for a pipe (repo).

        Args:
            repo_uuid: Pipe UUID (`repoUuid` in the API).

        Returns:
            List of agent dicts from `aiAgents`.
        """
        response = await self._executor.execute_query(
            GET_AI_AGENTS_QUERY, {"repoUuid": repo_uuid}
        )
        return unwrap_relay_connection_nodes(response.get("aiAgents"))

    async def delete_agent(self, agent_uuid: str) -> dict[str, Any]:
        """Delete an AI Agent permanently.

        Args:
            agent_uuid: Agent UUID.

        Returns:
            Dict with `success` bool from `deleteAiAgent`.
        """
        response = await self._executor.execute_query(
            DELETE_AI_AGENT_MUTATION, {"uuid": agent_uuid}
        )
        payload = response.get("deleteAiAgent", {})
        return {"success": bool(payload.get("success"))}
