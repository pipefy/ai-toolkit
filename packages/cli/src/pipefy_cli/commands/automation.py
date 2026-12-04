"""Traditional Pipefy automations (rules, logs, exports, usage)."""

from __future__ import annotations

import typer
from pipefy_sdk import (
    AUTOMATIONS_LIST_MAX_PAGE_SIZE,
    SIMULATION_DEFAULT_WAIT_SECONDS,
    SIMULATION_MAX_WAIT_SECONDS,
    AutomationConditionInput,
    CreateSendTaskAutomationInput,
    PipefyClient,
    unscoped_automation_list_filters,
)
from pydantic import ValidationError

from pipefy_cli.commands._automation_filter_help import (
    ACTION_FILTER_HELP,
    ACTIVE_FILTER_HELP,
    AUTOMATIONS_USAGE_FILTERS_HELP,
    EVENT_FILTER_HELP,
    SEARCH_FILTER_HELP,
    SORT_BY_HELP,
    SORT_ORDER_HELP,
    USAGE_SORT_HELP,
)
from pipefy_cli.commands._common import (
    ID_POSITIONAL_CONTEXT_SETTINGS,
    confirm_destructive,
    parse_json_object,
    parse_json_value,
    resource_id_argument,
    run_cli_command,
    run_pipefy_client_coroutine,
    validate_cards_page_size,
)
from pipefy_cli.output import render_json, render_rich

automation_app = typer.Typer(
    help="Traditional automations and related exports.", no_args_is_help=True
)

export_app = typer.Typer(help="Automation jobs export (async).", no_args_is_help=True)
send_task_app = typer.Typer(help="Send-a-task automation helper.", no_args_is_help=True)
events_app = typer.Typer(help="Automation trigger catalog.", no_args_is_help=True)
actions_app = typer.Typer(help="Automation action catalog.", no_args_is_help=True)

#: Scalar columns of a listing row, in the order the table prints them. The row also
#: carries ``event_params`` and ``condition``, which are nested structures a terminal
#: cell cannot show; ``--json`` is where an audit reads those.
_LIST_TABLE_COLUMNS = (
    "id",
    "name",
    "active",
    "action_id",
    "actionEnabled",
    "disabledReason",
    "event_id",
)


