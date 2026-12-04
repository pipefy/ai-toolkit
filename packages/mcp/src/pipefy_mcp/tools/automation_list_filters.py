"""Parse the ``automations`` listing filters that automation read tools share."""

from __future__ import annotations

from typing import Any

from pipefy_sdk import (
    AUTOMATION_EVENT_IDS,
    AUTOMATION_SORT_BY,
    AUTOMATION_SORT_ORDER,
    unscoped_automation_list_filters,
)
from typing_extensions import TypedDict

from pipefy_mcp.core.tool_error_envelope import tool_error
from pipefy_mcp.tools.validation_helpers import validate_optional_tool_id_list


class AutomationListFilters(TypedDict):
    """Checked filters for the ``automations`` root query, as client keyword arguments."""

    action_ids: list[str] | None
    event_id: str | None
    active: bool | None
    search: str | None
    sort_by: str | None
    sort_order: str | None


def invalid_choice_error(
    label: str, value: str | None, allowed: tuple[str, ...]
) -> dict[str, Any] | None:
    """Return the error payload when ``value`` is set and not one of ``allowed``."""
    if value is None or value in allowed:
        return None
    return tool_error(
        f"Invalid '{label}': received {value!r}, expected one of {list(allowed)}."
    )


def parse_automation_list_filters(
    *,
    action_ids: list[str | int] | None,
    event_id: str | None,
    active: bool | None,
    search: str | None,
    sort_by: str | None,
    sort_order: str | None,
) -> tuple[AutomationListFilters | None, dict[str, Any] | None]:
    """Check the listing filters before any API call.

    Returns ``(filters, None)``, or ``(None, error_payload)`` when an enum value
    is not one the API accepts or ``action_ids`` is an empty list. A blank
    ``search`` becomes ``None`` so it does not filter.
    """
    normalized_action_ids, err = validate_optional_tool_id_list(
        action_ids, "action_ids"
    )
    if err is not None:
        return None, err
    for label, value, allowed in (
        ("event_id", event_id, AUTOMATION_EVENT_IDS),
        ("sort_by", sort_by, AUTOMATION_SORT_BY),
        ("sort_order", sort_order, AUTOMATION_SORT_ORDER),
    ):
        err = invalid_choice_error(label, value, allowed)
        if err is not None:
            return None, err
    filters: AutomationListFilters = {
        "action_ids": normalized_action_ids,
        "event_id": event_id,
        "active": active,
        "search": (search or "").strip() or None,
        "sort_by": sort_by,
        "sort_order": sort_order,
    }
    return filters, None


def missing_list_scope_error(
    organization_id: str | None,
    pipe_id: str | None,
    filters: AutomationListFilters,
) -> dict[str, Any] | None:
    """Return the error payload when a filter is set and no organization or pipe is given."""
    unscoped = unscoped_automation_list_filters(organization_id, pipe_id, filters)
    if not unscoped:
        return None
    return tool_error(
        f"Missing 'organization_id' or 'pipe_id': received {unscoped} with no "
        "scope, expected one of the two when a filter or sort argument is set."
    )


__all__ = [
    "AutomationListFilters",
    "invalid_choice_error",
    "missing_list_scope_error",
    "parse_automation_list_filters",
]
