"""Generic v3 environment-adapter port and transport-neutral structured adapter.

Adapters translate external host events into typed contracts and approved framework
outputs back to the host. They do not select policies or write framework state
directly: authentication/consent checks use the injected governance service and chat
turns are delegated to an injected turn processor behind a port.
"""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any, Literal, Protocol

from pydantic import Field, ValidationError

from amxfl.core.contracts import StrictModel, new_id
from amxfl.governance.models import GovernanceError, Principal
from amxfl.governance.service import LearnerDataGovernor

ENVIRONMENT_ADAPTER_VERSION = "1.0.0"


class EnvironmentEvent(StrictModel):
    """Transport-neutral inbound environment event."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    type: Literal["join", "chat", "leave", "ping"]
    session_id: str | None = None
    learner_id: str | None = None
    token: str | None = Field(default=None, repr=False)
    consent_id: str | None = None
    learning_objective: str | None = None
    environment: str | None = None
    activity: str | None = None
    participant_ids: tuple[str, ...] = ()
    text: str | None = None
    answer_keys: tuple[str, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EnvironmentError(StrictModel):
    """Content-minimized outbound adapter error."""

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    retryable: bool = False


class EnvironmentOutbound(StrictModel):
    """Approved outbound payload returned to an environment host transport."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    adapter_id: str = Field(min_length=1)
    adapter_version: str = Field(default=ENVIRONMENT_ADAPTER_VERSION, min_length=1)
    type: Literal["joined", "response", "left", "pong", "error"]
    connection_id: str = Field(min_length=1)
    session_id: str | None = None
    learner_id: str | None = None
    status: str | None = None
    intervention_id: str | None = None
    response_text: str | None = None
    validation_report_id: str | None = None
    turn_id: str | None = None
    trace_id: str | None = None
    reconnected: bool = False
    learning_objective: str | None = None
    participant_ids: tuple[str, ...] = ()
    turn_count: int | None = None
    error: EnvironmentError | None = None


class EnvironmentTurnResult(StrictModel):
    """Result returned by an injected turn-processing port."""

    status: str = "delivered"
    failure_code: str | None = None
    failure_message: str | None = None
    failure_retryable: bool = False
    response_text: str | None = None
    intervention_id: str | None = None
    validation_report_id: str | None = None
    turn_id: str | None = None
    trace_id: str | None = None

    def failure_error(self) -> EnvironmentError | None:
        if self.failure_code is None:
            return None
        return EnvironmentError(
            code=self.failure_code,
            message=self.failure_message or self.failure_code,
            retryable=self.failure_retryable,
        )


class EnvironmentSession(StrictModel):
    """Adapter-visible summary of a joined environment session."""

    session_id: str = Field(min_length=1)
    learning_objective: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    activity: str = Field(min_length=1)
    participant_ids: tuple[str, ...] = ()
    turn_count: int = Field(default=0, ge=0)


class EnvironmentSessionDirectory(Protocol):
    """Port used by adapters to look up or create transport session summaries."""

    async def get(self, session_id: str) -> EnvironmentSession | None: ...

    async def put(self, session: EnvironmentSession) -> EnvironmentSession: ...


