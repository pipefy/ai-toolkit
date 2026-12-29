from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pipefy_sdk.phase_inventory import get_phase_not_found_message

# Typed SDK errors for gradual service-layer migration; not all call sites raise these yet.


class PipefyError(Exception):
    """Base class for Pipefy SDK errors."""


class PipefyAPIError(PipefyError):
    """Raised when the Pipefy GraphQL API returns an error payload."""


class PipefyRequestTimeoutError(PipefyError, TimeoutError):
    """Raised when a GraphQL request exceeds the SDK's request timeout.

    Both gql's per-execute timer and the httpx transport are bounded by
    ``GraphQLEndpoint.GRAPHQL_REQUEST_TIMEOUT_SECONDS``. When that bound fires gql
    raises a bare :class:`TimeoutError` with an empty message, so a caller — and
    the MCP error layer that reads ``str(exc)`` — cannot tell a timeout from any
    other blank error, nor how long the call waited. The executor translates that
    bare timeout into this error, whose message names the limit and its value.

    It subclasses :class:`TimeoutError` as well as :class:`PipefyError` so the two
    contracts hold at once: existing ``except TimeoutError`` handlers keep catching
    a timed-out request, and it is also catchable as the SDK root like every other
    SDK error. ``timeout_seconds`` carries the bound that fired.
    """

    def __init__(self, timeout_seconds: float) -> None:
        self.timeout_seconds = timeout_seconds
        super().__init__(
            f"Pipefy GraphQL request timed out after {timeout_seconds} s "
            f"(GraphQLEndpoint.GRAPHQL_REQUEST_TIMEOUT_SECONDS). "
            "A mutation can still have been applied. Read the state back before you retry."
        )


class AiAgentConfigureError(PipefyError):
    """Raised when ``create_ai_agent`` created the agent but its configure update failed.

    The agent exists and is disabled when ``disabled_at`` is set. Write its
    behaviors with ``update_ai_agent(agent_uuid, ...)``, which keeps it disabled.
    Then activate it with ``toggle_ai_agent_status`` only if it must run. To remove
    it, call ``delete_ai_agent``. The update's error is the ``__cause__``.
    """

    def __init__(
        self, *, agent_uuid: str, disabled_at: str | None, reason: str
    ) -> None:
        self.agent_uuid = agent_uuid
        self.disabled_at = disabled_at
        message = (
            f"AI Agent {agent_uuid} was created, but writing its instruction "
            f"and behaviors failed: {reason.strip().rstrip('.')}."
        )
        if disabled_at is not None:
            message += (
                f" The agent is disabled (disabledAt {disabled_at}). If get_ai_agent "
                "shows a behavior with active: true, a trigger event can still start "
                "a run: call toggle_ai_agent_status with active=false to stop the "
                "runs. A routine update_ai_agent keeps the agent disabled. After a "
                "successful update, call toggle_ai_agent_status with active=true only "
                "if you want the agent to run."
            )
        super().__init__(message)


class AiAgentDeactivateError(PipefyError):
    """Raised when an AI agent was saved as inactive but the call that turns it off failed.

    ``create_ai_agent`` and ``update_ai_agent`` raise it. The agent has the new
    configuration and shows ``disabledAt``, but a trigger event can still start a
    run, which then fails.
    Call ``toggle_ai_agent_status(agent_uuid, active=False)`` to stop the runs.
    The error of the failed call is the ``__cause__``.
    """

    def __init__(self, *, agent_uuid: str, reason: str) -> None:
        self.agent_uuid = agent_uuid
        super().__init__(
            f"AI Agent {agent_uuid} was saved with the new configuration, but the "
            f"call that turns it off failed: {reason.strip().rstrip('.')}. The agent "
            "shows disabledAt, but a trigger event can still start a run, which then "
            "fails. Call toggle_ai_agent_status with active=false (CLI: pipefy agent toggle "
            f"{agent_uuid} --inactive) to stop the runs."
        )


