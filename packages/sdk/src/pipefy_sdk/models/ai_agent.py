"""Pydantic models for AI Agent input validation."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from typing import Annotated, Any, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from pipefy_sdk.models.ai_automation import (
    AutomationEventParamsInput,
    FieldMapInput,
)
from pipefy_sdk.models.validators import NonBlankStr, PipefyId, PipeUuid

ACTION_ID_AI_BEHAVIOR = "ai_behavior"
MAX_BEHAVIORS = 5

# The automation event catalog lists these events, and its actionsBlacklist does not
# exclude ai_behavior, but Pipefy rejects them when it saves an agent.
AI_AGENT_UNSUPPORTED_EVENT_IDS = frozenset({"scheduler"})

# actionTypes that require pipeId + fieldsAttributes in metadata
_CARD_FIELD_ACTION_TYPES = frozenset(
    {"update_card", "create_card", "create_connected_card"}
)


def _validate_fields_attributes_entries(
    action_type: str, fields: list[FieldMapInput] | None
) -> None:
    """Require non-empty ``fieldsAttributes`` with ``fieldId`` and ``inputMode`` per entry."""
    if not fields:
        raise ValueError(
            f"actionType '{action_type}' requires metadata.fieldsAttributes "
            f"as a non-empty list of field entries."
        )
    for i, entry in enumerate(fields):
        if not entry.field_id:
            raise ValueError(
                f"actionType '{action_type}': fieldsAttributes[{i}] requires 'fieldId'."
            )
        if not entry.input_mode:
            raise ValueError(
                f"actionType '{action_type}': fieldsAttributes[{i}] "
                f"requires 'inputMode'."
            )


def _validate_card_field_metadata(
    action_type: str, metadata: AiBehaviorMetadataInput
) -> None:
    """Validate metadata for actions that operate on card fields.

    Args:
        action_type: The actionType string (used in error messages).
        metadata: The typed metadata from the action.

    Raises:
        ValueError: When required keys are missing or malformed.
    """
    if not metadata.pipe_id:
        raise ValueError(
            f"actionType '{action_type}' requires metadata.pipeId "
            f"(the pipe where the action executes)."
        )
    _validate_fields_attributes_entries(action_type, metadata.fields_attributes)


def _validate_create_table_record_metadata(metadata: AiBehaviorMetadataInput) -> None:
    """Validate metadata for create_table_record (table row, not pipe fields)."""
    if not metadata.table_id:
        raise ValueError(
            "actionType 'create_table_record' requires metadata.tableId "
            "(the table's numeric internal_id from get_table)."
        )
    _validate_fields_attributes_entries(
        "create_table_record", metadata.fields_attributes
    )
    ids = [("tableId", metadata.table_id)] + [
        (f"fieldsAttributes[{i}].fieldId", entry.field_id)
        for i, entry in enumerate(metadata.fields_attributes or [])
    ]
    # ASCII digits only: str.isdigit() also accepts Unicode digit characters.
    rejected = [
        f"{path} {value!r}"
        for path, value in ids
        if value and not (value.isascii() and value.isdigit())
    ]
    if rejected:
        raise ValueError(
            f"actionType 'create_table_record': {', '.join(rejected)} must be a "
            "numeric internal_id. Read the table's internal_id and "
            "table_fields[].internal_id from get_table."
        )


def _validate_send_email_template_metadata(metadata: AiBehaviorMetadataInput) -> None:
    """Validate metadata for send_email_template actions."""
    template_id = metadata.email_template_id
    if not isinstance(template_id, str) or not template_id.strip():
        raise ValueError(
            "actionType 'send_email_template' requires metadata.emailTemplateId "
            "(non-empty email template ID)."
        )
    mod = metadata.allow_template_modifications
    if mod is not None and not isinstance(mod, bool):
        raise ValueError(
            "actionType 'send_email_template': metadata.allowTemplateModifications "
            "must be a boolean when set."
        )


def _validate_move_card_metadata(metadata: AiBehaviorMetadataInput) -> None:
    """Validate metadata for move_card actions.

    Raises:
        ValueError: When destinationPhaseId is missing or blank.
    """
    dest = metadata.destination_phase_id
    if not isinstance(dest, str) or not dest.strip():
        raise ValueError(
            "actionType 'move_card' requires metadata.destinationPhaseId "
            "(the target phase ID)."
        )


_CAPABILITY_CANONICAL_SHAPE = '{"capabilityType": "<type>", "enabled": true|false}'


def _validate_capability_entries(
    capabilities: list[AiBehaviorCapabilityAttributes] | None,
) -> None:
    """Enforce the canonical capability wire shape on each entry.

    Every entry must carry a non-empty ``capabilityType`` string, a boolean
    ``enabled``, and no other keys (the GraphQL input type is closed — an unknown
    key fails the whole mutation with an opaque coercion error, so it is rejected
    here with a clear one). Legacy shapes (bare string lists, ``{"type": ...}``)
    are rejected: a string list fails Pydantic list coercion before this runs, and
    ``{"type": ...}`` lands here with ``capability_type`` unset. Enum membership is
    intentionally *not* checked — any ``capabilityType`` value passes through,
    because the capability set grows over time and the API validates the enum
    server-side on write.
    """
    if not capabilities:
        return
    for i, cap in enumerate(capabilities):
        ctype = cap.capability_type
        if not ctype or not ctype.strip():
            raise ValueError(
                f"capabilitiesAttributes[{i}] requires a non-empty 'capabilityType'. "
                f"Use the canonical shape {_CAPABILITY_CANONICAL_SHAPE}; legacy shapes "
                f'(string lists, {{"type": ...}}) are not accepted.'
            )
        if cap.enabled is None:
            raise ValueError(
                f"capabilitiesAttributes[{i}] (capabilityType '{ctype}') requires a "
                f"boolean 'enabled'. Use the canonical shape "
                f"{_CAPABILITY_CANONICAL_SHAPE}."
            )
        if cap.model_extra:
            unknown = ", ".join(sorted(cap.model_extra))
            raise ValueError(
                f"capabilitiesAttributes[{i}] (capabilityType '{ctype}') has unknown "
                f"key(s): {unknown}. The API accepts exactly 'capabilityType' and "
                f"'enabled'; unknown keys make the whole mutation fail."
            )


def _reject_non_mapping_capability_entries(value: object) -> object:
    """Give bare-string / non-object capability entries the canonical-shape error.

    A legacy string list fails ``AiBehaviorCapabilityAttributes`` coercion with an
    opaque ``model_type`` error before :func:`_validate_capability_entries` can run,
    so the caller never sees the canonical-shape guidance. Catch non-object entries
    here to surface the same actionable message as the other legacy shapes; object
    entries (including the legacy ``{"type": ...}`` shape) pass through untouched to
    normal coercion and the after-validator.
    """
    if not isinstance(value, list):
        return value
    for i, entry in enumerate(value):
        if not isinstance(entry, (dict, AiBehaviorCapabilityAttributes)):
            raise ValueError(
                f"capabilitiesAttributes[{i}] must be an object, not "
                f"{type(entry).__name__}. Use the canonical shape "
                f"{_CAPABILITY_CANONICAL_SHAPE}; legacy shapes (string lists, "
                f'{{"type": ...}}) are not accepted.'
            )
    return value


def _validate_action_metadata(action: AiBehaviorActionAttributes) -> None:
    """Validate metadata for a single action based on its actionType.

    Unknown actionTypes are passed through without validation.
    """
    action_type = action.action_type or ""
    metadata = action.metadata or AiBehaviorMetadataInput()

    if action_type in _CARD_FIELD_ACTION_TYPES:
        _validate_card_field_metadata(action_type, metadata)
    elif action_type == "move_card":
        _validate_move_card_metadata(metadata)
    elif action_type == "create_table_record":
        _validate_create_table_record_metadata(metadata)
    elif action_type == "send_email_template":
        _validate_send_email_template_metadata(metadata)


class AiBehaviorCapabilityAttributes(BaseModel):
    """One entry in ``aiBehaviorParams.capabilitiesAttributes``.

    A lenient typed shell: it parses any dict (``extra="allow"`` keeps unknown keys),
    so read/normalization paths (:class:`BehaviorPayload`) accept whatever the API
    stores — reads always return ``{capabilityType, enabled}``, both non-null. The
    canonical-shape rules (``capabilityType`` + boolean ``enabled`` required, no
    unknown keys) are enforced at the input boundary by :class:`BehaviorInput`, not
    here; enum membership is not checked client-side (the API validates it on write).
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    capability_type: str | None = Field(default=None, alias="capabilityType")
    enabled: bool | None = None


