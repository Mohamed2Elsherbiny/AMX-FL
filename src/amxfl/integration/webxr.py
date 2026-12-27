"""Transport-agnostic WebXR/immersive chatroom gateway adapter (M5).

The adapter maps typed WebXR messages onto governed AMXFL sessions. It does not
depend on a specific WebSocket/FastAPI implementation; a host transport can
forward connection messages into ``WebXRGateway.handle`` and send the returned
outbound payload back to the client.
"""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field, ValidationError

from amxfl.core.context import TurnResult
from amxfl.core.contracts import StrictModel, new_id
from amxfl.core.errors import AMXFLError, ConfigurationError, StateNotFoundError
from amxfl.framework import AMXFL, AMXFLSession
from amxfl.governance.models import GovernanceError, Principal
from amxfl.governance.service import LearnerDataGovernor


class WebXRMessage(StrictModel):
    """Inbound WebXR chat message (transport-decoded JSON object)."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    type: Literal["join", "chat", "leave", "ping"]
    session_id: str | None = None
    learner_id: str | None = None
    token: str | None = Field(default=None, repr=False)
    consent_id: str | None = None
    learning_objective: str | None = None
    environment: str = "immersive_vr"
    activity: str = "discussion"
    participant_ids: tuple[str, ...] = ()
    text: str | None = None
    answer_keys: tuple[str, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class WebXRError(StrictModel):
    code: str
    message: str
    retryable: bool = False


class WebXROutbound(StrictModel):
    """Outbound WebXR payload; contains no credentials or governance internals."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    type: Literal["joined", "response", "left", "pong", "error"]
    connection_id: str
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
    error: WebXRError | None = None


@dataclass(frozen=True)
class _Connection:
    connection_id: str
    session_id: str
    learner_id: str
    principal: Principal
    consent_id: str | None