class PipePhaseSetupError(PipefyError):
    """Raised when ``create_pipe`` created the pipe but setting up its phases failed.

    The pipe exists. Some default phases can remain, and of the requested phases
    only ``created_phases`` exist. Read the pipe with ``get_pipe`` and fix its
    phases, or remove it with ``delete_pipe``. The failed call's error is the
    ``__cause__``.
    """

    def __init__(
        self, *, pipe_id: str, created_phases: list[dict[str, Any]], reason: str
    ) -> None:
        self.pipe_id = pipe_id
        self.created_phases = created_phases
        names = ", ".join(phase["name"] for phase in created_phases) or "none"
        super().__init__(
            f"Pipe {pipe_id} was created, but setting up its phases failed: "
            f"{reason.strip().rstrip('.')}. Requested phases created: {names}. Read the "
            "pipe with get_pipe, then fix its phases or delete it with delete_pipe."
        )


class PhaseNotFoundError(PipefyError, ValueError):
    """Raised when a phase read returns no phase for ``phase_id``.

    The API returns no phase both when the phase does not exist and when the
    caller cannot read it. It subclasses :class:`ValueError` as well, so an
    existing ``except ValueError`` handler keeps catching it.
    """

    def __init__(self, phase_id: str | int) -> None:
        self.phase_id = str(phase_id)
        super().__init__(get_phase_not_found_message(phase_id))


def _text_or_none(value: object) -> str | None:
    """Read a blank or non-text value as absent."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


@dataclass(frozen=True)
class HtmlViolation:
    """One rule an interface's HTML broke, as the API reports it.

    ``code`` and ``message`` are non-empty. ``selector`` names the offending tag
    and ``attribute`` the offending attribute on it; each is ``None`` or
    non-empty, and both are ``None`` for a violation of the whole document, such
    as its size.
    """

    code: str
    message: str
    selector: str | None
    attribute: str | None

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.message.strip():
            raise ValueError("An HTML violation needs a non-empty code and message.")
        if self.selector == "" or self.attribute == "":
            raise ValueError(
                "An HTML violation's selector and attribute are None or non-empty."
            )

    @classmethod
    def from_extension(cls, raw: dict[str, Any]) -> HtmlViolation | None:
        """Parse one ``extensions.violations`` entry; ``None`` without a code and message."""
        code = _text_or_none(raw.get("code"))
        message = _text_or_none(raw.get("message"))
        if code is None or message is None:
            return None
        return cls(
            code=code,
            message=message,
            selector=_text_or_none(raw.get("selector")),
            attribute=_text_or_none(raw.get("attribute")),
        )


class HtmlValidationError(PipefyError):
    """Raised when an HTML interface write fails validation (``HTML_VALIDATION_FAILED``).

    Nothing was stored. ``violations`` lists every rule the HTML broke, at least
    one, so a caller can fix them all before writing again.
    """

    def __init__(self, violations: tuple[HtmlViolation, ...]) -> None:
        if not violations:
            raise ValueError("HtmlValidationError needs at least one violation.")
        self.violations = violations
        super().__init__(
            "HTML validation failed: "
            + " ".join(violation.message for violation in violations)
        )


class MeasureInUseError(PipefyError):
    """Raised when the API refuses a list that drops or renames bound measures.

    The error code is ``MEASURE_IN_USE``: the published HTML still binds them.
    Nothing was stored. ``measure_ids`` lists the measures to unbind first, at
    least one.
    """

    def __init__(self, measure_ids: Sequence[str]) -> None:
        if not measure_ids:
            raise ValueError("MeasureInUseError needs at least one measure id.")
        self.measure_ids = tuple(measure_ids)
        super().__init__(
            "Measures still bound by the published HTML: "
            + ", ".join(measure_ids)
            + "."
        )


class PortalPermissionError(ValueError):
    """Raised when a portal Interfaces operation fails with PERMISSION_DENIED."""