class AiBehaviorMetadataInput(BaseModel):
    """Behavior action ``metadata`` (``AiBehaviorMetadataInput``).

    Types the fields the per-actionType validators read; ``extra="allow"`` carries
    the growing tail (``mcpServerId``, ``toolName``, ``toolInputs``, ``emails``,
    ``title``, …) verbatim so GET→update round-trips stay byte-identical. All declared
    names are camelCase. ``allowTemplateModifications`` is typed ``Any`` on purpose:
    Pydantic's lax bool coercion would silently turn ``"yes"`` into ``True``, so the
    boolean contract is enforced by :func:`_validate_send_email_template_metadata`
    with an actionable message instead.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    pipe_id: str | None = Field(default=None, alias="pipeId")
    table_id: str | None = Field(default=None, alias="tableId")
    destination_phase_id: str | None = Field(default=None, alias="destinationPhaseId")
    email_template_id: str | None = Field(default=None, alias="emailTemplateId")
    allow_template_modifications: Any = Field(
        default=None, alias="allowTemplateModifications"
    )
    fields_attributes: list[FieldMapInput] | None = Field(
        default=None, alias="fieldsAttributes"
    )


class AiBehaviorActionAttributes(BaseModel):
    """One entry in ``aiBehaviorParams.actionsAttributes``.

    ``metadata`` is a typed :class:`AiBehaviorMetadataInput` shell: the validators read
    typed fields, while ``extra="allow"`` on that model keeps the growing tail (and
    injected keys like ``referenceId``) so GET→update round-trips serialize identically.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    id: str | None = None
    name: str | None = None
    action_type: str | None = Field(default=None, alias="actionType")
    reference_id: str | None = Field(default=None, alias="referenceId")
    metadata: AiBehaviorMetadataInput | None = None


