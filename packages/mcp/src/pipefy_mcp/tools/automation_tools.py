"""MCP tools for traditional Pipefy automations (trigger/action rules)."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pipefy_sdk import (
    AUTOMATIONS_LIST_MAX_PAGE_SIZE,
    SIMULATION_DEFAULT_WAIT_SECONDS,
    SIMULATION_MAX_WAIT_SECONDS,
    AutomationConditionInput,
    CreateSendTaskAutomationInput,
    PipefyId,
)
from pipefy_sdk.automation_preflight import AutomationPreflightError
from pydantic import Field, ValidationError

from pipefy_mcp.core.tool_error_envelope import tool_error_message
from pipefy_mcp.tools.automation_list_filters import (
    missing_list_scope_error,
    parse_automation_list_filters,
)
from pipefy_mcp.tools.automation_tool_helpers import (
    build_automation_error_payload,
    build_automation_mutation_success_payload,
    build_automation_read_success_payload,
    build_automation_simulation_read_payload,
    build_automation_simulation_success_payload,
    build_automations_listed_message,
    handle_automation_tool_graphql_error,
)
from pipefy_mcp.tools.destructive_tool_guard import check_destructive_confirmation
from pipefy_mcp.tools.graphql_error_helpers import enrich_permission_denied_error
from pipefy_mcp.tools.pagination_helpers import (
    build_pagination_info,
    validate_page_size,
)
from pipefy_mcp.tools.remote_profile import REMOTE
from pipefy_mcp.tools.tool_context import get_pipefy_client
from pipefy_mcp.tools.validation_helpers import (
    format_validation_error_message,
    mutation_error_if_not_optional_dict,
    validate_optional_tool_id,
    validate_optional_tool_id_list,
    validate_tool_id,
)


def _normalize_simulation_action_id(value: str | int) -> str | None:
    """Normalize simulation ``action_id`` (enum string such as ``generate_with_ai``, or positive int)."""
    if isinstance(value, int):
        return str(value) if value > 0 else None
    if isinstance(value, str):
        s = value.strip()
        return s if s else None
    return None


def _parse_condition_arg(
    condition: dict[str, Any] | None,
) -> tuple[AutomationConditionInput | None, dict[str, Any] | None]:
    """Parse a raw ``condition`` dict into the typed model at the tool boundary.

    Returns ``(model, None)`` on success (``(None, None)`` when omitted) or
    ``(None, error_payload)`` when the shape is invalid.
    """
    if condition is None:
        return None, None
    try:
        parsed = AutomationConditionInput.model_validate(condition)
    except ValidationError as exc:
        return None, build_automation_error_payload(
            f"Invalid 'condition': {format_validation_error_message(exc)}"
        )
    if not parsed.expressions:
        # An expressionless condition serializes to an empty payload that would
        # still win over extra_input.condition — almost always a mistake. Omit
        # condition to leave the rule unconditional.
        return None, build_automation_error_payload(
            "Invalid 'condition': provide at least one expression, or omit "
            "condition to leave the rule unconditional."
        )
    return parsed, None


class AutomationTools:
    """MCP tools for traditional (non-AI) pipe automations."""

    @staticmethod
    def register(mcp: MCPServer) -> None:
        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False),
            meta=REMOTE,
        )
        async def get_automation(
            ctx: Context, automation_id: PipefyId
        ) -> dict[str, Any]:
            """Load one automation rule by ID, including trigger and action payloads.

            Use this to inspect or debug a specific rule, or before ``update_automation`` /
            ``delete_automation``. Returned ``event_params``, ``action_params`` (e.g.
            ``aiParams`` with ``value`` / ``fieldIds`` / ``skillsIds``), and ``condition``
            align with ``simulate_automation`` and ``create_automation`` inputs. A
            ``condition`` with empty ``field_address`` / ``operation`` / ``value`` is the
            API placeholder (no real filter), not a missing field. For new rules, discover
            ``event_id`` / ``action_id`` via ``get_automation_events`` and ``get_automation_actions``
            on the target pipe, then call ``create_automation``.

            To copy a recurring (``scheduler``) rule, read ``schedulerCron``,
            ``scheduler_frequency``, and ``searchFor``. ``responseSchema`` is the
            schema set for the rule's response. The ``create_automation`` and
            ``update_automation`` input takes all four under the same names in
            ``extra_input``. A rule with a different trigger can return
            ``schedulerCron`` with all fields null. Do not copy that object, because
            the input requires a string in all five fields. ``action_repo_v2`` is the
            pipe or table where the action runs (``__typename`` tells which). Send its
            ``id`` as ``action_repo_id``. ``uuid``, ``url``, ``updatedAt``,
            ``createdBy``, ``updatedBy``, and ``runsOnlyInProduction`` are read-only.

            Args:
                automation_id: Automation rule ID (non-empty string or positive integer).

            Returns:
                On success, ``success``, ``message``, and ``data`` with the automation row (or
                ``None`` when not found). On validation or GraphQL errors, ``success: False`` with
                ``error``.
            """
            client = get_pipefy_client(ctx)
            aid, aid_err = validate_tool_id(automation_id, "automation_id")
            if aid_err is not None:
                return aid_err
            try:
                raw = await client.get_automation(aid)
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    False,
                    resource_kind="automation",
                    resource_id=aid,
                )
            message = (
                "No automation found for the given ID."
                if not raw
                else "Automation retrieved."
            )
            return build_automation_read_success_payload(raw, message)

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False),
            meta=REMOTE,
        )
        async def get_automations(
            ctx: Context,
            organization_id: PipefyId | None = None,
            pipe_id: PipefyId | None = None,
            first: int | None = None,
            after: str | None = None,
            action_ids: list[PipefyId] | None = None,
            event_id: str | None = None,
            active: bool | None = None,
            search: str | None = None,
            sort_by: str | None = None,
            sort_order: str | None = None,
        ) -> dict[str, Any]:
            """List one page of traditional automation rules, filtered by organization and/or pipe.

            Each row includes ``event_id``, ``event_params``, ``condition``,
            ``actionEnabled``, and ``disabledReason`` for auditing triggers, filters,
            and whether the action is enabled, without a detail call per rule. An empty
            condition expression is the API placeholder, not an active filter.
            Use ``get_automation`` for full action payloads before changing a rule.

            The API returns at most 50 rules per call. ``pagination.total_count`` is
            the full count; while ``pagination.has_more`` is true, call again with
            ``after=pagination.end_cursor``. An audit is complete only when
            ``has_more`` is false. When you set a filter, ``pagination.total_count``
            counts only the rules that match it.

            When only ``pipe_id`` is set (no ``organization_id``), the server resolves
            the org from the pipe first, then lists automations. That is two sequential
            API calls; passing ``organization_id`` directly needs one.

            A filter or sort argument needs ``organization_id`` or ``pipe_id``. Without
            one of them the tool returns an error, because the API cannot list rules
            with no organization. With no scope and no filter the list is empty.

            Args:
                organization_id: Organization to list. Give it or ``pipe_id``.
                pipe_id: When set, restrict to this pipe; omit for no pipe filter.
                first: Page size, 1 to 50 (the API cap). Defaults to 50.
                after: ``pagination.end_cursor`` from the previous page.
                action_ids: Optional action IDs to filter by, such as ``update_card_field`` (the ``action_id`` value of a row); when provided, must be non-empty.
                event_id: Optional trigger event: card_moved, field_updated, card_created, scheduler, sla_based, card_left_phase, card_inbox_received_email, all_children_in_phase, http_response_received, manually_triggered.
                active: Optional filter for enabled (true) or disabled (false) automations.
                search: Optional free-text match on automation name.
                sort_by: Optional sort field: created_at, name, or updated_at.
                sort_order: Optional sort direction: asc or desc.

            Returns:
                On success, ``success``, ``message``, ``data`` with this page's automation
                summaries, and ``pagination`` (``has_more``, ``end_cursor``, ``page_size``,
                ``total_count``). On validation or GraphQL errors, ``success: False``
                with ``error``.
            """
            client = get_pipefy_client(ctx)
            ok_o, org, org_err = validate_optional_tool_id(
                organization_id, "organization_id"
            )
            if org_err is not None:
                return org_err
            ok_p, pipe, pipe_err = validate_optional_tool_id(pipe_id, "pipe_id")
            if pipe_err is not None:
                return pipe_err
            page_size, size_err = validate_page_size(
                first, max_size=AUTOMATIONS_LIST_MAX_PAGE_SIZE
            )
            if size_err is not None:
                return size_err
            filters, filters_err = parse_automation_list_filters(
                action_ids=action_ids,
                event_id=event_id,
                active=active,
                search=search,
                sort_by=sort_by,
                sort_order=sort_order,
            )
            if filters_err is not None:
                return filters_err
            scope_err = missing_list_scope_error(org, pipe, filters)
            if scope_err is not None:
                return scope_err
            cursor = after.strip() if after is not None and after.strip() else None
            try:
                page = await client.get_automations(
                    organization_id=org,
                    pipe_id=pipe,
                    first=page_size,
                    after=cursor,
                    **filters,
                )
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    False,
                    resource_kind="pipe" if pipe else "organization",
                    resource_id=pipe or org,
                )
            pagination = build_pagination_info(
                page_info=page["pageInfo"], page_size=page_size
            )
            pagination["total_count"] = page["totalCount"]
            rows = page["nodes"]
            return build_automation_read_success_payload(
                rows,
                build_automations_listed_message(
                    len(rows), page["totalCount"], has_more=pagination["has_more"]
                ),
                pagination=pagination,
            )

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False),
            meta=REMOTE,
        )
        async def get_automation_actions(
            ctx: Context,
            pipe_id: PipefyId,
        ) -> dict[str, Any]:
            """List automation action types available on a pipe (labels, fields, IDs).

            Call this before ``create_automation`` or ``update_automation`` to choose valid
            ``action_id`` values and ``acceptedParameters`` hints for the Pipefy API payload.

            For action ``update_card_field``, ``acceptedParameters`` lists only
            ``fields_map_order`` and ``card_id`` — it **does not** document ``field_map``.
            Use the **Traditional ``update_card_field`` action** subsection in
            ``create_automation`` (and skill ``pipefy-automations``) for the full
            ``action_params.field_map`` shape. Inspect an existing rule with ``get_automation``.

            Discover via: ``get_automation_events(pipe_id)`` before ``create_automation``;
            ``field_map`` shape in ``create_automation`` docstring; existing rules via
            ``get_automation(automation_id)``.

            Args:
                pipe_id: Pipe ID.
            """
            client = get_pipefy_client(ctx)
            pid, pid_err = validate_tool_id(pipe_id, "pipe_id")
            if pid_err is not None:
                return pid_err
            try:
                rows = await client.get_automation_actions(pid)
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    False,
                    resource_kind="pipe",
                    resource_id=pid,
                )
            return build_automation_read_success_payload(
                rows,
                "Automation actions catalog retrieved.",
            )

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False),
            meta=REMOTE,
        )
        async def get_automation_events(
            ctx: Context, pipe_id: PipefyId
        ) -> dict[str, Any]:
            """List automation trigger event definitions (IDs and metadata).

            Pipefy's schema exposes one global event catalog (no per-pipe GraphQL filter);
            ``pipe_id`` is kept so callers anchor to a workflow context. Use results with
            ``get_automation_actions`` on the same pipe before ``create_automation``.

            Args:
                pipe_id: Pipe ID (context for the agent; required by the tool).
            """
            client = get_pipefy_client(ctx)
            pid, pid_err = validate_tool_id(pipe_id, "pipe_id")
            if pid_err is not None:
                return pid_err
            try:
                rows = await client.get_automation_events(pid)
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    False,
                    resource_kind="pipe",
                    resource_id=pid,
                )
            return build_automation_read_success_payload(
                rows,
                "Automation events catalog retrieved.",
            )

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False),
            meta=REMOTE,
        )
        async def get_automation_event_attributes(ctx: Context) -> dict[str, Any]:
            """List the official **event-scoped** ``field_map.value`` token catalog.

            **Not the full token list.** Pipefy's ``automationEventAttributes`` GraphQL
            field currently exposes only ``automation_event_execution_datetime`` (one row).
            Do not treat this tool as exhaustive discovery for ``field_map.value``.

            For card-attribute tokens (``%{id}``, ``%{created_at}``, ``%{title}``,
            ``%{due_date}``, ``%{finished_at}``, ``%{current_phase}``, ``%{assignees}``,
            ``%{labels}``, ``%{created_by}``, copy-from-field ``%{<internal_id>}``, etc.)
            see ``create_automation`` docstring and
            ``docs/mcp/tools/automations-and-ai.md#common-value-tokens-copy_from``.
            """
            client = get_pipefy_client(ctx)
            try:
                rows = await client.get_automation_event_attributes()
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    False,
                )
            return build_automation_read_success_payload(
                rows,
                "Automation event attributes catalog retrieved.",
            )

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False),
            meta=REMOTE,
        )
        async def simulate_automation(
            ctx: Context,
            pipe_id: PipefyId,
            action_id: str,
            sample_card_id: PipefyId,
            event_id: PipefyId | None = None,
            event_params: Any | None = None,
            action_params: Any | None = None,
            condition: Any | None = None,
            name: str | None = None,
            extra_input: Any | None = None,
            debug: bool = False,
        ) -> dict[str, Any]:
            """Dry-run an **AI automation** (``generate_with_ai``) against a real card (safe simulation, no live side effects).

            The Pipefy ``createAutomationSimulation`` API currently **only** accepts
            ``action_id = "generate_with_ai"``; passing any other action (e.g.
            ``move_single_card``, ``send_a_task``) returns a validation error. Use this
            to preview AI-generated output on ``sample_card_id`` before enabling the rule.

            The tool reads the simulation one time. ``field_ids`` holds the
            ``action_params.aiParams.fieldIds`` that the tool sends, after the
            ``extra_input`` merge. When ``status`` is ``processing``, read the result
            with ``get_automation_simulation`` and send the same ``simulation_id`` and
            ``field_ids`` on each read. If ``field_ids`` is empty, omit it. Each call of
            this tool starts a new simulation. When the first read is already
            ``success``, ``warnings`` lists bracket placeholders and the fields with no
            value, as ``get_automation_simulation`` does. The fields are the ones in
            ``field_ids``. Compare each flagged text with the output that the prompt
            asks for. Accept text that the prompt asks for, such as a literal
            ``[URGENT]`` prefix. For an unfilled marker, such as ``[Your Name]`` where
            the reply needs a real name, correct the instruction in the prompt and
            simulate again.

            **Pipe context:** ``pipe_id`` is forwarded as ``event_repo_id`` and ``action_repo_id`` on the
            simulation input (Pipefy often returns ``INTERNAL_SERVER_ERROR`` if these are omitted). Override
            via ``extra_input`` for cross-pipe setups.

            Args:
                pipe_id: Pipe ID — default ``event_repo_id`` / ``action_repo_id`` for the simulation input.
                action_id: Simulation action id — currently only ``generate_with_ai`` is accepted by the API.
                sample_card_id: Card id the simulation executes against.
                event_id: Optional trigger event id when the scenario needs it.
                event_params: Optional JSON object (trigger parameters).
                action_params: Optional JSON object (action parameters).
                condition: Optional JSON object (condition payload).
                name: Optional simulation input name.
                extra_input: Optional map of extra ``CreateAutomationSimulationInput`` fields (merged last).
                debug: When True, append GraphQL codes and correlation_id to errors.
            """
            client = get_pipefy_client(ctx)
            pid, pid_err = validate_tool_id(pipe_id, "pipe_id")
            if pid_err is not None:
                return pid_err
            sid, sid_err = validate_tool_id(sample_card_id, "sample_card_id")
            if sid_err is not None:
                return sid_err
            aid = _normalize_simulation_action_id(action_id)
            if aid is None:
                return build_automation_error_payload(
                    message=(
                        "Invalid 'action_id': use a non-empty string or "
                        "positive integer."
                    ),
                )
            eid: str | None = None
            if event_id is not None:
                eid, eid_err = validate_tool_id(event_id, "event_id")
                if eid_err is not None:
                    return eid_err
            for arg_name, val in (
                ("event_params", event_params),
                ("action_params", action_params),
                ("condition", condition),
            ):
                bad = mutation_error_if_not_optional_dict(val, arg_name=arg_name)
                if bad is not None:
                    return bad
            bad = mutation_error_if_not_optional_dict(
                extra_input, arg_name="extra_input"
            )
            if bad is not None:
                return bad
            if name is not None and not name.strip():
                return build_automation_error_payload(
                    message="Invalid 'name': provide a non-empty string when supplied.",
                )
            try:
                result = await client.simulate_automation(
                    pipe_id=pid,
                    action_id=aid,
                    sample_card_id=sid,
                    event_id=eid,
                    event_params=event_params,
                    action_params=action_params,
                    condition=condition,
                    name=name.strip() if name is not None else None,
                    extra_input=extra_input,
                )
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    debug,
                    resource_kind="pipe",
                    resource_id=pid,
                )
            sim_row = result["automation_simulation"]
            if not isinstance(sim_row, dict):
                sim_row = {}
            return build_automation_simulation_success_payload(
                result["simulation_id"],
                sim_row,
                result["warnings"],
                result["field_ids"],
            )

        @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True), meta=REMOTE)
        async def get_automation_simulation(
            ctx: Context,
            simulation_id: PipefyId,
            timeout_seconds: Annotated[
                int, Field(ge=0, le=SIMULATION_MAX_WAIT_SECONDS)
            ] = SIMULATION_DEFAULT_WAIT_SECONDS,
            field_ids: list[PipefyId] | None = None,
            debug: bool = False,
        ) -> dict[str, Any]:
            """Read the result of an AI automation simulation, and wait while it runs.

            ``simulate_automation`` often returns ``status`` ``processing`` with no
            result. This tool reads the simulation every 2 seconds until ``status`` is
            not ``processing`` or ``timeout_seconds`` passes. It does not start a new
            simulation. The first read always runs, also with 0, and uses the client's
            request timeout (30 seconds). Each later wait and read ends by the limit,
            counted from the start of the call. So one call ends by the limit, unless
            the first read alone takes longer. If the limit passes first, the result
            holds the last read, with ``status`` ``processing``. Then call this tool
            again with the same ``simulation_id``.

            ``warnings`` lists the output to check before you trust the prompt. A
            ``placeholder`` warning holds a bracket placeholder such as ``[Your Name]``.
            An ``empty`` warning names a field in ``field_ids`` that got no value. A
            warning does not stop the call. Compare each flagged text with the output
            that the prompt asks for. Accept text that the prompt asks for, such as a
            literal ``[URGENT]`` prefix. For an unfilled marker, such as ``[Your Name]``
            where the reply needs a real name, correct the instruction in the prompt and
            simulate again.

            Args:
                simulation_id: The ``simulation_id`` that ``simulate_automation`` returned.
                timeout_seconds: Maximum wait, from 0 to 45. With 0, the tool reads one time.
                field_ids: The ``aiParams.fieldIds`` of the simulated prompt. Without
                    them, ``warnings`` has no ``empty`` items.
                debug: When True, append GraphQL codes and correlation_id to errors.
            """
            client = get_pipefy_client(ctx)
            sim_id, sim_err = validate_tool_id(simulation_id, "simulation_id")
            if sim_err is not None:
                return sim_err
            field_id_strs, ids_err = validate_optional_tool_id_list(
                field_ids, "field_ids"
            )
            if ids_err is not None:
                return ids_err
            try:
                result = await client.get_automation_simulation(
                    sim_id, timeout_seconds=timeout_seconds, field_ids=field_id_strs
                )
            except ValueError as exc:
                return build_automation_error_payload(message=str(exc))
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(exc, ctx, debug)
            return build_automation_simulation_read_payload(
                result["simulation_id"],
                result["automation_simulation"],
                result["warnings"],
                result["waited_seconds"],
                field_id_strs,
            )

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False),
            meta=REMOTE,
        )
        async def create_automation(
            ctx: Context,
            pipe_id: PipefyId,
            name: str,
            trigger_id: PipefyId,
            action_id: PipefyId,
            active: bool = True,
            action_repo_id: PipefyId | None = None,
            condition: dict[str, Any] | None = None,
            extra_input: Any | None = None,
            debug: bool = False,
        ) -> dict[str, Any]:
            """Create a traditional automation rule on a pipe (event + action).

            Use ``get_automation_events`` and ``get_automation_actions`` on ``pipe_id`` first to obtain
            valid ``trigger_id`` and ``action_id``. Optional ``extra_input`` merges extra
            ``CreateAutomationInput`` fields; its top-level keys are snake_case (``action_params``,
            ``event_params``, ``condition``, ...). The reliable way to shape it is to mirror what
            ``get_automation`` returns for an existing rule. Use ``update_automation`` with
            ``active: false`` to disable a rule after creation.

            For ``card_moved`` rules with action ``move_single_card``, when ``extra_input`` includes
            ``event_params.to_phase_id`` and ``action_params.to_phase_id``, the tool rejects
            impossible transitions before calling the API, using the
            same read-only transition data as ``move_card_to_phase``.

            **Cross-pipe actions** (e.g. ``create_connected_card``, ``move_card_to_pipe``):
            set ``action_repo_id`` to the **destination** pipe ID. When omitted it defaults to
            ``pipe_id`` (same-pipe automation). Cross-pipe actions typically require
            ``action_params`` inside ``extra_input`` — for example, ``create_connected_card`` needs
            ``{"action_params": {"pipeId": "<child_pipe_id>", "fieldsAttributes": [...]}}``.

            **Traditional ``update_card_field`` action** — stamp or copy values on the triggering
            card (not the MCP ``update_card_field`` tool, which uses field **slugs**). Pass
            ``action_id: "update_card_field"`` and nest params under ``extra_input.action_params``.
            Set ``active: false`` while testing, then ``get_automation`` to verify, then enable via
            ``update_automation``.

            Minimal ``extra_input`` fragment (replace ``DESTINATION_INTERNAL_ID`` with digits from
            field discovery)::

                {"action_params": {"card_id": "%{id}", "field_map": [{"fieldId": "DESTINATION_INTERNAL_ID", "inputMode": "copy_from", "value": "%{automation_event_execution_datetime}"}], "fields_map_order": ["DESTINATION_INTERNAL_ID"]}}

            ``field_map[]`` keys: ``fieldId`` (numeric ``internal_id``, not slug),
            ``inputMode`` (``copy_from`` | ``fixed_value`` | ``fill_with_ai``), ``value`` (literal or
            ``%{…}`` template when ``copy_from``). ``card_id`` must be ``"%{id}"`` for the triggering
            card.

            Common ``value`` tokens when ``inputMode`` is ``copy_from``:

            - ``%{id}``: triggering card id (use in ``card_id``, not only ``value``)
            - ``%{created_at}``: card creation timestamp
            - ``%{automation_event_execution_datetime}``: automation run timestamp
            - ``%{<internal_id>}``: copy from another field (digits only, e.g. ``%{421234567}``)

            **Condition** (``condition``) — gate the rule on field tests. It is a
            ``ConditionInput``: ``{"expressions": [...], "expressions_structure": [[...]]}``.
            Each expression is ``{"field_address": "<internal_id>", "operation": "<op>",
            "value": "<value>", "structure_id": <int>}``. ``field_address`` is the field
            **internal_id** (numeric; the last dotted segment when addressing a connected
            card's field), **not** a slug. ``expressions_structure`` groups expressions by
            ``structure_id`` (not position) as OR-of-ANDs: the expressions in one inner array
            are AND'd, and the inner arrays are OR'd, e.g. ``[[0, 1], [2]]`` is
            ``(expr0 AND expr1) OR expr2``. Give each expression its own ``structure_id``.
            The API silently drops a number that matches no ``structure_id``, an expression
            the structure does not list, and an expression with no ``field_address`` or
            ``operation``; an empty ``expressions_structure`` matches every card. ``operation``
            is one of: ``equals``, ``not_equals``, ``present``, ``blank``,
            ``string_contains``, ``string_not_contains``, ``number_greater_than``,
            ``number_less_than``, ``date_is_today``, ``date_is_yesterday``,
            ``date_in_current_week``, ``date_in_last_week``, ``date_in_current_month``,
            ``date_in_last_month``, ``date_in_current_year``, ``date_in_last_year``,
            ``date_is``, ``date_is_after``, ``date_is_before`` (the API validates the value).
            Omit ``value`` for ``present``/``blank``. Passing ``condition`` wins over any
            ``condition`` nested in ``extra_input``.

            Discover via: ``get_start_form_fields(pipe_id)``, ``get_phase_fields(phase_id)`` →
            ``internal_id``; ``get_automation_events(pipe_id)`` and ``get_automation_actions(pipe_id)``
            for trigger/action ids; ``get_automation_event_attributes`` for official ``field_map``
            value tokens; ``get_automation`` on an existing rule to mirror ``action_params``.

            Args:
                pipe_id: Pipe ID where the trigger event fires (source pipe).
                name: Rule name.
                trigger_id: Event ID from ``get_automation_events``.
                action_id: Action type ID from ``get_automation_actions``.
                active: When True (default), the rule is created **enabled**. Set False to start disabled. If ``extra_input`` includes ``active``, that value wins.
                action_repo_id: Pipe ID where the action executes (destination pipe). Defaults to ``pipe_id``. Required for cross-pipe actions.
                condition: Optional typed trigger condition (see **Condition** above). Wins over ``extra_input.condition``.
                extra_input: Optional extra fields for the mutation input; top-level keys are snake_case (mirror ``get_automation`` output).
                debug: When True, append GraphQL codes and correlation_id to errors.
            """
            client = get_pipefy_client(ctx)
            pid, pid_err = validate_tool_id(pipe_id, "pipe_id")
            if pid_err is not None:
                return pid_err
            tid, tid_err = validate_tool_id(trigger_id, "trigger_id")
            if tid_err is not None:
                return tid_err
            aid, aid_err = validate_tool_id(action_id, "action_id")
            if aid_err is not None:
                return aid_err
            if not name.strip():
                return build_automation_error_payload(
                    message="Invalid 'name': provide a non-empty string.",
                )
            _, arid, arid_err = validate_optional_tool_id(
                action_repo_id, "action_repo_id"
            )
            if arid_err is not None:
                return arid_err
            bad = mutation_error_if_not_optional_dict(
                extra_input, arg_name="extra_input"
            )
            if bad is not None:
                return bad
            parsed_condition, cond_err = _parse_condition_arg(condition)
            if cond_err is not None:
                return cond_err
            try:
                raw = await client.create_automation(
                    pid,
                    name.strip(),
                    tid,
                    aid,
                    active=active,
                    action_repo_id=arid,
                    condition=parsed_condition,
                    extra_input=extra_input,
                )
            except AutomationPreflightError as preflight_exc:
                return build_automation_error_payload(str(preflight_exc))
            except Exception as exc:  # noqa: BLE001
                if arid and arid != pid:
                    perm_msg = await enrich_permission_denied_error(
                        exc, [pid, arid], client
                    )
                    if perm_msg:
                        base = await handle_automation_tool_graphql_error(
                            exc,
                            ctx,
                            debug,
                            resource_kind="pipe",
                            resource_id=pid,
                        )
                        prev = tool_error_message(base)
                        err_body = base.get("error")
                        c = err_body.get("code") if isinstance(err_body, dict) else None
                        return build_automation_error_payload(
                            message=f"{perm_msg}\n{prev}",
                            code=c if isinstance(c, str) else None,
                        )
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    debug,
                    resource_kind="pipe",
                    resource_id=pid,
                )
            block = raw.get("createAutomation") or {}
            automation = block.get("automation") or {}
            if not isinstance(automation, dict):
                automation = {}
            return build_automation_mutation_success_payload(automation, "created")

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False),
            meta=REMOTE,
        )
        async def create_send_task_automation(
            ctx: Context,
            pipe_id: PipefyId,
            name: str,
            event_id: str,
            task_title: str,
            recipients: str,
            active: bool = True,
            event_params: dict[str, Any] | None = None,
            condition: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            """Create a traditional automation that sends a task to recipients when a trigger fires on a pipe.

            By default the rule is created **active** (``active=True``). Set ``active=False``
            to create the rule disabled — recommended when testing, so it does not fire
            until you explicitly enable it via ``update_automation``.

            **Compatible triggers** (examples): ``card_created``, ``card_moved``, ``field_updated``,
            ``card_inbox_received_email``, ``all_children_in_phase``, ``manually_triggered``,
            ``http_response_received``.

            **Incompatible / blocked**: ``scheduler`` is rejected by this tool before the API call.
            ``sla_based`` and ``card_left_phase`` are documented as incompatible with the send-a-task
            action in Pipefy; the API will reject them if used.

            **event_params**: optional dict of trigger-specific filters, for example ``{"to_phase_id": "..."}``
            for ``card_moved``, or ``{"triggerFieldIds": ["..."]}`` for ``field_updated``.

            Args:
                pipe_id: Pipe ID where the trigger event is evaluated.
                name: Automation rule display name.
                event_id: Trigger event ID (e.g. ``card_created``).
                task_title: Title of the task sent to recipients.
                recipients: One or more e-mail addresses separated by commas.
                active: When True (default), the rule is created enabled and will fire immediately. Set False to start disabled.
                event_params: Optional trigger filter payload (camelCase/snake_case as returned by catalog tools).
                condition: Optional condition expressions payload.
            """
            client = get_pipefy_client(ctx)
            try:
                validated = CreateSendTaskAutomationInput(
                    pipe_id=pipe_id,
                    name=name,
                    event_id=event_id,
                    task_title=task_title,
                    recipients=recipients,
                    event_params=event_params,
                    condition=condition,
                )
            except ValidationError as exc:
                return build_automation_error_payload(
                    format_validation_error_message(exc)
                )

            try:
                raw = await client.create_send_task_automation(
                    validated.pipe_id,
                    validated.name,
                    validated.event_id,
                    validated.task_title,
                    validated.recipients,
                    active=active,
                    event_params=validated.event_params,
                    condition=validated.condition,
                )
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    False,
                    resource_kind="pipe",
                    resource_id=str(validated.pipe_id),
                )
            block = raw.get("createAutomation") or {}
            automation = block.get("automation") or {}
            if not isinstance(automation, dict):
                automation = {}
            return build_automation_mutation_success_payload(automation, "created")

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False),
            meta=REMOTE,
        )
        async def update_automation(
            ctx: Context,
            automation_id: PipefyId,
            condition: dict[str, Any] | None = None,
            extra_input: Any | None = None,
            debug: bool = False,
        ) -> dict[str, Any]:
            """Update an existing traditional automation (partial ``UpdateAutomationInput``).

            Optional ``extra_input`` holds fields to change; its top-level keys are snake_case
            (``action_params``, ``event_params``, ...), matching what ``get_automation`` returns.
            Call ``get_automation``
            first when patching ``action_params`` — especially ``field_map`` for
            ``update_card_field`` rules (same shape as ``create_automation``: numeric ``fieldId``,
            ``inputMode``, ``value``, ``card_id``, ``fields_map_order``).

            Pass ``condition`` to replace the rule's trigger condition; its shape, the
            ``field_address`` = internal_id rule, the ``expressions_structure`` OR-of-ANDs
            grouping, and the ``operation`` values are documented on ``create_automation``.
            A ``condition`` argument wins over any ``condition`` in ``extra_input``.

            ``field_map`` and move-transition preflight run on ``create_automation`` only, not on
            this tool. Invalid ``fieldId`` or impossible phase transitions may still fail at the API.

            Provide ``condition`` and/or ``extra_input`` — an update with neither
            changes nothing and is rejected.

            Args:
                automation_id: Automation rule ID.
                condition: Optional typed trigger condition to replace (see ``create_automation``).
                extra_input: Optional fields to patch on the rule.
                debug: When True, append GraphQL codes and correlation_id to errors.
            """
            client = get_pipefy_client(ctx)
            rid, rid_err = validate_tool_id(automation_id, "automation_id")
            if rid_err is not None:
                return rid_err
            bad = mutation_error_if_not_optional_dict(
                extra_input, arg_name="extra_input"
            )
            if bad is not None:
                return bad
            parsed_condition, cond_err = _parse_condition_arg(condition)
            if cond_err is not None:
                return cond_err
            if parsed_condition is None and not extra_input:
                return build_automation_error_payload(
                    "Nothing to update: provide 'condition' and/or 'extra_input'."
                )
            try:
                raw = await client.update_automation(
                    rid,
                    condition=parsed_condition,
                    extra_input=extra_input,
                )
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    debug,
                    resource_kind="automation",
                    resource_id=rid,
                )
            block = raw.get("updateAutomation") or {}
            automation = block.get("automation") or {}
            if not isinstance(automation, dict):
                automation = {}
            return build_automation_mutation_success_payload(automation, "updated")

        @mcp.tool(
            annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True),
            meta=REMOTE,
        )
        async def delete_automation(
            ctx: Context,
            automation_id: PipefyId,
            confirm: bool = False,
            confirmation_token: str | None = None,
            debug: bool = False,
        ) -> dict[str, Any]:
            """Delete an automation rule permanently.

            Two-step operation: preview with ``confirm=False`` (default), then echo
            ``confirmation_token`` from the preview on step 2.

            Args:
                automation_id: Automation rule ID to delete.
                confirm: Set to True with the preview token to execute the deletion (step 2).
                confirmation_token: Token from the preview response.
                debug: When True, append GraphQL codes and correlation_id to errors.
            """
            client = get_pipefy_client(ctx)
            rid, rid_err = validate_tool_id(automation_id, "automation_id")
            if rid_err is not None:
                return rid_err

            guard = await check_destructive_confirmation(
                ctx,
                confirm=confirm,
                resource_descriptor=f"automation (ID: {automation_id})",
                resource_identity={"automation_id": rid},
                tool_name="delete_automation",
                confirmation_token=confirmation_token,
            )
            if guard is not None:
                return guard

            try:
                raw = await client.delete_automation(rid)
            except Exception as exc:  # noqa: BLE001
                return await handle_automation_tool_graphql_error(
                    exc,
                    ctx,
                    debug,
                    resource_kind="automation",
                    resource_id=rid,
                )
            if not raw.get("success"):
                return build_automation_error_payload(
                    message="Delete automation did not succeed.",
                )
            return build_automation_mutation_success_payload({}, "deleted")
