"""Organization tag subcommands (pipes and database tables)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

import typer
from pipefy_sdk import (
    RESOURCE_TAGS_DEFAULT_PAGE_SIZE,
    RESOURCE_TAGS_MAX_PAGE_SIZE,
    NewTag,
    PipefyClient,
    ResourceTagsChange,
    ResourceTagsNotUpdatedError,
    TagCategoryMismatchError,
    TaggedResource,
    TagUpdate,
)

from pipefy_cli.commands._common import run_cli_command, validate_cards_page_size

tag_app = typer.Typer(
    help="Organization tags on pipes and database tables.", no_args_is_help=True
)

_Parsed = TypeVar("_Parsed")

_ORG_HELP = "Organization UUID or numeric organization id."
_TYPE_HELP = "Resource type: 'pipe', or 'database' for a database table."
_RESOURCE_HELP = (
    "UUID of the pipe or table, not its numeric id. A pipe UUID is the `uuid` "
    "field of `pipefy pipe get`. A table UUID is the `uuid` field of "
    "`pipefy table get`."
)


def _parse_or_exit(parse: Callable[[], _Parsed]) -> _Parsed:
    """Run a parser before any API call. A ``ValueError`` exits 2 with its message."""
    try:
        return parse()
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc


def _json_failure(
    exc: TagCategoryMismatchError | ResourceTagsNotUpdatedError,
) -> dict[str, Any]:
    """The ``--json`` output of a write that the API applied in part or in another way."""
    return {
        "success": False,
        "error": {"code": exc.code, "message": str(exc), "details": exc.details()},
    }


@tag_app.command("list")
def tag_list(
    ctx: typer.Context,
    organization: str = typer.Option(..., "--organization", "--org", help=_ORG_HELP),
    search: str | None = typer.Option(None, "--search", help="Text to filter by."),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """List the tags of an organization by category (``get_tags``)."""

    async def factory(client: PipefyClient):
        return {"tagsByCategory": await client.get_tags(organization, search=search)}

    run_cli_command(ctx, json_out, factory)


@tag_app.command("resource")
def tag_resource(
    ctx: typer.Context,
    resource_type: str = typer.Option(..., "--type", help=_TYPE_HELP),
    resource_uuid: str = typer.Option(..., "--resource", help=_RESOURCE_HELP),
    search: str | None = typer.Option(None, "--search", help="Text to filter by."),
    first: int = typer.Option(
        RESOURCE_TAGS_DEFAULT_PAGE_SIZE,
        "--first",
        help=f"Categories per page, 1 to {RESOURCE_TAGS_MAX_PAGE_SIZE}.",
    ),
    after: str | None = typer.Option(None, "--after", help="Cursor of the next page."),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """List every organization tag with ``onResource`` for one resource (``get_resource_tags``).

    The tags on the resource are the ones with ``onResource: true``.
    """
    resource = _parse_or_exit(
        lambda: TaggedResource.parse(resource_type, resource_uuid)
    )
    page_size = validate_cards_page_size(first, max_size=RESOURCE_TAGS_MAX_PAGE_SIZE)

    async def factory(client: PipefyClient):
        page = await client.get_resource_tags(
            resource, search=search, first=page_size, after=after
        )
        return {"tagsByCategoryOnResource": page}

    run_cli_command(ctx, json_out, factory)


@tag_app.command("create")
def tag_create(
    ctx: typer.Context,
    organization: str = typer.Option(..., "--organization", "--org", help=_ORG_HELP),
    name: str = typer.Option(..., "--name", "-n", help="Tag name."),
    description: str | None = typer.Option(None, "--description"),
    category: str | None = typer.Option(
        None,
        "--category",
        help=(
            "Tag category UUID (from `pipefy tag list`). Omit it to use the "
            "default category of the organization."
        ),
    ),
    visible_to_members: bool | None = typer.Option(
        None, "--visible-to-members/--no-visible-to-members"
    ),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """Create a tag (``create_tag``). The CLI has no command to delete a tag.

    When the API saves the tag in a category other than ``--category``, the
    command exits 1 and prints the tag UUID and that category. Do not create
    the tag again: change its category with ``pipefy tag update``. With
    ``--json``, stdout holds ``success: false`` and an ``error`` object with
    ``code`` ``TAG_CATEGORY_MISMATCH``, ``message`` and ``details``.
    """
    new_tag = _parse_or_exit(
        lambda: NewTag.parse(
            name,
            description=description,
            tag_category_uuid=category,
            visible_to_members=visible_to_members,
        )
    )

    async def factory(client: PipefyClient):
        try:
            tag = await client.create_tag(organization, new_tag)
        except TagCategoryMismatchError as exc:
            if not json_out:
                raise
            return _json_failure(exc)
        return {"createTag": tag}

    run_cli_command(ctx, json_out, factory, exit_1_on_unsuccessful=True)


@tag_app.command("update")
def tag_update(
    ctx: typer.Context,
    tag_uuid: str = typer.Option(
        ..., "--tag", help="Tag UUID (from `pipefy tag list`)."
    ),
    name: str | None = typer.Option(None, "--name", "-n"),
    description: str | None = typer.Option(None, "--description"),
    category: str | None = typer.Option(
        None,
        "--category",
        help=(
            "Tag category UUID (from `pipefy tag list`). Omit it to keep the "
            "current category."
        ),
    ),
    visible_to_members: bool | None = typer.Option(
        None, "--visible-to-members/--no-visible-to-members"
    ),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """Change a tag (``update_tag``). The command sends only the options you give."""
    update = _parse_or_exit(
        lambda: TagUpdate.parse(
            tag_uuid,
            name=name,
            description=description,
            tag_category_uuid=category,
            visible_to_members=visible_to_members,
        )
    )

    async def factory(client: PipefyClient):
        return {"updateTag": await client.update_tag(update)}

    run_cli_command(ctx, json_out, factory)


def _run_resource_tags_change(
    ctx: typer.Context,
    json_out: bool,
    *,
    resource_type: str,
    resource_uuid: str,
    operation: str,
    tag_uuids: list[str],
) -> None:
    change = _parse_or_exit(
        lambda: ResourceTagsChange.parse(
            resource_type=resource_type,
            resource_uuid=resource_uuid,
            operation=operation,
            tag_uuids=tag_uuids,
        )
    )

    async def factory(client: PipefyClient):
        try:
            result = await client.update_resource_tags(change)
        except ResourceTagsNotUpdatedError as exc:
            if not json_out:
                raise
            return _json_failure(exc)
        return {change.operation.mutation_name: result}

    run_cli_command(ctx, json_out, factory, exit_1_on_unsuccessful=True)


@tag_app.command("add")
def tag_add(
    ctx: typer.Context,
    resource_type: str = typer.Option(..., "--type", help=_TYPE_HELP),
    resource_uuid: str = typer.Option(..., "--resource", help=_RESOURCE_HELP),
    tag_uuids: list[str] = typer.Option(
        ..., "--tag", help="Tag UUID to add. Repeat for more tags."
    ),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """Add tags to a resource (``update_resource_tags`` with ``ADD``). Other tags stay.

    When the API does not apply every tag, the command prints the API errors
    and exits 1. With ``--json``, stdout holds ``success: false`` and an
    ``error`` object with ``code`` ``RESOURCE_TAGS_NOT_UPDATED``, ``message``
    and ``details``.
    """
    _run_resource_tags_change(
        ctx,
        json_out,
        resource_type=resource_type,
        resource_uuid=resource_uuid,
        operation="ADD",
        tag_uuids=tag_uuids,
    )


@tag_app.command("remove")
def tag_remove(
    ctx: typer.Context,
    resource_type: str = typer.Option(..., "--type", help=_TYPE_HELP),
    resource_uuid: str = typer.Option(..., "--resource", help=_RESOURCE_HELP),
    tag_uuids: list[str] = typer.Option(
        ..., "--tag", help="Tag UUID to remove. Repeat for more tags."
    ),
    json_out: bool = typer.Option(False, "--json", "-j"),
) -> None:
    """Remove tags from a resource (``update_resource_tags`` with ``REMOVE``).

    Other tags stay, and the removed tags still exist in the organization.

    When the API does not apply every tag, the command prints the API errors
    and exits 1. With ``--json``, stdout holds ``success: false`` and an
    ``error`` object with ``code`` ``RESOURCE_TAGS_NOT_UPDATED``, ``message``
    and ``details``.
    """
    _run_resource_tags_change(
        ctx,
        json_out,
        resource_type=resource_type,
        resource_uuid=resource_uuid,
        operation="REMOVE",
        tag_uuids=tag_uuids,
    )
