"""GraphQL variables for the filters of the ``automations`` root query.

``get_automations`` and ``get_automation_execution_metrics`` read the same
connection, so both build its filter variables here.
"""

from __future__ import annotations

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


__all__ = ["automation_list_filter_variables"]
