"""Help text for the automation filters that several commands share."""

from __future__ import annotations

from pipefy_sdk import AUTOMATION_EVENT_IDS, AUTOMATION_SORT_BY, AUTOMATION_SORT_ORDER

ACTION_FILTER_HELP = "Action ID to filter by (repeat for multiple)."
EVENT_FILTER_HELP = f"Filter by trigger event: {' | '.join(AUTOMATION_EVENT_IDS)}."
ACTIVE_FILTER_HELP = "Filter enabled (--active) or disabled (--inactive) automations."
SEARCH_FILTER_HELP = "Free-text match on automation name."
SORT_BY_HELP = f"Sort field: {' | '.join(AUTOMATION_SORT_BY)}."
SORT_ORDER_HELP = f"Sort direction: {' | '.join(AUTOMATION_SORT_ORDER)}."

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
