"""Help text for the automation filters that several commands share."""

from __future__ import annotations

USAGE_FILTERS_HELP = (
    "Optional JSON object (FilterParams) with the keys action, event, "
    "pipes (pipe UUIDs), and status. Each key takes a list."
)
USAGE_SORT_HELP = "Optional JSON object (SortCriteria) with the keys by and order."
