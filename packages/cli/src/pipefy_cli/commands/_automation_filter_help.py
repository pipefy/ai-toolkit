"""Help text for the automation filters that several commands share."""

from __future__ import annotations

USAGE_FILTERS_HELP = (
    "Optional JSON object (FilterParams) with the keys action, event, "
    "pipes (pipe UUIDs), and status. Each key takes a list."
)
AUTOMATIONS_USAGE_FILTERS_HELP = (
    f"{USAGE_FILTERS_HELP} The schema also accepts tagsUuids, but in tests the "
    "API failed with a server error or ignored it. To filter or group by tag, "
    "read the tags on each row."
)
USAGE_SORT_HELP = "Optional JSON object (SortCriteria) with the keys by and order."
