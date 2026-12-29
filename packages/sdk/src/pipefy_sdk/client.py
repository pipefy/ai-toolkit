"""Facade that wires Pipefy domain services for MCP tools and the CLI."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from httpx import Auth

from pipefy_sdk import __version__
from pipefy_sdk.ai_pipe_validation import resolve_and_populate_field_refs
from pipefy_sdk.ai_preflight import (
    filter_ai_automation_summaries,
    validate_ai_agent_behaviors_sdk,
    validate_ai_automation_prompt_sdk,
)
from pipefy_sdk.automation_input import normalize_automation_input_keys
from pipefy_sdk.automation_preflight import (
    validate_automation_field_map_field_ids,
    validate_traditional_automation_move_transition,
)
from pipefy_sdk.automation_simulation import SIMULATION_DEFAULT_WAIT_SECONDS
from pipefy_sdk.exceptions import AiAgentConfigureError, AiAgentDeactivateError
from pipefy_sdk.field_condition_planner import (
    field_condition_actions_from_payload,
    phase_fields_from_payload,
)
from pipefy_sdk.field_filters import (
    filter_editable_field_definitions,
    filter_fields_by_definitions,
    phase_fill_no_write_result,
    skipped_field_ids,
)
from pipefy_sdk.graphql_executor import (
    AuthenticatedExecutor,
    GraphQLEndpoint,
    GraphQLExecutor,
    PipefyGraphQLError,
)
from pipefy_sdk.graphql_inputs import (
    CreateFieldConditionInput,
    CreatePhaseFieldInput,
    UpdateFieldConditionInput,
    UpdateLabelInput,
    UpdatePhaseFieldInput,
    UpdatePhaseInput,
    UpdatePipeInput,
)
from pipefy_sdk.member_removal import MemberRemovalResult, verify_member_removal
from pipefy_sdk.models.ai_agent import (
    BehaviorInput,
    CreateAiAgentInput,
    UpdateAiAgentInput,
)
from pipefy_sdk.models.ai_automation import (
    AutomationConditionInput,
    CreateAiAutomationInput,
    UpdateAiAutomationInput,
)
from pipefy_sdk.models.attachment import (
    Attachment,
    AttachmentTarget,
    AttachmentUploadResult,
    PresignedUploadTarget,
)
from pipefy_sdk.models.inbox_email import InboxEmailDraft
from pipefy_sdk.models.knowledge_base import DataLookupCondition
from pipefy_sdk.models.portal import (
    InterfaceAction,
    InterfaceDataSource,
    PortalColor,
    PortalPageLayoutRow,
)
from pipefy_sdk.organization_tags import (
    NewTag,
    ResourceTagsChange,
    TaggedResource,
    TagUpdate,
)
from pipefy_sdk.phase_transition import (
    PhaseRef,
    PhaseTransitionError,
    RequiredField,
    current_phase_from_card_payload,
    empty_required_fields,
    filled_field_ids_from_card_payload,
    is_phase_transition_error,
    move_targets_from_payload,
    start_form_phase_id_from_card_payload,
)
from pipefy_sdk.services.advanced_automations_service import AdvancedAutomationsService
from pipefy_sdk.services.ai_agent_service import AiAgentService
from pipefy_sdk.services.attachment_service import AttachmentService
from pipefy_sdk.services.automation_graphql_types import (
    AutomationActionRow,
    AutomationEventAttributeRow,
    AutomationEventRow,
    AutomationListPage,
    AutomationRuleRecord,
    AutomationSimulationReadResult,
    CreateAutomationMutationResult,
    DeleteAutomationServiceResult,
    SimulateAutomationServiceResult,
    UpdateAutomationMutationResult,
)
from pipefy_sdk.services.automation_service import AutomationService
from pipefy_sdk.services.card_service import CardService
from pipefy_sdk.services.knowledge_base_service import KnowledgeBaseService
from pipefy_sdk.services.llm_provider_service import (
    DEFAULT_PROVIDER_PAGE_SIZE,
    LlmProviderService,
)
from pipefy_sdk.services.member_service import MemberService
from pipefy_sdk.services.observability_service import (
    AUTOMATION_EXECUTION_METRICS_MAX_PAGE_SIZE,
    ObservabilityService,
)
from pipefy_sdk.services.organization_service import OrganizationService
from pipefy_sdk.services.pipe_config_service import PipeConfigService
from pipefy_sdk.services.pipe_service import (
    SEARCH_PIPES_MAX_PER_ORG_CAP,
    PipeService,
)
from pipefy_sdk.services.portal_service import PortalService
from pipefy_sdk.services.relation_service import RelationService
from pipefy_sdk.services.report_service import ReportService
from pipefy_sdk.services.schema_introspection_service import (
    SchemaIntrospectionService,
)
from pipefy_sdk.services.service_account_service import ServiceAccountService
from pipefy_sdk.services.table_service import (
    SEARCH_TABLES_FIRST_DEFAULT,
    TableService,
)
from pipefy_sdk.services.tag_graphql import (
    ResourceTagsPage,
    ResourceTagsUpdate,
    TagCategoryWithTags,
    TagGraphQL,
    TagRecord,
)
from pipefy_sdk.services.types import (
    ActiveLlmProviderPayload,
    AgentServiceResult,
    AiAgentGraphPayload,
    AutomationServiceResult,
    CardSearch,
    CreatePipeLabel,
    CreatePipePhase,
    CreatePipeStartFormField,
    KnowledgeBaseAccessProbeResult,
    KnowledgeBaseDataLookupPayload,
    KnowledgeBaseDeleteResult,
    KnowledgeBaseDocumentPayload,
    KnowledgeBasePayload,
    KnowledgeBasePlainTextPayload,
    LlmProviderMutationResult,
    LlmProviderPayload,
    LlmProvidersResult,
    LlmProviderWritePayload,
    MePayload,
    ProviderAccessProbeResult,
    ProviderDependenciesResult,
    RecordFilter,
    RecordOrder,
    ToggleAgentStatusResult,
)
from pipefy_sdk.services.user_service import UserService
from pipefy_sdk.services.webhook_service import WebhookService
from pipefy_sdk.settings import PipefySettings
from pipefy_sdk.telemetry import ClientDeployment, ClientSurface, telemetry_headers

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Executors:
    """The three GraphQL executors a fully wired ``PipefyClient`` runs on."""

    public: GraphQLExecutor
    interfaces: GraphQLExecutor
    internal: GraphQLExecutor


@dataclass(frozen=True)
class PipefyEndpoints:
    """The three shared, auth-less GraphQL endpoints a Pipefy engine runs on.

    Built once per process and reused across identities; each endpoint carries its
    own schema cache. A per-request session binds an ``auth`` to these to get its
    :class:`Executors`.
    """

    public: GraphQLEndpoint
    interfaces: GraphQLEndpoint
    internal: GraphQLEndpoint


def build_endpoints(
    settings: PipefySettings,
    *,
    surface: ClientSurface = "sdk",
    deployment: ClientDeployment | None = None,
) -> PipefyEndpoints:
    """Build one auth-less endpoint per Pipefy API endpoint from ``settings``.

    This is the seam that resolves each endpoint URL from settings; the endpoints
    take a ready URL and stay agnostic to endpoint topology and to identity.

    The client telemetry headers are resolved once here from ``surface``,
    ``deployment``, and the package version, then shared by all three endpoints:
    every endpoint targets a Pipefy API host, so each carries the same stamp.
    ``surface`` is the caller's entry point (the MCP server passes ``mcp``, the CLI
    ``cli``); direct SDK use keeps the ``sdk`` default. ``deployment`` says where
    that entry point runs and is passed only by a surface that can run in more than
    one place (the MCP server passes ``hosted`` under the remote profile and
    ``local`` otherwise); omitting it leaves the headers as they were before the
    deployment axis existed.
    """
    cache_schema = settings.gql_reuse_fetched_graphql_schema
    headers = telemetry_headers(
        surface=surface, version=__version__, deployment=deployment
    )
    return PipefyEndpoints(
        public=GraphQLEndpoint(
            url=settings.graphql_url, cache_schema=cache_schema, headers=headers
        ),
        interfaces=GraphQLEndpoint(
            url=settings.interfaces_graphql_url,
            cache_schema=cache_schema,
            headers=headers,
        ),
        internal=GraphQLEndpoint(
            url=settings.internal_api_url,
            cache_schema=cache_schema,
            headers=headers,
        ),
    )


def _bind(endpoints: PipefyEndpoints, auth: Auth) -> Executors:
    """Bind one identity's ``auth`` to shared endpoints, one executor each.

    All three executors share the one ``auth`` instance so the OAuth token cache
    is not duplicated across a session's endpoints.
    """
    return Executors(
        public=AuthenticatedExecutor(endpoint=endpoints.public, auth=auth),
        interfaces=AuthenticatedExecutor(endpoint=endpoints.interfaces, auth=auth),
        internal=AuthenticatedExecutor(endpoint=endpoints.internal, auth=auth),
    )


def build_executors(
    settings: PipefySettings,
    auth: Auth,
    *,
    surface: ClientSurface = "sdk",
    deployment: ClientDeployment | None = None,
) -> Executors:
    """Build shared endpoints and bind ``auth`` to them in one step.

    Back-compat convenience over :func:`build_endpoints` + :func:`_bind`: it builds
    the endpoints from ``settings`` and binds them to a single ``auth``. Callers
    that want the endpoints once and many identities later use the engine instead.
    """
    return _bind(
        build_endpoints(settings, surface=surface, deployment=deployment), auth
    )


@dataclass(frozen=True)
class PipefyEngine:
    """Process-scoped, auth-agnostic core: the shared endpoints and settings.

    Hold one per process. Call :meth:`session` per request with the caller's
    ``auth`` to get a cheap, identity-bound :class:`PipefyClient`. The endpoints
    (and their schema caches) are shared across every session, so a future auth
    transform (OBO exchange, a distinct downstream audience) is a change to the
    ``auth`` the caller passes to :meth:`session`, not to the engine. ``settings``
    rides along because it is process config the services need at wiring time (the
    webhook service reads ``allow_insecure_urls`` / ``default_webhook_name``).
    """

    endpoints: PipefyEndpoints
    settings: PipefySettings

    @classmethod
    def build(
        cls,
        settings: PipefySettings,
        *,
        surface: ClientSurface = "sdk",
        deployment: ClientDeployment | None = None,
    ) -> PipefyEngine:
        """Build the shared endpoints from ``settings`` and hold both."""
        return cls(
            build_endpoints(settings, surface=surface, deployment=deployment), settings
        )

    def session(self, auth: Auth) -> PipefyClient:
        """Bind ``auth`` to the shared endpoints and return an operation surface."""
        return PipefyClient.from_executors(
            _bind(self.endpoints, auth), settings=self.settings
        )


class PipefyClient:
    """Facade client for Pipefy API operations.

    Most methods delegate to one domain service. A few combine reads from
    several services, such as :meth:`move_card_to_phase`, which reads why the
    API refused a move.

    A session in the engine/session split: an identity-bound surface over the
    shared endpoints. Build one per request via :meth:`PipefyEngine.session`, or
    directly through the back-compat constructor.
    """

    def __init__(
        self,
        settings: PipefySettings,
        *,
        auth: Auth,
        surface: ClientSurface = "sdk",
        deployment: ClientDeployment | None = None,
    ) -> None:
        """Build a facade wired with a pre-constructed ``httpx.Auth``.

        Back-compat entry point: it builds the shared endpoints and binds ``auth``
        in one step, converging on the same wiring as :meth:`PipefyEngine.session`.

        Args:
            settings: Pipefy endpoint configuration.
            auth: ``httpx.Auth`` that supplies the credentials for every GraphQL
                call (construct via ``pipefy_auth.resolve`` or one of the bearer
                adapters from ``pipefy_auth``).
            surface: Client surface stamped into the telemetry headers. The
                composition root passes its own (``mcp``/``cli``); direct SDK use
                keeps the ``sdk`` default.
            deployment: Where that surface runs (``local``/``hosted``), stamped into
                the telemetry headers beside it. Only a surface that can run in more
                than one place passes it; left unset, the headers keep their
                pre-deployment-axis shape.
        """
        self._wire(
            build_executors(settings, auth, surface=surface, deployment=deployment),
            settings,
        )

    @classmethod
    def from_executors(
        cls, executors: Executors, *, settings: PipefySettings
    ) -> PipefyClient:
        """Build a session over prebuilt, already identity-bound executors.

        The engine's per-request entry point: :meth:`PipefyEngine.session` binds an
        identity's ``auth`` to the shared endpoints and hands the executors here,
        along with the engine's ``settings`` for the services that need it.
        """
        client = cls.__new__(cls)
        client._wire(executors, settings)
        return client

    def _wire(self, ex: Executors, settings: PipefySettings) -> None:
        """Wire the domain services onto ``ex`` (the sole construction path)."""
        self._internal_executor = ex.internal
        self._pipe_service = PipeService(executor=ex.public)
        self._card_service = CardService(executor=ex.public)
        self._pipe_config_service = PipeConfigService(
            executor=ex.public, pipe_service=self._pipe_service
        )
        self._table_service = TableService(executor=ex.public)
        self._relation_service = RelationService(
            executor=ex.public,
            internal_executor=ex.internal,
        )
        self._member_service = MemberService(
            executor=ex.public,
            pipe_service=self._pipe_service,
        )
        self._service_account_service = ServiceAccountService(executor=ex.public)
        self._webhook_service = WebhookService(
            executor=ex.public,
            settings=settings,
            card_service=self._card_service,
        )
        self._automation_service = AutomationService(executor=ex.public)
        self._ai_agent_service = AiAgentService(executor=ex.public)
        self._llm_provider_service = LlmProviderService(executor=ex.public)
        self._knowledge_base_service = KnowledgeBaseService(executor=ex.public)
        self._observability_service = ObservabilityService(executor=ex.public)
        self._report_service = ReportService(executor=ex.public)
        self._organization_service = OrganizationService(executor=ex.public)
        self._tag_graphql = TagGraphQL(executor=ex.public)
        self._user_service = UserService(executor=ex.public)
        self._attachment_service = AttachmentService(
            executor=ex.public,
            card_service=self._card_service,
            table_service=self._table_service,
            settings=settings,
        )
        self._introspection_service = SchemaIntrospectionService(executor=ex.public)
        self._advanced_automations_service = AdvancedAutomationsService(
            internal_executor=ex.internal
        )
        self._portal_service = PortalService(
            public_executor=ex.public,
            interfaces_executor=ex.interfaces,
            internal_executor=ex.internal,
        )

    async def get_pipe(self, pipe_id: str | int) -> dict:
        """Get a pipe by ID, including phases, labels, and start form fields."""
        return await self._pipe_service.get_pipe(pipe_id)

    async def get_pipe_with_preferences(self, pipe_id: str | int) -> dict:
        """Get a pipe with AI preferences, phases with fields, and start form fields."""
        return await self._pipe_service.get_pipe_with_preferences(pipe_id)

    async def create_pipe(
        self,
        name: str,
        organization_id: str | int,
        phases: list[CreatePipePhase] | None = None,
        start_form_fields: list[CreatePipeStartFormField] | None = None,
        labels: list[CreatePipeLabel] | None = None,
    ) -> dict:
        """Create a new pipe in the organization.

        With ``phases``, the pipe gets exactly those phases, in that order, each
        connected to the phases beside it. Without it, the pipe gets Pipefy's
        default Inbox, Doing and Done. Phase names must be unique.
        ``start_form_fields`` and ``labels`` are created in the same call. The
        result lists the new pipe's phases, start form fields and labels with
        their ids.

        Raises:
            ValueError: A phase name is blank or repeated, or a label color is not
                hex. Nothing was created.
            PipePhaseSetupError: The pipe was created, but setting up its phases
                failed. It carries ``pipe_id`` and ``created_phases`` for recovery;
                the failed call's error is ``__cause__``.
        """
        return await self._pipe_config_service.create_pipe(
            name,
            organization_id,
            phases=phases,
            start_form_fields=start_form_fields,
            labels=labels,
        )

    async def update_pipe(self, input: UpdatePipeInput) -> dict:
        """Update pipe attributes."""
        return await self._pipe_config_service.update_pipe(input)

    async def delete_pipe(self, pipe_id: str | int) -> dict:
        """Delete a pipe by ID (permanent)."""
        return await self._pipe_config_service.delete_pipe(pipe_id)

    async def clone_pipe(
        self,
        pipe_template_id: str | int,
        organization_id: str | int | None = None,
    ) -> dict:
        """Clone a pipe from a template pipe ID."""
        return await self._pipe_config_service.clone_pipe(
            pipe_template_id,
            organization_id=organization_id,
        )

    async def create_phase(
        self,
        pipe_id: str | int,
        name: str,
        done: bool = False,
        index: float | int | None = None,
        description: str | None = None,
    ) -> dict:
        """Create a phase in a pipe."""
        return await self._pipe_config_service.create_phase(
            pipe_id,
            name,
            done=done,
            index=index,
            description=description,
        )

    async def update_phase(self, input: UpdatePhaseInput) -> dict:
        """Update phase attributes."""
        return await self._pipe_config_service.update_phase(input)

    async def add_phase_move_targets(
        self,
        phase_id: str | int,
        target_phase_ids: Sequence[str | int],
    ) -> dict:
        """Add phases a card can move to from ``phase_id``.

        The call keeps the current connections and adds ``target_phase_ids``. It
        does not remove a connection. Ask a pipe admin to remove it in the Pipefy
        UI. The write changes only the connections, not the phase name. Returns the
        connections read back after the write, in the shape of
        :meth:`get_phase_allowed_move_targets`. When every target is already
        connected, the call makes no write and returns its first read.

        The API has no atomic add. The call keeps the connections that its first
        read returned. If another client saves a connection on the same phase
        after that read, this write removes it. Send all new destinations of one
        phase in one call. If you need more than one call for the same phase,
        wait for each call to finish before you start the next one. The
        read-back shows the saved state at that moment. It does not stop a
        later write by another client, such as the Pipefy UI.

        Raises:
            ValueError: ``target_phase_ids`` is a string or bytes, an id is
                blank, or the list is empty.
            PhaseNotFoundError: The first read does not find the phase. It is
                also a ``ValueError``.
            PipefyAPIError: The write returns ``success: false``, or the
                read-back returns no phase.
        """
        return await self._pipe_config_service.add_phase_move_targets(
            phase_id, target_phase_ids
        )

    async def delete_phase(self, phase_id: str | int) -> dict:
        """Delete a phase by ID (permanent)."""
        return await self._pipe_config_service.delete_phase(phase_id)

    async def create_phase_field(self, input: CreatePhaseFieldInput) -> dict:
        """Create a field on a phase (`type` is passed through to the API)."""
        return await self._pipe_config_service.create_phase_field(input)

    async def update_phase_field(
        self,
        input: UpdatePhaseFieldInput,
        *,
        phase_id: str | int | None = None,
        pipe_id: str | int | None = None,
    ) -> dict:
        """Update a phase field, resolving a slug `id` when `phase_id`/`pipe_id` is given."""
        return await self._pipe_config_service.update_phase_field(
            input, phase_id=phase_id, pipe_id=pipe_id
        )

    async def delete_phase_field(
        self,
        field_id: str | int,
        *,
        pipe_uuid: str | None = None,
    ) -> dict:
        """Delete a phase field by ID (permanent)."""
        return await self._pipe_config_service.delete_phase_field(
            field_id, pipe_uuid=pipe_uuid
        )

    async def create_label(self, pipe_id: str | int, name: str, color: str) -> dict:
        """Create a label on a pipe."""
        return await self._pipe_config_service.create_label(pipe_id, name, color)

    async def update_label(self, input: UpdateLabelInput) -> dict:
        """Update a label. The API requires both `name` and `color` on every update."""
        return await self._pipe_config_service.update_label(input)

    async def delete_label(self, label_id: str | int) -> dict:
        """Delete a label by ID (permanent)."""
        return await self._pipe_config_service.delete_label(label_id)

    async def create_field_condition(self, input: CreateFieldConditionInput) -> dict:
        """Create a field condition (``createFieldCondition``)."""
        return await self._pipe_config_service.create_field_condition(input)

    async def update_field_condition(self, input: UpdateFieldConditionInput) -> dict:
        """Update an existing field condition."""
        return await self._pipe_config_service.update_field_condition(input)

    async def delete_field_condition(self, condition_id: str) -> dict:
        """Delete a field condition by ID (permanent)."""
        return await self._pipe_config_service.delete_field_condition(condition_id)

    async def get_field_conditions(self, phase_id: str | int) -> dict:
        """List field conditions defined on a phase."""
        return await self._pipe_config_service.get_field_conditions(phase_id)

    async def get_field_condition(self, condition_id: str | int) -> dict:
        """Get one field condition by ID (rule, expressions, actions)."""
        return await self._pipe_config_service.get_field_condition(condition_id)

    async def get_table(self, table_id: str | int) -> dict:
        """Get a database table by ID (metadata, fields, authorization)."""
        return await self._table_service.get_table(table_id)

    async def get_tables(self, table_ids: list[str | int]) -> dict:
        """Get multiple database tables by ID."""
        return await self._table_service.get_tables(table_ids)

    async def get_table_records(
        self,
        table_id: str | int,
        first: int = 50,
        after: str | None = None,
    ) -> dict:
        """List table records with cursor pagination (see `pageInfo` in the response)."""
        return await self._table_service.get_table_records(
            table_id, first=first, after=after
        )

    async def get_table_record(self, record_id: str | int) -> dict:
        """Get a single table record by ID."""
        return await self._table_service.get_table_record(record_id)

    async def find_records(
        self,
        table_id: str | int,
        field_id: str,
        field_value: str,
        first: int | None = None,
        after: str | None = None,
    ) -> dict:
        """Find table records where the given field equals the given value."""
        return await self._table_service.find_records(
            table_id,
            field_id,
            field_value,
            first=first,
            after=after,
        )

    async def create_table(
        self, name: str, organization_id: str | int, **attrs: Any
    ) -> dict:
        """Create a database table (see Pipefy `CreateTableInput`)."""
        return await self._table_service.create_table(name, organization_id, **attrs)

    async def update_table(self, table_id: str | int, **attrs: Any) -> dict:
        """Update a database table (see Pipefy `UpdateTableInput`)."""
        return await self._table_service.update_table(table_id, **attrs)

    async def delete_table(self, table_id: str | int) -> dict:
        """Delete a database table by ID (permanent)."""
        return await self._table_service.delete_table(table_id)

    async def create_table_record(
        self,
        table_id: str | int,
        fields: dict[str, Any] | list[dict[str, Any]],
        **attrs: Any,
    ) -> dict:
        """Create a record in a database table."""
        return await self._table_service.create_table_record(table_id, fields, **attrs)

    async def update_table_record(
        self, record_id: str | int, fields: dict[str, Any]
    ) -> dict:
        """Update a table record (title, due_date, status — see `UpdateTableRecordInput`)."""
        return await self._table_service.update_table_record(record_id, fields)

    async def delete_table_record(self, record_id: str | int) -> dict:
        """Delete a table record by ID (permanent)."""
        return await self._table_service.delete_table_record(record_id)

    async def set_table_record_field_value(
        self,
        record_id: str | int,
        field_id: str | int,
        value: Any,
    ) -> dict:
        """Update a single custom field on a table record."""
        return await self._table_service.set_table_record_field_value(
            record_id, field_id, value
        )

    async def create_table_field(
        self,
        table_id: str | int,
        label: str,
        field_type: str,
        **attrs: Any,
    ) -> dict:
        """Create a field on a database table (see Pipefy `CreateTableFieldInput`)."""
        return await self._table_service.create_table_field(
            table_id, label, field_type, **attrs
        )

    async def update_table_field(
        self, field_id: str | int, table_id: str | int | None = None, **attrs: Any
    ) -> dict:
        """Update a database table field (see Pipefy `UpdateTableFieldInput`).

        Args:
            field_id: Table field ID to update.
            table_id: Table ID containing this field (required by API).
            **attrs: Other UpdateTableFieldInput attributes.

        Raises:
            ValueError: When ``table_id`` is omitted or ``None``.
        """
        return await self._table_service.update_table_field(
            field_id, table_id=table_id, **attrs
        )

    async def delete_table_field(
        self, field_id: str | int, table_id: str | int
    ) -> dict:
        """Delete a database table field by ID (permanent)."""
        return await self._table_service.delete_table_field(field_id, table_id)

    async def get_pipe_relations(self, pipe_id: str | int) -> dict:
        """Get parent and child pipe relations for a pipe."""
        return await self._relation_service.get_pipe_relations(pipe_id)

    async def get_table_relations(self, relation_ids: list[str | int]) -> dict:
        """Batch-fetch table relations by table-relation ID (see Pipefy `table_relations`)."""
        return await self._relation_service.get_table_relations(relation_ids)

    async def create_pipe_relation(
        self,
        parent_id: str | int,
        child_id: str | int,
        name: str,
        extra_input: dict[str, Any] | None = None,
    ) -> dict:
        """Create a parent-child pipe relation (optional ``extra_input`` uses CreatePipeRelationInput camelCase keys)."""
        return await self._relation_service.create_pipe_relation(
            parent_id, child_id, name, **(extra_input or {})
        )

    async def update_pipe_relation(
        self,
        relation_id: str | int,
        name: str,
        extra_input: dict[str, Any] | None = None,
    ) -> dict:
        """Update a pipe relation (optional ``extra_input`` uses UpdatePipeRelationInput camelCase keys)."""
        return await self._relation_service.update_pipe_relation(
            relation_id, name, **(extra_input or {})
        )

    async def delete_pipe_relation(self, relation_id: str | int) -> dict:
        """Delete a pipe relation by ID (permanent)."""
        return await self._relation_service.delete_pipe_relation(relation_id)

    async def create_card_relation(
        self,
        parent_id: str | int,
        child_id: str | int,
        source_id: str | int,
        extra_input: dict[str, Any] | None = None,
    ) -> dict:
        """Connect a child card to a parent card via a pipe relation (optional ``extra_input`` for CreateCardRelationInput)."""
        return await self._relation_service.create_card_relation(
            parent_id, child_id, source_id, **(extra_input or {})
        )

    async def invite_members(
        self, pipe_id: str, members: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Invite one or more users to a pipe by email.

        Args:
            pipe_id: ID of the pipe.
            members: List of dicts with at least `email` and `role_name`.
        """
        return await self._member_service.invite_members(pipe_id, members)

    async def add_service_account_to_pipe(
        self, pipe_id: str, email: str, role_name: str
    ) -> dict[str, Any]:
        """Grant a service account membership on a pipe, by email.

        For the iPaaS (Advanced Automations) setup path: a service account must
        be a pipe member before pipe-scoped calls under its identity succeed.

        Args:
            pipe_id: ID of the pipe.
            email: The service account's email address.
            role_name: Pipe role to grant (e.g. 'admin', 'member').
        """
        return await self._member_service.add_service_account_to_pipe(
            pipe_id, email, role_name
        )

    async def create_service_account(
        self,
        *,
        organization_uuid: str,
        name: str,
        role: str,
        description: str | None = None,
        expiration: dict[str, Any] | None = None,
        pipe_ids: list[str] | None = None,
        pipe_role: str = "admin",
    ) -> dict[str, Any]:
        """Create an organization service account, optionally adding it to pipes.

        Returns the service account including its OAuth2 client credentials and
        token endpoint — available only once, at creation. Never log the result.

        When ``pipe_ids`` is given, the new account is added to each pipe (by
        email) with ``pipe_role`` right after creation, and the returned payload
        gains a ``pipe_memberships`` list — one entry per pipe with its invite
        outcome. A per-pipe failure is recorded there, not raised: the account is
        already created, so partial results must surface.

        Args:
            organization_uuid: The organization UUID.
            name: Service account name (backend caps at 20 characters).
            role: Organization role (e.g. 'normal', 'admin').
            description: Optional description.
            expiration: Optional token expiration ``{"unit": ..., "value": ...}``.
            pipe_ids: Optional pipes to add the new account to immediately.
            pipe_role: Pipe role to grant on those pipes (default 'admin').
        """
        result = await self._service_account_service.create_service_account(
            organization_uuid=organization_uuid,
            name=name,
            role=role,
            description=description,
            expiration=expiration,
        )
        if not pipe_ids:
            return result

        account = (result.get("createServiceAccount") or {}).get("serviceAccount") or {}
        email = account.get("email")
        memberships: list[dict[str, Any]] = []
        for pipe_id in pipe_ids:
            entry: dict[str, Any] = {"pipe_id": str(pipe_id)}
            if not email:
                entry["invited"] = False
                entry["error"] = "Service account email missing from create payload."
                memberships.append(entry)
                continue
            try:
                invite = await self.add_service_account_to_pipe(
                    str(pipe_id), email, pipe_role
                )
            except Exception as exc:  # noqa: BLE001
                entry["invited"] = False
                entry["error"] = str(exc)
                memberships.append(entry)
                continue
            payload = (invite or {}).get("inviteMembers") or {}
            errors = [
                str(e["message"])
                for e in (payload.get("errors") or [])
                if isinstance(e, dict) and e.get("message")
            ]
            entry["invited"] = bool(payload.get("users")) and not errors
            if errors:
                entry["errors"] = errors
            memberships.append(entry)
        result["pipe_memberships"] = memberships
        return result

    async def delete_service_account(
        self,
        *,
        organization_uuid: str,
        service_account_uuid: str,
    ) -> dict[str, Any]:
        """Delete an organization service account.

        Args:
            organization_uuid: The organization UUID.
            service_account_uuid: The service account UUID.
        """
        return await self._service_account_service.delete_service_account(
            organization_uuid=organization_uuid,
            service_account_uuid=service_account_uuid,
        )

    async def remove_members_from_pipe(
        self, pipe_id: str, user_ids: list[str]
    ) -> dict[str, Any]:
        """Remove one or more users from a pipe.

        Args:
            pipe_id: ID or UUID of the pipe.
            user_ids: List of user IDs or UUIDs to remove.
        """
        return await self._member_service.remove_members_from_pipe(pipe_id, user_ids)

    async def remove_member_from_pipe(
        self, pipe_id: str, user_ids: list[str]
    ) -> MemberRemovalResult:
        """Remove users from a pipe, then read members back to detect a no-op.

        Runs the same mutation as :meth:`remove_members_from_pipe` (the raw
        mutation with no read-back), then verifies whether any requested user
        remains. Org-level permissions can override pipe-level removal.
        """
        raw = await self.remove_members_from_pipe(pipe_id, user_ids)
        warning = await verify_member_removal(self, pipe_id, user_ids)
        return {"data": raw, "warning": warning}

    async def set_role(
        self, pipe_id: str, member_id: str, role_name: str
    ) -> dict[str, Any]:
        """Set a member's role on a pipe.

        Args:
            pipe_id: ID of the pipe.
            member_id: User ID of the member.
            role_name: New role name (e.g. 'member', 'admin').
        """
        return await self._member_service.set_role(pipe_id, member_id, role_name)

    async def send_inbox_email(
        self,
        card_id: str,
        to: list[str],
        subject: str,
        body: str,
        *,
        from_: str,
        **attrs: Any,
    ) -> dict[str, Any]:
        """Send an email from a card's inbox.

        Args:
            card_id: ID of the card with inbox.
            to: List of recipient email addresses.
            subject: Email subject.
            body: Email body (plain text).
            from_: Sender email address (required by API).
            **attrs: Extra CreateAndSendInboxEmailInput fields (html, cc, bcc, repoId, etc.).
        """
        return await self._webhook_service.send_inbox_email(
            card_id, to, subject, body, from_=from_, **attrs
        )

    async def get_card_inbox_emails(
        self,
        card_id: str,
        *,
        email_type: str | None = None,
    ) -> dict[str, Any]:
        """List emails (sent and received) for a card's inbox.

        Args:
            card_id: ID of the card with inbox.
            email_type: Optional filter: 'sent' | 'received'. When omitted, returns all.
        """
        return await self._webhook_service.get_card_inbox_emails(
            card_id, email_type=email_type
        )

    async def get_email_templates(
        self,
        repo_id: str,
        *,
        filter_by_name: str | None = None,
        first: int = 50,
    ) -> dict[str, Any]:
        """List email templates for a pipe or table."""
        return await self._webhook_service.get_email_templates(
            repo_id,
            filter_by_name=filter_by_name,
            first=first,
        )

    async def get_parsed_email_template(
        self,
        email_template_id: str,
        *,
        card_uuid: str | None = None,
    ) -> dict[str, Any]:
        """Get an email template with placeholders resolved for a card."""
        return await self._webhook_service.get_parsed_email_template(
            email_template_id,
            card_uuid=card_uuid,
        )

    async def draft_email_from_template(
        self,
        card_id: str,
        email_template_id: str,
        *,
        to: list[str] | None = None,
        from_: str | None = None,
        **attrs: Any,
    ) -> InboxEmailDraft:
        """Resolve a template for a card into the email a send would deliver.

        Reads only: nothing is sent. Show the draft for approval, then send it
        with ``send_inbox_email_draft``.

        Args:
            card_id: Numeric ID of the card with inbox.
            email_template_id: ID of the email template.
            to: Optional override for recipients; if omitted, uses template's toEmail.
            from_: Optional override for sender; if omitted, uses template's fromEmail.
            **attrs: Extra CreateAndSendInboxEmailInput fields (cc, bcc, repoId, etc.).
        """
        return await self._webhook_service.draft_email_from_template(
            card_id,
            email_template_id,
            to=to,
            from_=from_,
            **attrs,
        )

    async def send_inbox_email_draft(self, draft: InboxEmailDraft) -> dict[str, Any]:
        """Send an ``InboxEmailDraft`` as-is, e.g. one from ``draft_email_from_template``."""
        return await self._webhook_service.send_inbox_email_draft(draft)

    async def send_email_with_template(
        self,
        card_id: str,
        email_template_id: str,
        *,
        to: list[str] | None = None,
        from_: str | None = None,
        **attrs: Any,
    ) -> dict[str, Any]:
        """Send an email from a card's inbox using an existing email template.

        Args:
            card_id: Numeric ID of the card with inbox.
            email_template_id: ID of the email template.
            to: Optional override for recipients; if omitted, uses template's toEmail.
            from_: Optional override for sender; if omitted, uses template's fromEmail.
            **attrs: Extra CreateAndSendInboxEmailInput fields (cc, bcc, repoId, etc.).
        """
        return await self._webhook_service.send_email_with_template(
            card_id,
            email_template_id,
            to=to,
            from_=from_,
            **attrs,
        )

    async def create_webhook(
        self,
        pipe_id: str,
        url: str,
        actions: list[str],
        **attrs: Any,
    ) -> dict[str, Any]:
        """Create a webhook for pipe events. URL must be HTTPS.

        Args:
            pipe_id: ID of the pipe.
            url: HTTPS URL to receive events.
            actions: List of event action strings (e.g. ['card.create', 'card.move']).
            **attrs: Extra CreateWebhookInput fields (name, filters, headers, etc.).
        """
        return await self._webhook_service.create_webhook(
            pipe_id, url, actions, **attrs
        )

    async def get_webhooks(self, pipe_id: str) -> dict[str, Any]:
        """List webhooks configured on a pipe."""
        return await self._webhook_service.get_webhooks(pipe_id)

    async def update_webhook(self, webhook_id: str, **attrs: Any) -> dict[str, Any]:
        """Update a webhook (see Pipefy ``UpdateWebhookInput``)."""
        return await self._webhook_service.update_webhook(webhook_id, **attrs)

    async def delete_webhook(self, webhook_id: str) -> dict[str, Any]:
        """Delete a webhook by ID (permanent).

        Args:
            webhook_id: ID of the webhook to delete.
        """
        return await self._webhook_service.delete_webhook(webhook_id)

    async def get_automation(self, automation_id: str) -> AutomationRuleRecord | None:
        """Get a traditional automation rule by ID (trigger, actions, status)."""
        return await self._automation_service.get_automation(automation_id)

    async def get_pipe_organization_id(self, pipe_id: str) -> str | None:
        """Resolve the organization that owns ``pipe_id``, or None when the API omits it.

        Paging the same pipe's automations resolves this once and passes it on every
        page, rather than letting ``get_automations`` look it up per call.
        """
        return await self._automation_service.get_pipe_organization_id(pipe_id)

    async def get_automations(
        self,
        organization_id: str | None = None,
        pipe_id: str | None = None,
        *,
        first: int | None = None,
        after: str | None = None,
        action_ids: list[str] | None = None,
        event_id: str | None = None,
        active: bool | None = None,
        search: str | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
    ) -> AutomationListPage:
        """List one page of traditional automation rules for an organization and/or pipe.

        A call needs ``organization_id`` or ``pipe_id``. The API caps a page at 50
        rules; read ``pageInfo.hasNextPage`` and ``totalCount`` before treating the
        page as the complete set. With filters set, ``totalCount`` counts only the
        matching rules.

        Args:
            action_ids: ``action_id`` values of rows, such as ``update_card_field``.
            event_id: One of ``AUTOMATION_EVENT_IDS``.
            search: Free-text match on automation name.
            sort_by: One of ``AUTOMATION_SORT_BY``.
            sort_order: One of ``AUTOMATION_SORT_ORDER``.

        Raises:
            ValueError: ``organization_id`` and ``pipe_id`` are both ``None`` or blank.
        """
        return await self._automation_service.get_automations(
            organization_id=organization_id,
            pipe_id=pipe_id,
            first=first,
            after=after,
            action_ids=action_ids,
            event_id=event_id,
            active=active,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
        )

    async def get_ai_automation(
        self, automation_id: str
    ) -> AutomationRuleRecord | None:
        """Return an automation rule by id, or None when the id is missing."""
        return await self.get_automation(automation_id)

    async def get_ai_automations(
        self,
        pipe_id: str,
        organization_id: str | None = None,
        *,
        first: int | None = None,
        after: str | None = None,
    ) -> AutomationListPage:
        """List one page of AI (``generate_with_ai``) automation rules for a pipe.

        The row filter runs after the page, so ``totalCount`` and ``pageInfo``
        describe the mixed connection.
        """
        page = await self.get_automations(
            organization_id=organization_id,
            pipe_id=pipe_id,
            first=first,
            after=after,
        )
        return {**page, "nodes": filter_ai_automation_summaries(page["nodes"])}

    async def get_automation_actions(self, pipe_id: str) -> list[AutomationActionRow]:
        """List available automation action types for a pipe (for building create/update payloads)."""
        return await self._automation_service.get_automation_actions(pipe_id)

    async def get_automation_events(self, pipe_id: str) -> list[AutomationEventRow]:
        """List available automation trigger events for a pipe (for building create/update payloads)."""
        return await self._automation_service.get_automation_events(pipe_id)

    async def get_automation_event_attributes(
        self,
    ) -> list[AutomationEventAttributeRow]:
        """List official event-attribute tokens for traditional automation ``field_map.value``."""
        return await self._automation_service.get_automation_event_attributes()

    async def create_automation(
        self,
        pipe_id: str,
        name: str,
        trigger_id: str,
        action_id: str,
        *,
        active: bool = True,
        action_repo_id: str | None = None,
        condition: AutomationConditionInput | None = None,
        extra_input: dict[str, Any] | None = None,
    ) -> CreateAutomationMutationResult:
        """Create a traditional automation rule (optional ``extra_input`` uses CreateAutomationInput field names).

        Runs :func:`pipefy_sdk.automation_preflight.validate_traditional_automation_move_transition`
        before the API call so callers receive a clear message when a ``card_moved → move_single_card``
        rule references an unreachable destination phase. The check is a no-op for other
        trigger/action combinations.

        When ``extra_input.action_params.field_map`` is present, runs
        :func:`pipefy_sdk.automation_preflight.validate_automation_field_map_field_ids`
        against ``action_repo_id`` (default ``pipe_id``) so unknown or slug ``fieldId``
        values fail before GraphQL.

        Args:
            pipe_id: Pipe ID (event source).
            name: Rule name.
            trigger_id: Event ID.
            action_id: Action ID.
            active: When True (default), create the rule enabled. Set False to start disabled.
            action_repo_id: Pipe ID where the action executes. Defaults to ``pipe_id``.
                For cross-pipe actions (``create_connected_card``, ``move_card_to_pipe``),
                pass the **destination** pipe ID.
            condition: Typed trigger condition. When set, it is serialized and sent as the
                mutation's ``condition``; it wins over any ``condition`` in ``extra_input``.
            extra_input: Extra ``CreateAutomationInput`` keys. Top-level keys are snake_case
                (``action_params``, ``event_params``, ...) and are normalized to the exact API
                field names before sending. ``active`` here overrides the ``active`` argument.

        Raises:
            AutomationPreflightError: When the move-card transition or ``field_map``
                destination ``fieldId`` is invalid.
        """
        extra_input = normalize_automation_input_keys(extra_input)
        if condition is not None:
            extra_input = {
                **(extra_input or {}),
                "condition": condition.to_api_payload(),
            }
        await validate_traditional_automation_move_transition(
            self, trigger_id, action_id, extra_input
        )
        await validate_automation_field_map_field_ids(
            self, str(action_repo_id or pipe_id), extra_input
        )
        return await self._automation_service.create_automation(
            pipe_id,
            name,
            trigger_id,
            action_id,
            action_repo_id=action_repo_id,
            active=active,
            **(extra_input or {}),
        )

    async def create_send_task_automation(
        self,
        pipe_id: str,
        name: str,
        event_id: str,
        task_title: str,
        recipients: str,
        *,
        active: bool = True,
        event_params: dict[str, Any] | None = None,
        condition: dict[str, Any] | None = None,
    ) -> CreateAutomationMutationResult:
        """Create a ``send_a_task`` traditional automation (delegates to AutomationService)."""
        return await self._automation_service.create_send_task_automation(
            pipe_id,
            name,
            event_id,
            task_title,
            recipients,
            active=active,
            event_params=event_params,
            condition=condition,
        )

    async def update_automation(
        self,
        automation_id: str,
        *,
        condition: AutomationConditionInput | None = None,
        extra_input: dict[str, Any] | None = None,
    ) -> UpdateAutomationMutationResult:
        """Update a traditional automation (optional ``extra_input`` uses UpdateAutomationInput field names).

        Top-level ``extra_input`` keys are snake_case and are normalized to the exact API field
        names before sending, as in :meth:`create_automation`. A typed ``condition`` is serialized
        and wins over any ``condition`` in ``extra_input``.

        Does not run ``field_map`` or move-transition preflight (those run on ``create_automation`` only).
        """
        extra_input = normalize_automation_input_keys(extra_input)
        if condition is not None:
            extra_input = {
                **(extra_input or {}),
                "condition": condition.to_api_payload(),
            }
        return await self._automation_service.update_automation(
            automation_id, **(extra_input or {})
        )

    async def simulate_automation(
        self,
        *,
        pipe_id: str,
        action_id: str,
        sample_card_id: str,
        event_id: str | None = None,
        event_params: dict[str, Any] | None = None,
        action_params: dict[str, Any] | None = None,
        condition: dict[str, Any] | None = None,
        name: str | None = None,
        extra_input: dict[str, Any] | None = None,
    ) -> SimulateAutomationServiceResult:
        """Start an AI automation simulation on a sample card, and read it one time.

        The API accepts only ``action_id`` ``generate_with_ai``. When ``status`` is
        ``processing``, read the result with ``get_automation_simulation``. When the
        first read is already ``success``, ``warnings`` lists the output to check. It
        uses the rules of ``get_automation_simulation`` and the ``fieldIds`` in the
        ``action_params.aiParams`` that the call sends, after the ``extra_input``
        merge. Otherwise ``warnings`` is empty. ``field_ids`` holds those
        ``fieldIds``. Send them as ``field_ids`` on each ``get_automation_simulation``
        read.
        """
        return await self._automation_service.simulate_automation(
            pipe_id=pipe_id,
            action_id=action_id,
            sample_card_id=sample_card_id,
            event_id=event_id,
            event_params=event_params,
            action_params=action_params,
            condition=condition,
            name=name,
            extra_input=extra_input,
        )

    async def get_automation_simulation(
        self,
        simulation_id: str,
        *,
        timeout_seconds: int = SIMULATION_DEFAULT_WAIT_SECONDS,
        field_ids: Sequence[str | int] | None = None,
    ) -> AutomationSimulationReadResult:
        """Read the result of an AI automation simulation, and wait while it runs.

        ``simulate_automation`` often returns ``status`` ``processing`` with no result.
        This method reads the simulation every 2 seconds until ``status`` is not
        ``processing`` or ``timeout_seconds`` passes. It does not start a new
        simulation. The first read always runs, also with 0, and uses the client's
        request timeout (30 seconds). Each later wait and read ends by the limit,
        counted from the start of the call. So one call ends by the limit, unless the
        first read alone takes longer. If the limit passes first, the result holds the
        last read, with ``status`` ``processing``. Then call this method again with the
        same ``simulation_id``.

        ``warnings`` lists the output to check before you trust the prompt. A
        ``placeholder`` warning holds a bracket placeholder such as ``[Your Name]``. An
        ``empty`` warning names a field in ``field_ids`` that got no value. A warning does
        not stop the call. Compare each flagged text with the output that the prompt asks
        for. Accept text that the prompt asks for, such as a literal ``[URGENT]`` prefix.
        For an unfilled marker, such as ``[Your Name]`` where the reply needs a real
        name, correct the instruction in the prompt and simulate again.

        Args:
            simulation_id: The ``simulation_id`` that ``simulate_automation`` returned.
            timeout_seconds: Maximum wait, from 0 to 45. With 0, the method reads one time.
            field_ids: The ``aiParams.fieldIds`` of the simulated prompt. Without them,
                ``warnings`` has no ``empty`` items.

        Raises:
            ValueError: ``timeout_seconds`` is not from 0 to 45, or no simulation has
                this ``simulation_id``.
        """
        return await self._automation_service.get_automation_simulation(
            simulation_id, timeout_seconds=timeout_seconds, field_ids=field_ids
        )

    async def delete_automation(
        self, automation_id: str
    ) -> DeleteAutomationServiceResult:
        """Delete a traditional automation rule by ID (permanent)."""
        return await self._automation_service.delete_automation(automation_id)

    async def delete_ai_automation(
        self, automation_id: str
    ) -> DeleteAutomationServiceResult:
        """Delete an automation rule by id."""
        return await self.delete_automation(automation_id)

    async def get_ai_agent(self, agent_uuid: str) -> AiAgentGraphPayload:
        """Get an AI Agent by UUID (name, instruction, behaviors)."""
        return await self._ai_agent_service.get_agent(agent_uuid)

    async def get_ai_agents(self, repo_uuid: str) -> list[AiAgentGraphPayload]:
        """List AI Agents for a pipe UUID (`repoUuid` in the API)."""
        return await self._ai_agent_service.get_agents(repo_uuid)

    async def delete_ai_agent(self, agent_uuid: str) -> dict:
        """Delete an AI Agent by UUID (permanent)."""
        return await self._ai_agent_service.delete_agent(agent_uuid)

    async def get_llm_providers(
        self,
        organization_uuid: str,
        *,
        only_active: bool = False,
        first: int = DEFAULT_PROVIDER_PAGE_SIZE,
        after: str | None = None,
    ) -> LlmProvidersResult:
        """List the organization's LLM providers (custom + Pipefy-managed system)."""
        return await self._llm_provider_service.get_llm_providers(
            organization_uuid, only_active=only_active, first=first, after=after
        )

    async def get_available_ai_models(self, provider_name: str) -> list[str]:
        """List the model names a provider vendor exposes (ProviderName enum)."""
        return await self._llm_provider_service.get_available_ai_models(provider_name)

    async def get_default_llm_provider(
        self, owner_id: str, *, owner_type: str = "organization"
    ) -> LlmProviderPayload:
        """Resolve the default LLM provider for an owner (org default by default)."""
        return await self._llm_provider_service.get_default_llm_provider(
            owner_id, owner_type=owner_type
        )

    async def get_llm_provider_dependencies(
        self,
        provider_id: str,
        organization_uuid: str,
        *,
        first: int = DEFAULT_PROVIDER_PAGE_SIZE,
        after: str | None = None,
    ) -> ProviderDependenciesResult:
        """List the owners that depend on an LLM provider."""
        return await self._llm_provider_service.get_llm_provider_dependencies(
            provider_id, organization_uuid, first=first, after=after
        )

    async def validate_llm_provider_access(
        self, organization_uuid: str
    ) -> ProviderAccessProbeResult:
        """Probe LLM provider read access; classifies errors instead of raising."""
        return await self._llm_provider_service.validate_llm_provider_access(
            organization_uuid
        )

    async def create_llm_provider(
        self,
        organization_uuid: str,
        *,
        name: str,
        configuration_file_path: str | Path,
    ) -> LlmProviderWritePayload:
        """Create a custom (BYOM) LLM provider (configuration from a local JSON file)."""
        return await self._llm_provider_service.create_llm_provider(
            organization_uuid,
            name=name,
            configuration_file_path=configuration_file_path,
        )

    async def update_llm_provider(
        self,
        provider_id: str,
        organization_uuid: str,
        *,
        configuration_file_path: str | Path,
        name: str | None = None,
    ) -> LlmProviderWritePayload:
        """Update a custom (BYOM) LLM provider (full configuration replacement)."""
        return await self._llm_provider_service.update_llm_provider(
            provider_id,
            organization_uuid,
            configuration_file_path=configuration_file_path,
            name=name,
        )

    async def delete_llm_provider(
        self, provider_id: str, organization_uuid: str
    ) -> LlmProviderMutationResult:
        """Delete a custom (BYOM) LLM provider (permanent)."""
        return await self._llm_provider_service.delete_llm_provider(
            provider_id, organization_uuid
        )

    async def set_llm_provider_active_status(
        self, provider_id: str, *, active: bool
    ) -> LlmProviderMutationResult:
        """Activate or deactivate a custom (BYOM) LLM provider."""
        return await self._llm_provider_service.set_llm_provider_active_status(
            provider_id, active=active
        )

    async def set_default_llm_provider(
        self,
        organization_id: str,
        *,
        provider_id: str | None = None,
        system_provider_id: str | None = None,
    ) -> ActiveLlmProviderPayload:
        """Set the organization default provider (exactly one of provider/system id)."""
        return await self._llm_provider_service.set_default_llm_provider(
            organization_id,
            provider_id=provider_id,
            system_provider_id=system_provider_id,
        )

    async def reset_default_llm_provider(
        self, organization_id: str
    ) -> LlmProviderMutationResult:
        """Reset (clear) the organization's default LLM provider assignment."""
        return await self._llm_provider_service.reset_default_llm_provider(
            organization_id
        )

    async def get_ai_knowledge_bases(
        self, pipe_uuid: str
    ) -> list[KnowledgeBasePayload]:
        """List every knowledge base item on a pipe (plain text, docs, lookups)."""
        return await self._knowledge_base_service.get_ai_knowledge_bases(pipe_uuid)

    async def get_ai_knowledge_base_plain_text(
        self, plain_text_id: str, pipe_uuid: str
    ) -> KnowledgeBasePlainTextPayload:
        """Fetch one pipe-scoped knowledge base plain text by id."""
        return await self._knowledge_base_service.get_ai_knowledge_base_plain_text(
            plain_text_id, pipe_uuid
        )

    async def create_ai_knowledge_base_plain_text(
        self,
        pipe_uuid: str,
        *,
        name: str,
        content: str,
        description: str,
    ) -> KnowledgeBasePlainTextPayload:
        """Create a pipe-scoped knowledge base plain text (limits enforced client-side)."""
        return await self._knowledge_base_service.create_ai_knowledge_base_plain_text(
            pipe_uuid, name=name, content=content, description=description
        )

    async def update_ai_knowledge_base_plain_text(
        self,
        plain_text_id: str,
        pipe_uuid: str,
        *,
        name: str | None = None,
        content: str | None = None,
        description: str | None = None,
    ) -> KnowledgeBasePlainTextPayload:
        """Update a pipe-scoped knowledge base plain text (partial; validates given fields)."""
        return await self._knowledge_base_service.update_ai_knowledge_base_plain_text(
            plain_text_id,
            pipe_uuid,
            name=name,
            content=content,
            description=description,
        )

    async def delete_ai_knowledge_base_plain_text(
        self, plain_text_id: str, pipe_uuid: str
    ) -> KnowledgeBaseDeleteResult:
        """Delete a pipe-scoped knowledge base plain text (permanent)."""
        return await self._knowledge_base_service.delete_ai_knowledge_base_plain_text(
            plain_text_id, pipe_uuid
        )

    async def get_ai_knowledge_base_document(
        self, document_id: str, pipe_uuid: str
    ) -> KnowledgeBaseDocumentPayload:
        """Fetch one pipe-scoped knowledge base document by id."""
        return await self._knowledge_base_service.get_ai_knowledge_base_document(
            document_id, pipe_uuid
        )

    async def create_ai_knowledge_base_document(
        self,
        pipe_uuid: str,
        *,
        name: str,
        description: str,
        file_path: str | Path,
    ) -> KnowledgeBaseDocumentPayload:
        """Create a pipe-scoped knowledge base document from a local PDF (one-shot upload).

        Reads the PDF (``.pdf`` and 20 MiB cap enforced client-side), uploads it
        via a presigned URL, then runs the create mutation. Raises
        ``KnowledgeBaseDocumentUploadError`` (with ``step``) on pipeline failure.
        """
        return await self._knowledge_base_service.create_ai_knowledge_base_document(
            pipe_uuid, name=name, description=description, file_path=file_path
        )

    async def update_ai_knowledge_base_document(
        self,
        document_id: str,
        pipe_uuid: str,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> KnowledgeBaseDocumentPayload:
        """Update a knowledge base document's metadata (name/description; no file replacement)."""
        return await self._knowledge_base_service.update_ai_knowledge_base_document(
            document_id, pipe_uuid, name=name, description=description
        )

    async def delete_ai_knowledge_base_document(
        self, document_id: str, pipe_uuid: str
    ) -> KnowledgeBaseDeleteResult:
        """Delete a pipe-scoped knowledge base document (permanent)."""
        return await self._knowledge_base_service.delete_ai_knowledge_base_document(
            document_id, pipe_uuid
        )

    async def get_ai_knowledge_base_data_lookup(
        self, data_lookup_id: str, pipe_uuid: str
    ) -> KnowledgeBaseDataLookupPayload:
        """Fetch one pipe-scoped knowledge base data lookup by id (reads never include conditions)."""
        return await self._knowledge_base_service.get_ai_knowledge_base_data_lookup(
            data_lookup_id, pipe_uuid
        )

    async def create_ai_knowledge_base_data_lookup(
        self,
        pipe_uuid: str,
        *,
        name: str,
        description: str,
        source_repo_id: str,
        output_fields: list[str],
        conditions: list[dict[str, Any] | DataLookupCondition],
        search_query: str | None = None,
    ) -> KnowledgeBaseDataLookupPayload:
        """Create a pipe-scoped knowledge base data lookup (definition validated client-side)."""
        return await self._knowledge_base_service.create_ai_knowledge_base_data_lookup(
            pipe_uuid,
            name=name,
            description=description,
            source_repo_id=source_repo_id,
            output_fields=output_fields,
            conditions=conditions,
            search_query=search_query,
        )

    async def update_ai_knowledge_base_data_lookup(
        self,
        data_lookup_id: str,
        pipe_uuid: str,
        *,
        source_repo_id: str,
        output_fields: list[str],
        conditions: list[dict[str, Any] | DataLookupCondition],
        search_query: str | None = None,
        name: str | None = None,
        description: str | None = None,
    ) -> KnowledgeBaseDataLookupPayload:
        """Update a knowledge base data lookup (full replacement of the definition)."""
        return await self._knowledge_base_service.update_ai_knowledge_base_data_lookup(
            data_lookup_id,
            pipe_uuid,
            source_repo_id=source_repo_id,
            output_fields=output_fields,
            conditions=conditions,
            search_query=search_query,
            name=name,
            description=description,
        )

    async def delete_ai_knowledge_base_data_lookup(
        self, data_lookup_id: str, pipe_uuid: str
    ) -> KnowledgeBaseDeleteResult:
        """Delete a pipe-scoped knowledge base data lookup (permanent)."""
        return await self._knowledge_base_service.delete_ai_knowledge_base_data_lookup(
            data_lookup_id, pipe_uuid
        )

    async def validate_knowledge_base_access(
        self, pipe_uuid: str
    ) -> KnowledgeBaseAccessProbeResult:
        """Probe knowledge-base read access for a pipe; classifies errors instead of raising."""
        return await self._knowledge_base_service.validate_knowledge_base_access(
            pipe_uuid
        )

    async def create_ai_agent(
        self, agent_input: CreateAiAgentInput
    ) -> AgentServiceResult:
        """Create an AI Agent and write its instruction and behaviors.

        Runs ``createAiAgent`` and then :meth:`update_ai_agent`. The API stamps
        ``disabledAt`` on a new agent, and only an update with an active behavior
        clears it, so the update omits ``disabledAt`` unless ``agent_input.disabled_at``
        is set. Placeholder and token prep happen when :class:`CreateAiAgentInput`
        validates. Behavior ids are cleared, so behaviors read from another agent
        become new behaviors of this one.

        Raises:
            AiAgentConfigureError: The agent was created but the update failed. It
                carries ``agent_uuid`` for recovery; the update's error is ``__cause__``.
            AiAgentDeactivateError: The agent was created and configured as inactive,
                but the call that turns it off failed.
        """
        created = await self._ai_agent_service.create_agent(agent_input)
        agent_uuid = created["agent_uuid"]
        try:
            updated = await self.update_ai_agent(
                UpdateAiAgentInput(
                    uuid=agent_uuid,
                    name=agent_input.name,
                    repo_uuid=agent_input.repo_uuid,
                    instruction=agent_input.instruction,
                    behaviors=[
                        b.model_copy(update={"id": None}) for b in agent_input.behaviors
                    ],
                    data_source_ids=agent_input.data_source_ids,
                    disabled_at=agent_input.disabled_at,
                    preserve_disabled_at=False,
                )
            )
        except AiAgentDeactivateError:
            raise
        except Exception as exc:
            raise AiAgentConfigureError(
                agent_uuid=agent_uuid,
                disabled_at=created["disabled_at"],
                reason=str(exc) or type(exc).__name__,
            ) from exc
        return {
            **updated,
            "message": f"AI Agent created and configured successfully. UUID: {agent_uuid}",
        }

    async def update_ai_agent(
        self, agent_input: UpdateAiAgentInput
    ) -> AgentServiceResult:
        """Replace an AI Agent configuration (instruction and behaviors).

        Resolves field-slug references inside behaviors to numeric IDs and
        populates ``referencedFieldIds`` before calling the service, so
        callers do not need to remember the prep step. Placeholder and token
        prep happen when :class:`UpdateAiAgentInput` validates.

        The behavior and action ids are checked again first, so a behavior or
        action added to ``agent_input`` after it was built cannot overwrite
        another one that has the same id.

        Raises:
            AiAgentDeactivateError: The agent was saved as inactive, but the call
                that turns it off failed.
        """
        # Validated behaviors are never expanded again, so this repeats only
        # the checks on the whole input, such as the duplicate-id checks.
        agent_input = UpdateAiAgentInput.model_validate(agent_input)
        raw_behaviors = [b.model_dump(by_alias=True) for b in agent_input.behaviors]
        resolved_dicts = await resolve_and_populate_field_refs(
            self, raw_behaviors, repo_uuid=agent_input.repo_uuid
        )
        resolved_behaviors = [BehaviorInput.model_validate(d) for d in resolved_dicts]
        prepared = agent_input.model_copy(update={"behaviors": resolved_behaviors})
        return await self._ai_agent_service.update_agent(prepared)

    async def toggle_ai_agent_status(
        self, agent_uuid: str, *, active: bool
    ) -> ToggleAgentStatusResult:
        """Enable or disable an AI Agent."""
        return await self._ai_agent_service.toggle_agent_status(
            agent_uuid=agent_uuid, active=active
        )

    async def create_ai_automation(
        self, automation_input: CreateAiAutomationInput
    ) -> AutomationServiceResult:
        """Create an AI Automation (``generate_with_ai``) via the public ``createAutomation``.

        Uses the session's normal auth on the public ``/graphql`` endpoint; no
        service-account credentials or internal API access are required.
        """
        return await self._automation_service.create_ai_automation(automation_input)

    async def update_ai_automation(
        self, automation_input: UpdateAiAutomationInput
    ) -> AutomationServiceResult:
        """Update an existing AI Automation via the public ``updateAutomation``."""
        return await self._automation_service.update_ai_automation(automation_input)

    async def validate_ai_agent_behaviors(
        self,
        pipe_id: str,
        behaviors: list[dict[str, Any]],
        *,
        strict_unknown_action_types: bool = True,
        data_source_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Dry-run AI Agent behaviors against a pipe's fields, phases, and relations (read-only).

        Call before :meth:`create_ai_agent` / :meth:`update_ai_agent`. Delegates to
        :func:`pipefy_sdk.ai_preflight.validate_ai_agent_behaviors_sdk`; see it for the
        checks and the ``{success, valid, problems, warnings, message}`` result.
        """
        return await validate_ai_agent_behaviors_sdk(
            self,
            pipe_id,
            behaviors,
            strict_unknown_action_types=strict_unknown_action_types,
            data_source_ids=data_source_ids,
        )

    async def validate_ai_automation_prompt(
        self,
        pipe_id: str,
        prompt: str,
        field_ids: list[str],
        event_id: str | None = None,
    ) -> dict[str, Any]:
        """Pre-flight an AI Automation prompt, output fields, and trigger (read-only).

        Call before :meth:`create_ai_automation`. Delegates to
        :func:`pipefy_sdk.ai_preflight.validate_ai_automation_prompt_sdk`; see it for the
        checks and the ``{success, valid, problems, warnings, field_map}`` result. A failed
        pipe read returns only ``{success, valid, error}``, with ``success`` false.
        """
        return await validate_ai_automation_prompt_sdk(
            self, pipe_id, prompt, field_ids, event_id
        )

    async def get_pipe_members(self, pipe_id: str | int) -> dict:
        """Get the members of a pipe."""
        return await self._pipe_service.get_pipe_members(pipe_id)

    async def create_card(
        self,
        pipe_id: str | int,
        fields: dict[str, Any] | list[dict[str, Any]],
        *,
        phase_id: str | int | None = None,
        title: str | None = None,
    ) -> dict:
        """Create a card in the specified pipe with the given fields."""
        return await self._card_service.create_card(
            pipe_id, fields, phase_id=phase_id, title=title
        )

    async def add_card_comment(self, card_id: str | int, text: str) -> dict:
        """Add a text comment to a card by its ID."""
        return await self._card_service.create_comment(card_id, text)

    async def update_comment(self, comment_id: str | int, text: str) -> dict:
        """Update an existing comment by its ID."""
        return await self._card_service.update_comment(comment_id, text)

    async def delete_comment(self, comment_id: str | int) -> dict:
        """Delete a comment by its ID."""
        return await self._card_service.delete_comment(comment_id)

    async def get_card(self, card_id: str | int, include_fields: bool = False) -> dict:
        """Get a card by its ID.

        Args:
            card_id: The ID of the card.
            include_fields: If True, include the card's custom fields (name, value) in the response.
        """
        return await self._card_service.get_card(card_id, include_fields=include_fields)

    async def get_cards(
        self,
        pipe_id: str | int,
        search: CardSearch | None = None,
        include_fields: bool = False,
        *,
        first: int | None = None,
        after: str | None = None,
    ) -> dict:
        """Get cards in the pipe with optional search filters and pagination.

        Args:
            pipe_id: The ID of the pipe.
            search: Optional search filters.
            include_fields: If True, include each card's custom fields (name, value) in the response.
            first: Max cards to return per page.
            after: Cursor for fetching the next page (from ``pageInfo.endCursor``).
        """
        return await self._card_service.get_cards(
            pipe_id, search, include_fields=include_fields, first=first, after=after
        )

    async def get_records(
        self,
        pipe_id: str | int,
        where: RecordFilter | None = None,
        search_term: str | None = None,
        phase_id: str | int | None = None,
        order_by: list[RecordOrder] | None = None,
        include_fields: bool = False,
        *,
        first: int | None = None,
        after: str | None = None,
    ) -> dict:
        """List, count and filter the cards of a pipe (the ``records`` GraphQL query).

        Returns camelCase ``{"records": {totalCount, pageInfo, edges}}``; ``totalCount`` is the whole result.
        ``field`` (in ``where`` and ``order_by``) takes the lowercase, hyphenated field uuid, else ``ValueError``.
        ``in`` matches any and ``contains`` all; ``like``/``ilike`` match each word, any case (``%`` is literal).
        Dates take an offset, but a ``date`` field the bare date. ``first`` is 1 to 50 (larger is capped); with ``where`` or
        ``search_term`` pages stop at 10,000. Page by passing ``endCursor`` back as ``after``.
        """
        return await self._card_service.get_records(
            pipe_id,
            where,
            search_term,
            phase_id,
            order_by,
            include_fields,
            first=first,
            after=after,
        )

    async def find_cards(
        self,
        pipe_id: str | int,
        field_id: str,
        field_value: str,
        include_fields: bool = False,
        *,
        first: int | None = None,
        after: str | None = None,
    ) -> dict:
        """Find cards in the pipe where the given field equals the given value.

        Args:
            pipe_id: The ID of the pipe to search in.
            field_id: Pipefy field identifier (e.g. from get_start_form_fields or get_phase_fields).
            field_value: Value to match for that field (string; use format expected by field type).
            include_fields: If True, include each card's custom fields (name, value) in the response.
            first: Max cards per page (optional).
            after: Cursor from ``pageInfo.endCursor`` for the next page (optional).
        """
        return await self._card_service.find_cards(
            pipe_id,
            field_id,
            field_value,
            include_fields=include_fields,
            first=first,
            after=after,
        )

    async def move_card_to_phase(
        self, card_id: str | int, destination_phase_id: str | int
    ) -> dict:
        """Move a card to a specific phase.

        Raises:
            PhaseTransitionError: The API refused the move. It keeps the API's
                message and names the card's current phase, the phases it can
                move to from there, and the required fields of that phase that
                are empty on the card. The extra reads run only on this error,
                and one that fails leaves its part unknown.
        """
        try:
            return await self._card_service.move_card_to_phase(
                card_id, destination_phase_id
            )
        except PipefyGraphQLError as exc:
            if not is_phase_transition_error(exc):
                raise
            raise await self._explain_refused_move(
                exc, str(card_id), str(destination_phase_id)
            ) from exc

    async def _explain_refused_move(
        self, exc: PipefyGraphQLError, card_id: str, destination_phase_id: str
    ) -> PhaseTransitionError:
        """Read why a move was refused; each read is best effort on this error path."""
        current_phase: PhaseRef | None = None
        filled: frozenset[str] = frozenset()
        start_form_id: str | None = None
        valid_destinations: tuple[PhaseRef, ...] | None = None
        required: tuple[RequiredField, ...] | None = None
        try:
            card_payload = await self._card_service.get_card_phase_and_field_values(
                card_id
            )
            current_phase = current_phase_from_card_payload(card_payload)
            filled = filled_field_ids_from_card_payload(card_payload)
            start_form_id = start_form_phase_id_from_card_payload(card_payload)
        except Exception:  # noqa: BLE001 - keep the API's error, not the read's
            logger.info(
                "Refused move: reading card %s failed; its phase is unknown",
                card_id,
                exc_info=True,
            )
        if current_phase is not None:
            try:
                targets = await self.get_phase_allowed_move_targets(current_phase.id)
                valid_destinations = move_targets_from_payload(targets)
            except Exception:  # noqa: BLE001
                logger.info(
                    "Refused move: reading the move targets of phase %s failed",
                    current_phase.id,
                    exc_info=True,
                )
            if current_phase.id == destination_phase_id:
                required = ()
            else:
                required = await self._empty_required_fields(
                    current_phase.id, start_form_id, filled
                )
        return PhaseTransitionError(
            exc.errors,
            card_id=card_id,
            destination_phase_id=destination_phase_id,
            current_phase=current_phase,
            valid_destinations=valid_destinations,
            required_fields=required,
        )

    async def _empty_required_fields(
        self, phase_id: str, start_form_id: str | None, filled: frozenset[str]
    ) -> tuple[RequiredField, ...] | None:
        """The required fields of ``phase_id`` not in ``filled``; ``None`` if unreadable.

        The hide rules come from the phase and from the start form
        (``start_form_id``), where the API stores a rule created for a phase.
        When those reads fail, the fields come back with ``hidden_by_condition``
        unknown.
        """
        try:
            fields = phase_fields_from_payload(await self.get_phase_fields(phase_id))
        except Exception:  # noqa: BLE001
            logger.info(
                "Refused move: reading the fields of phase %s failed",
                phase_id,
                exc_info=True,
            )
            return None
        rule_phases = [phase_id]
        if start_form_id is not None and start_form_id != phase_id:
            rule_phases.append(start_form_id)
        actions: list[dict[str, Any]] = []
        for rule_phase in rule_phases:
            try:
                actions += field_condition_actions_from_payload(
                    await self.get_field_conditions(rule_phase)
                )
            except Exception:  # noqa: BLE001
                logger.info(
                    "Refused move: reading the field conditions of phase %s "
                    "failed; hidden_by_condition is unknown",
                    rule_phase,
                    exc_info=True,
                )
                return empty_required_fields(fields, filled, None)
        return empty_required_fields(fields, filled, actions)

    async def update_card_field(
        self, card_id: str | int, field_id: str, new_value: Any
    ) -> dict:
        """Update a single field of a card."""
        return await self._card_service.update_card_field(card_id, field_id, new_value)

    async def update_card(
        self,
        card_id: str | int,
        title: str | None = None,
        assignee_ids: list[str | int] | None = None,
        label_ids: list[str | int] | None = None,
        due_date: str | None = None,
        field_updates: list[dict] | None = None,
    ) -> dict:
        """Update a card's attributes or fields with intelligent mutation selection."""
        return await self._card_service.update_card(
            card_id=card_id,
            title=title,
            assignee_ids=assignee_ids,
            label_ids=label_ids,
            due_date=due_date,
            field_updates=field_updates,
        )

    async def fill_card_phase_fields(
        self,
        card_id: str | int,
        phase_id: str | int,
        fields: dict[str, Any] | None,
        *,
        required_fields_only: bool = False,
    ) -> dict[str, Any]:
        """Fill a card's phase fields using only IDs the phase exposes as editable.

        Reads :meth:`get_phase_fields` once, then writes via :meth:`update_card`
        only when at least one value survives the editable-id filter. Dropped
        keys are returned in ``skipped_field_ids``; a write that drops nothing
        omits that key. When nothing survives, no
        write is issued; the result reports ``success``, ``message``,
        ``phase_id``, ``phase_name``, and ``skipped_field_ids``. Pass
        ``required_fields_only=True`` to filter phase definitions to required
        fields only (forwarded as ``required_only`` on :meth:`get_phase_fields`).
        """
        phase_fields_result = await self.get_phase_fields(
            phase_id, required_only=required_fields_only
        )
        expected_fields = filter_editable_field_definitions(
            phase_fields_result.get("fields", [])
        )
        given_fields = fields or {}
        field_data = filter_fields_by_definitions(given_fields, expected_fields)
        if not field_data:
            return phase_fill_no_write_result(
                phase_fields_result,
                fields,
                phase_id=phase_id,
                required_fields_only=required_fields_only,
            )
        dropped = skipped_field_ids(given_fields, field_data)
        field_updates = [
            {"field_id": field_id, "value": value}
            for field_id, value in field_data.items()
        ]
        api_response = await self.update_card(card_id, field_updates=field_updates)
        if dropped:
            return {**api_response, "skipped_field_ids": dropped}
        return api_response

    async def delete_card(self, card_id: str | int) -> dict:
        """Delete a card by its ID."""
        return await self._card_service.delete_card(card_id)

    async def get_card_relations(self, card_id: str | int) -> dict:
        """Get parent and child card relations for a card."""
        return await self._card_service.get_card_relations(card_id)

    async def delete_card_relation(
        self,
        child_id: str | int,
        parent_id: str | int,
        source_id: str | int,
    ) -> dict:
        """Delete a relation link between two cards (Internal API, requires OAuth)."""
        return await self._relation_service.delete_card_relation(
            child_id, parent_id, source_id
        )

    async def get_start_form_fields(
        self, pipe_id: str | int, required_only: bool = False
    ) -> dict:
        """Get the start form fields of a pipe."""
        return await self._pipe_service.get_start_form_fields(pipe_id, required_only)

    async def search_pipes(
        self,
        pipe_name: str | None = None,
        *,
        max_pipes_per_org: int = SEARCH_PIPES_MAX_PER_ORG_CAP,
    ) -> dict:
        """Search for pipes across all organizations"""
        return await self._pipe_service.search_pipes(
            pipe_name,
            max_pipes_per_org=max_pipes_per_org,
        )

    async def search_tables(
        self,
        table_name: str | None = None,
        *,
        first: int = SEARCH_TABLES_FIRST_DEFAULT,
    ) -> dict:
        """Search for databases (tables) across all organizations"""
        return await self._table_service.search_tables(table_name, first=first)

    async def get_phase_fields(
        self, phase_id: str | int, required_only: bool = False
    ) -> dict:
        """Get the fields available in a specific phase."""
        return await self._pipe_service.get_phase_fields(phase_id, required_only)

    async def get_phase_allowed_move_targets(self, phase_id: str | int) -> dict:
        """Phases reachable from ``phase_id`` per Pipefy transition rules (read-only)."""
        return await self._pipe_service.get_phase_allowed_move_targets(phase_id)

    async def get_phase_cards_count(self, phase_id: str | int) -> int:
        """Total card count for ``phase_id`` via native ``Phase.cards_count``."""
        return await self._pipe_service.get_phase_cards_count(phase_id)

    async def get_phase(self, phase_id: str | int) -> dict:
        """Phase id, name, and native ``cards_count``."""
        return await self._pipe_service.get_phase(phase_id)

    async def get_phase_cards(
        self,
        phase_id: str | int,
        *,
        first: int | None = None,
        after: str | None = None,
        include_fields: bool = False,
    ) -> dict:
        """Paginated cards in ``phase_id`` via ``Phase.cards``."""
        return await self._pipe_service.get_phase_cards(
            phase_id,
            first=first,
            after=after,
            include_fields=include_fields,
        )

    async def get_pipe_reports(
        self,
        pipe_uuid: str,
        *,
        first: int = 30,
        after: str | None = None,
        search: str | None = None,
        report_id: str | None = None,
        order: dict | None = None,
    ) -> dict:
        """List pipe reports with pagination and optional search/filter."""
        return await self._report_service.get_pipe_reports(
            pipe_uuid,
            first=first,
            after=after,
            search=search,
            report_id=report_id,
            order=order,
        )

    async def get_pipe_report_columns(self, pipe_uuid: str) -> dict:
        """Get available columns for a pipe report."""
        return await self._report_service.get_pipe_report_columns(pipe_uuid)

    async def get_pipe_report_filterable_fields(self, pipe_uuid: str) -> dict:
        """Get filterable fields for a pipe report."""
        return await self._report_service.get_pipe_report_filterable_fields(pipe_uuid)

    async def get_organization_report(self, report_id: str) -> dict:
        """Get a single organization report by ID."""
        return await self._report_service.get_organization_report(report_id)

    async def get_organization_reports(
        self,
        organization_id: str,
        *,
        first: int = 30,
        after: str | None = None,
    ) -> dict:
        """List organization reports with pagination."""
        return await self._report_service.get_organization_reports(
            organization_id, first=first, after=after
        )

    async def get_pipe_report_export(self, export_id: str) -> dict:
        """Check the status of a pipe report export."""
        return await self._report_service.get_pipe_report_export(export_id)

    async def get_organization_report_export(self, export_id: str) -> dict:
        """Check the status of an organization report export."""
        return await self._report_service.get_organization_report_export(export_id)

    async def create_pipe_report(
        self,
        pipe_id: str,
        name: str,
        *,
        fields: list[str] | None = None,
        filter: dict | None = None,
        formulas: list[list[str]] | None = None,
    ) -> dict:
        """Create a pipe report with name, fields, and optional filter."""
        return await self._report_service.create_pipe_report(
            pipe_id, name, fields=fields, filter=filter, formulas=formulas
        )

    async def update_pipe_report(
        self,
        report_id: str,
        *,
        name: str | None = None,
        color: str | None = None,
        fields: list[str] | None = None,
        filter: dict | None = None,
        formulas: list[list[str]] | None = None,
        featured_field: str | None = None,
    ) -> dict:
        """Update a pipe report. Only provided values are changed."""
        return await self._report_service.update_pipe_report(
            report_id,
            name=name,
            color=color,
            fields=fields,
            filter=filter,
            formulas=formulas,
            featured_field=featured_field,
        )

    async def delete_pipe_report(self, report_id: str) -> dict:
        """Delete a pipe report by ID (permanent)."""
        return await self._report_service.delete_pipe_report(report_id)

    async def create_organization_report(
        self,
        organization_id: str,
        name: str,
        pipe_ids: list[str],
        *,
        fields: list[str] | None = None,
        filter: dict | None = None,
    ) -> dict:
        """Create an org-wide report spanning multiple pipes."""
        return await self._report_service.create_organization_report(
            organization_id, name, pipe_ids, fields=fields, filter=filter
        )

    async def update_organization_report(
        self,
        report_id: str,
        *,
        name: str | None = None,
        color: str | None = None,
        fields: list[str] | None = None,
        filter: dict | None = None,
        pipe_ids: list[str] | None = None,
    ) -> dict:
        """Update an organization report. Only provided values are changed."""
        return await self._report_service.update_organization_report(
            report_id,
            name=name,
            color=color,
            fields=fields,
            filter=filter,
            pipe_ids=pipe_ids,
        )

    async def delete_organization_report(self, report_id: str) -> dict:
        """Delete an organization report by ID (permanent)."""
        return await self._report_service.delete_organization_report(report_id)

    async def export_pipe_report(
        self,
        pipe_id: str,
        pipe_report_id: str,
        *,
        sort_by: dict | None = None,
        filter: dict | None = None,
        columns: list[str] | None = None,
    ) -> dict:
        """Trigger an async pipe report export."""
        return await self._report_service.export_pipe_report(
            pipe_id,
            pipe_report_id,
            sort_by=sort_by,
            filter=filter,
            columns=columns,
        )

    async def export_organization_report(
        self,
        organization_id: str | int,
        *,
        organization_report_id: str | int | None = None,
        pipe_ids: list[str | int] | None = None,
        sort_by: dict | None = None,
        filter: dict | None = None,
        columns: list[str] | None = None,
    ) -> dict:
        """Trigger an async organization report export."""
        return await self._report_service.export_organization_report(
            organization_id,
            organization_report_id=organization_report_id,
            pipe_ids=pipe_ids,
            sort_by=sort_by,
            filter=filter,
            columns=columns,
        )

    async def export_pipe_audit_logs(
        self,
        pipe_uuid: str,
        *,
        search_term: str | None = None,
    ) -> dict:
        """Trigger an async pipe audit logs export."""
        return await self._report_service.export_pipe_audit_logs(
            pipe_uuid,
            search_term=search_term,
        )

    async def get_organization(self, organization_id: str) -> dict[str, Any]:
        """Fetch organization details by ID.

        Args:
            organization_id: Numeric organization ID.
        """
        return await self._organization_service.get_organization(organization_id)

    async def list_organizations(self) -> list[dict[str, Any]]:
        """List the organizations the caller can access (no id required)."""
        return await self._organization_service.list_organizations()

    async def get_tags(
        self, organization_uuid: str | int, *, search: str | None = None
    ) -> list[TagCategoryWithTags]:
        """List the tag categories of an organization, each with its tags.

        Args:
            organization_uuid: Organization UUID or numeric organization id.
            search: Text to filter tags by.
        """
        return await self._tag_graphql.get_tags(organization_uuid, search=search)

    async def get_resource_tags(
        self,
        resource: TaggedResource,
        *,
        search: str | None = None,
        first: int | None = None,
        after: str | None = None,
    ) -> ResourceTagsPage:
        """List every organization tag by category, with ``onResource`` for the resource."""
        return await self._tag_graphql.get_resource_tags(
            resource, search=search, first=first, after=after
        )

    async def create_tag(
        self, organization_uuid: str | int, new_tag: NewTag
    ) -> TagRecord:
        """Create a tag in an organization.

        Args:
            organization_uuid: Organization UUID or numeric organization id.

        Raises:
            TagCategoryMismatchError: The API created the tag in a category
                other than ``new_tag.tag_category_uuid``. The tag exists, so do
                not create it again.
        """
        return await self._tag_graphql.create_tag(organization_uuid, new_tag)

    async def update_tag(self, update: TagUpdate) -> TagRecord:
        """Change the name, description, category, or visibility of a tag."""
        return await self._tag_graphql.update_tag(update)

    async def update_resource_tags(
        self, change: ResourceTagsChange
    ) -> ResourceTagsUpdate:
        """Add tags to a pipe or database table, or remove them. Other tags stay.

        Raises:
            ResourceTagsNotUpdatedError: The API reports ``success: false`` or
                returns errors.
        """
        return await self._tag_graphql.update_resource_tags(change)

    async def get_advanced_automations_token(self, pipe_id: str | int) -> str:
        """Mint a short-lived advanced-automations (iPaaS) access token for a pipe.

        Requires automation-create permission on the pipe and iPaaS enabled on
        the organization; the Internal API rejects the request otherwise.
        """
        return await self._advanced_automations_service.get_token(pipe_id)

    async def list_portals(
        self,
        organization_uuid: str | int,
        search_term: str | None = None,
    ) -> list[dict[str, Any]]:
        """List portals for an organization.

        Args:
            organization_uuid: Organization UUID, or numeric organization id.
            search_term: Optional name filter.
        """
        return await self._portal_service.list_portals(
            organization_uuid, search_term=search_term
        )

    async def get_portal(self, portal_uuid: str) -> dict[str, Any]:
        """Fetch a portal by UUID.

        Args:
            portal_uuid: Portal interface UUID.
        """
        return await self._portal_service.get_portal(portal_uuid)

    async def list_html_interfaces(
        self,
        organization_uuid: str | int,
        search_term: str | None = None,
    ) -> list[dict[str, Any]]:
        """List an organization's HTML interfaces (``contentModeHtml``).

        Args:
            organization_uuid: Organization UUID, or numeric organization id.
            search_term: Optional name filter.
        """
        return await self._portal_service.list_html_interfaces(
            organization_uuid, search_term=search_term
        )

    async def get_html_interface(self, interface_uuid: str) -> dict[str, Any]:
        """Fetch an HTML interface with each element's live HTML document.

        Args:
            interface_uuid: HTML interface UUID.

        Raises:
            PipefyGraphQLError: No interface has this uuid; the API answers a
                missing uuid with an error.
            ValueError: The interface is a grid interface, or the response has no
                interface.
        """
        return await self._portal_service.get_html_interface(interface_uuid)

    async def write_html_document(
        self, *, page_id: str, element_id: str, content: str
    ) -> dict[str, Any]:
        """Write and publish the HTML of an HTML interface's ``customCode`` element.

        Args:
            page_id: Page holding the element.
            element_id: The page's ``customCode`` element.
            content: The whole HTML document; it replaces the live one.

        Raises:
            HtmlValidationError: The HTML broke the API's HTML rules; nothing was
                stored, and ``violations`` lists every rule it broke.
            PortalPermissionError: The caller cannot update the interface.
            PipefyGraphQLError: No page has this id, or the element is not on the
                page; the API answers a missing target with an error.
        """
        return await self._portal_service.write_html_document(
            page_id=page_id, element_id=element_id, content=content
        )

    async def list_interface_repos(
        self,
        organization_id: str | int,
        *,
        interface_uuid: str | None = None,
        repo_name: str | None = None,
    ) -> list[dict[str, Any]]:
        """List the pipes and tables an interface element can take as a data source.

        Args:
            organization_id: Numeric organization id; a uuid is rejected.
            interface_uuid: Interface the source is for. For a portal or
                sub-portal, the organization's findable published pipes qualify;
                otherwise the published pipes and tables the caller administers.
            repo_name: Case-insensitive part of the repo name.

        Raises:
            ValueError: ``organization_id`` is not numeric; nothing is sent.
        """
        return await self._portal_service.list_interface_repos(
            organization_id, interface_uuid=interface_uuid, repo_name=repo_name
        )

    async def get_interface_repo_fields(
        self, repo_uuid: str, *, interface_uuid: str | None = None
    ) -> list[dict[str, Any]]:
        """List a pipe's or table's custom fields, for an interface data source.

        A custom field's data source key is its ``uuid``. The built-in keys (such
        as ``title``) come from ``get_interface_html_guidelines``, as
        ``filters.fixedColumnNames``.

        Args:
            repo_uuid: The repo's uuid, as ``list_interface_repos`` returns it.
            interface_uuid: Interface the source is for.

        Raises:
            ValueError: The response has no repo structure.
            PipefyGraphQLError: No repo has this uuid, or the caller cannot read it.
        """
        return await self._portal_service.get_interface_repo_fields(
            repo_uuid, interface_uuid=interface_uuid
        )

    async def set_interface_sources(
        self,
        page_id: str,
        element_id: str,
        data_sources: list[InterfaceDataSource | dict[str, Any]],
        *,
        interface_uuid: str,
    ) -> dict[str, Any]:
        """Replace the data sources of an HTML interface's ``customCode`` element.

        The element's ``metadata`` and ``editable`` are read and sent back unchanged.

        Args:
            page_id: Page holding the element.
            element_id: The page's ``customCode`` element.
            data_sources: The complete source list (``id``, ``name``, ``repoId``,
                ``fieldKeys``, optional ``filters``); ``[]`` removes them all.
            interface_uuid: HTML interface holding the page.

        Returns:
            The element ``id`` (and ``uuid``) and the ``dataSources`` as sent, once
            the update reports success; they are not read back. Call
            ``get_html_interface`` for the stored sources.

        Raises:
            pydantic.ValidationError: ``data_sources`` breaks a source rule; nothing
                is sent.
            ValueError: The element is not on page ``page_id``, is not ``customCode``,
                or the update reports ``success=false``.
            PortalPermissionError: The caller cannot update the interface.
            PipefyGraphQLError: The caller cannot manage a repo that a new or
                widened source reads, or an action in the element's
                ``metadata.actions`` no longer passes the API's checks (it names
                a source the list drops, or a deleted page or automation).
                Nothing is stored; change or drop that action with
                ``set_interface_actions`` first.
        """
        return await self._portal_service.set_interface_sources(
            page_id, element_id, data_sources, interface_uuid=interface_uuid
        )

    async def set_interface_actions(
        self,
        page_id: str,
        element_id: str,
        actions: list[InterfaceAction | dict[str, Any]],
        *,
        interface_uuid: str,
        editable: bool | None = None,
    ) -> dict[str, Any]:
        """Replace the actions of an HTML interface's ``customCode`` element.

        The actions are stored as ``metadata.actions``; the element's other
        metadata keys and its data sources are read and sent back unchanged, and
        ``editable`` is kept unless passed. Each action's ``sourceId`` or ``repoId``
        must name one of the element's sources, so call ``set_interface_sources``
        first.

        Args:
            page_id: Page holding the element.
            element_id: The page's ``customCode`` element.
            actions: The complete action list (``openStartForm``, ``openRecord``,
                ``triggerAutomation`` or ``openCard``, each with an ``actionId``);
                ``[]`` removes them all.
            interface_uuid: HTML interface holding the page.
            editable: Whether viewers can save edits to ``data-pfy-editable``
                fields; ``None`` keeps the stored flag.

        Returns:
            The element ``id`` (and ``uuid``), the ``actions`` and the ``editable``
            flag as sent, once the update reports success; they are not read
            back. Call ``get_html_interface`` for the stored ``metadata.actions``.

        Raises:
            pydantic.ValidationError: ``actions`` breaks an action rule; nothing is
                sent.
            ValueError: The element is not on page ``page_id``, is not
                ``customCode``, lacks a source or repo an action names, or the
                update reports ``success=false``.
            PortalPermissionError: The caller cannot update the interface.
            PipefyGraphQLError: No interface has ``interface_uuid``, or the API
                refused an action (for example an automation id that is not
                manually triggered); nothing is stored.
        """
        return await self._portal_service.set_interface_actions(
            page_id,
            element_id,
            actions,
            interface_uuid=interface_uuid,
            editable=editable,
        )

    async def set_interface_measures(
        self,
        page_id: str,
        element_id: str,
        measures: list[dict[str, Any]],
        *,
        interface_uuid: str,
    ) -> dict[str, Any]:
        """Replace the measures of an HTML interface's ``customCode`` element.

        The measures are stored as ``metadata.measures``; the element's other
        metadata keys, its data sources and ``editable`` are read and sent back
        unchanged. The API checks each measure against the element's sources, so
        call ``set_interface_sources`` first. The API owns the measure rules
        (operations, operands, filters); this only checks the list's shape.

        Args:
            page_id: Page holding the element.
            element_id: The page's ``customCode`` element.
            measures: The complete measure list; ``[]`` removes them all.
            interface_uuid: HTML interface holding the page.

        Returns:
            The element ``id`` (and ``uuid``) and the ``measures`` as sent, once
            the update reports success; they are not read back. Call
            ``get_html_interface`` for the stored ``metadata.measures``.

        Raises:
            pydantic.ValidationError: ``measures`` has more than 20 items, an item
                that is not an object, or a repeated ``id``; nothing is sent.
            ValueError: The element is not on page ``page_id``, is not
                ``customCode``, or the update reports ``success=false``.
            PortalPermissionError: The caller cannot update the interface.
            MeasureInUseError: The published HTML still binds a measure the
                list drops or renames; nothing is stored.
            PipefyGraphQLError: No interface has ``interface_uuid``, or the API
                refused a measure; nothing is stored.
        """
        return await self._portal_service.set_interface_measures(
            page_id, element_id, measures, interface_uuid=interface_uuid
        )

    async def get_interface_html_guidelines(
        self,
        *,
        organization_uuid: str | int | None = None,
        include_design_system: bool = False,
    ) -> dict[str, Any]:
        """Fetch the rules, data-binding vocabulary and design system for ``customCode`` HTML.

        Returns the allowed tags and attributes, every forbidden tag/attribute/CSS
        construct with its violation code, the full error-code list,
        ``dataPfyVocabulary`` (what each ``data-pfy-*`` attribute does, for most
        which element it goes on, and the value it takes), ``customElements``
        (custom elements a page may use beyond ``allowedTags``; returned even
        without ``include_design_system``), the filter-tree format (a worked
        example plus the operators each field type supports), and content-size
        and nesting limits. With ``organization_uuid`` the rules are that
        organization's: they may allow more than the defaults, for example
        ``<iframe>`` embeds, in which case ``allowedTags`` lists ``iframe`` and
        ``embedRule`` says how to write one. Without it, for an organization
        that allows nothing extra, and for a uuid that names no organization or
        one the caller cannot see (no error, ``embedRule`` null), they are the
        default rules. A numeric id that is not one of the caller's
        organizations raises instead.

        Args:
            organization_uuid: Organization UUID or numeric organization id
                whose rules to fetch. ``None`` fetches the default rules.
            include_design_system: Also select ``designSystem``, a component
                catalog (tokens, icons and components with usage examples) to
                style generated content consistently. It is most of the
                response, so the query skips it unless asked.

        Raises:
            ValueError: ``organization_uuid`` is given but empty, is neither a
                uuid nor a numeric id, or is a numeric id with no organization
                uuid behind it. No guidelines request is sent.
            PipefyGraphQLError: Looking up a numeric id fails, for example with
                a permission error when the id is not one of the caller's
                organizations. The error is not mapped, and no guidelines
                request is sent.
        """
        return await self._portal_service.get_interface_html_guidelines(
            organization_uuid=organization_uuid,
            include_design_system=include_design_system,
        )

    async def create_interface(
        self,
        organization_uuid: str | int,
        name: str,
        *,
        color: PortalColor = "blue",
        data_sources: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create an HTML interface (``contentModeHtml``) with one ``customCode`` page.

        Args:
            organization_uuid: Organization UUID or numeric organization id.
            name: Interface name; also used as the one page's title.
            color: A ``PortalColor`` value, e.g. ``blue`` or ``purple``.
                Defaults to ``blue``.
            data_sources: The page's element's source bindings; ``[]``/``None``
                for none. Each source has ``id`` (the handle the HTML reads it
                by), ``name``, ``repoId``, ``fieldKeys`` (1 to 30) and optional
                ``filters``. At most 10 sources; ``id``/``name`` unique among them.
        """
        return await self._portal_service.create_interface(
            organization_uuid, name, color=color, data_sources=data_sources
        )

    async def create_portal(self, organization_uuid: str | int) -> dict[str, Any]:
        """Create or fetch the organization's main portal (idempotent).

        Args:
            organization_uuid: Organization UUID or numeric organization id.
        """
        return await self._portal_service.create_portal(organization_uuid)

    async def update_portal(
        self,
        interface_uuid: str,
        *,
        name: str | None = None,
        visibility: str | None = None,
        color: str | None = None,
        icon: str | None = None,
        display_pipefy_header: bool | None = None,
    ) -> dict[str, Any]:
        """Update portal metadata.

        Args:
            interface_uuid: Portal interface UUID.
            name: Optional display name.
            visibility: ``internal``, ``private``, or ``public``.
            color: Optional theme color.
            icon: Optional icon identifier.
            display_pipefy_header: Whether to show the Pipefy header.
        """
        return await self._portal_service.update_portal(
            interface_uuid,
            name=name,
            visibility=visibility,
            color=color,
            icon=icon,
            display_pipefy_header=display_pipefy_header,
        )

    async def delete_portal(self, interface_uuid: str) -> dict[str, Any]:
        """Delete a portal interface (irreversible).

        Args:
            interface_uuid: Portal interface UUID.
        """
        return await self._portal_service.delete_portal(interface_uuid)

    async def create_portal_page(
        self,
        interface_uuid: str,
        title: str,
        *,
        description: str | None = None,
        index: int | None = None,
    ) -> dict[str, Any]:
        """Create a portal page.

        Args:
            interface_uuid: Parent portal interface UUID.
            title: Page title.
            description: Optional page description.
            index: Optional sort index.
        """
        return await self._portal_service.create_portal_page(
            interface_uuid,
            title,
            description=description,
            index=index,
        )

    async def update_portal_page(
        self,
        interface_uuid: str,
        page_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        index: int | None = None,
    ) -> dict[str, Any]:
        """Update portal page metadata.

        Args:
            interface_uuid: Parent portal interface UUID.
            page_id: Page UUID.
            title: Optional new title.
            description: Optional new description.
            index: Optional sort index.
        """
        return await self._portal_service.update_portal_page(
            interface_uuid,
            page_id,
            title=title,
            description=description,
            index=index,
        )

    async def delete_portal_page(
        self, interface_uuid: str, page_id: str
    ) -> dict[str, Any]:
        """Delete a portal page (irreversible).

        Args:
            interface_uuid: Parent portal interface UUID.
            page_id: Page UUID.
        """
        return await self._portal_service.delete_portal_page(interface_uuid, page_id)

    async def sort_portal_pages(
        self, interface_uuid: str, page_ids: list[str]
    ) -> dict[str, Any]:
        """Reorder portal pages.

        Args:
            interface_uuid: Parent portal interface UUID.
            page_ids: Ordered list of page UUIDs.
        """
        return await self._portal_service.sort_portal_pages(interface_uuid, page_ids)

    async def update_portal_page_layout(
        self, page_id: str, layout: list[PortalPageLayoutRow | dict[str, Any]]
    ) -> dict[str, Any]:
        """Update a portal page grid layout.

        Args:
            page_id: Page UUID.
            layout: Full row array from ``get_portal`` -> ``pages[].layout``, as
                dicts or parsed rows. Each row needs a non-empty id, type
                ``"row"``, and children as non-empty strings. ``[]`` is an empty
                page.
        """
        return await self._portal_service.update_portal_page_layout(page_id, layout)

    async def create_portal_element(
        self,
        page_id: str,
        *,
        type: str,
        metadata: dict[str, Any],
        data_sources: list[dict[str, Any]] | None = None,
        element_id: str | None = None,
        editable: bool | None = None,
        layout: list[PortalPageLayoutRow | dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create a portal page element.

        Args:
            page_id: Parent page UUID.
            type: ``InterfacePageElementType`` value (e.g. ``forms``, ``link``).
            metadata: Element metadata JSON.
            data_sources: Optional data source bindings.
            element_id: Optional client-provided element UUID.
            editable: Optional editable flag.
            layout: Optional full page layout row array (``get_portal`` ->
                ``pages[].layout``) with a row whose children list ``element_id``,
                to create and place in one call. Each row needs a non-empty id,
                type ``"row"``, and children as non-empty strings. Omit to leave
                the grid untouched.
        """
        return await self._portal_service.create_portal_element(
            page_id,
            type=type,
            metadata=metadata,
            data_sources=data_sources,
            element_id=element_id,
            editable=editable,
            layout=layout,
        )

    async def update_portal_element(
        self,
        element_id: str,
        page_id: str,
        *,
        type: str,
        metadata: dict[str, Any],
        data_sources: list[dict[str, Any]] | None = None,
        portal_uuid: str | None = None,
        editable: bool | None = None,
    ) -> dict[str, Any]:
        """Update a portal page element (full metadata replace).

        Returned ``metadata`` is the validated input echo (``updateElement`` does not
        return stored element data). Use ``get_portal`` after update when you need
        server-side state.

        Args:
            element_id: Element UUID.
            page_id: Parent page UUID.
            type: Element type for metadata validation.
            metadata: Complete metadata blob.
            data_sources: Data source bindings that replace the element's list;
                ``[]`` unlinks them all. Omit, with ``portal_uuid``, to keep the
                current ones; passing the ``dataSources`` and ``editable`` already
                read from ``get_portal`` skips the second read.
            portal_uuid: Portal holding the element; required when
                ``data_sources`` is omitted. The keep path resends the element's
                ``dataSources`` (``repoId`` and ``fieldKeys``) and, unless
                ``editable`` is given, its ``editable`` flag.
            editable: Editable flag; the API requires it when a data source lists
                ``fieldKeys``.
        """
        return await self._portal_service.update_portal_element(
            element_id,
            page_id,
            type=type,
            metadata=metadata,
            data_sources=data_sources,
            portal_uuid=portal_uuid,
            editable=editable,
        )

    async def delete_portal_element(
        self,
        element_id: str,
        page_id: str,
        *,
        layout: list[PortalPageLayoutRow | dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Delete a portal page element (irreversible).

        Args:
            element_id: Element UUID.
            page_id: Parent page UUID.
            layout: Optional full page layout row array (``get_portal`` ->
                ``pages[].layout``) with ``element_id`` removed from every row,
                written in the same call. Omit to leave the grid untouched.
        """
        return await self._portal_service.delete_portal_element(
            element_id, page_id, layout=layout
        )

    async def duplicate_portal_element(
        self,
        *,
        element_id: str,
        portal_uuid: str,
        page_id: str,
    ) -> dict[str, Any]:
        """Duplicate a portal page element on the same page.

        ``portal_uuid`` and ``page_id`` identify where the source element lives.

        Args:
            element_id: Element UUID to duplicate.
            portal_uuid: Portal interface UUID that owns the page.
            page_id: Page UUID that contains the element.
        """
        return await self._portal_service.duplicate_portal_element(
            element_id=element_id,
            portal_uuid=portal_uuid,
            page_id=page_id,
        )

    async def create_sub_portal(
        self,
        main_portal_uuid: str,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Create a sub-portal on a main portal.

        Args:
            main_portal_uuid: Parent main portal interface UUID.
            name: Optional display name.
        """
        return await self._portal_service.create_sub_portal(main_portal_uuid, name)

    async def update_sub_portal_element(
        self,
        portal_uuid: str,
        element_id: str,
        sub_portal_uuid: str,
    ) -> dict[str, Any]:
        """Attach a sub-portal to a portal page element.

        Args:
            portal_uuid: Main portal interface UUID.
            element_id: Page element UUID.
            sub_portal_uuid: Sub-portal UUID.
        """
        return await self._portal_service.update_sub_portal_element(
            portal_uuid,
            element_id,
            sub_portal_uuid,
        )

    async def publish_sub_portal(
        self,
        portal_uuid: str,
        element_id: str,
        sub_portal_uuid: str,
    ) -> dict[str, Any]:
        """Publish a sub-portal on a page element.

        Args:
            portal_uuid: Main portal interface UUID.
            element_id: Page element UUID.
            sub_portal_uuid: Sub-portal UUID.
        """
        return await self._portal_service.publish_sub_portal(
            portal_uuid,
            element_id,
            sub_portal_uuid,
        )

    async def unpublish_sub_portal(
        self,
        portal_uuid: str,
        element_id: str,
    ) -> dict[str, Any]:
        """Unpublish a sub-portal from a page element via ``updateSubPortalElement``.

        Sends ``subPortalUuid: null`` to clear the link. Distinct from
        ``delete_sub_portal_element`` (removes the wiring slot) and
        ``delete_sub_portal`` (deletes the sub-portal entity).

        Args:
            portal_uuid: Main portal interface UUID.
            element_id: Page element UUID.
        """
        return await self._portal_service.unpublish_sub_portal(
            portal_uuid,
            element_id,
        )

    async def delete_sub_portal_element(
        self,
        portal_uuid: str,
        element_id: str,
    ) -> dict[str, Any]:
        """Remove sub-portal wiring from a page element.

        Args:
            portal_uuid: Main portal interface UUID.
            element_id: Page element UUID.
        """
        return await self._portal_service.delete_sub_portal_element(
            portal_uuid,
            element_id,
        )

    async def delete_sub_portal(self, uuid: str) -> dict[str, Any]:
        """Delete a sub-portal entity (irreversible).

        Args:
            uuid: Sub-portal UUID.
        """
        return await self._portal_service.delete_sub_portal(uuid)

    async def get_me(self) -> MePayload | None:
        """Return the authenticated user's identity, or ``None`` when ``me`` resolves null."""
        return await self._user_service.get_me()

    async def upload_attachment(
        self,
        attachment: Attachment,
        *,
        organization_id: str,
        target: AttachmentTarget,
    ) -> AttachmentUploadResult:
        """Upload ``attachment`` to ``target`` via the standard Pipefy pipeline.

        Runs file read, presigned URL, S3 PUT, and field update in one call.
        ``target`` is a :class:`CardTarget` or :class:`TableRecordTarget`.

        Raises:
            AttachmentUploadError: On any pipeline failure; ``step`` identifies
                the failing stage.
        """
        return await self._attachment_service.upload_attachment(
            attachment, organization_id=organization_id, target=target
        )

    async def create_attachment_presigned_url(
        self,
        *,
        organization_id: str,
        file_name: str,
        content_type: str | None = None,
        content_length: int | None = None,
    ) -> PresignedUploadTarget:
        """Mint a presigned upload target (no bytes transferred).

        The caller PUTs the file bytes to the returned ``upload_url`` and then
        stores ``storage_path`` on the attachment field. See
        :meth:`AttachmentService.create_presigned_url`.
        """
        return await self._attachment_service.create_presigned_url(
            organization_id=organization_id,
            file_name=file_name,
            content_type=content_type,
            content_length=content_length,
        )

    async def introspect_type(
        self, type_name: str, *, max_depth: int = 1
    ) -> dict[str, Any]:
        """Introspect a GraphQL type by name (fields, inputFields, or enumValues).

        Args:
            type_name: Schema type name (e.g. Card, CreateCardInput).
            max_depth: How many levels of referenced types to resolve (default 1).
        """
        return await self._introspection_service.introspect_type(
            type_name, max_depth=max_depth
        )

    async def introspect_mutation(
        self, mutation_name: str, *, max_depth: int = 1
    ) -> dict[str, Any]:
        """Introspect a root mutation field (arguments and return type).

        Args:
            mutation_name: Mutation field name as exposed on the Mutation type.
            max_depth: How many levels of referenced types to resolve (default 1).
        """
        return await self._introspection_service.introspect_mutation(
            mutation_name, max_depth=max_depth
        )

    async def introspect_query(
        self, query_name: str, *, max_depth: int = 1
    ) -> dict[str, Any]:
        """Introspect a root query field (arguments and return type).

        Args:
            query_name: Query field name as exposed on the Query type.
            max_depth: How many levels of referenced types to resolve (default 1).
        """
        return await self._introspection_service.introspect_query(
            query_name, max_depth=max_depth
        )

    async def search_schema(
        self, keyword: str, *, kind: str | None = None
    ) -> dict[str, Any]:
        """Search schema types by keyword (name or description).

        Args:
            keyword: Case-insensitive substring to match.
            kind: Optional GraphQL type kind filter (e.g. OBJECT, INPUT_OBJECT, ENUM).
        """
        return await self._introspection_service.search_schema(keyword, kind=kind)

    async def execute_graphql(
        self, query: str, variables: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Execute arbitrary GraphQL after syntax validation (fallback / advanced use).

        Args:
            query: GraphQL document string.
            variables: Optional variables for the operation.
        """
        return await self._introspection_service.execute_graphql(query, variables)

    async def get_ai_agent_logs(
        self,
        repo_uuid: str,
        *,
        first: int = 30,
        after: str | None = None,
        status: str | None = None,
        search_term: str | None = None,
    ) -> dict[str, Any]:
        """List AI agent execution logs for a pipe (paginated).

        Args:
            repo_uuid: Pipe UUID.
            first: Page size.
            after: Cursor for next page.
            status: AiAgentLogStatus filter (processing, failed, success).
            search_term: Free-text search.
        """
        return await self._observability_service.get_ai_agent_logs(
            repo_uuid, first=first, after=after, status=status, search_term=search_term
        )

    async def get_ai_agent_log_details(self, log_uuid: str) -> dict[str, Any]:
        """Get detailed AI agent execution log with tracing nodes.

        Args:
            log_uuid: UUID of the AI agent log entry.
        """
        return await self._observability_service.get_ai_agent_log_details(log_uuid)

    async def get_automation_logs(
        self,
        automation_id: str,
        *,
        first: int = 30,
        after: str | None = None,
        status: str | None = None,
        search_term: str | None = None,
    ) -> dict[str, Any]:
        """List execution logs for a specific automation (paginated).

        Args:
            automation_id: Automation ID.
            first: Page size.
            after: Cursor for next page.
            status: AutomationLogStatus filter (processing, failed, success).
            search_term: Free-text search.
        """
        return await self._observability_service.get_automation_logs(
            automation_id,
            first=first,
            after=after,
            status=status,
            search_term=search_term,
        )

    async def get_automation_logs_by_repo(
        self,
        repo_id: str,
        *,
        first: int = 30,
        after: str | None = None,
        status: str | None = None,
        search_term: str | None = None,
    ) -> dict[str, Any]:
        """List automation logs for all automations in a pipe/repo (paginated).

        Args:
            repo_id: Pipe/repo ID.
            first: Page size.
            after: Cursor for next page.
            status: AutomationLogStatus filter (processing, failed, success).
            search_term: Free-text search.
        """
        rules = await self.get_automations(pipe_id=str(repo_id))
        if not rules["nodes"]:
            return {
                "automationLogsByRepo": {
                    "nodes": [],
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "totalCount": 0,
                }
            }
        return await self._observability_service.get_automation_logs_by_repo(
            repo_id, first=first, after=after, status=status, search_term=search_term
        )

    async def get_agents_usage(
        self,
        organization_uuid: str,
        filter_date: dict[str, str],
        *,
        filters: dict[str, Any] | None = None,
        search: str | None = None,
        sort: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Get AI agent usage stats for an org within a date range.

        The response holds the first page of rows, and this method takes no cursor.
        While ``agents.pageInfo.hasNextPage`` is true, a total by tag from these
        rows is incomplete.

        Args:
            organization_uuid: Organization UUID.
            filter_date: DateRange dict with ``from`` and ``to`` ISO8601 strings.
            filters: Optional ``FilterParams`` with the keys ``action``, ``event``, ``pipes`` (pipe UUIDs), and ``status``. Each key takes a list.
            search: Free-text search.
            sort: Optional ``SortCriteria`` with the keys ``by`` and ``order``.
        """
        return await self._observability_service.get_agents_usage(
            organization_uuid, filter_date, filters=filters, search=search, sort=sort
        )

    async def get_automations_usage(
        self,
        organization_uuid: str,
        filter_date: dict[str, str],
        *,
        filters: dict[str, Any] | None = None,
        search: str | None = None,
        sort: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Get automation usage stats for an org within a date range.

        Each row lists its ``tags``, which are the tags of the automation's pipe.
        The ``tagsUuids`` filter key is not supported. To filter or group by tag,
        read the ``tags`` on each row.

        The response holds the first page of rows, and this method takes no cursor.
        While ``automations.pageInfo.hasNextPage`` is true, a total by tag from
        these rows is incomplete.

        Args:
            organization_uuid: Organization UUID.
            filter_date: DateRange dict with ``from`` and ``to`` ISO8601 strings.
            filters: Optional ``FilterParams`` with the keys ``action``, ``event``, ``pipes`` (pipe UUIDs), and ``status``. Each key takes a list.
            search: Free-text search.
            sort: Optional ``SortCriteria`` with the keys ``by`` and ``order``.
        """
        return await self._observability_service.get_automations_usage(
            organization_uuid, filter_date, filters=filters, search=search, sort=sort
        )

    async def get_automation_execution_metrics(
        self,
        organization_id: str,
        automation_ids: list[str] | None = None,
        *,
        repo_id: str | None = None,
        action_ids: list[str] | None = None,
        event_id: str | None = None,
        active: bool | None = None,
        search: str | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        period: str = "SIXTY_MINUTES",
        first: int = AUTOMATION_EXECUTION_METRICS_MAX_PAGE_SIZE,
        after: str | None = None,
    ) -> dict[str, Any]:
        """Get execution metrics for automations within a rolling period.

        Partial success: returns metrics for the automations this token may read
        plus a ``partial_errors`` list naming any that failed. ``page_info``
        carries the cursor for paging past the 50-automation max page.

        Args:
            organization_id: Numeric org id, not a UUID.
            automation_ids: IDs to fetch metrics for. Omit to fetch every
                automation in the organization (optionally narrowed by the
                filters below).
            repo_id: Optional pipe/repo ID to scope the query.
            action_ids: Optional action IDs to filter by.
            event_id: Optional trigger event, one of ``AUTOMATION_EVENT_IDS``.
            active: Optional enabled/disabled filter.
            search: Optional free-text match on automation name.
            sort_by: Optional sort field, one of ``AUTOMATION_SORT_BY``.
            sort_order: Optional sort direction, one of ``AUTOMATION_SORT_ORDER``.
            period: One of ``AUTOMATION_EXECUTION_METRICS_PERIODS`` (default
                SIXTY_MINUTES, the API default).
            first: Page size (default and max 50).
            after: Cursor from the previous page's ``page_info.endCursor``.
        """
        return await self._observability_service.get_automation_execution_metrics(
            organization_id,
            automation_ids,
            repo_id=repo_id,
            action_ids=action_ids,
            event_id=event_id,
            active=active,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            period=period,
            first=first,
            after=after,
        )

    async def get_ai_credit_usage(
        self,
        organization_uuid: str,
        period: str,
    ) -> dict[str, Any]:
        """Get AI credit usage dashboard for an org.

        Args:
            organization_uuid: Organization UUID, or numeric organization id as a string (resolved
                to UUID before calling the API).
            period: PeriodFilter (current_month, last_month, last_3_months).
        """
        return await self._observability_service.get_ai_credit_usage(
            organization_uuid, period
        )

    async def export_automation_jobs(
        self,
        organization_id: str,
        period: str,
    ) -> dict[str, Any]:
        """Trigger async export of automation job history.

        Args:
            organization_id: Organization ID.
            period: PeriodFilter (current_month, last_month, last_3_months); mapped to GraphQL ``filter``.
        """
        return await self._observability_service.export_automation_jobs(
            organization_id, period
        )

    async def get_automation_jobs_export(self, export_id: str) -> dict[str, Any]:
        """Get automation jobs export status and signed file URL when ready.

        Args:
            export_id: Id from ``export_automation_jobs`` / ``createAutomationJobsExport`` response.
        """
        return await self._observability_service.get_automation_jobs_export(export_id)

    async def get_automation_jobs_export_csv(
        self,
        export_id: str,
        *,
        max_output_chars: int = 400_000,
        max_download_bytes: int = 50 * 1024 * 1024,
    ) -> dict[str, Any]:
        """Download a finished automation jobs export xlsx and return the first sheet as CSV.

        Args:
            export_id: Id from ``export_automation_jobs`` when status is ``finished``.
            max_output_chars: Truncate CSV text beyond this length (UTF-8 characters).
            max_download_bytes: Refuse larger downloads.
        """
        return await self._observability_service.get_automation_jobs_export_csv(
            export_id,
            max_output_chars=max_output_chars,
            max_download_bytes=max_download_bytes,
        )