class InMemoryEnvironmentSessionDirectory:
    """Deterministic in-memory session summary directory for adapter tests."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._sessions: dict[str, EnvironmentSession] = {}

    async def get(self, session_id: str) -> EnvironmentSession | None:
        async with self._lock:
            session = self._sessions.get(session_id)
            return session.model_copy(deep=True) if session is not None else None

    async def put(self, session: EnvironmentSession) -> EnvironmentSession:
        async with self._lock:
            stored = session.model_copy(deep=True)
            self._sessions[session.session_id] = stored
            return stored.model_copy(deep=True)


class EnvironmentTurnProcessor(Protocol):
    """Injected framework turn-processing boundary behind the adapter."""

    async def process_turn(
        self,
        *,
        session_id: str,
        learner_id: str,
        text: str,
        metadata: Mapping[str, Any],
        answer_keys: tuple[str, ...],
        constraints: Mapping[str, Any],
        principal: Principal,
        consent_id: str | None,
    ) -> EnvironmentTurnResult: ...


class EnvironmentAdapter(Protocol):
    """Common interface implemented by v3 environment adapters."""

    adapter_id: str
    adapter_version: str

    async def handle(
        self,
        connection_id: str,
        event: EnvironmentEvent | Mapping[str, Any],
    ) -> EnvironmentOutbound: ...


class _Connection:
    __slots__ = ("connection_id", "consent_id", "learner_id", "principal", "session_id")

    def __init__(
        self,
        *,
        connection_id: str,
        session_id: str,
        learner_id: str,
        principal: Principal,
        consent_id: str | None,
    ) -> None:
        self.connection_id = connection_id
        self.session_id = session_id
        self.learner_id = learner_id
        self.principal = principal
        self.consent_id = consent_id


class StructuredEventAdapter:
    """Second, non-WebXR adapter for JSON/HTTP/CLI-style structured events.

    It implements the same :class:`EnvironmentAdapter` port as the WebXR adapter and
    delegates chat turns to an injected :class:`EnvironmentTurnProcessor` (for example
    the v3 RAR workflow) without importing any domain package or WebXR type.
    """

    adapter_id = "structured_events"
    adapter_version = ENVIRONMENT_ADAPTER_VERSION

    def __init__(
        self,
        *,
        governor: LearnerDataGovernor,
        turn_processor: EnvironmentTurnProcessor,
        sessions: EnvironmentSessionDirectory | None = None,
        default_environment: str = "http_cli",
        default_activity: str = "discussion",
        adapter_id: str | None = None,
    ) -> None:
        self.governor = governor
        self.turn_processor = turn_processor
        self.sessions: EnvironmentSessionDirectory = (
            sessions if sessions is not None else InMemoryEnvironmentSessionDirectory()
        )
        self.default_environment = default_environment
        self.default_activity = default_activity
        if adapter_id is not None:
            self.adapter_id = adapter_id
        self._connections: dict[str, _Connection] = {}
        self._connections_lock = asyncio.Lock()
        self._join_lock = asyncio.Lock()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    def _outbound(
        self,
        *,
        connection_id: str,
        type_: Literal["joined", "response", "left", "pong", "error"],
        session_id: str | None = None,
        learner_id: str | None = None,
        status: str | None = None,
        intervention_id: str | None = None,
        response_text: str | None = None,
        validation_report_id: str | None = None,
        turn_id: str | None = None,
        trace_id: str | None = None,
        reconnected: bool = False,
        learning_objective: str | None = None,
        participant_ids: tuple[str, ...] = (),
        turn_count: int | None = None,
        error: EnvironmentError | None = None,
    ) -> EnvironmentOutbound:
        return EnvironmentOutbound(
            adapter_id=self.adapter_id,
            adapter_version=self.adapter_version,
            type=type_,
            connection_id=connection_id,
            session_id=session_id,
            learner_id=learner_id,
            status=status,
            intervention_id=intervention_id,
            response_text=response_text,
            validation_report_id=validation_report_id,
            turn_id=turn_id,
            trace_id=trace_id,
            reconnected=reconnected,
            learning_objective=learning_objective,
            participant_ids=participant_ids,
            turn_count=turn_count,
            error=error,
        )

    def _error(
        self,
        connection_id: str,
        code: str,
        message: str,
        *,
        session_id: str | None = None,
        learner_id: str | None = None,
    ) -> EnvironmentOutbound:
        return self._outbound(
            connection_id=connection_id,
            type_="error",
            session_id=session_id,
            learner_id=learner_id,
            error=EnvironmentError(code=code, message=message),
        )

    async def handle(
        self,
        connection_id: str,
        event: EnvironmentEvent | Mapping[str, Any],
    ) -> EnvironmentOutbound:
        if not isinstance(connection_id, str) or not connection_id:
            raise ValueError("connection_id must be a non-empty string")
        if isinstance(event, EnvironmentEvent):
            parsed = event
        else:
            try:
                parsed = EnvironmentEvent.model_validate(dict(event))
            except ValidationError:
                await self.governor.record_event(
                    "connection_rejected",
                    details={"reason": "invalid_message_schema"},
                )
                return self._error(
                    connection_id,
                    "invalid_message",
                    "Event failed schema validation",
                )
        if parsed.type == "join":
            return await self._handle_join(connection_id, parsed)
        if parsed.type == "chat":
            return await self._handle_chat(connection_id, parsed)
        if parsed.type == "leave":
            return await self._handle_leave(connection_id)
        return await self._handle_ping(connection_id)

    async def _handle_join(
        self, connection_id: str, event: EnvironmentEvent
    ) -> EnvironmentOutbound:
        if not event.learner_id:
            return self._error(
                connection_id, "invalid_message", "learner_id is required"
            )
        principal = await self.governor.authenticate(
            event.token, session_id=event.session_id
        )
        if principal is None:
            await self.governor.record_event(
                "connection_rejected",
                session_id=event.session_id,
                learner_id=event.learner_id,
                details={"reason": "authentication_failed"},
            )
            return self._error(
                connection_id,
                "authentication_failed",
                "Authentication failed",
                session_id=event.session_id,
                learner_id=event.learner_id,
            )

        session_id = event.session_id or new_id("sess")
        async with self._join_lock:
            existing = await self.sessions.get(session_id)
            if existing is None and not event.learning_objective:
                return self._error(
                    connection_id,
                    "invalid_message",
                    "learning_objective is required for a new session",
                    session_id=session_id,
                    learner_id=event.learner_id,
                )
            try:
                await self.governor.authorize_access(
                    principal=principal,
                    session_id=session_id,
                    learner_id=event.learner_id,
                    consent_id=event.consent_id,
                )
            except GovernanceError as exc:
                await self.governor.record_event(
                    "connection_rejected",
                    session_id=session_id,
                    principal_id=principal.principal_id,
                    learner_id=event.learner_id,
                    details={"reason": exc.reason},
                )
                return self._error(
                    connection_id,
                    exc.reason,
                    exc.message,
                    session_id=session_id,
                    learner_id=event.learner_id,
                )

            reconnected = existing is not None
            if existing is not None:
                if (
                    existing.participant_ids
                    and event.learner_id not in existing.participant_ids
                ):
                    await self.governor.record_event(
                        "connection_rejected",
                        session_id=session_id,
                        principal_id=principal.principal_id,
                        learner_id=event.learner_id,
                        details={"reason": "not_a_session_participant"},
                    )
                    return self._error(
                        connection_id,
                        "authorization_failed",
                        "Learner is not a participant in this session",
                        session_id=session_id,
                        learner_id=event.learner_id,
                    )
                session = existing
            else:
                participants = tuple(event.participant_ids) or (event.learner_id,)
                if event.learner_id not in participants:
                    participants = (event.learner_id, *participants)
                assert event.learning_objective is not None
                session = await self.sessions.put(
                    EnvironmentSession(
                        session_id=session_id,
                        learning_objective=event.learning_objective,
                        environment=event.environment or self.default_environment,
                        activity=event.activity or self.default_activity,
                        participant_ids=participants,
                    )
                )

        connection = _Connection(
            connection_id=connection_id,
            session_id=session_id,
            learner_id=event.learner_id,
            principal=principal,
            consent_id=event.consent_id,
        )
        async with self._connections_lock:
            self._connections[connection_id] = connection
        await self.governor.record_event(
            "session_joined",
            session_id=session_id,
            principal_id=principal.principal_id,
            learner_id=event.learner_id,
            details={"reconnected": reconnected},
        )
        return self._outbound(
            connection_id=connection_id,
            type_="joined",
            session_id=session_id,
            learner_id=event.learner_id,
            status="joined",
            reconnected=reconnected,
            learning_objective=session.learning_objective,
            participant_ids=session.participant_ids,
            turn_count=session.turn_count,
        )

    async def _get_connection(self, connection_id: str) -> _Connection | None:
        async with self._connections_lock:
            return self._connections.get(connection_id)

    async def _handle_chat(
        self, connection_id: str, event: EnvironmentEvent
    ) -> EnvironmentOutbound:
        connection = await self._get_connection(connection_id)
        if connection is None:
            await self.governor.record_event(
                "connection_rejected", details={"reason": "not_connected"}
            )
            return self._error(
                connection_id,
                "not_connected",
                "Connection has not joined a session",
            )
        if event.session_id is not None and event.session_id != connection.session_id:
            await self.governor.record_event(
                "connection_rejected",
                session_id=connection.session_id,
                principal_id=connection.principal.principal_id,
                learner_id=connection.learner_id,
                details={"reason": "session_mismatch"},
            )
            return self._error(
                connection_id,
                "authorization_failed",
                "Message session does not match connection session",
                session_id=connection.session_id,
                learner_id=connection.learner_id,
            )
        if event.learner_id is not None and event.learner_id != connection.learner_id:
            await self.governor.record_event(
                "connection_rejected",
                session_id=connection.session_id,
                principal_id=connection.principal.principal_id,
                learner_id=connection.learner_id,
                details={"reason": "learner_mismatch"},
            )
            return self._error(
                connection_id,
                "authorization_failed",
                "Message learner does not match connection learner",
                session_id=connection.session_id,
                learner_id=connection.learner_id,
            )
        if not event.text or not event.text.strip():
            return self._error(
                connection_id,
                "invalid_message",
                "chat requires non-empty text",
                session_id=connection.session_id,
                learner_id=connection.learner_id,
            )

        try:
            result = await self.turn_processor.process_turn(
                session_id=connection.session_id,
                learner_id=connection.learner_id,
                text=event.text,
                metadata=event.metadata,
                answer_keys=event.answer_keys,
                constraints=event.constraints,
                principal=connection.principal,
                consent_id=connection.consent_id,
            )
        except GovernanceError as exc:
            return self._error(
                connection_id,
                exc.reason,
                exc.message,
                session_id=connection.session_id,
                learner_id=connection.learner_id,
            )
        except Exception as exc:  # noqa: BLE001 - contain arbitrary processor failure
            await self.governor.record_event(
                "connection_rejected",
                session_id=connection.session_id,
                principal_id=connection.principal.principal_id,
                learner_id=connection.learner_id,
                details={"reason": "adapter_exception", "type": type(exc).__name__},
            )
            return self._error(
                connection_id,
                "gateway_error",
                "Processing failed",
                session_id=connection.session_id,
                learner_id=connection.learner_id,
            )

        session = await self.sessions.get(connection.session_id)
        if session is not None and result.failure_code is None:
            await self.sessions.put(
                session.model_copy(update={"turn_count": session.turn_count + 1})
            )
        return self._outbound(
            connection_id=connection_id,
            type_="response",
            session_id=connection.session_id,
            learner_id=connection.learner_id,
            status=result.status,
            intervention_id=result.intervention_id,
            response_text=result.response_text,
            validation_report_id=result.validation_report_id,
            turn_id=result.turn_id,
            trace_id=result.trace_id,
            error=result.failure_error(),
        )

    async def _handle_leave(self, connection_id: str) -> EnvironmentOutbound:
        async with self._connections_lock:
            connection = self._connections.pop(connection_id, None)
        if connection is None:
            return self._error(
                connection_id,
                "not_connected",
                "Connection has not joined a session",
            )
        await self.governor.record_event(
            "session_left",
            session_id=connection.session_id,
            principal_id=connection.principal.principal_id,
            learner_id=connection.learner_id,
        )
        return self._outbound(
            connection_id=connection_id,
            type_="left",
            session_id=connection.session_id,
            learner_id=connection.learner_id,
            status="left",
        )

    async def _handle_ping(self, connection_id: str) -> EnvironmentOutbound:
        connection = await self._get_connection(connection_id)
        return self._outbound(
            connection_id=connection_id,
            type_="pong",
            session_id=connection.session_id if connection else None,
            learner_id=connection.learner_id if connection else None,
            status="pong",
        )


__all__ = [
    "ENVIRONMENT_ADAPTER_VERSION",
    "EnvironmentAdapter",
    "EnvironmentError",
    "EnvironmentEvent",
    "EnvironmentOutbound",
    "EnvironmentSession",
    "EnvironmentSessionDirectory",
    "EnvironmentTurnProcessor",
    "EnvironmentTurnResult",
    "InMemoryEnvironmentSessionDirectory",
    "StructuredEventAdapter",
]
