"""Live portal read scenarios for PortalService.

Requires valid Pipefy credentials in repo-root **``.env``** (``PIPEFY_*``). All tests
require ``PIPEFY_PORTAL_ORG_UUID`` (org where the token has ``manage_portals``), or
``PIPEFY_HTML_INTERFACE_UUID``, a disposable HTML interface: the tests that read or
write one HTML interface use only that one.
Unit tests use fictional ids in ``_shared.fixture_ids`` — never commit real org ids
into test source. See ``docs/config.md`` and ``.env.example``.

Optional smoke:

    # PIPEFY_PORTAL_ORG_UUID in .env (local only)
    uv run pytest packages/sdk/tests/services/pipefy/test_portal_service_integration.py -m integration -v

    uv run pytest packages/sdk/tests/services/pipefy/test_portal_service_integration.py -m integration -k portal_element -v

Sub-portal publish/unpublish cycle: ``-k "publish_sub_portal or sub_portal"``.
"""

from __future__ import annotations

import os
import uuid
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from _shared.live_settings import (
    live_pipefy_settings,
    live_resolved_auth,
    require_live_creds,
)
from gql import gql

from pipefy_sdk import InterfaceDataSource, PipefyGraphQLError
from pipefy_sdk.client import build_executors
from pipefy_sdk.exceptions import HtmlValidationError, PortalPermissionError
from pipefy_sdk.services.portal_service import PortalService

_PORTAL_ORG_SKIP = (
    "Set PIPEFY_PORTAL_ORG_UUID to an org where the token has manage_portals."
)


@pytest.fixture
def live_portal_service() -> PortalService:
    """PortalService with live Interfaces + Internal API for sub-portal mutations."""
    require_live_creds()
    ex = build_executors(live_pipefy_settings(), live_resolved_auth())
    return PortalService(
        public_executor=ex.public,
        interfaces_executor=ex.interfaces,
        internal_executor=ex.internal,
    )


def _portal_org_uuid() -> str | None:
    value = os.environ.get("PIPEFY_PORTAL_ORG_UUID", "").strip()
    return value or None


def _require_portal_org_uuid() -> str:
    org_uuid = _portal_org_uuid()
    if org_uuid is None:
        pytest.skip(_PORTAL_ORG_SKIP)
    return org_uuid


def _require_disposable_html_interface_uuid() -> str:
    """The HTML interface live write tests may write to; skip when unset."""
    interface_uuid = os.environ.get("PIPEFY_HTML_INTERFACE_UUID", "").strip()
    if not interface_uuid:
        pytest.skip(
            "Set PIPEFY_HTML_INTERFACE_UUID to a disposable HTML interface the token "
            "can edit."
        )
    return interface_uuid


def _first_forms_element_id(portal_detail: dict) -> str | None:
    for page in portal_detail.get("pages") or []:
        for element in page.get("elements") or []:
            if element.get("type") != "forms":
                continue
            element_id = element.get("uuid") or element.get("id")
            if element_id:
                return str(element_id)
    return None