class AiBehaviorParams(BaseModel):
    """The ``actionParams.aiBehaviorParams`` payload.

    Per-field camelCase aliases match the declared ``AiBehaviorParamsInput`` schema
    names; ``extra="allow"`` lets unknown keys pass through verbatim. No structural
    validation here beyond the nested models — the presence/shape rules live on
    :class:`BehaviorInput`.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    instruction: str | None = None
    actions_attributes: list[AiBehaviorActionAttributes] | None = Field(
        default=None, alias="actionsAttributes"
    )
    capabilities_attributes: Annotated[
        list[AiBehaviorCapabilityAttributes] | None,
        BeforeValidator(_reject_non_mapping_capability_entries),
    ] = Field(default=None, alias="capabilitiesAttributes")
    data_source_ids: list[str] | None = Field(default=None, alias="dataSourceIds")
    referenced_field_ids: list[str] | None = Field(
        default=None, alias="referencedFieldIds"
    )
    provider_id: str | None = Field(default=None, alias="providerId")
    system_provider_id: str | None = Field(default=None, alias="systemProviderId")


class AiBehaviorActionParams(BaseModel):
    """The ``actionParams`` payload for an AI behavior.

    Only ``aiBehaviorParams`` is modeled. Sibling automation-action params
    (e.g. ``card_id``, ``to_phase_id``, ``field_map`` — genuinely snake_case wire
    names in ``AutomationActionParamsInput``) are never touched: ``extra="allow"``
    passes them through byte-for-byte. Aliasing is strictly per declared field, so
    no blanket snake→camel conversion can corrupt those siblings.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    ai_behavior_params: AiBehaviorParams | None = Field(
        default=None, alias="aiBehaviorParams"
    )


