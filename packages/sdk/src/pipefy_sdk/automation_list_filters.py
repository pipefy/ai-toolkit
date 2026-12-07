"""GraphQL variables for the filters of the ``automations`` root query.

``get_automations`` and ``get_automation_execution_metrics`` read the same
connection, so both build its filter variables here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def automation_list_filter_variables(
    *,
    action_ids: list[str] | None = None,
    event_id: str | None = None,
    active: bool | None = None,
    search: str | None = None,
    sort_by: str | None = None,
    sort_order: str | None = None,
) -> dict[str, Any]:
    """Map the optional ``automations`` filters to variables, leaving out unset ones.

    An empty ``action_ids`` list and a blank ``search`` count as unset. A
    ``search`` with text is sent without its outer whitespace. ``sort`` is an
    ``AutomationSortCriteria`` that holds only the fields given, so a caller can
    sort by field alone, by order alone, or by both.
    """
    variables: dict[str, Any] = {}
    if action_ids:
        variables["actionIds"] = action_ids
    if event_id is not None:
        variables["eventId"] = event_id
    if active is not None:
        variables["active"] = active
    search_text = (search or "").strip()
    if search_text:
        variables["search"] = search_text
    sort = {
        key: value
        for key, value in (("by", sort_by), ("order", sort_order))
        if value is not None
    }
    if sort:
        variables["sort"] = sort
    return variables


def unscoped_automation_list_filters(
    organization_id: str | None,
    pipe_id: str | None,
    filters: Mapping[str, object],
) -> list[str]:
    """Name the entries of ``filters`` that are set when no organization or pipe is given.

    The ``automations`` query needs an organization. Without ``organization_id``
    or ``pipe_id`` the list cannot run, and an empty page would tell the caller
    that no rule matches. A value of ``False`` is a filter. Returns ``[]`` when a
    scope is given or every entry is ``None``.
    """
    if organization_id is not None or pipe_id is not None:
        return []
    return [name for name, value in filters.items() if value is not None]


__all__ = ["automation_list_filter_variables", "unscoped_automation_list_filters"]
