"""The typed error for a card move the API refused, and the pure parts of building it.

The API answers every refused ``moveCardToPhase`` with ``PHASE_TRANSITION_ERROR``,
whatever the reason: the destination is not connected to the card's current
phase, a required field of that phase is empty, or both at once (one message
joins the reasons with ``", "``). The code does not say which. The message
does, in the user's language, so :class:`PhaseTransitionError` keeps it as
the API wrote it and adds what the follow-up reads found: the phases the card
can move to, from the phase's ``cards_can_be_moved_to_phases``, and the
required fields of that phase that are empty on the card, from the phase's
fields and the card's values. The message is not parsed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pipefy_sdk.field_condition_planner import find_required_hidden_fields
from pipefy_sdk.graphql_executor import PipefyGraphQLError, graphql_error_message
from pipefy_sdk.transition_hints import (
    TRANSITION_RULES_HINT,
    format_allowed_destinations_phrase,
)

PHASE_TRANSITION_ERROR_CODE = "PHASE_TRANSITION_ERROR"

_REQUIRED_HIDDEN_HINT = (
    "is required and empty, and a field condition can hide it. If the API's "
    "message does not name it, fill the other fields and retry first."
)

# Values the API returns for a field that holds nothing (a list field reads "[]").
_EMPTY_VALUES = frozenset({"", "[]"})


@dataclass(frozen=True)
class PhaseRef:
    """A phase as a refused move reports it: its id, and its name when the API gave one."""

    id: str
    name: str | None

    def as_dict(self) -> dict[str, str | None]:
        return {"id": self.id, "name": self.name}


@dataclass(frozen=True)
class RequiredField:
    """A required field of the card's current phase that is empty on the card.

    ``hidden_by_condition`` is true when a field condition has a hide action
    for this field: that rule can hide it. The rules read are those of the
    card's current phase and of the pipe's start form, where the API stores a
    rule created for a phase. The SDK does not check whether the rule's
    condition holds for this card, so true does not mean the field is hidden
    right now. It is false when no such rule was found, and ``None`` when the
    field conditions could not be read.
    """

    id: str
    label: str | None
    hidden_by_condition: bool | None

    def as_dict(self) -> dict[str, str | bool | None]:
        return {
            "id": self.id,
            "label": self.label,
            "hidden_by_condition": self.hidden_by_condition,
        }


def is_phase_transition_error(exc: PipefyGraphQLError) -> bool:
    """True when any error in ``exc`` carries ``PHASE_TRANSITION_ERROR``."""
    for error in exc.errors:
        if not isinstance(error, dict):
            continue
        extensions = error.get("extensions")
        if not isinstance(extensions, dict):
            continue
        code = extensions.get("code")
        if (
            isinstance(code, str)
            and code.strip().upper() == PHASE_TRANSITION_ERROR_CODE
        ):
            return True
    return False


def current_phase_from_card_payload(payload: object) -> PhaseRef | None:
    """Read ``card.current_phase`` from a ``get_card`` payload; ``None`` when absent."""
    if not isinstance(payload, dict):
        return None
    card = payload.get("card")
    if not isinstance(card, dict):
        return None
    return _phase_ref(card.get("current_phase"))


def start_form_phase_id_from_card_payload(payload: object) -> str | None:
    """Read ``card.pipe.startFormPhaseId`` from a card payload; ``None`` when absent."""
    if not isinstance(payload, dict):
        return None
    card = payload.get("card")
    pipe = card.get("pipe") if isinstance(card, dict) else None
    if not isinstance(pipe, dict) or pipe.get("startFormPhaseId") is None:
        return None
    return str(pipe["startFormPhaseId"])


def move_targets_from_payload(payload: object) -> tuple[PhaseRef, ...] | None:
    """Read ``phase.cards_can_be_moved_to_phases`` from a ``get_phase_allowed_move_targets`` payload.

    Returns ``None`` when the payload has no phase, so a caller can tell "could
    not read the targets" from "the phase has no targets" (an empty tuple).
    """
    if not isinstance(payload, dict):
        return None
    phase = payload.get("phase")
    if not isinstance(phase, dict):
        return None
    rows = phase.get("cards_can_be_moved_to_phases")
    if not isinstance(rows, list):
        return ()
    refs = (_phase_ref(row) for row in rows)
    return tuple(ref for ref in refs if ref is not None)


def filled_field_ids_from_card_payload(payload: object) -> frozenset[str]:
    """The ids of the fields that hold a value, from a card phase-and-values payload."""
    if not isinstance(payload, dict):
        return frozenset()
    card = payload.get("card")
    if not isinstance(card, dict) or not isinstance(card.get("fields"), list):
        return frozenset()
    filled: set[str] = set()
    for row in card["fields"]:
        if not isinstance(row, dict) or not isinstance(row.get("field"), dict):
            continue
        field_id = row["field"].get("id")
        value = row.get("value")
        if field_id is None or value is None:
            continue
        if isinstance(value, str) and value.strip() in _EMPTY_VALUES:
            continue
        filled.add(str(field_id))
    return frozenset(filled)


def empty_required_fields(
    field_definitions: list[Any],
    filled_field_ids: frozenset[str],
    actions: list[Any] | None,
) -> tuple[RequiredField, ...]:
    """The required fields in ``field_definitions`` whose id is not in ``filled_field_ids``.

    ``field_definitions`` are the current phase's fields
    (``phase_fields_from_payload``) and ``actions`` the actions of the field
    conditions that can target them (``field_condition_actions_from_payload``), or ``None`` when
    they could not be read, which leaves ``hidden_by_condition`` unknown. A
    hide action can name a field by ``internal_id``, ``id`` or ``uuid``.
    """
    hidden = (
        None
        if actions is None
        else set(find_required_hidden_fields(field_definitions, actions))
    )
    result: list[RequiredField] = []
    for field in field_definitions:
        if not isinstance(field, dict) or not field.get("required"):
            continue
        if field.get("id") is None or str(field["id"]) in filled_field_ids:
            continue
        keys = {str(field[k]) for k in ("internal_id", "id", "uuid") if field.get(k)}
        label = field.get("label")
        result.append(
            RequiredField(
                id=str(field["id"]),
                label=label if isinstance(label, str) and label else None,
                hidden_by_condition=None if hidden is None else bool(keys & hidden),
            )
        )
    return tuple(result)


def _phase_ref(raw: object) -> PhaseRef | None:
    if not isinstance(raw, dict) or raw.get("id") is None:
        return None
    name = raw.get("name")
    return PhaseRef(
        id=str(raw["id"]),
        name=name if isinstance(name, str) and name else None,
    )


class PhaseTransitionError(PipefyGraphQLError):
    """Raised when the API refuses a card move with ``PHASE_TRANSITION_ERROR``.

    ``errors`` is the API's error list, unchanged, so code that reads
    ``PipefyGraphQLError.errors`` keeps working. The other attributes say why
    the move was refused, as far as the follow-up reads could tell:

    - ``current_phase``: the phase the card is in, or ``None`` when the card
      could not be read.
    - ``valid_destinations``: the phases the card can move to from there.
      ``None`` when they could not be read; an empty tuple when the phase has
      no connections.
    - ``required_fields``: the required fields of that phase that are empty
      on the card, each with ``hidden_by_condition``. Read from the card's
      values, not from the message. Empty when the card is already in the
      destination phase, and ``None`` when the card or the phase's fields
      could not be read.

    The message starts with the API's text, with a closing period added when it
    has no closing punctuation. The valid destinations follow when the
    destination is not among them (and is not the card's own phase), then a
    hint for each required field a field condition can hide.
    """

    def __init__(
        self,
        errors: list[Any],
        *,
        card_id: str,
        destination_phase_id: str,
        current_phase: PhaseRef | None,
        valid_destinations: tuple[PhaseRef, ...] | None,
        required_fields: tuple[RequiredField, ...] | None,
    ) -> None:
        self.card_id = card_id
        self.destination_phase_id = destination_phase_id
        self.current_phase = current_phase
        self.valid_destinations = valid_destinations
        self.required_fields = required_fields
        super().__init__(errors, message=self._build_message(errors))

    @property
    def destination_allowed(self) -> bool | None:
        """Whether the destination is connected to the current phase; ``None`` when unknown."""
        if self.valid_destinations is None:
            return None
        return any(p.id == self.destination_phase_id for p in self.valid_destinations)

    @property
    def already_in_destination(self) -> bool:
        """True when the card is already in the destination phase.

        The API refuses that move with the same code. The phase is not among
        its own destinations, but adding it as one is not the fix, so the
        message keeps the API's text alone.
        """
        return (
            self.current_phase is not None
            and self.current_phase.id == self.destination_phase_id
        )

    def details(self) -> dict[str, Any]:
        """The follow-up reads as JSON-ready data, for the MCP tool and the CLI to return."""
        return {
            "current_phase": (
                self.current_phase.as_dict() if self.current_phase else None
            ),
            "valid_destinations": (
                None
                if self.valid_destinations is None
                else [p.as_dict() for p in self.valid_destinations]
            ),
            "required_fields": (
                None
                if self.required_fields is None
                else [f.as_dict() for f in self.required_fields]
            ),
        }

    def _build_message(self, errors: list[Any]) -> str:
        api_message = graphql_error_message(errors).rstrip()
        if not api_message.endswith((".", "!", "?")):
            api_message += "."
        parts = [api_message]
        if (
            self.destination_allowed is False
            and self.current_phase is not None
            and not self.already_in_destination
        ):
            phase = self.current_phase
            from_label = f"'{phase.name}' (id {phase.id})" if phase.name else phase.id
            destinations = format_allowed_destinations_phrase(
                [p.as_dict() for p in self.valid_destinations or ()]
            )
            parts.append(
                f"Card {self.card_id} is in phase {from_label}, which cannot move "
                f"cards to phase {self.destination_phase_id}. Valid destinations "
                f"from that phase: {destinations}."
            )
            parts.append(TRANSITION_RULES_HINT)
        for field in self.required_fields or ():
            if field.hidden_by_condition:
                name = field.label or field.id
                parts.append(f'Field "{name}" {_REQUIRED_HIDDEN_HINT}')
        return " ".join(parts)


__all__ = [
    "PHASE_TRANSITION_ERROR_CODE",
    "PhaseRef",
    "PhaseTransitionError",
    "RequiredField",
    "current_phase_from_card_payload",
    "empty_required_fields",
    "filled_field_ids_from_card_payload",
    "start_form_phase_id_from_card_payload",
    "is_phase_transition_error",
    "move_targets_from_payload",
]
