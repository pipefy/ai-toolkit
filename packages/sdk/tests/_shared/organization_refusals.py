"""The exception the SDK raises for an organization it refuses.

MCP and CLI tests that check how a layer shows that refusal take its text from
here, so a change to the SDK's message is noticed instead of copied by hand.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from pipefy_sdk.utils.organization_identifiers import resolve_organization_uuid


async def sdk_organization_refusal(organization: str | int) -> ValueError:
    """Return the real ``ValueError`` for an organization that cannot be resolved.

    The lookup finds no organization, so a numeric id fails as "not found" and a
    string that is neither a uuid nor a number fails before any lookup.
    """
    executor = AsyncMock(return_value={"organization": None})
    with pytest.raises(ValueError) as refusal:
        await resolve_organization_uuid(executor, organization)
    return refusal.value
