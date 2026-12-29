"""MCP tools for AI Agent operations (create, read, update, delete)."""

from __future__ import annotations

from datetime import datetime, timezone

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pipefy_sdk import (
    AiAgentConfigureError,
    AiAgentDeactivateError,
    BehaviorPayload,
    CreateAiAgentInput,
    PipefyClient,
    PipefyId,
    UpdateAiAgentInput,
)
from pipefy_sdk.ai_phase_transition_validation import (
    collect_ai_behavior_move_transition_problems,
)
from pipefy_sdk.ai_pipe_validation import resolve_and_populate_field_refs
from pydantic import ValidationError

from pipefy_mcp.tools.ai_tool_helpers import (
    build_ai_tool_error,
    build_create_agent_partial_failure,
    build_create_agent_success,
    build_delete_agent_success,
    build_get_agent_success,
    build_get_agents_success,
    build_toggle_agent_status_success,
    build_update_agent_success,
    collect_pipe_ids_from_behaviors,
    enrich_behavior_error,
    fetch_pipe_validation_context,
    validate_behaviors_against_pipe,
)
from pipefy_mcp.tools.destructive_tool_guard import check_destructive_confirmation
from pipefy_mcp.tools.graphql_error_helpers import (
    enrich_permission_denied_error,
    extract_error_strings,
)
from pipefy_mcp.tools.remote_profile import REMOTE
from pipefy_mcp.tools.tool_context import get_pipefy_client
from pipefy_mcp.tools.validation_helpers import format_validation_error_message

VALIDATE_FETCH_TIMEOUT_SECONDS = 30


_RECORD_NOT_SAVED_PATTERN = "RECORD_NOT_SAVED"

_ROLLBACK_RECOVERY_NOTE = (
    "A rejected update is not rolled back. "
    "Call get_ai_agent to see what is left, fix the payload, and send the full list again."
)

_SENT_BEHAVIOR_IDS_NOTE = (
    "This update sent behavior ids from an earlier get_ai_agent read. "
    "If the agent changed after that read, call get_ai_agent again and send the "
    "full list with the ids it returns."
)

_PAYLOAD_OK_SUFFIX = (
    "\n\nNote: Pre-flight found no field, phase, relation, or actionType problems. "
    "RECORD_NOT_SAVED does not name the cause. "
    "The same message covers an unknown event_id, "
    "a human_validation action without emails and title, "
    "and other payload errors. "
    "Rule those out before you conclude the pipe does not support AI agent behaviors. "
    + _ROLLBACK_RECOVERY_NOTE
)


def _extract_pipe_id_from_behaviors(behaviors: list[dict]) -> str | None:
    """Best-effort extraction of a numeric pipe ID from behavior metadata.

    Looks for ``metadata.pipeId`` in the first action that has one.
    Returns ``None`` when no pipe ID can be found.
    """
    for b in behaviors:
        if not isinstance(b, dict):
            continue
        try:
            payload = BehaviorPayload.model_validate(b)
        except ValidationError:
            continue
        abp = (
            payload.action_params.ai_behavior_params if payload.action_params else None
        )
        if abp is None:
            continue
        for a in abp.actions_attributes or []:
            metadata = a.metadata
            pid = metadata.pipe_id if metadata else None
            if pid:
                return str(pid)
    return None