class BehaviorPayload(BaseModel):
    """Lenient, casing-agnostic view of a behavior for reads and normalization.

    ``populate_by_name`` accepts snake_case or camelCase for every field (via the
    same per-field aliases as :class:`BehaviorInput`); ``extra="allow"`` preserves
    tool-boundary sugar (``instruction_template``, ``template_params``) and any
    other keys. Unlike :class:`BehaviorInput` it runs no structural validation, so
    consumers can parse once and read typed attributes instead of walking the dict
    with dual-alias branches. Dumping with ``by_alias=True`` emits the declared
    wire names.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    name: str | None = None
    event_id: str | None = Field(default=None, alias="eventId")
    action_id: str | None = Field(default=None, alias="actionId")
    active: bool | None = None
    condition: dict | None = None
    event_params: AutomationEventParamsInput | None = Field(
        default=None, alias="eventParams"
    )
    action_params: AiBehaviorActionParams | None = Field(
        default=None, alias="actionParams"
    )


class BehaviorInput(BaseModel):
    """One AI agent behavior; accepts snake_case or camelCase, dumps with camelCase aliases.

    The Pipefy API requires ``actionParams.aiBehaviorParams.actionsAttributes`` with at least
    one action; otherwise ``updateAiAgent`` fails (e.g. "The instructions must contain at least 1 action").

    Optional ``eventParams`` configures the trigger.

    Optional ``id`` is the behavior id from ``get_ai_agent``. With it, an update changes
    that behavior in place and keeps its id. Without it, the update creates a new behavior.
    An update deletes each behavior of the agent whose id is not in the list. Create
    ignores ``id``, so behaviors read from another agent can seed a new one. On a
    behavior with ``id``, leave out ``condition``, ``eventParams``, or ``providerId``,
    ``systemProviderId`` or ``dataSourceIds`` in ``aiBehaviorParams`` to clear it, as
    on a new behavior.

    Optional ``actionParams.aiBehaviorParams.capabilitiesAttributes`` is a list of capability
    entries in the canonical shape ``{"capabilityType": "<type>", "enabled": true|false}``.
    Both keys are required per entry; legacy shapes (bare string lists, ``{"type": ...}``)
    are rejected. ``capabilityType`` values are not checked against a known-enum set
    (any value passes through; the API validates the enum on write).

    Optional ``providerId`` / ``systemProviderId`` select the behavior's LLM provider; at
    most one may be set (reads resolve a single active provider, so co-presence is
    unverifiable).

    For each action dict, known ``actionType`` values get ``metadata`` checks:
    ``update_card`` / ``create_card`` / ``create_connected_card`` need ``pipeId`` and non-empty
    ``fieldsAttributes`` (each entry needs ``fieldId`` and ``inputMode``); ``move_card`` needs
    ``destinationPhaseId``; ``create_table_record`` needs ``tableId`` and non-empty
    ``fieldsAttributes`` (same entry shape as card actions; ``pipeId`` not required), and
    ``tableId`` and each ``fieldId`` must be the numeric ``internal_id`` from ``get_table``;
    ``send_email_template`` needs ``emailTemplateId`` and optional ``allowTemplateModifications``
    (boolean). Other types are not validated here.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: PipefyId | None = None
    name: NonBlankStr
    event_id: NonBlankStr = Field(alias="eventId")
    action_id: str = Field(default=ACTION_ID_AI_BEHAVIOR, alias="actionId")
    active: bool = True
    condition: dict | None = None
    event_params: AutomationEventParamsInput | None = Field(
        default=None, alias="eventParams"
    )
    action_params: AiBehaviorActionParams | None = Field(
        default=None, alias="actionParams"
    )

    @model_validator(mode="before")
    @classmethod
    def data_source_ids_must_not_be_at_the_root(cls, value: object) -> object:
        """Reject data source ids at the behavior root, which the save would drop."""
        if not isinstance(value, dict):
            return value
        for key in ("dataSourceIds", "data_source_ids"):
            if value.get(key) is not None:
                raise ValueError(
                    f"{key} {value[key]!r} is at the behavior root, where it is "
                    f"not saved. {KNOWLEDGE_BASE_ATTACH_RULE}"
                )
        return value

    @field_validator("event_id")
    @classmethod
    def event_must_be_available_for_ai_agents(cls, value: str) -> str:
        """Reject catalog events that Pipefy refuses on an AI agent behavior."""
        if value in AI_AGENT_UNSUPPORTED_EVENT_IDS:
            raise ValueError(
                f'eventId "{value}" is not available for AI agent behaviors. '
                "Pipefy rejects it when it saves the agent. "
                "Pick another event from get_automation_events."
            )
        return value

    @model_validator(mode="after")
    def ai_behavior_must_include_at_least_one_action(self) -> Self:
        """Reject behaviors that would fail updateAiAgent in production."""
        params = self.action_params
        if params is None:
            raise ValueError(
                "Each behavior must include actionParams with aiBehaviorParams.actionsAttributes "
                'containing at least one action (e.g. actionType "move_card" with metadata).'
            )
        abp = params.ai_behavior_params
        if abp is None:
            raise ValueError(
                "Each behavior must include actionParams.aiBehaviorParams with "
                "a non-empty actionsAttributes list."
            )
        actions = abp.actions_attributes
        if not actions:
            raise ValueError(
                "Each behavior must set actionParams.aiBehaviorParams.actionsAttributes with "
                'at least one action (Pipefy: "The instructions must contain at least 1 action").'
            )
        for action in actions:
            _validate_action_metadata(action)
        _validate_capability_entries(abp.capabilities_attributes)
        for wire_name, value in (
            ("providerId", abp.provider_id),
            ("systemProviderId", abp.system_provider_id),
        ):
            # Blank strings would dodge the co-presence check below (falsy) yet
            # still be serialized to the API (exclude_none keeps them).
            if value is not None and not value.strip():
                raise ValueError(
                    f"aiBehaviorParams.{wire_name} must be a non-empty string when "
                    f"set; omit the field to leave the provider unset."
                )
        if abp.provider_id and abp.system_provider_id:
            raise ValueError(
                "A behavior may set at most one of providerId / systemProviderId. "
                "Reads resolve a single active provider per behavior, so co-presence "
                "is unverifiable — send only the one that applies."
            )
        return self


