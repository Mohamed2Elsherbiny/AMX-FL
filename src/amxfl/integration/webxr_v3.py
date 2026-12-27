"""v3 environment-adapter wrapper around the retained 2.0 WebXR gateway.

The legacy :class:`amxfl.integration.webxr.WebXRGateway` remains unchanged. This
wrapper maps generic :class:`~amxfl.integration.environment.EnvironmentEvent` values
to ``WebXRMessage`` and maps ``WebXROutbound`` back to the common
:class:`~amxfl.integration.environment.EnvironmentOutbound` contract so WebXR and
non-WebXR adapters pass the same adapter contract suite.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from amxfl.integration.environment import (
    ENVIRONMENT_ADAPTER_VERSION,
    EnvironmentError,
    EnvironmentEvent,
    EnvironmentOutbound,
)
from amxfl.integration.webxr import WebXRGateway, WebXRMessage


class WebXRV3Adapter:
    """Common-contract adapter delegating WebXR transport semantics to 2.0 gateway."""

    adapter_id = "webxr"
    adapter_version = ENVIRONMENT_ADAPTER_VERSION

    def __init__(
        self,
        gateway: WebXRGateway,
        *,
        adapter_id: str | None = None,
    ) -> None:
        self.gateway = gateway
        if adapter_id is not None:
            self.adapter_id = adapter_id

    @property
    def connection_count(self) -> int:
        return self.gateway.connection_count

    @staticmethod
    def _to_webxr_message(event: EnvironmentEvent) -> WebXRMessage:
        return WebXRMessage(
            type=event.type,
            session_id=event.session_id,
            learner_id=event.learner_id,
            token=event.token,
            consent_id=event.consent_id,
            learning_objective=event.learning_objective,
            environment=event.environment or "immersive_vr",
            activity=event.activity or "discussion",
            participant_ids=event.participant_ids,
            text=event.text,
            answer_keys=event.answer_keys,
            constraints=dict(event.constraints),
            metadata=dict(event.metadata),
        )

    def _map_outbound(
        self, connection_id: str, outbound: Any
    ) -> EnvironmentOutbound:
        error = None
        raw_error = outbound.error
        if raw_error is not None:
            error = EnvironmentError(
                code=raw_error.code,
                message=raw_error.message,
                retryable=raw_error.retryable,
            )
        return EnvironmentOutbound(
            adapter_id=self.adapter_id,
            adapter_version=self.adapter_version,
            type=outbound.type,
            connection_id=connection_id,
            session_id=outbound.session_id,
            learner_id=outbound.learner_id,
            status=outbound.status,
            intervention_id=outbound.intervention_id,
            response_text=outbound.response_text,
            validation_report_id=outbound.validation_report_id,
            turn_id=outbound.turn_id,
            trace_id=outbound.trace_id,
            reconnected=outbound.reconnected,
            learning_objective=outbound.learning_objective,
            participant_ids=outbound.participant_ids,
            turn_count=outbound.turn_count,
            error=error,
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
                if self.gateway.governor is not None:
                    await self.gateway.governor.record_event(
                        "connection_rejected",
                        details={"reason": "invalid_message_schema"},
                    )
                return EnvironmentOutbound(
                    adapter_id=self.adapter_id,
                    adapter_version=self.adapter_version,
                    type="error",
                    connection_id=connection_id,
                    error=EnvironmentError(
                        code="invalid_message",
                        message="Event failed schema validation",
                    ),
                )
        message = self._to_webxr_message(parsed)
        outbound = await self.gateway.handle(connection_id, message)
        return self._map_outbound(connection_id, outbound)


__all__ = ["WebXRV3Adapter"]