@automation_app.command("list")
def automation_list(
    ctx: typer.Context,
    organization: str | None = typer.Option(
        None,
        "--organization",
        "--org",
        help="Optional organization id filter.",
    ),
    pipe: str | None = typer.Option(None, "--pipe", help="Optional pipe id filter."),
    first: int | None = typer.Option(
        None,
        "--first",
        help=(
            f"Page size, 1 to {AUTOMATIONS_LIST_MAX_PAGE_SIZE} (the API cap). "
            "Defaults to the cap."
        ),
    ),
    after: str | None = typer.Option(
        None, "--after", help="pageInfo.endCursor from the previous page."
    ),
    action_ids: list[str] = typer.Option([], "--action", help=ACTION_FILTER_HELP),
    event: str | None = typer.Option(None, "--event", help=EVENT_FILTER_HELP),
    active: bool | None = typer.Option(
        None, "--active/--inactive", help=ACTIVE_FILTER_HELP
    ),
    search: str | None = typer.Option(None, "--search", help=SEARCH_FILTER_HELP),
    sort_by: str | None = typer.Option(None, "--sort-by", help=SORT_BY_HELP),
    sort_order: str | None = typer.Option(None, "--sort-order", help=SORT_ORDER_HELP),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """List one page of automation rules (``get_automations``).

    The API caps a page at 50 rules. ``--json`` prints the whole page (``nodes``,
    ``totalCount``, and ``pageInfo``). Without ``--json``, the scalar columns of
    each row print as a table with ``totalCount`` and ``hasNextPage`` beside it;
    ``event_params`` and ``condition`` are nested and read from ``--json``.
    With a filter set, ``totalCount`` counts only the rules that match it.
    A filter or sort option needs ``--organization`` or ``--pipe``.
    """

    first = validate_cards_page_size(first, max_size=AUTOMATIONS_LIST_MAX_PAGE_SIZE)
    unscoped = unscoped_automation_list_filters(
        organization,
        pipe,
        {
            "--action": action_ids or None,
            "--event": event,
            "--active/--inactive": active,
            "--search": search,
            "--sort-by": sort_by,
            "--sort-order": sort_order,
        },
    )
    if unscoped:
        raise typer.BadParameter(
            f"Provide --organization or --pipe with {', '.join(unscoped)}: "
            "the API cannot list automations with no organization."
        )
    cursor = after.strip() if after and after.strip() else None

    async def factory(client: PipefyClient):
        return await client.get_automations(
            organization_id=organization,
            pipe_id=pipe,
            first=first,
            after=cursor,
            action_ids=action_ids or None,
            event_id=event,
            active=active,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
        )

    page = run_pipefy_client_coroutine(ctx, factory, value_error_exit_code=2)
    if json_out:
        render_json(page)
        return
    render_rich(
        [{k: row[k] for k in _LIST_TABLE_COLUMNS if k in row} for row in page["nodes"]]
    )
    info = page["pageInfo"]
    typer.echo(
        f"totalCount={page['totalCount']} hasNextPage={info.get('hasNextPage')} "
        f"endCursor={info.get('endCursor')}"
    )


@automation_app.command("get", context_settings=ID_POSITIONAL_CONTEXT_SETTINGS)
def automation_get(
    ctx: typer.Context,
    automation_id: str = resource_id_argument(help="Automation rule id."),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Load one automation (``get_automation``)."""

    async def factory(client: PipefyClient):
        row = await client.get_automation(automation_id)
        if row is None:
            return {
                "success": False,
                "message": "No automation found for the given ID.",
            }
        return {"success": True, "message": "Automation retrieved.", "data": row}

    run_cli_command(ctx, json_out, factory)


def _parse_condition_option(raw: str | None) -> AutomationConditionInput | None:
    """Parse the ``--condition`` JSON object into the typed model, or None."""
    obj = parse_json_object(raw, "--condition")
    if obj is None:
        return None
    try:
        parsed = AutomationConditionInput.model_validate(obj)
    except ValidationError as exc:
        raise typer.BadParameter(f"--condition: {exc}") from exc
    if not parsed.expressions:
        raise typer.BadParameter(
            "--condition: provide at least one expression, or omit it to leave "
            "the rule unconditional."
        )
    return parsed


_CONDITION_HELP = (
    "Optional JSON ConditionInput: "
    '{"expressions": [{"field_address": "<internal_id>", "operation": "equals", '
    '"value": "x", "structure_id": 0}], "expressions_structure": [[0]]}. '
    "field_address is a field internal_id (not a slug); operations include equals, "
    "not_equals, present, blank, string_contains, number_greater_than, date_is_after. "
    "expressions_structure lists structure_id values: AND inside an inner array, OR "
    "across inner arrays, so [[0, 1], [2]] is (0 AND 1) OR 2."
)


@automation_app.command("create")
def automation_create(
    ctx: typer.Context,
    pipe: str = typer.Option(..., "--pipe", help="Source pipe id (trigger context)."),
    name: str = typer.Option(..., "--name", "-n", help="Rule name."),
    trigger_id: str = typer.Option(
        ...,
        "--event-id",
        "--trigger-id",
        help="Trigger event id from ``automation events list`` (``--trigger-id`` retained as alias).",
    ),
    action_id: str = typer.Option(
        ...,
        "--action-id",
        help="Action id from ``automation actions list``.",
    ),
    active: bool = typer.Option(
        True, "--active/--no-active", help="Create enabled or disabled."
    ),
    action_repo: str | None = typer.Option(
        None,
        "--action-repo",
        help="Destination pipe id for cross-pipe actions (defaults to --pipe).",
    ),
    condition: str | None = typer.Option(None, "--condition", help=_CONDITION_HELP),
    extra: str | None = typer.Option(
        None,
        "--extra",
        help=(
            "Optional JSON object: extra CreateAutomationInput fields. Top-level keys "
            "are snake_case (e.g. action_params, event_params); camelCase is also accepted."
        ),
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Create an automation rule (``create_automation``)."""
    extra_obj = parse_json_object(extra, "--extra")
    cond = _parse_condition_option(condition)

    async def factory(client: PipefyClient):
        return await client.create_automation(
            pipe,
            name.strip(),
            trigger_id,
            action_id,
            active=active,
            action_repo_id=action_repo,
            condition=cond,
            extra_input=extra_obj,
        )

    run_cli_command(ctx, json_out, factory)


@automation_app.command("update", context_settings=ID_POSITIONAL_CONTEXT_SETTINGS)
def automation_update(
    ctx: typer.Context,
    automation_id: str = resource_id_argument(help="Automation rule id."),
    condition: str | None = typer.Option(None, "--condition", help=_CONDITION_HELP),
    extra: str | None = typer.Option(
        None,
        "--extra",
        help=(
            "JSON object: UpdateAutomationInput fields to patch. Top-level keys are "
            "snake_case (e.g. action_params, event_params); camelCase is also accepted."
        ),
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Update an automation (``update_automation``)."""
    cond = _parse_condition_option(condition)
    extra_obj: dict | None = None
    if extra is not None:
        parsed = parse_json_value(extra, "--extra")
        if not isinstance(parsed, dict):
            raise typer.BadParameter("--extra must be a JSON object")
        extra_obj = parsed
    if cond is None and extra_obj is None:
        raise typer.BadParameter("provide --extra and/or --condition")

    async def factory(client: PipefyClient):
        return await client.update_automation(
            automation_id, condition=cond, extra_input=extra_obj
        )

    run_cli_command(ctx, json_out, factory)


@automation_app.command("delete", context_settings=ID_POSITIONAL_CONTEXT_SETTINGS)
def automation_delete(
    ctx: typer.Context,
    automation_id: str = resource_id_argument(help="Automation rule id."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Skip interactive confirmation."
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Delete an automation rule (``delete_automation``)."""
    confirm_destructive(
        yes=yes, description=f"automation {automation_id}", verb="delete"
    )

    async def factory(client: PipefyClient):
        return await client.delete_automation(automation_id)

    run_cli_command(ctx, json_out, factory)


@automation_app.command("simulate")
def automation_simulate(
    ctx: typer.Context,
    pipe: str = typer.Option(
        ..., "--pipe", help="Pipe id (event/action repo defaults)."
    ),
    action_id: str = typer.Option(
        ..., "--action-id", help="Simulation action id (e.g. generate_with_ai)."
    ),
    sample_card: str = typer.Option(
        ..., "--sample-card", help="Card id for the dry-run."
    ),
    event_id: str | None = typer.Option(
        None, "--event-id", help="Optional trigger event id."
    ),
    event_params: str | None = typer.Option(
        None, "--event-params", help="Optional JSON object."
    ),
    action_params: str | None = typer.Option(
        None, "--action-params", help="Optional JSON object."
    ),
    condition: str | None = typer.Option(
        None, "--condition", help="Optional JSON object."
    ),
    name: str | None = typer.Option(None, "--name", help="Optional simulation name."),
    extra: str | None = typer.Option(
        None,
        "--extra",
        help="Optional JSON object merged into simulation input.",
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Dry-run an automation against a card (``simulate_automation``)."""
    ep = parse_json_object(event_params, "--event-params")
    ap = parse_json_object(action_params, "--action-params")
    cond = parse_json_object(condition, "--condition")
    ex = parse_json_object(extra, "--extra")

    async def factory(client: PipefyClient):
        return await client.simulate_automation(
            pipe_id=pipe,
            action_id=action_id,
            sample_card_id=sample_card,
            event_id=event_id,
            event_params=ep,
            action_params=ap,
            condition=cond,
            name=name,
            extra_input=ex,
        )

    run_cli_command(ctx, json_out, factory)


@automation_app.command("simulation", context_settings=ID_POSITIONAL_CONTEXT_SETTINGS)
def automation_simulation(
    ctx: typer.Context,
    simulation_id: str = resource_id_argument(
        help="The simulation_id that `pipefy automation simulate` printed."
    ),
    timeout: int = typer.Option(
        SIMULATION_DEFAULT_WAIT_SECONDS,
        "--timeout",
        min=0,
        max=SIMULATION_MAX_WAIT_SECONDS,
        help="Maximum wait in seconds, from 0 to 45. With 0, the command reads one time.",
    ),
    field_ids: list[str] | None = typer.Option(
        None,
        "--field-id",
        help="A field id of the simulated prompt (aiParams.fieldIds), to list fields with no output (repeatable).",
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Read a simulation result and wait while it runs (``get_automation_simulation``).

    The command reads the simulation every 2 seconds until its status is not
    processing or the --timeout passes. It does not start a new simulation. The
    first read always runs, also with 0, and uses the client's request timeout (30
    seconds). Each later wait and read ends by the limit, counted from the start of
    the call. So one call ends by the limit, unless the first read alone takes
    longer.
    ``warnings`` lists bracket placeholders such as [Your Name] and the --field-id
    fields with no output. Compare each flagged text with the output that the prompt
    asks for. Accept text that the prompt asks for, such as a literal [URGENT]
    prefix. For an unfilled marker, such as [Your Name] where the reply needs a real
    name, correct the instruction in the prompt and simulate again.
    """

    async def factory(client: PipefyClient):
        return await client.get_automation_simulation(
            simulation_id, timeout_seconds=timeout, field_ids=field_ids or None
        )

    run_cli_command(ctx, json_out, factory)


@send_task_app.command("create")
def automation_send_task_create(
    ctx: typer.Context,
    pipe: str = typer.Option(..., "--pipe", help="Pipe id."),
    name: str = typer.Option(..., "--name", "-n", help="Rule name."),
    event_id: str = typer.Option(..., "--event-id", help="Trigger event id."),
    task_title: str = typer.Option(..., "--task-title", help="Task title."),
    recipients: str = typer.Option(
        ...,
        "--recipients",
        help="Recipient emails (comma-separated).",
    ),
    active: bool = typer.Option(
        True, "--active/--no-active", help="Create enabled or disabled."
    ),
    event_params: str | None = typer.Option(
        None, "--event-params", help="Optional JSON object."
    ),
    condition: str | None = typer.Option(
        None, "--condition", help="Optional JSON object."
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Create a send-a-task automation (``create_send_task_automation``)."""
    ep = parse_json_object(event_params, "--event-params")
    cond = parse_json_object(condition, "--condition")
    try:
        validated = CreateSendTaskAutomationInput(
            pipe_id=pipe,
            name=name,
            event_id=event_id,
            task_title=task_title,
            recipients=recipients,
            event_params=ep,
            condition=cond,
        )
    except ValidationError as exc:
        raise typer.BadParameter(str(exc)) from exc

    async def factory(client: PipefyClient):
        return await client.create_send_task_automation(
            validated.pipe_id,
            validated.name,
            validated.event_id,
            validated.task_title,
            validated.recipients,
            active=active,
            event_params=validated.event_params,
            condition=validated.condition,
        )

    run_cli_command(ctx, json_out, factory)


@automation_app.command("logs")
def automation_logs(
    ctx: typer.Context,
    automation: str | None = typer.Option(
        None,
        "--automation",
        help="Automation id (use this or --repo, not both).",
    ),
    repo: str | None = typer.Option(
        None,
        "--repo",
        help="Pipe id: list logs for all automations in the repo (``get_automation_logs_by_repo``).",
    ),
    first: int = typer.Option(30, "--first", help="Page size."),
    after: str | None = typer.Option(None, "--after", help="Pagination cursor."),
    status: str | None = typer.Option(None, "--status", help="Log status filter."),
    search: str | None = typer.Option(None, "--search", help="Free-text search."),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """List automation execution logs (``get_automation_logs`` or ``get_automation_logs_by_repo``)."""
    if (automation is None) == (repo is None):
        raise typer.BadParameter("Provide exactly one of --automation or --repo.")

    async def factory(client: PipefyClient):
        if automation is not None:
            return await client.get_automation_logs(
                automation,
                first=first,
                after=after,
                status=status,
                search_term=search,
            )
        return await client.get_automation_logs_by_repo(
            repo or "",
            first=first,
            after=after,
            status=status,
            search_term=search,
        )

    run_cli_command(ctx, json_out, factory)


@events_app.command("list")
def automation_events_list(
    ctx: typer.Context,
    pipe: str = typer.Option(..., "--pipe", help="Pipe id (context for catalog)."),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """List trigger events (``get_automation_events``)."""

    async def factory(client: PipefyClient):
        return await client.get_automation_events(pipe)

    run_cli_command(ctx, json_out, factory)


@automation_app.command("event-attributes")
def automation_event_attributes(
    ctx: typer.Context,
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """List official event-attribute tokens (``get_automation_event_attributes``)."""

    async def factory(client: PipefyClient):
        return await client.get_automation_event_attributes()

    run_cli_command(ctx, json_out, factory)


@actions_app.command("list")
def automation_actions_list(
    ctx: typer.Context,
    pipe: str = typer.Option(..., "--pipe", help="Pipe id."),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """List action types for a pipe (``get_automation_actions``)."""

    async def factory(client: PipefyClient):
        return await client.get_automation_actions(pipe)

    run_cli_command(ctx, json_out, factory)


@automation_app.command("usage")
def automation_usage(
    ctx: typer.Context,
    organization: str = typer.Option(
        ...,
        "--organization",
        "--org",
        help="Organization UUID or numeric id (resolved like MCP).",
    ),
    date_from: str = typer.Option(
        ...,
        "--from",
        help="Range start (ISO8601), maps to filter_date.from.",
    ),
    date_to: str = typer.Option(
        ...,
        "--to",
        help="Range end (ISO8601), maps to filter_date.to.",
    ),
    filters: str | None = typer.Option(
        None, "--filters", help=AUTOMATIONS_USAGE_FILTERS_HELP
    ),
    search: str | None = typer.Option(
        None, "--search", help="Optional free-text search."
    ),
    sort: str | None = typer.Option(None, "--sort", help=USAGE_SORT_HELP),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Automation usage for an org in a date range (``get_automations_usage``).

    Each row lists its tags, which are the tags of the automation's pipe.
    Prints the first page of rows and takes no cursor. When
    ``automations.pageInfo.hasNextPage`` is true, a total by tag from these rows
    is incomplete. To read each page, run the ``automationsUsageDetails`` query
    with ``pipefy graphql exec``.
    """
    filter_date = {"from": date_from, "to": date_to}
    filters_obj = parse_json_object(filters, "--filters")
    sort_obj = parse_json_object(sort, "--sort")

    async def factory(client: PipefyClient):
        return await client.get_automations_usage(
            organization,
            filter_date,
            filters=filters_obj,
            search=search,
            sort=sort_obj,
        )

    run_cli_command(ctx, json_out, factory)


@export_app.command("jobs")
def automation_export_jobs(
    ctx: typer.Context,
    organization: str = typer.Option(
        ...,
        "--organization",
        "--org",
        help="Organization id.",
    ),
    period: str = typer.Option(
        ...,
        "--period",
        help="Period filter: current_month, last_month, or last_3_months.",
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Start automation jobs export (``export_automation_jobs``)."""

    async def factory(client: PipefyClient):
        return await client.export_automation_jobs(organization, period)

    run_cli_command(ctx, json_out, factory)


@export_app.command("status", context_settings=ID_POSITIONAL_CONTEXT_SETTINGS)
def automation_export_status(
    ctx: typer.Context,
    export_id: str = resource_id_argument(help="Export id from ``export jobs``."),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Poll export status / signed URL (``get_automation_jobs_export``)."""

    async def factory(client: PipefyClient):
        return await client.get_automation_jobs_export(export_id)

    run_cli_command(ctx, json_out, factory)


@export_app.command("csv", context_settings=ID_POSITIONAL_CONTEXT_SETTINGS)
def automation_export_csv(
    ctx: typer.Context,
    export_id: str = resource_id_argument(help="Finished export id."),
    json_out: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Print machine-readable JSON to stdout.",
    ),
) -> None:
    """Download finished export as CSV text (``get_automation_jobs_export_csv``)."""

    async def factory(client: PipefyClient):
        return await client.get_automation_jobs_export_csv(export_id)

    run_cli_command(ctx, json_out, factory)


automation_app.add_typer(send_task_app, name="send-task")
automation_app.add_typer(export_app, name="export")
automation_app.add_typer(events_app, name="events")
automation_app.add_typer(actions_app, name="actions")