class AiAgentTools:
    """Declares MCP tools for AI Agent CRUD and status."""

    @staticmethod
    def register(mcp: MCPServer) -> None:
        """Register AI Agent tools on the MCP server."""

        def error_payload_from_exception(exc: BaseException) -> dict:
            msgs = extract_error_strings(exc)
            text = "; ".join(msgs) if msgs else str(exc)
            return build_ai_tool_error(text)

        def deactivate_failure_payload(exc: AiAgentDeactivateError) -> dict:
            """Failure without behavior hints, because the API accepted the behaviors."""
            return {**build_ai_tool_error(str(exc)), "agent_uuid": exc.agent_uuid}

        async def _enrich_with_validation(
            exc: BaseException, behaviors: list[dict], client: PipefyClient
        ) -> str:
            """Enrich an error with validation context for RECORD_NOT_SAVED.

            When the error matches RECORD_NOT_SAVED, runs
            ``validate_behaviors_against_pipe``. Problems found are appended.
            When none are found, a note says RECORD_NOT_SAVED does not name
            the cause. Falls back to standard enrichment when validation
            cannot run or for non-RECORD_NOT_SAVED errors.
            """
            enriched = enrich_behavior_error(exc, behaviors)

            if _RECORD_NOT_SAVED_PATTERN not in str(exc):
                return enriched

            pipe_id = _extract_pipe_id_from_behaviors(behaviors)
            if not pipe_id:
                return enriched

            try:
                (
                    field_ids,
                    phase_ids,
                    related_pipe_ids,
                    pipe_event_ids,
                    _fetch_warnings,
                ) = await fetch_pipe_validation_context(
                    client,
                    pipe_id,
                    timeout=VALIDATE_FETCH_TIMEOUT_SECONDS,
                )

                problems, _ = validate_behaviors_against_pipe(
                    behaviors,
                    pipe_id=pipe_id,
                    pipe_field_ids=field_ids,
                    pipe_phase_ids=phase_ids,
                    related_pipe_ids=related_pipe_ids,
                    pipe_event_ids=pipe_event_ids,
                    unknown_action_types="error",
                )
                transition_problems = (
                    await collect_ai_behavior_move_transition_problems(
                        client, behaviors
                    )
                )
                all_problems = [*problems, *transition_problems]

                if not all_problems:
                    return enriched + _PAYLOAD_OK_SUFFIX
                return (
                    enriched
                    + "\n\nValidation found problems:\n"
                    + "\n".join(f"  - {p}" for p in all_problems)
                    + "\n\n"
                    + _ROLLBACK_RECOVERY_NOTE
                )
            except Exception:  # noqa: BLE001
                return enriched

        async def _describe_update_error(
            exc: BaseException,
            agent_input: CreateAiAgentInput | UpdateAiAgentInput,
            client: PipefyClient,
        ) -> str:
            """Error text for a failed ``updateAiAgent``, with permission and validation hints."""
            raw = [b.model_dump(by_alias=True) for b in agent_input.behaviors]
            try:
                resolved = await resolve_and_populate_field_refs(
                    client, raw, repo_uuid=agent_input.repo_uuid
                )
            except Exception:  # noqa: BLE001
                resolved = raw
            pipe_ids = collect_pipe_ids_from_behaviors(resolved)
            perm_msg = await enrich_permission_denied_error(exc, pipe_ids, client)
            error_text = await _enrich_with_validation(exc, resolved, client)
            return f"{perm_msg}\n{error_text}" if perm_msg else error_text

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False),
            meta=REMOTE,
        )
        async def create_ai_agent(
            ctx: Context,
            name: str,
            repo_uuid: str,
            instruction: str,
            behaviors: list[dict],
            data_source_ids: list[str] | None = None,
            active: bool = True,
        ) -> dict:
            """Create an AI Agent and configure it in one call (GraphQL create + update).

            Requires a non-empty instruction and 1–5 behaviors. Instruction maps to the agent's
            Description field in the Pipefy UI (agent-level purpose). Each behavior's prompt/instruction
            lives in ``actionParams.aiBehaviorParams.instruction`` when sent to the API.

            Each behavior must also include ``actionParams.aiBehaviorParams.actionsAttributes`` with
            at least one action; otherwise the API rejects the update.

            Active lifecycle: default ``active=True`` creates an enabled agent. The chained
            configure update omits ``disabledAt`` so the API clears its default disabled shell.
            Pass ``active=False`` to create inactive (sets ``disabled_at`` on create and the
            chained update so the second step does not revive). Confirm status from the
            response ``disabled_at`` / ``active`` fields - no extra get required. To change
            status later, use ``toggle_ai_agent_status`` (not ``update_ai_agent``). An agent
            with no active behavior is disabled by the API regardless of this flag
            (``BehaviorInput.active`` defaults to true).

            Discovery workflow (call these tools first):
              1. ``get_pipe(pipe_id)`` → obtain ``uuid`` (use as ``repo_uuid``) and phase IDs.
              2. ``get_automation_events(pipe_id)`` → pick a valid ``event_id`` for the behavior
                 (e.g. ``card_created``, ``card_moved``, ``field_updated``).
              3. ``get_automation_actions(pipe_id)`` → find available ``actionType`` values.

            Behavior dict example::

              {
                "name": "When card is created: classify request",
                "event_id": "card_created",
                "actionParams": {
                  "aiBehaviorParams": {
                    "instruction": "Read %{field:<input_internal_id>} and fill the category.",
                    "actionsAttributes": [
                      {
                        "name": "Update category",
                        "actionType": "update_card",
                        "metadata": {
                          "pipeId": "<pipe_id>",
                          "fieldsAttributes": [
                            {"fieldId": "<output_field_id>", "inputMode": "fill_with_ai", "value": ""}
                          ]
                        }
                      }
                    ]
                  }
                }
              }

            Input vs output fields:
              - ``inputMode: "fill_with_ai"`` marks **output** fields the model writes.
              - ``inputMode: "copy_from"`` copies the field that ``value`` names as
                ``%{field:<internal_id>}``. When the behavior ``instruction`` names other
                fields, prefer ``fill_with_ai``. If you keep ``copy_from``, name its source
                field in the instruction too. The copy can fail without it, and in some runs
                even with it, while the run reports success.
              - **Input** field references (``%{field:<internal_id>}`` in
                ``aiBehaviorParams.instruction``, auto-populated into ``referencedFieldIds`` on
                create/update) are needed **only when** the model must read card field values.
                They are not required for every ``fill_with_ai`` (e.g. instruction-only fills,
                OCR/attachment, or knowledge-base context). When card inputs are needed and
                omitted, ``card.fields`` arrives empty at trigger time and the model may
                hallucinate. A wrong **numeric** input id is accepted silently (validate and
                create/update) and becomes a dead ``referencedFieldId``; a wrong **slug**
                never resolves and is dropped by the digits-only extractor (unresolved
                token). Either way ``card.fields`` stays empty (same hallucination);
                confirm the id with ``get_start_form_fields`` / ``get_phase_fields``.
                Dotted connected-pipe refs
                (``%{field:<parent>.<child>}``) are not forwarded at runtime; to read a
                connected card field, use a field on the current pipe.

            Known ``actionType`` values and their required ``metadata``:
              - ``move_card`` → ``{"destinationPhaseId": "<phase_id>"}``
              - ``update_card`` → ``{"pipeId": "<pipe_id>", "fieldsAttributes": [{"fieldId": "...", "inputMode": "fill_with_ai", "value": ""}]}``
              - ``create_card`` → ``{"pipeId": "<pipe_id>", "fieldsAttributes": [...]}``
              - ``create_connected_card`` → ``{"pipeId": "<pipe_id>", "fieldsAttributes": [...]}``
                Requires a pipe relation between source and destination pipes
                (verify with ``get_pipe_relations``).
              - ``create_table_record`` → ``{"tableId": "<table_id>", "fieldsAttributes": [{"fieldId": "...", "inputMode": "...", ...}, ...]}``
                (``pipeId`` not required; field IDs belong to the table.)
              - ``send_email_template`` → ``{"emailTemplateId": "<template_id>"}``;
                optional ``allowTemplateModifications`` (boolean).
              - ``human_validation`` → ``{"emails": ["<email>"], "title": "<task title>"}``
                (either key alone is accepted; empty metadata is rejected).
              - ``mcp_tool`` → ``{"mcpServerId": "<server_id>", "toolName": "<tool>", "toolInputs": [...]}``
                (each input has ``name`` and ``source``: ``fixed_value`` with ``value``, or
                ``card_field`` with ``fieldId``).

            Optional ``actionParams.aiBehaviorParams.capabilitiesAttributes`` — a list of
            capability entries, each exactly ``{"capabilityType": "<type>", "enabled": true|false}``
            (legacy string lists / ``{"type": ...}`` / extra keys are rejected). Common types:
            ``advanced_ocr`` (product name IDP / Intelligent Document Processing),
            ``math_operations`` (Calculations & Analysis), ``web_search``, ``web_scraping``,
            ``max_effort``; unknown types pass through — the API validates the enum and
            entitlement on write (a capability may require organization-level enablement).

            Optional ``actionParams.aiBehaviorParams.providerId`` / ``systemProviderId`` select the
            behavior's LLM provider; set at most one. Discover IDs with ``get_llm_providers``
            (``providerId`` for a custom/byom provider, ``systemProviderId`` for a
            Pipefy-managed/system one).

            Optional ``eventParams`` per behavior (filters when the trigger fires):
              - ``card_moved`` → ``{"to_phase_id": "<phase_id>"}``: the phase the card enters.
              - ``field_updated`` → ``{"triggerFieldIds": ["<field_id>"]}``: the fields whose change fires it.
              - ``sla_based`` → ``{"kindOfSla": "Late"}``, or ``Expired``, or ``Overdue``.
              - ``card_left_phase`` → ``{"fromPhaseId": "<phase_id>"}``: the phase the card leaves.
              - ``card_inbox_received_email`` → ``{"inPhaseId": "<phase_id>"}``.
              - ``all_children_in_phase`` → ``{"to_phase_id": "<phase_id>"}``: a phase of
                the agent's pipe.
              - ``http_response_received`` → ``{"triggerAutomationId": "<automation_id>"}``: the
                traditional automation that sends the HTTP request.
              - ``card_created`` and ``manually_triggered`` take no ``eventParams``.
            ``scheduler`` is in the ``get_automation_events`` catalog, but AI agents do not
            accept it. The tool rejects it before any API call.

            Behavior keys accept both ``snake_case`` (``event_id``, ``event_params``,
            ``action_params``) and ``camelCase`` (``eventId``, ``eventParams``, ``actionParams``).
            The canonical wire format is camelCase. ``eventParams`` keys also accept the
            snake_case names that ``get_automation_events`` lists (``from_phase_id``,
            ``kind_of_sla``).

            Important constraints:
              - **Full-replace save**: the API replaces the entire behaviors list on every call.
                Always send the complete set (1–5). Omitting a behavior deletes it.
              - **``update_card`` vs ``update_card_field``**: use ``update_card``; the API does
                not accept ``update_card_field`` as an actionType for AI behaviors.
              - **``metadata: {}`` is never valid** for known action types — it causes
                ``RECORD_NOT_SAVED``. Always include the required keys.
              - Behavior ``instruction``: the Pipefy AI Agent UI renders chip tokens only
                for the ``%{field:<internal_id>}`` / ``%{action:<uuid>}`` namespaces. A slug
                in ``%{field:<slug>}`` is rewritten to its internal id, and it must be a field
                of the agent's own pipe (``repo_uuid``), not of the action's pipe. The tool
                normalizes all of these aliases to the canonical form before the API call:
                ``{field:X}`` / ``{action:<uuid>}`` / ``%{<digits>}`` / ``{<digits>}`` —
                the last two are the ``create_ai_automation`` syntax which the UI does **not**
                render as chips, so we promote them to ``%{field:<digits>}``. ``%{action:<uuid>}``
                lines are appended per action automatically; do not set ``referenceId`` manually.
            - **Template params:** per behavior you may pass ``template_params`` (or ``placeholders``)
                with string values and use ``{{name}}`` in any string (instruction, metadata IDs, etc.).
                Optionally set ``instruction_template`` instead of ``actionParams.aiBehaviorParams.instruction``
                — the tool interpolates and writes the final instruction before calling the API.

            Args:
                name: Agent display name.
                repo_uuid: UUID of the pipe (from ``get_pipe``), not the numeric pipe ID.
                    Discover via: ``search_pipes`` then ``get_pipe(pipe_id).uuid``.
                instruction: Agent-level purpose (Pipefy UI "Description"; API ``instruction``).
                behaviors: 1–5 behavior dicts. Each requires ``name``, ``event_id``, and
                    ``actionParams.aiBehaviorParams`` with a non-empty ``actionsAttributes`` list.
                    Optional: ``eventParams`` to filter event triggers (e.g. ``triggerFieldIds``, ``to_phase_id``).
                    Optional: ``template_params`` / ``placeholders``, ``instruction_template``.
                    See example above for the full shape.
                    Discover via: ``get_automation_events(pipe_id)`` for ``event_id`` and
                    ``get_phase_fields(phase_id)`` for ``triggerFieldIds`` / ``destinationPhaseId``.
                data_source_ids: Optional knowledge-source IDs (same as ``update_ai_agent``).
                active: When True (default), create enabled. When False, create inactive by
                    setting ``disabled_at`` (ISO-8601 UTC) on create and the chained update.
            """
            client = get_pipefy_client(ctx)
            await ctx.debug(
                f"create_ai_agent: name={name}, repo_uuid={repo_uuid}, "
                f"instruction_len={len(instruction)}, behaviors_count={len(behaviors)}, "
                f"data_source_ids={data_source_ids!r}, active={active}"
            )
            if not name or not name.strip():
                return build_ai_tool_error("name must not be blank")
            if not repo_uuid or not repo_uuid.strip():
                return build_ai_tool_error("repo_uuid must not be blank")
            if not instruction or not instruction.strip():
                return build_ai_tool_error("instruction must not be blank")
            disabled_at = None if active else datetime.now(timezone.utc).isoformat()
            try:
                validated = CreateAiAgentInput(
                    name=name,
                    repo_uuid=repo_uuid,
                    instruction=instruction,
                    behaviors=behaviors,
                    data_source_ids=data_source_ids or [],
                    disabled_at=disabled_at,
                )
            except ValidationError as exc:
                return build_ai_tool_error(format_validation_error_message(exc))

            try:
                result = await client.create_ai_agent(validated)
            except AiAgentConfigureError as exc:
                return build_create_agent_partial_failure(
                    agent_uuid=exc.agent_uuid,
                    error=await _describe_update_error(
                        exc.__cause__ or exc, validated, client
                    ),
                    disabled_at=exc.disabled_at,
                )
            except AiAgentDeactivateError as exc:
                return deactivate_failure_payload(exc)
            except Exception as exc:  # noqa: BLE001
                behavior_dicts = [
                    b.model_dump(by_alias=True, exclude_none=True)
                    for b in validated.behaviors
                ]
                pipe_ids = collect_pipe_ids_from_behaviors(behavior_dicts)
                perm_msg = await enrich_permission_denied_error(exc, pipe_ids, client)
                error_text = enrich_behavior_error(exc, behavior_dicts)
                if perm_msg:
                    error_text = f"{perm_msg}\n{error_text}"
                return build_ai_tool_error(error_text)

            return build_create_agent_success(
                agent_uuid=result["agent_uuid"],
                message=result["message"],
                disabled_at=result.get("disabled_at"),
            )

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False),
            meta=REMOTE,
        )
        async def update_ai_agent(
            ctx: Context,
            uuid: str,
            name: str,
            repo_uuid: str,
            instruction: str,
            behaviors: list[dict],
            data_source_ids: list[str] | None = None,
            disabled_at: str | None = None,
        ) -> dict:
            """Update an AI Agent: replaces the entire config.

            Always send the **complete** behaviors list (1–5). Omitting a behavior deletes it.
            Each behavior must include ``actionParams.aiBehaviorParams.actionsAttributes`` with at least
            one action (same constraint and shape as ``create_ai_agent`` — see its docstring for the
            full behavior dict example, discovery workflow, and constraints).

            Active lifecycle: a routine update does not intentionally reactivate or deactivate the
            agent. Pass ``disabled_at`` from a prior ``get_ai_agent`` (agent ``disabledAt``) to
            preserve without an extra read; when omitted, the SDK re-reads and re-sends. Use
            ``toggle_ai_agent_status`` to activate or deactivate. Confirm status from the response
            ``disabled_at`` / ``active`` fields. An agent with no active behavior is disabled by the
            API regardless of preserve (``BehaviorInput.active`` defaults to true).

            After a status toggle turns an agent off, ``get_ai_agent`` returns ``active: false`` on
            each behavior. It does not show which behaviors run after activation. When you add or
            change a behavior on a disabled agent, set ``active: true`` on each behavior that must
            run after activation.

            To modify an existing agent: call ``get_ai_agent`` first, edit the returned config,
            and send the full payload back. Keep each behavior's ``id`` from ``get_ai_agent`` to
            update that behavior in place; leave ``id`` out to create a behavior. A behavior whose id
            is not in the list is deleted. An ``id`` that is not on the agent is rejected before any
            change. An action keeps its ``id`` while the agent still has it under that behavior;
            the SDK drops every other action ``id``. To copy a behavior or an action, leave ``id``
            out on the copy: one ``id`` on two behaviors, or on two actions of one behavior, is
            rejected. On a behavior that keeps its ``id``, leave out ``condition``,
            ``eventParams``, or ``providerId``, ``systemProviderId`` or ``dataSourceIds`` in
            ``aiBehaviorParams`` to clear it. On every update the SDK replaces each action's
            ``referenceId`` and the ``%{action:<uuid>}`` lines in each behavior instruction, so the
            read-back config can be sent as is (same as create flow).

            A rejected save is not rolled back. The API removes the behaviors that are not in the list
            before it saves the new list, so a failed update can delete them. Keep the
            ``get_ai_agent`` result, and after a failure read the agent again and resend the full list.

            Instruction token aliases are normalized before the API call (same rules as
            ``create_ai_agent``): ``{field:X}`` / ``{action:<uuid>}`` / ``%{<digits>}`` /
            ``{<digits>}`` are rewritten to ``%{field:<internal_id>}`` so the Pipefy UI
            renders chip tokens correctly.

            Known ``actionType`` values and their required ``metadata`` (same as ``create_ai_agent``):
              - ``move_card`` → ``{"destinationPhaseId": "<phase_id>"}``
              - ``update_card`` → ``{"pipeId": "<pipe_id>", "fieldsAttributes": [{"fieldId": "...", "inputMode": "fill_with_ai", "value": ""}]}``
              - ``create_card`` → ``{"pipeId": "<pipe_id>", "fieldsAttributes": [...]}``
              - ``create_connected_card`` → ``{"pipeId": "<pipe_id>", "fieldsAttributes": [...]}``
                (requires a pipe relation — verify with ``get_pipe_relations``).
              - ``create_table_record`` → ``{"tableId": "<table_id>", "fieldsAttributes": [...]}``
                (``pipeId`` not required; field IDs belong to the table.)
              - ``send_email_template`` → ``{"emailTemplateId": "<template_id>"}``;
                optional ``allowTemplateModifications`` (boolean).
              - ``human_validation`` → ``{"emails": ["<email>"], "title": "<task title>"}``
                (either key alone is accepted; empty metadata is rejected).
              - ``mcp_tool`` → ``{"mcpServerId": "<server_id>", "toolName": "<tool>", "toolInputs": [...]}``
                (each input has ``name`` and ``source``: ``fixed_value`` with ``value``, or
                ``card_field`` with ``fieldId``).

            ``fill_with_ai`` marks output fields; declare input ``%{field:<internal_id>}`` tokens
            in the behavior ``instruction`` only when the model must read card fields (see
            ``create_ai_agent`` for the full input vs output note). A wrong **numeric** input
            id is accepted silently and becomes a dead ``referencedFieldId``; a wrong
            **slug** never resolves and is dropped by the digits-only extractor
            (unresolved token). Either way ``card.fields`` stays empty (same
            hallucination); confirm ids with ``get_start_form_fields`` /
            ``get_phase_fields``. Dotted connected-pipe refs (``%{field:<parent>.<child>}``)
            are not forwarded at runtime; use a field on the current pipe instead.

            ``inputMode: "copy_from"`` copies the field that ``value`` names as
            ``%{field:<internal_id>}``. When the behavior ``instruction`` names other
            fields, prefer ``fill_with_ai``. If you keep ``copy_from``, name its source
            field in the instruction too. The copy can fail without it, and in some runs
            even with it, while the run reports success.

            Optional ``capabilitiesAttributes`` / ``providerId`` / ``systemProviderId`` inside
            ``actionParams.aiBehaviorParams`` — same rules as ``create_ai_agent``; see its
            docstring.

            Args:
                uuid: UUID of the agent to update.
                    Discover via: ``get_ai_agents(repo_uuid)[].uuid``.
                name: Agent display name.
                repo_uuid: UUID of the pipe (from ``get_pipe``).
                    Discover via: ``search_pipes`` then ``get_pipe(pipe_id).uuid``.
                instruction: Agent-level purpose (Pipefy UI "Description"; API ``instruction``).
                behaviors: 1–5 behavior dicts. Same shape as ``create_ai_agent``: each needs ``name``,
                    ``event_id``, and ``actionParams.aiBehaviorParams.actionsAttributes``.
                    Accepts both ``snake_case`` and ``camelCase`` keys.
                    Optional: ``template_params`` / ``placeholders`` and ``instruction_template``
                    (same interpolation as ``create_ai_agent``).
                    Discover via: ``get_automation_events(pipe_id)`` and ``get_phase_fields(phase_id)``.
                data_source_ids: Optional list of data source IDs. Omit to keep the agent's current
                    knowledge bases; pass ``[]`` to detach them all.
                disabled_at: Optional ISO-8601 ``disabledAt`` from ``get_ai_agent``. Pass through to
                    skip the preserve re-read and avoid a toggle race. Omit to let the SDK preserve.
            """
            client = get_pipefy_client(ctx)
            await ctx.debug(
                f"update_ai_agent: uuid={uuid}, behaviors_count={len(behaviors)}"
            )
            if not uuid or not uuid.strip():
                return build_ai_tool_error("uuid must not be blank")
            if not name or not name.strip():
                return build_ai_tool_error("name must not be blank")
            if not repo_uuid or not repo_uuid.strip():
                return build_ai_tool_error("repo_uuid must not be blank")
            try:
                validated = UpdateAiAgentInput(
                    uuid=uuid,
                    name=name,
                    repo_uuid=repo_uuid,
                    instruction=instruction,
                    behaviors=behaviors,
                    data_source_ids=data_source_ids,
                    disabled_at=disabled_at,
                )
            except ValidationError as exc:
                return build_ai_tool_error(format_validation_error_message(exc))

            try:
                result = await client.update_ai_agent(validated)
            except AiAgentDeactivateError as exc:
                return deactivate_failure_payload(exc)
            except Exception as exc:  # noqa: BLE001
                error_text = await _describe_update_error(exc, validated, client)
                if any(b.id is not None for b in validated.behaviors):
                    error_text += "\n\n" + _SENT_BEHAVIOR_IDS_NOTE
                return build_ai_tool_error(error_text)

            return build_update_agent_success(
                agent_uuid=result["agent_uuid"],
                message=result["message"],
                disabled_at=result.get("disabled_at"),
            )

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False),
            meta=REMOTE,
        )
        async def toggle_ai_agent_status(
            ctx: Context,
            uuid: str,
            active: bool,
        ) -> dict:
            """Enable or disable an AI Agent (explicit activation path).

            Set active=true to activate or active=false to deactivate.
            Does not require resending the agent configuration.
            Use this tool to change active status; ``update_ai_agent`` preserves
            disabled state and is not the activation path (an update whose behaviors
            all carry ``active: false`` can still deactivate via the API).

            Args:
                uuid: UUID of the agent to enable/disable.
                active: True to activate, False to deactivate.
            """
            client = get_pipefy_client(ctx)
            await ctx.debug(f"toggle_ai_agent_status: uuid={uuid}, active={active}")
            agent_uuid = uuid.strip()
            if not agent_uuid:
                return build_ai_tool_error("uuid must not be blank")

            try:
                result = await client.toggle_ai_agent_status(
                    agent_uuid=agent_uuid, active=active
                )
            except Exception as exc:  # noqa: BLE001
                return error_payload_from_exception(exc)

            return build_toggle_agent_status_success(message=result["message"])

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=True),
            meta=REMOTE,
        )
        async def get_ai_agent(ctx: Context, uuid: str) -> dict:
            """Get an AI Agent by UUID with full behavior configuration.

            Returns the complete agent config including, per behavior: ``eventParams``
            (trigger filters like ``to_phase_id``, ``triggerFieldIds``),
            ``actionParams.aiBehaviorParams`` with ``instruction``, ``actionsAttributes``
            (each with ``actionType``, ``metadata``, ``referenceId``), ``referencedFieldIds``,
            and ``dataSourceIds``.

            The response is complete enough to re-send via ``update_ai_agent`` (clone/modify
            workflow). Use ``get_pipe`` to find the pipe's ``uuid`` field, then ``get_ai_agents``
            to list agents and obtain UUIDs.

            Args:
                uuid: Agent UUID.
            """
            client = get_pipefy_client(ctx)
            agent_uuid = uuid.strip()
            await ctx.debug(f"get_ai_agent: uuid={agent_uuid}")
            if not agent_uuid:
                return build_ai_tool_error("uuid must not be blank")
            try:
                agent = await client.get_ai_agent(agent_uuid)
            except Exception as exc:  # noqa: BLE001
                return error_payload_from_exception(exc)
            if not agent:
                return build_ai_tool_error(f"AI Agent not found: {agent_uuid}")
            return build_get_agent_success(agent)

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=True),
            meta=REMOTE,
        )
        async def get_ai_agents(ctx: Context, repo_uuid: str) -> dict:
            """List all AI Agents for a pipe. Use before creating an agent to avoid duplicates.

            Args:
                repo_uuid: UUID of the pipe.
            """
            client = get_pipefy_client(ctx)
            pipe_uuid = repo_uuid.strip()
            await ctx.debug(f"get_ai_agents: repo_uuid={pipe_uuid}")
            if not pipe_uuid:
                return build_ai_tool_error("repo_uuid must not be blank")
            try:
                agents = await client.get_ai_agents(pipe_uuid)
            except Exception as exc:  # noqa: BLE001
                return error_payload_from_exception(exc)
            return build_get_agents_success(agents)

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True),
            meta=REMOTE,
        )
        async def delete_ai_agent(
            ctx: Context,
            uuid: str,
            confirm: bool = False,
            confirmation_token: str | None = None,
        ) -> dict:
            """Delete an AI Agent permanently. This action is irreversible.

            Two-step operation: preview with ``confirm=False`` (default), then echo
            ``confirmation_token`` from the preview on step 2.

            Args:
                uuid: Agent UUID.
                confirm: Set to True with the preview token to execute the deletion (step 2).
                confirmation_token: Token from the preview response.
            """
            client = get_pipefy_client(ctx)
            agent_uuid = uuid.strip()
            await ctx.debug(f"delete_ai_agent: uuid={agent_uuid}")
            if not agent_uuid:
                return build_ai_tool_error("uuid must not be blank")

            guard = await check_destructive_confirmation(
                ctx,
                confirm=confirm,
                resource_descriptor=f"AI agent (UUID: {agent_uuid})",
                resource_identity={"uuid": agent_uuid},
                tool_name="delete_ai_agent",
                confirmation_token=confirmation_token,
            )
            if guard is not None:
                return guard

            try:
                result = await client.delete_ai_agent(agent_uuid)
            except Exception as exc:  # noqa: BLE001
                return error_payload_from_exception(exc)
            if not result.get("success"):
                return build_ai_tool_error(
                    "delete_ai_agent failed: API returned success=false"
                )
            return build_delete_agent_success(
                message=f"AI Agent deleted successfully. UUID: {agent_uuid}",
            )

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False),
            meta=REMOTE,
        )
        async def validate_ai_agent_behaviors(
            ctx: Context,
            pipe_id: PipefyId,
            behaviors: list[dict],
            strict_unknown_action_types: bool = True,
            data_source_ids: list[str] | None = None,
        ) -> dict:
            """Dry-run validation of AI Agent behaviors against a pipe's fields, phases, and relations.

            Call **before** ``create_ai_agent`` / ``update_ai_agent`` to catch problems early
            (invalid fieldIds, missing phase IDs, absent pipe relations for ``create_connected_card``).

            Known ``actionType`` values for pipe-context checks are:
            ``move_card``, ``update_card``, ``create_card``, ``create_connected_card``,
            ``create_table_record``, and ``send_email_template``.
            For ``move_card`` with trigger ``card_moved`` and ``eventParams.to_phase_id``,
            the tool also checks that ``destinationPhaseId`` is allowed from that phase
            (``cards_can_be_moved_to_phases``).
            For ``all_children_in_phase``, ``eventParams.to_phase_id`` must be a phase
            of this pipe.
            For ``create_table_record``, ``fieldsAttributes`` hold **table** field IDs — they are not
            validated against the source pipe; the tool adds a **warning** to verify IDs with
            ``get_table`` / ``get_table_record`` instead. ``send_email_template`` does not run
            pipe field-ID checks on its metadata.

            Runs Pydantic model validation (same as the mutation tools) plus cross-references
            against live pipe data. Does not persist anything. Model validation rejects
            malformed ``capabilitiesAttributes`` entries (each must be
            ``{"capabilityType": "<type>", "enabled": true|false}``), a behavior that sets
            both ``providerId`` and ``systemProviderId``, and ``event_id`` ``scheduler``,
            which AI agents do not accept. ``capabilityType`` values are not
            checked against a known-enum set — any value passes through and the API validates
            the enum on write (capabilities may also require organization-level enablement).

            Field IDs are matched against start-form fields and phase fields (via
            ``get_phase_fields`` per phase), accepting both slug ``id`` and numeric
            ``internal_id``. Slug resolution (``%{field:<slug>}`` → ``%{field:<internal_id>}``)
            and ``referencedFieldIds`` population still happen only in ``create_ai_agent`` /
            ``update_ai_agent``.

            Response fields:
              - ``success``: the tool finished without an unexpected failure (same idea as other
                read tools); ``False`` only when returning a generic tool error (e.g. blank
                ``pipe_id``, or pipe fetch failed).
              - ``valid``: ``True`` only when ``problems`` is empty (no blocking issues).
              - ``warnings``: non-blocking notices (e.g. unknown ``actionType`` when
                ``strict_unknown_action_types`` is ``False``, or relations could not be loaded).
              - ``problems``, ``message``: blocking issues and a short summary.

            Example shapes::

              {"success": true, "valid": true, "problems": [], "warnings": [], "message": "..."}
              {"success": true, "valid": false, "problems": ["..."], "warnings": [], "message": "..."}
              {"success": true, "valid": true, "problems": [], "warnings": ["..."], "message": "..."}

            Args:
                pipe_id: Numeric pipe ID (used to fetch fields, phases, and relations).
                    Discover via: ``search_pipes`` or ``get_organization``.
                behaviors: 1–5 behavior dicts (same shape as ``create_ai_agent``). Each must
                    include ``name``, ``event_id`` (or ``eventId``), and ``actionParams`` with
                    ``aiBehaviorParams`` (``instruction`` + ``actionsAttributes``).
                    Discover via: ``get_automation_events(pipe_id)`` for ``event_id`` and
                    ``get_start_form_fields(pipe_id)`` / ``get_phase_fields(phase_id)`` for
                    ``fieldId`` values (slug or ``internal_id``).
                strict_unknown_action_types: When ``True`` (default), unknown ``actionType`` values
                    are reported in ``problems``. When ``False``, they appear in ``warnings`` only.
                data_source_ids: Optional agent-level knowledge base IDs to attach. These are
                    unioned with each behavior's ``actionParams.aiBehaviorParams.dataSourceIds``
                    and checked against the pipe's knowledge bases (via ``get_ai_knowledge_bases``);
                    unknown IDs produce **warnings** only (``valid`` stays true). If the knowledge
                    base list cannot be read, a single warning is added and the membership check is
                    skipped. Discover valid IDs via ``get_ai_knowledge_bases(pipe_uuid)``.
            """
            client = get_pipefy_client(ctx)
            pid = str(pipe_id).strip()
            await ctx.debug(
                f"validate_ai_agent_behaviors: pipe_id={pid}, "
                f"behaviors_count={len(behaviors)}"
            )
            if not pid:
                return build_ai_tool_error("pipe_id must not be blank")

            result = await client.validate_ai_agent_behaviors(
                pid,
                behaviors,
                strict_unknown_action_types=strict_unknown_action_types,
                data_source_ids=data_source_ids,
            )
            if not result.get("success"):
                probs = result.get("problems") or []
                detail = str(probs[0]) if probs else result.get("message")
                return build_ai_tool_error(
                    str(detail or result.get("error") or "validation failed")
                )
            await ctx.debug(
                f"validate_ai_agent_behaviors: valid={result.get('valid')}, "
                f"problems={len(result.get('problems') or [])}, "
                f"warnings={len(result.get('warnings') or [])}"
            )
            return result