def _normalize_agent_instruction(value: object) -> object:
    """Rewrite instruction token aliases to the canonical ``%{field:…}`` / ``%{action:…}`` form."""
    # Deferred: behavior_placeholders imports pipefy_sdk.models.
    from pipefy_sdk.behavior_placeholders import normalize_pipefy_ai_instruction_tokens

    return (
        normalize_pipefy_ai_instruction_tokens(value)
        if isinstance(value, str)
        else value
    )


def _expand_raw_behaviors(value: object) -> object:
    """Expand ``{{placeholders}}`` and normalize tokens in raw behavior dicts.

    ``BehaviorInput`` instances pass through as they are: expansion is not
    idempotent, so a behavior that was already validated is never expanded again.
    """
    from pipefy_sdk.behavior_placeholders import expand_behavior_placeholders

    # Any iterable, not only list: pydantic also coerces tuples and generators.
    if isinstance(value, (str, bytes, dict)) or not isinstance(value, Iterable):
        return value
    return [
        expand_behavior_placeholders(b) if isinstance(b, dict) else b for b in value
    ]


KNOWLEDGE_BASE_ATTACH_RULE = (
    "Put each knowledge base id in both the agent-level data_source_ids and the "
    "behavior's actionParams.aiBehaviorParams.dataSourceIds. With the id on "
    "the behavior only, the agent fails to save."
)


def behavior_sources_missing_from_agent(
    behavior_source_ids: Sequence[Sequence[str]],
    agent_source_ids: Collection[str],
) -> list[str]:
    """Label each behavior knowledge base id that the agent-level list leaves out.

    Args:
        behavior_source_ids: The ``dataSourceIds`` of each behavior, in behavior order.
        agent_source_ids: The agent-level ``data_source_ids``.
    """
    return [
        f"behaviors[{i}].actionParams.aiBehaviorParams.dataSourceIds {source_id!r}"
        for i, source_ids in enumerate(behavior_source_ids)
        for source_id in source_ids
        if source_id not in agent_source_ids
    ]


def behavior_data_source_ids(behavior: BehaviorInput) -> list[str]:
    """The ``actionParams.aiBehaviorParams.dataSourceIds`` of one behavior, or ``[]``."""
    params = (
        behavior.action_params.ai_behavior_params if behavior.action_params else None
    )
    return list(params.data_source_ids or []) if params else []


def _raise_for_behavior_only_sources(
    behaviors: list[BehaviorInput], agent_source_ids: list[str]
) -> None:
    missing = behavior_sources_missing_from_agent(
        [behavior_data_source_ids(b) for b in behaviors], set(agent_source_ids)
    )
    if missing:
        raise ValueError(
            f"{', '.join(missing)}: not in the agent-level data_source_ids. "
            f"{KNOWLEDGE_BASE_ATTACH_RULE}"
        )