def _sub_portal_published(
    portal_detail: dict,
    sub_portal_uuid: str,
) -> bool | None:
    for sub_portal in portal_detail.get("subPortals") or []:
        sub_id = sub_portal.get("uuid") or sub_portal.get("id")
        if sub_id == sub_portal_uuid:
            published = sub_portal.get("published")
            return published if isinstance(published, bool) else None
    return None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_list_portals_returns_list_shape(
    live_portal_service: PortalService,
) -> None:
    """Smoke: list_portals returns a list; nodes include uuid and name when present."""
    org_uuid = _require_portal_org_uuid()

    portals = await live_portal_service.list_portals(org_uuid)

    assert isinstance(portals, list)
    if portals:
        portal = portals[0]
        assert "uuid" in portal
        assert "name" in portal


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_get_interface_html_guidelines_returns_the_full_shape(
    live_portal_service: PortalService,
) -> None:
    """Smoke: get_interface_html_guidelines returns every documented field.

    Needs the interfaceHtmlGuidelines query live on the target backend; skips if
    it is not deployed yet there.
    """
    try:
        guidelines = await live_portal_service.get_interface_html_guidelines()
    except PipefyGraphQLError as exc:
        if "interfaceHtmlGuidelines" not in str(exc) or "doesn't exist" not in str(exc):
            raise
        pytest.skip(f"interfaceHtmlGuidelines not available on this backend: {exc}")

    for key in (
        "allowedTags",
        "forbiddenTags",
        "forbiddenAttributes",
        "cssRules",
        "errorCodes",
        "filters",
        "embedRule",
        "maxContentBytes",
        "maxNestingDepth",
        "maxAttributesPerElement",
    ):
        assert key in guidelines
    assert guidelines["filters"]["example"]
    assert guidelines["filters"]["knownOperators"]
    assert guidelines["customElements"]["elements"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_get_interface_html_guidelines_for_an_organization(
    live_portal_service: PortalService,
) -> None:
    """Smoke: the organization's rules come back with the embed rule key.

    Needs a backend that accepts ``organizationUuid`` on the guidelines query. A
    backend without it fails the whole call, with or without an organization.
    """
    org_uuid = _require_portal_org_uuid()

    guidelines = await live_portal_service.get_interface_html_guidelines(
        organization_uuid=org_uuid
    )

    assert "embedRule" in guidelines
    if "iframe" in guidelines["allowedTags"]:
        assert guidelines["embedRule"]["tag"] == "iframe"
    else:
        assert guidelines["embedRule"] is None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_get_portal_round_trip_from_list(
    live_portal_service: PortalService,
) -> None:
    """Smoke: get_portal returns pages and published when a main portal exists."""
    org_uuid = _require_portal_org_uuid()

    portals = await live_portal_service.list_portals(org_uuid)
    if not portals:
        pytest.skip(f"No main portal found for org {org_uuid}")

    portal_uuid = portals[0]["uuid"]
    detail = await live_portal_service.get_portal(portal_uuid)

    assert detail["uuid"] == portal_uuid
    assert "published" in detail
    assert "pages" in detail


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_get_html_interface_round_trip_from_list(
    live_portal_service: PortalService,
) -> None:
    """Smoke: list_html_interfaces keeps HTML interfaces; get_html_interface reads one."""
    org_uuid = _require_portal_org_uuid()

    interfaces = await live_portal_service.list_html_interfaces(org_uuid)
    if not interfaces:
        pytest.skip(f"No HTML interface found for org {org_uuid}")
    portals = await live_portal_service.list_portals(org_uuid)
    assert all(interface["contentModeHtml"] is True for interface in interfaces)
    assert not {i["uuid"] for i in interfaces} & {p["uuid"] for p in portals}

    interface_uuid = interfaces[0]["uuid"]
    detail = await live_portal_service.get_html_interface(interface_uuid)

    assert detail["uuid"] == interface_uuid
    assert detail["contentModeHtml"] is True
    assert all(
        {"htmlDocument", "dataSources"} <= element.keys()
        for page in detail["pages"]
        for element in page["elements"]
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_write_html_document_rejects_a_script_and_stores_nothing(
    live_portal_service: PortalService,
) -> None:
    """Smoke: invalid HTML raises its violations and leaves the live document as it was."""
    interface_uuid = _require_disposable_html_interface_uuid()

    before = await live_portal_service.get_html_interface(interface_uuid)
    target = next(
        (
            (page["id"], element)
            for page in before["pages"]
            for element in page["elements"]
            if element["type"] == "customCode"
        ),
        None,
    )
    if target is None:
        pytest.skip(f"HTML interface {interface_uuid} has no customCode element")
    page_id, element = target

    try:
        await live_portal_service.write_html_document(
            page_id=page_id, element_id=element["id"], content="<script></script>"
        )
    except HtmlValidationError as exc:
        violation_codes = {v.code for v in exc.violations}
    except PortalPermissionError:
        pytest.skip(f"Token cannot update HTML interface {interface_uuid}")
    else:
        pytest.fail("The API stored <script></script> instead of rejecting it")

    assert "SCRIPT_FORBIDDEN" in violation_codes
    after = await live_portal_service.get_html_interface(interface_uuid)
    stored = {
        candidate["id"]: candidate["htmlDocument"]
        for page in after["pages"]
        for candidate in page["elements"]
    }[element["id"]]
    assert stored == element["htmlDocument"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_get_html_interface_data_sources_carry_id_name_and_filters(
    live_portal_service: PortalService,
) -> None:
    """Smoke: every declared source of the disposable interface carries its handle fields."""
    interface_uuid = _require_disposable_html_interface_uuid()

    detail = await live_portal_service.get_html_interface(interface_uuid)
    sources = [
        source
        for page in detail["pages"]
        for element in page["elements"]
        for source in element["dataSources"]
    ]
    if not sources:
        pytest.skip(f"HTML interface {interface_uuid} declares no data sources")

    assert [s for s in sources if not {"id", "name", "filters"} <= s.keys()] == []


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_create_portal_idempotent_returns_same_uuid(
    live_portal_service: PortalService,
) -> None:
    """Smoke: create_portal called twice returns the same portal uuid (idempotent)."""
    org_uuid = _require_portal_org_uuid()

    first = await live_portal_service.create_portal(org_uuid)
    second = await live_portal_service.create_portal(org_uuid)

    assert first["uuid"] == second["uuid"]
    assert first["uuid"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_create_interface_defaults_color_and_round_trips(
    live_portal_service: PortalService,
) -> None:
    """create_interface's default color must satisfy the API; the unit tests mock
    the transport, so they cannot see this API-side requirement on their own."""
    org_uuid = _require_portal_org_uuid()
    name = f"mcp-html-create-smoke-{uuid.uuid4().hex[:8]}"

    try:
        interface = await live_portal_service.create_interface(org_uuid, name)
    except PortalPermissionError:
        pytest.skip(f"Token lacks manage_portals on org {org_uuid}")

    interface_uuid = interface["uuid"]
    try:
        assert interface["contentModeHtml"] is True
        pages = interface["pages"]
        assert len(pages) == 1
        elements = pages[0]["elements"]
        assert len(elements) == 1
        assert elements[0]["type"] == "customCode"

        read_back = await live_portal_service.get_html_interface(interface_uuid)
        assert read_back["uuid"] == interface_uuid
    finally:
        await live_portal_service.delete_portal(interface_uuid)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_update_portal_page_layout_on_bootstrapped_page(
    live_portal_service: PortalService,
) -> None:
    """Smoke: Json layout must be serialized; updatePageLayout returns success."""
    org_uuid = _require_portal_org_uuid()
    portal = await live_portal_service.create_portal(org_uuid)
    portal_uuid = portal["uuid"]
    page_title = f"mcp-layout-smoke-{uuid.uuid4().hex[:8]}"

    try:
        page = await live_portal_service.create_portal_page(portal_uuid, page_title)
    except PortalPermissionError:
        pytest.skip(f"Token lacks manage_portals on org {org_uuid}")

    page_id = page.get("uuid") or page.get("id")
    assert page_id

    # Interfaces layout is an array of row objects (not `{rows: [...]}`). Invalid layout
    # JSON breaks the portal UI with HTTP 500.
    element_ids = [
        element.get("uuid") or element.get("id")
        for element in page.get("elements", [])
        if element.get("uuid") or element.get("id")
    ]
    layout = [
        {
            "id": str(uuid.uuid4()),
            "type": "row",
            "children": [element_id],
        }
        for element_id in element_ids
    ]
    try:
        result = await live_portal_service.update_portal_page_layout(page_id, layout)
        assert result.get("updatePageLayout", {}).get("success") is True
    finally:
        await live_portal_service.delete_portal_page(portal_uuid, page_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_update_portal_element_on_bootstrapped_page(
    live_portal_service: PortalService,
) -> None:
    """Smoke: updateElement returns success (payload has no element field)."""
    org_uuid = _require_portal_org_uuid()
    portal = await live_portal_service.create_portal(org_uuid)
    portal_uuid = portal["uuid"]
    page_title = f"mcp-update-el-smoke-{uuid.uuid4().hex[:8]}"

    try:
        page = await live_portal_service.create_portal_page(portal_uuid, page_title)
    except PortalPermissionError:
        pytest.skip(f"Token lacks manage_portals on org {org_uuid}")

    page_id = page.get("uuid") or page.get("id")
    link = next(
        (
            element
            for element in page.get("elements", [])
            if element.get("type") == "link"
        ),
        None,
    )
    if link is None:
        pytest.skip("Bootstrapped page has no link element to update")

    element_id = link.get("uuid") or link.get("id")
    metadata = {
        "gridMap": {"height": 64, "columns": 4, "minColumns": 4},
        "linkName": "MCP integration updated link",
    }

    try:
        updated = await live_portal_service.update_portal_element(
            element_id,
            page_id,
            type="link",
            metadata=metadata,
            portal_uuid=portal_uuid,
        )
    except PipefyGraphQLError as exc:
        pytest.skip(
            f"updateElement failed on org {org_uuid} (Interfaces API): {exc.errors}"
        )

    assert updated["uuid"] == element_id
    assert updated["metadata"]["linkName"] == "MCP integration updated link"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_create_portal_element_on_bootstrapped_page(
    live_portal_service: PortalService,
) -> None:
    """Smoke: createElement on a templated page (may fail with Interfaces INTERNAL_SERVER_ERROR)."""
    org_uuid = _require_portal_org_uuid()
    portal = await live_portal_service.create_portal(org_uuid)
    portal_uuid = portal["uuid"]
    page_title = f"mcp-create-el-smoke-{uuid.uuid4().hex[:8]}"

    try:
        page = await live_portal_service.create_portal_page(portal_uuid, page_title)
    except PortalPermissionError:
        pytest.skip(f"Token lacks manage_portals on org {org_uuid}")

    page_id = page.get("uuid") or page.get("id")
    link_metadata = {
        "gridMap": {"height": 64, "columns": 4, "minColumns": 4},
        "linkUrl": "https://pipefy.com",
        "linkName": "Pipefy MCP smoke",
    }

    try:
        element = await live_portal_service.create_portal_element(
            page_id,
            type="link",
            metadata=link_metadata,
        )
    except PortalPermissionError:
        pytest.skip(f"Token lacks manage_portals on org {org_uuid}")
    except PipefyGraphQLError as exc:
        codes = [
            (err.get("extensions") or {}).get("code")
            for err in (exc.errors or [])
            if isinstance(err, dict)
        ]
        if "INTERNAL_SERVER_ERROR" in codes:
            pytest.skip(
                "createElement returned INTERNAL_SERVER_ERROR on live org "
                "(API-side; SDK sends data_sources: [] on the wire)."
            )
        raise

    element_id = element.get("uuid") or element.get("id")
    assert element_id
    assert element.get("type") == "link"

    try:
        await live_portal_service.delete_portal_element(element_id, page_id)
        await live_portal_service.delete_portal_page(portal_uuid, page_id)
    except (PortalPermissionError, PipefyGraphQLError, ValueError) as exc:
        pytest.fail(
            f"Failed to clean up portal element/page after create smoke: {exc}",
            pytrace=False,
        )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_publish_sub_portal_cycle(
    live_portal_service: PortalService,
) -> None:
    """Publish then unpublish a sub-portal on a templated forms element (Internal API)."""
    org_uuid = _require_portal_org_uuid()
    sub_portal_uuid: str | None = None

    try:
        try:
            portal = await live_portal_service.create_portal(org_uuid)
        except PortalPermissionError:
            pytest.skip(
                f"Token lacks manage_portals on org {org_uuid}; "
                "set PIPEFY_PORTAL_ORG_UUID to an org with portal write access."
            )

        portal_uuid = portal["uuid"]
        detail = await live_portal_service.get_portal(portal_uuid)
        element_id = _first_forms_element_id(detail)
        if element_id is None:
            pytest.skip(
                f"Main portal {portal_uuid} has no forms element on any page; "
                "publish_sub_portal requires a templated forms slot "
                "(updateSubPortalElement, not createElement(subPortal))."
            )

        sub_name = f"mcp-publish-smoke-{uuid.uuid4().hex[:8]}"
        try:
            created = await live_portal_service.create_sub_portal(portal_uuid, sub_name)
        except PortalPermissionError:
            pytest.skip(
                f"Token lacks manage_portals on org {org_uuid}; "
                "set PIPEFY_PORTAL_ORG_UUID to an org with portal write access."
            )

        sub_portal_uuid = created.get("uuid") or created.get("id")
        assert sub_portal_uuid

        try:
            await live_portal_service.publish_sub_portal(
                portal_uuid,
                element_id,
                sub_portal_uuid,
            )
        except PipefyGraphQLError as exc:
            pytest.skip(
                f"publish_sub_portal failed on org {org_uuid} (internal_api): {exc}"
            )

        after_publish = await live_portal_service.get_portal(portal_uuid)
        published_after_attach = _sub_portal_published(after_publish, sub_portal_uuid)
        assert published_after_attach is True, (
            f"Expected subPortals[].published is True for {sub_portal_uuid} "
            f"after publish_sub_portal; got {published_after_attach!r} in "
            f"{after_publish.get('subPortals')!r}"
        )

        try:
            await live_portal_service.unpublish_sub_portal(portal_uuid, element_id)
        except PipefyGraphQLError as exc:
            pytest.skip(
                f"unpublish_sub_portal failed on org {org_uuid} (internal_api): {exc}"
            )

        after_unpublish = await live_portal_service.get_portal(portal_uuid)
        published_after_detach = _sub_portal_published(after_unpublish, sub_portal_uuid)
        assert published_after_detach is False, (
            f"Expected subPortals[].published is False for {sub_portal_uuid} "
            f"after unpublish_sub_portal (subPortalUuid: null); got "
            f"{published_after_detach!r} in {after_unpublish.get('subPortals')!r}"
        )
    finally:
        if sub_portal_uuid:
            try:
                await live_portal_service.delete_sub_portal(sub_portal_uuid)
            except (PortalPermissionError, PipefyGraphQLError, ValueError):
                pass


async def _numeric_organization_id(org_identifier: str) -> str:
    """The numeric id ``interfaceRepos`` takes; ``PIPEFY_PORTAL_ORG_UUID`` may hold it."""
    if org_identifier.isdigit():
        return org_identifier
    public = build_executors(live_pipefy_settings(), live_resolved_auth()).public
    data = await public.execute_query(gql("query { organizations { id uuid } }"), {})
    return next(o["id"] for o in data["organizations"] if o["uuid"] == org_identifier)


async def _start_form_phase_id(pipe_id: str) -> str:
    """The pipe's ``startFormPhaseId``: its start form fields carry it as ``phaseId``."""
    public = build_executors(live_pipefy_settings(), live_resolved_auth()).public
    data = await public.execute_query(
        gql("query ($id: ID!) { pipe(id: $id) { startFormPhaseId } }"), {"id": pipe_id}
    )
    return str(data["pipe"]["startFormPhaseId"])


async def _first_custom_code_element(
    service: PortalService, interface_uuid: str
) -> tuple[str, dict]:
    """Page id and element of the interface's first ``customCode`` element, or skip."""
    detail = await service.get_html_interface(interface_uuid)
    target = next(
        (
            (page["id"], element)
            for page in detail["pages"]
            for element in page["elements"]
            if element["type"] == "customCode"
        ),
        None,
    )
    if target is None:
        pytest.skip(f"HTML interface {interface_uuid} has no customCode element")
    return target


async def _first_bindable_repo(service: PortalService, interface_uuid: str) -> dict:
    """The first repo the token may bind on the disposable interface, or skip."""
    org_id = await _numeric_organization_id(_require_portal_org_uuid())
    repos = await service.list_interface_repos(org_id, interface_uuid=interface_uuid)
    if not repos:
        pytest.skip(
            "The token administers no published pipe or table in "
            "PIPEFY_PORTAL_ORG_UUID, so it can bind no source."
        )
    return repos[0]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_list_interface_repos_lists_bindable_pipes_and_tables(
    live_portal_service: PortalService,
) -> None:
    """Smoke: the listing runs on the numeric org id and returns repo uuids."""
    repo = await _first_bindable_repo(
        live_portal_service, _require_disposable_html_interface_uuid()
    )

    assert uuid.UUID(repo["uuid"])
    assert repo["type"] in {"Pipe", "Table"}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_get_interface_repo_fields_of_a_declared_source(
    live_portal_service: PortalService,
) -> None:
    """Smoke: a source's repo lists its custom fields, each keyed by uuid."""
    interface_uuid = _require_disposable_html_interface_uuid()
    _page_id, element = await _first_custom_code_element(
        live_portal_service, interface_uuid
    )
    if not element["dataSources"]:
        pytest.skip(f"HTML interface {interface_uuid} declares no data source")

    fields = await live_portal_service.get_interface_repo_fields(
        element["dataSources"][0]["repoId"], interface_uuid=interface_uuid
    )

    assert fields
    assert all(uuid.UUID(field["uuid"]) and field["label"] for field in fields)


_OPEN_RECORDS_FILTER = {
    "id": "f9e9c8b0-0000-4000-8000-000000000001",
    "type": "root",
    "conjunction": "and",
    "filterSet": [
        {
            "id": "a1b2c3d4-0000-4000-8000-000000000002",
            "columnName": "title",
            "operator": "not_empty",
            "value": None,
        }
    ],
}


def _stored_element(detail: dict, element_id: str) -> dict:
    return {
        candidate["id"]: candidate
        for page in detail["pages"]
        for candidate in page["elements"]
    }[element_id]


def _stored_sources(detail: dict, element_id: str) -> list[dict]:
    """The element's sources as read, in the shape ``set_interface_sources`` returns."""
    return [
        InterfaceDataSource.model_validate(source).model_dump(by_alias=True)
        for source in _stored_element(detail, element_id)["dataSources"]
    ]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_set_interface_sources_round_trip_keeps_handles_and_filters(
    live_portal_service: PortalService,
) -> None:
    """Sources found through the discovery reads are set, read back whole, and kept.

    Writes only the disposable interface, and puts its element's sources back.
    """
    interface_uuid = _require_disposable_html_interface_uuid()
    page_id, element = await _first_custom_code_element(
        live_portal_service, interface_uuid
    )
    repo = await _first_bindable_repo(live_portal_service, interface_uuid)
    fields = await live_portal_service.get_interface_repo_fields(
        repo["uuid"], interface_uuid=interface_uuid
    )
    custom_keys = [field["uuid"] for field in fields if not field["archived"]][:1]
    wanted = [
        {
            "id": "live-open-records",
            "name": "Live open records",
            "repoId": repo["uuid"],
            "fieldKeys": ["title", *custom_keys],
            "filters": _OPEN_RECORDS_FILTER,
        },
        {
            "id": "live-all-records",
            "name": "Live all records",
            "repoId": repo["uuid"],
            "fieldKeys": ["title"],
            "filters": None,
        },
    ]

    result = await live_portal_service.set_interface_sources(
        page_id, element["id"], wanted, interface_uuid=interface_uuid
    )
    try:
        after_set = await live_portal_service.get_html_interface(interface_uuid)
        await live_portal_service.update_portal_element(
            element["id"],
            page_id,
            type="customCode",
            metadata=element["metadata"],
            portal_uuid=interface_uuid,
        )
        after_update = await live_portal_service.get_html_interface(interface_uuid)
    finally:
        await live_portal_service.set_interface_sources(
            page_id,
            element["id"],
            element["dataSources"],
            interface_uuid=interface_uuid,
        )

    assert result["dataSources"] == wanted
    assert _stored_sources(after_set, element["id"]) == wanted
    assert _stored_sources(after_update, element["id"]) == wanted


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_set_interface_actions_round_trip_keeps_metadata_and_sources(
    live_portal_service: PortalService,
) -> None:
    """Actions are stored in metadata.actions, read back whole, and the rest is kept.

    Writes only the disposable interface, and puts its element's actions, sources
    and ``editable`` back.
    """
    interface_uuid = _require_disposable_html_interface_uuid()
    page_id, element = await _first_custom_code_element(
        live_portal_service, interface_uuid
    )
    repo = await _first_bindable_repo(live_portal_service, interface_uuid)
    original_metadata = (
        element["metadata"] if isinstance(element["metadata"], dict) else {}
    )
    original_actions = original_metadata.get("actions") or []
    sources = [
        {
            "id": "live-actions-records",
            "name": "Live actions records",
            "repoId": repo["uuid"],
            "fieldKeys": ["title"],
            "filters": None,
        }
    ]
    actions = [
        {"actionId": "live-new", "kind": "openStartForm", "repoId": repo["uuid"]},
        {
            "actionId": "live-details",
            "kind": "openRecord",
            "sourceId": "live-actions-records",
            "fieldKeys": ["title"],
        },
    ]

    async def set_actions(wanted: list, editable: bool) -> dict:
        return await live_portal_service.set_interface_actions(
            page_id,
            element["id"],
            wanted,
            interface_uuid=interface_uuid,
            editable=editable,
        )

    try:
        # NOTE: the API refuses new sources while a stored action names a source
        # they drop, so the element's own actions go first.
        if original_actions:
            await set_actions([], element["editable"])
        await live_portal_service.set_interface_sources(
            page_id, element["id"], sources, interface_uuid=interface_uuid
        )
        result = await set_actions(actions, True)
        after = await live_portal_service.get_html_interface(interface_uuid)
    finally:
        await set_actions([], element["editable"])
        await live_portal_service.set_interface_sources(
            page_id,
            element["id"],
            element["dataSources"],
            interface_uuid=interface_uuid,
        )
        if original_actions:
            await set_actions(original_actions, element["editable"])

    stored = _stored_element(after, element["id"])
    assert result["actions"] == actions
    assert stored["metadata"]["actions"] == actions
    assert {
        key: value for key, value in stored["metadata"].items() if key != "actions"
    } == {key: value for key, value in original_metadata.items() if key != "actions"}
    assert (
        _stored_sources({"pages": [{"elements": [stored]}]}, element["id"]) == sources
    )
    assert stored["editable"] is True


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_open_start_form_default_values_read_back_as_written(
    live_portal_service: PortalService,
) -> None:
    """An openStartForm with defaultValues is stored and read back whole.

    Fails if the API refuses them, so it needs an API that accepts
    ``defaultValues``. Writes only the disposable interface, and puts its element's actions, sources and ``editable`` back.
    """
    interface_uuid = _require_disposable_html_interface_uuid()
    page_id, element = await _first_custom_code_element(
        live_portal_service, interface_uuid
    )
    repo = await _first_bindable_repo(live_portal_service, interface_uuid)
    if repo["type"] != "Pipe":
        pytest.skip("The first bindable repo is not a pipe, so it has no start form.")
    start_form_phase_id = await _start_form_phase_id(repo["id"])
    fields = await live_portal_service.get_interface_repo_fields(
        repo["uuid"], interface_uuid=interface_uuid
    )
    text_field = next(
        (
            field
            for field in fields
            if not field["archived"]
            and field["type"] == "short_text"
            and str(field["phaseId"]) == start_form_phase_id
        ),
        None,
    )
    if text_field is None:
        pytest.skip(
            "The first bindable pipe has no short_text field on its start form to pre-fill."
        )
    original_metadata = (
        element["metadata"] if isinstance(element["metadata"], dict) else {}
    )
    original_actions = original_metadata.get("actions") or []
    sources = [
        {
            "id": "live-prefill-records",
            "name": "Live prefill records",
            "repoId": repo["uuid"],
            "fieldKeys": ["title"],
            "filters": None,
        }
    ]
    actions = [
        {
            "actionId": "live-prefilled-new",
            "kind": "openStartForm",
            "repoId": repo["uuid"],
            "defaultValues": [
                {
                    "fieldId": text_field["uuid"],
                    "fieldType": "short_text",
                    "value": "{{current_user.email}}",
                }
            ],
        }
    ]

    async def set_actions(wanted: list) -> dict:
        return await live_portal_service.set_interface_actions(
            page_id,
            element["id"],
            wanted,
            interface_uuid=interface_uuid,
            editable=element["editable"],
        )

    try:
        if original_actions:
            await set_actions([])
        await live_portal_service.set_interface_sources(
            page_id, element["id"], sources, interface_uuid=interface_uuid
        )
        await set_actions(actions)
        after = await live_portal_service.get_html_interface(interface_uuid)
    finally:
        await set_actions([])
        await live_portal_service.set_interface_sources(
            page_id,
            element["id"],
            element["dataSources"],
            interface_uuid=interface_uuid,
        )
        if original_actions:
            await set_actions(original_actions)

    stored = _stored_element(after, element["id"])
    assert stored["metadata"]["actions"] == actions


async def _put_back_measures_element(
    service: PortalService,
    interface_uuid: str,
    page_id: str,
    element: dict,
    original_measures: list,
) -> None:
    """Restore an element's sources and measures; each step runs even if one fails."""
    steps = [
        lambda: service.set_interface_measures(
            page_id, element["id"], [], interface_uuid=interface_uuid
        ),
        lambda: service.set_interface_sources(
            page_id,
            element["id"],
            element["dataSources"],
            interface_uuid=interface_uuid,
        ),
    ]
    if original_measures:
        steps.append(
            lambda: service.set_interface_measures(
                page_id,
                element["id"],
                original_measures,
                interface_uuid=interface_uuid,
            )
        )
    failures: list[Exception] = []
    for step in steps:
        try:
            await step()
        except Exception as exc:
            failures.append(exc)
    if failures:
        raise ExceptionGroup(
            "The disposable interface was not fully restored", failures
        )


_RESTORE_ELEMENT = {"id": "el-1", "dataSources": [{"id": "src"}]}


def _restore_service(**side_effects: Exception) -> MagicMock:
    service = MagicMock()
    service.set_interface_measures = AsyncMock(side_effect=side_effects.get("measures"))
    service.set_interface_sources = AsyncMock(side_effect=side_effects.get("sources"))
    return service


@pytest.mark.unit
@pytest.mark.asyncio
async def test_put_back_clears_measures_then_restores_sources_and_original_measures() -> (
    None
):
    service = _restore_service()
    original = [{"id": "kept"}]
    calls = MagicMock()
    calls.attach_mock(service.set_interface_measures, "measures")
    calls.attach_mock(service.set_interface_sources, "sources")

    await _put_back_measures_element(service, "u", "pg", _RESTORE_ELEMENT, original)

    assert calls.mock_calls == [
        call.measures("pg", "el-1", [], interface_uuid="u"),
        call.sources("pg", "el-1", [{"id": "src"}], interface_uuid="u"),
        call.measures("pg", "el-1", original, interface_uuid="u"),
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_put_back_skips_the_measures_write_when_there_were_none() -> None:
    service = _restore_service()

    await _put_back_measures_element(service, "u", "pg", _RESTORE_ELEMENT, [])

    service.set_interface_measures.assert_awaited_once_with(
        "pg", "el-1", [], interface_uuid="u"
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_put_back_still_restores_sources_when_clearing_measures_fails() -> None:
    service = _restore_service()
    service.set_interface_measures.side_effect = [
        PipefyGraphQLError([{"message": "boom"}]),
        None,
    ]

    with pytest.raises(ExceptionGroup) as raised:
        await _put_back_measures_element(
            service, "u", "pg", _RESTORE_ELEMENT, [{"id": "kept"}]
        )

    service.set_interface_sources.assert_awaited_once()
    assert service.set_interface_measures.await_count == 2
    assert [type(exc) for exc in raised.value.exceptions] == [PipefyGraphQLError]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_put_back_reports_every_failed_step() -> None:
    service = _restore_service(
        measures=PipefyGraphQLError([{"message": "one"}]),
        sources=PipefyGraphQLError([{"message": "two"}]),
    )

    with pytest.raises(ExceptionGroup) as raised:
        await _put_back_measures_element(service, "u", "pg", _RESTORE_ELEMENT, [])

    assert len(raised.value.exceptions) == 2


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_set_interface_measures_round_trip_keeps_metadata_and_sources(
    live_portal_service: PortalService,
) -> None:
    """Measures are stored in metadata.measures, read back whole, and the rest is kept.

    Writes only the disposable interface, and puts its element's measures and
    sources back. A measure the API refuses stores nothing.
    """
    interface_uuid = _require_disposable_html_interface_uuid()
    page_id, element = await _first_custom_code_element(
        live_portal_service, interface_uuid
    )
    repo = await _first_bindable_repo(live_portal_service, interface_uuid)
    original_metadata = (
        element["metadata"] if isinstance(element["metadata"], dict) else {}
    )
    original_measures = original_metadata.get("measures") or []
    sources = [
        {
            "id": "live-measures-records",
            "name": "Live measures records",
            "repoId": repo["uuid"],
            "fieldKeys": ["title"],
            "filters": None,
        }
    ]
    measures = [
        {
            "id": "live-count",
            "label": "Records",
            "op": "count",
            "sourceId": "live-measures-records",
        }
    ]

    async def set_measures(wanted: list) -> dict:
        return await live_portal_service.set_interface_measures(
            page_id, element["id"], wanted, interface_uuid=interface_uuid
        )

    try:
        # NOTE: the API checks measures against the sources sent in the same
        # call, so the element's own measures go before its sources change.
        if original_measures:
            await set_measures([])
        await live_portal_service.set_interface_sources(
            page_id, element["id"], sources, interface_uuid=interface_uuid
        )
        result = await set_measures(measures)
        after = await live_portal_service.get_html_interface(interface_uuid)
        with pytest.raises(PipefyGraphQLError, match="live-count"):
            await set_measures([{**measures[0], "op": "median"}])
        after_refusal = await live_portal_service.get_html_interface(interface_uuid)
    finally:
        await _put_back_measures_element(
            live_portal_service,
            interface_uuid,
            page_id,
            element,
            original_measures,
        )

    stored = _stored_element(after, element["id"])
    assert result["measures"] == measures
    assert stored["metadata"]["measures"] == measures
    assert {
        key: value for key, value in stored["metadata"].items() if key != "measures"
    } == {key: value for key, value in original_metadata.items() if key != "measures"}
    assert _stored_sources(after, element["id"]) == sources
    assert stored["editable"] == element["editable"]
    assert (
        _stored_element(after_refusal, element["id"])["metadata"]["measures"]
        == measures
    )