class WebXRGateway:
    """Concurrent-safe governed adapter between WebXR transport and AMXFL."""

    def __init__(
        self,
        framework: AMXFL,
        governor: LearnerDataGovernor | None = None,
        *,
        default_environment: str = "immersive_vr",
        default_activity: str = "discussion",
    ) -> None:
        self.framework = framework
        self.governor = governor or framework.governor
        if self.governor is None:
            raise ConfigurationError(
                "WebXRGateway requires a LearnerDataGovernor via argument or AMXFL"
            )
        self.default_environment = default_environment
        self.default_activity = default_activity
        self._connections: dict[str, _Connection] = {}
        self._connections_lock = asyncio.Lock()
        self._join_lock = asyncio.Lock()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    def _error(
        self,
        connection_id: str,
        code: str,
        message: str,
        *,
        session_id: str | None = None,
        learner_id: str | None = None,
    ) -> WebXROutbound:
        return WebXROutbound(
            type="error",
            connection_id=connection_id,
            session_id=session_id,
            learner_id=learner_id,
            error=WebXRError(code=code, message=message),
        )

    async def _get_connection(self, connection_id: str) -> _Connection | None:
        async with self._connections_lock:
            return self._connections.get(connection_id)

    async def handle(
        self,
        connection_id: str,
        message: WebXRMessage | Mapping[str, Any],
    ) -> WebXROutbound:
        if not isinstance(connection_id, str) or not connection_id:
            raise ValueError("connection_id must be a non-empty string")
        if isinstance(message, WebXRMessage):
            parsed = message
        else:
            try:
                parsed = WebXRMessage.model_validate(dict(message))
            except ValidationError:
                # Never echo raw input/validation payload; it may contain tokens.
                await self.governor.record_event(
                    "connection_rejected",
                    session_id=None,
                    details={"reason": "invalid_message_schema"},
                )
                return self._error(
                    connection_id,
                    "invalid_message",
                    "Message failed schema validation",
                )
        if parsed.type == "join":
            return await self._handle_join(connection_id, parsed)
        if parsed.type == "chat":
            return await self._handle_chat(connection_id, parsed)
        if parsed.type == "leave":
            return await self._handle_leave(connection_id)
        return await self._handle_ping(connection_id)

    async def _handle_join(
        self, connection_id: str, message: WebXRMessage
    ) -> WebXROutbound:
        if not message.learner_id:
            return self._error(
                connection_id, "invalid_message", "learner_id is required"
            )
        principal = await self.governor.authenticate(
            message.token, session_id=message.session_id
        )
        if principal is None:
            await self.governor.record_event(
                "connection_rejected",
                session_id=message.session_id,
                learner_id=message.learner_id,
                details={"reason": "authentication_failed"},
            )
            return self._error(
                connection_id,
                "authentication_failed",
                "Authentication failed",
                session_id=message.session_id,
                learner_id=message.learner_id,
            )

        session_id = message.session_id or new_id("sess")
        async with self._join_lock:
            existing_session = None
            try:
                existing_session = await self.framework.store.get_session(session_id)
            except StateNotFoundError:
                existing_session = None

            if existing_session is None and not message.learning_objective:
                return self._error(
                    connection_id,
                    "invalid_message",
                    "learning_objective is required for a new session",
                    session_id=session_id,
                    learner_id=message.learner_id,
                )

            try:
                await self.governor.authorize_access(
                    principal=principal,
                    session_id=session_id,
                    learner_id=message.learner_id,
                    consent_id=message.consent_id,
                )
            except GovernanceError as exc:
                await self.governor.record_event(
                    "connection_rejected",
                    session_id=session_id,
                    principal_id=principal.principal_id,
                    learner_id=message.learner_id,
                    details={"reason": exc.reason},
                )
                return self._error(
                    connection_id,
                    exc.reason,
                    exc.message,
                    session_id=session_id,
                    learner_id=message.learner_id,
                )

            reconnected = existing_session is not None
            if existing_session is not None:
                if (
                    existing_session.participant_ids
                    and message.learner_id
                    not in existing_session.participant_ids
                ):
                    await self.governor.record_event(
                        "connection_rejected",
                        session_id=session_id,
                        principal_id=principal.principal_id,
                        learner_id=message.learner_id,
                        details={"reason": "not_a_session_participant"},
                    )
                    return self._error(
                        connection_id,
                        "authorization_failed",
                        "Learner is not a participant in this session",
                        session_id=session_id,
                        learner_id=message.learner_id,
                    )
                session = existing_session
            else:
                participants = tuple(message.participant_ids) or (
                    message.learner_id,
                )
                if message.learner_id not in participants:
                    participants = (message.learner_id, *participants)
                assert message.learning_objective is not None
                await self.framework.create_session(
                    learning_objective=message.learning_objective,
                    environment=message.environment or self.default_environment,
                    activity=message.activity or self.default_activity,
                    participant_ids=participants,
                    session_id=session_id,
                )
                session = await self.framework.store.get_session(session_id)

        connection = _Connection(
            connection_id=connection_id,
            session_id=session_id,
            learner_id=message.learner_id,
            principal=principal,
            consent_id=message.consent_id,
        )
        async with self._connections_lock:
            self._connections[connection_id] = connection
        await self.governor.record_event(
            "session_joined",
            session_id=session_id,
            principal_id=principal.principal_id,
            learner_id=message.learner_id,
            details={"reconnected": reconnected},
        )
        return WebXROutbound(
            type="joined",
            connection_id=connection_id,
            session_id=session_id,
            learner_id=message.learner_id,
            status="joined",
            reconnected=reconnected,
            learning_objective=session.learning_objective,
            participant_ids=session.participant_ids,
            turn_count=len(session.interaction_history),
        )

    async def _handle_chat(
        self, connection_id: str, message: WebXRMessage
    ) -> WebXROutbound:
        connection = await self._get_connection(connection_id)
        if connection is None:
            await self.governor.record_event(
                "connection_rejected",
                details={"reason": "not_connected"},
            )
            return self._error(
                connection_id,
                "not_connected",
                "Connection has not joined a session",
            )
        if message.session_id is not None and (
            message.session_id != connection.session_id
        ):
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
        if message.learner_id is not None and (
            message.learner_id != connection.learner_id
        ):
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
        if not message.text or not message.text.strip():
            return self._error(
                connection_id,
                "invalid_message",
                "chat requires non-empty text",
                session_id=connection.session_id,
                learner_id=connection.learner_id,
            )
        session_handle = AMXFLSession(self.framework, connection.session_id)
        try:
            result = await session_handle.process(
                learner_id=connection.learner_id,
                message=message.text,
                metadata=message.metadata,
                answer_keys=message.answer_keys,
                constraints=message.constraints,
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
        except AMXFLError as exc:
            return self._error(
                connection_id,
                getattr(exc, "code", "gateway_error"),
                "Processing failed",
                session_id=connection.session_id,
                learner_id=connection.learner_id,
            )
        except Exception as exc:  # never echo raw exception/learner content
            await self.governor.record_event(
                "connection_rejected",
                session_id=connection.session_id,
                principal_id=connection.principal.principal_id,
                learner_id=connection.learner_id,
                details={"reason": "gateway_exception", "type": type(exc).__name__},
            )
            return self._error(
                connection_id,
                "gateway_error",
                "Processing failed",
                session_id=connection.session_id,
                learner_id=connection.learner_id,
            )
        return self._outbound_from_result(
            connection_id, connection, result
        )

    def _outbound_from_result(
        self,
        connection_id: str,
        connection: _Connection,
        result: TurnResult,
    ) -> WebXROutbound:
        error = None
        if result.failure is not None:
            error = WebXRError(
                code=result.failure.code,
                message=result.failure.message,
                retryable=result.failure.retryable,
            )
        return WebXROutbound(
            type="response",
            connection_id=connection_id,
            session_id=connection.session_id,
            learner_id=connection.learner_id,
            status=result.status,
            intervention_id=result.intervention_id,
            response_text=result.response_text,
            validation_report_id=result.validation_report_id,
            turn_id=result.turn_id,
            trace_id=result.trace_id,
            error=error,
        )

    async def _handle_leave(self, connection_id: str) -> WebXROutbound:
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
        return WebXROutbound(
            type="left",
            connection_id=connection_id,
            session_id=connection.session_id,
            learner_id=connection.learner_id,
            status="left",
        )

    async def _handle_ping(self, connection_id: str) -> WebXROutbound:
        connection = await self._get_connection(connection_id)
        return WebXROutbound(
            type="pong",
            connection_id=connection_id,
            session_id=connection.session_id if connection else None,
            learner_id=connection.learner_id if connection else None,
            status="pong",
        )

    async def purge_expired(self, *, now: Any = None) -> dict[str, Any]:
        result = await self.governor.purge_expired(
            self.framework.store, now=now
        )
        purged = set(result["purged_session_ids"])
        async with self._connections_lock:
            for connection_id in [
                connection_id
                for connection_id, connection in self._connections.items()
                if connection.session_id in purged
            ]:
                self._connections.pop(connection_id, None)
        return result

    async def erase_learner(
        self, *, session_id: str, learner_id: str
    ) -> bool:
        erased = await self.governor.erase_learner_data(
            self.framework.store,
            session_id=session_id,
            learner_id=learner_id,
        )
        async with self._connections_lock:
            for connection_id in [
                connection_id
                for connection_id, connection in self._connections.items()
                if connection.session_id == session_id
                and connection.learner_id == learner_id
            ]:
                self._connections.pop(connection_id, None)
        return erased


__all__ = [
    "WebXRGateway",
    "WebXRMessage",
    "WebXROutbound",
    "WebXRError",
]
