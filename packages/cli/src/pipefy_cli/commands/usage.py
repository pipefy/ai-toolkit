"""AI usage dashboards (agents, automations, credits)."""

from __future__ import annotations

import typer
from pipefy_sdk import (
    AUTOMATION_EXECUTION_METRICS_MAX_PAGE_SIZE,
    AUTOMATION_EXECUTION_METRICS_PERIODS,
    PipefyClient,
)

from pipefy_cli.commands._automation_filter_help import (
    ACTION_FILTER_HELP,
    ACTIVE_FILTER_HELP,
    AUTOMATIONS_USAGE_FILTERS_HELP,
    EVENT_FILTER_HELP,
    SEARCH_FILTER_HELP,
    SORT_BY_HELP,
    SORT_ORDER_HELP,
    USAGE_FILTERS_HELP,
    USAGE_SORT_HELP,
)
from pipefy_cli.commands._common import parse_json_object, run_cli_command

usage_app = typer.Typer(help="AI and automation usage metrics.", no_args_is_help=True)

_EXECUTION_METRICS_PERIOD_HELP = " | ".join(AUTOMATION_EXECUTION_METRICS_PERIODS)


def _parse_date_range(from_iso: str, to_iso: str) -> dict[str, str]:
    return {"from": from_iso.strip(), "to": to_iso.strip()}


@usage_app.command("agents")
def usage_agents(
    ctx: typer.Context,
    organization: str = typer.Option(
        ...,
        "--organization",
        "--org",
        help="Organization UUID (or numeric id resolvable by SDK).",
    ),
    date_from: str = typer.Option(
        ..., "--from", help="ISO8601 start (filter_date.from)."
    ),
    date_to: str = typer.Option(..., "--to", help="ISO8601 end (filter_date.to)."),
    filters: str | None = typer.Option(None, "--filters", help=USAGE_FILTERS_HELP),
    search: str | None = typer.Option(
        None, "--search", help="Optional free-text search."
    ),
    sort: str | None = typer.Option(None, "--sort", help=USAGE_SORT_HELP),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """AI agent usage for an org (``get_agents_usage``).

    Prints the first page of rows and takes no cursor. When
    ``agents.pageInfo.hasNextPage`` is true, a total by tag from these rows is
    incomplete. To read each page, run the ``agentsUsageDetails`` query with
    ``pipefy graphql exec``.
    """
    filt = parse_json_object(filters, "--filters")
    sort_obj = parse_json_object(sort, "--sort")

    async def factory(client: PipefyClient):
        return await client.get_agents_usage(
            organization,
            _parse_date_range(date_from, date_to),
            filters=filt,
            search=search,
            sort=sort_obj,
        )

    run_cli_command(ctx, json_out, factory)


@usage_app.command("automations")
def usage_automations(
    ctx: typer.Context,
    organization: str = typer.Option(..., "--organization", "--org"),
    date_from: str = typer.Option(..., "--from"),
    date_to: str = typer.Option(..., "--to"),
    filters: str | None = typer.Option(
        None, "--filters", help=AUTOMATIONS_USAGE_FILTERS_HELP
    ),
    search: str | None = typer.Option(None, "--search"),
    sort: str | None = typer.Option(None, "--sort", help=USAGE_SORT_HELP),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """Automation usage for an org (``get_automations_usage``).

    Each row lists its tags, which are the tags of the automation's pipe.
    Prints the first page of rows and takes no cursor. When
    ``automations.pageInfo.hasNextPage`` is true, a total by tag from these rows
    is incomplete. To read each page, run the ``automationsUsageDetails`` query
    with ``pipefy graphql exec``.
    """
    filt = parse_json_object(filters, "--filters")
    sort_obj = parse_json_object(sort, "--sort")

    async def factory(client: PipefyClient):
        return await client.get_automations_usage(
            organization,
            _parse_date_range(date_from, date_to),
            filters=filt,
            search=search,
            sort=sort_obj,
        )

    run_cli_command(ctx, json_out, factory)


@usage_app.command("execution-metrics")
def usage_execution_metrics(
    ctx: typer.Context,
    organization: str = typer.Option(
        ...,
        "--organization",
        "--org",
        help="Organization ID (numeric org id, same as in the Pipefy URL).",
    ),
    automation_ids: list[str] = typer.Option(
        [],
        "--automation",
        "-a",
        help="Automation ID to fetch metrics for (repeat for multiple; omit to fetch all automations in the organization).",
    ),
    repo: str | None = typer.Option(
        None, "--repo", help="Optional pipe/repo ID to scope the query."
    ),
    action_ids: list[str] = typer.Option([], "--action", help=ACTION_FILTER_HELP),
    event: str | None = typer.Option(None, "--event", help=EVENT_FILTER_HELP),
    active: bool | None = typer.Option(
        None, "--active/--inactive", help=ACTIVE_FILTER_HELP
    ),
    search: str | None = typer.Option(None, "--search", help=SEARCH_FILTER_HELP),
    sort_by: str | None = typer.Option(None, "--sort-by", help=SORT_BY_HELP),
    sort_order: str | None = typer.Option(None, "--sort-order", help=SORT_ORDER_HELP),
    period: str = typer.Option(
        "SIXTY_MINUTES",
        "--period",
        help=_EXECUTION_METRICS_PERIOD_HELP,
    ),
    first: int = typer.Option(
        AUTOMATION_EXECUTION_METRICS_MAX_PAGE_SIZE,
        "--first",
        help=f"Page size (1-{AUTOMATION_EXECUTION_METRICS_MAX_PAGE_SIZE}).",
    ),
    after: str | None = typer.Option(
        None, "--after", help="Cursor from a previous page's page_info.endCursor."
    ),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """Automation execution metrics (``get_automation_execution_metrics``).

    Returns metrics for the automations the token may read plus a ``partial_errors``
    list naming any that were denied, and a ``page_info`` for paging with ``--after``.
    """

    async def factory(client: PipefyClient):
        return await client.get_automation_execution_metrics(
            organization,
            automation_ids or None,
            repo_id=repo,
            action_ids=action_ids or None,
            event_id=event,
            active=active,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            period=period,
            first=first,
            after=after,
        )

    run_cli_command(ctx, json_out, factory)


@usage_app.command("credits")
def usage_credits(
    ctx: typer.Context,
    organization: str = typer.Option(..., "--organization", "--org"),
    period: str = typer.Option(
        "current_month",
        "--period",
        help="current_month | last_month | last_3_months",
    ),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """AI credit usage dashboard (``get_ai_credit_usage``)."""

    async def factory(client: PipefyClient):
        return await client.get_ai_credit_usage(organization, period)

    run_cli_command(ctx, json_out, factory)