_AgentInstruction = Annotated[str, BeforeValidator(_normalize_agent_instruction)]
_AgentBehaviors = Annotated[
    list[BehaviorInput],
    BeforeValidator(_expand_raw_behaviors),
    Field(
        min_length=1,
        max_length=MAX_BEHAVIORS,
        description="List of behaviors (1 to MAX_BEHAVIORS)",
    ),
]


class CreateAiAgentInput(BaseModel):
    """Validated input for create-and-configure (``PipefyClient.create_ai_agent``).

    Raw behavior dicts (not ``BehaviorInput`` instances) get the same prep as the
    MCP tools: ``template_params`` / ``placeholders`` and ``instruction_template``
    are expanded, and instruction token aliases are normalized, on the agent
    ``instruction`` and on each behavior's. ``disabled_at`` creates the agent inactive.
    """

    name: NonBlankStr
    repo_uuid: PipeUuid
    instruction: Annotated[NonBlankStr, BeforeValidator(_normalize_agent_instruction)]
    behaviors: _AgentBehaviors
    data_source_ids: list[str] = Field(default_factory=list)
    disabled_at: NonBlankStr | None = None

    @model_validator(mode="after")
    def behavior_sources_must_be_agent_sources(self) -> Self:
        _raise_for_behavior_only_sources(self.behaviors, self.data_source_ids)
        return self


class UpdateAiAgentInput(BaseModel):
    """Validated input for updating an AI Agent.

    Raw behavior dicts and ``instruction`` get the same prep as on
    :class:`CreateAiAgentInput`.

    Prefer passing ``disabled_at`` from a prior ``get_ai_agent`` read (pass-through;
    skips the preserve re-read). When ``preserve_disabled_at`` is True (default) and
    ``disabled_at`` is None, the adapter fetches the current agent and re-sends
    ``disabledAt`` if set (routine update must not clear a disabled agent). When
    False and ``disabled_at`` is None, ``disabledAt`` is omitted from the payload so
    the API can clear a default disabled shell (create-active configure chain).

    When ``data_source_ids`` is None, ``dataSourceIds`` is omitted from the payload,
    so the update keeps the agent's current knowledge bases. The adapter then reads
    that list and rejects a behavior ``actionParams.aiBehaviorParams.dataSourceIds``
    entry that is not in it. Pass ``[]`` to detach them all.
    """

    uuid: NonBlankStr
    name: NonBlankStr
    repo_uuid: PipeUuid
    behaviors: _AgentBehaviors
    instruction: _AgentInstruction | None = None
    data_source_ids: list[str] | None = None
    disabled_at: NonBlankStr | None = None
    preserve_disabled_at: bool = True

    @model_validator(mode="after")
    def behavior_sources_must_be_agent_sources(self) -> Self:
        if self.data_source_ids is not None:
            _raise_for_behavior_only_sources(self.behaviors, self.data_source_ids)
        return self

    @model_validator(mode="after")
    def behavior_ids_must_be_unique(self) -> Self:
        """Reject one ``id`` on two behaviors: the update would save only one of them."""
        ids = [b.id for b in self.behaviors if b.id is not None]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(
                f"Behavior id(s) {', '.join(duplicates)} appear on more than one "
                "behavior. Keep the id on the behavior you update, and leave id out "
                "on each copy."
            )
        return self

    @model_validator(mode="after")
    def action_ids_must_be_unique_per_behavior(self) -> Self:
        """Reject one action ``id`` on two actions of a behavior that keeps its ``id``.

        The update would save only one of those actions. A behavior without ``id``
        is created again, with new actions, so its action ids do not matter.
        """
        for behavior in self.behaviors:
            if behavior.id is None:
                continue
            ai_params = (
                behavior.action_params or AiBehaviorActionParams()
            ).ai_behavior_params
            actions = (ai_params.actions_attributes if ai_params else None) or []
            ids = [a.id for a in actions if a.id and a.id.strip()]
            duplicates = sorted({i for i in ids if ids.count(i) > 1})
            if duplicates:
                raise ValueError(
                    f"Action id(s) {', '.join(duplicates)} appear on more than one "
                    f"action of behavior {behavior.id}. Keep the id on the action you "
                    "update, and leave id out on each copy."
                )
        return self
