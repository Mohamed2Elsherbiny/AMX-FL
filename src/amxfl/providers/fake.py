"""Deterministic fake provider for tests and local contract verification."""
from __future__ import annotations

from collections.abc import Sequence

from amxfl.providers.base import (
    CompletionRequest,
    CompletionResponse,
    ModelProvider,
)

ScriptedItem = str | Exception | CompletionResponse


class FakeProvider(ModelProvider):
    """Returns queued strings/responses/errors and records every request."""

    name = "fake"

    def __init__(
        self,
        responses: Sequence[ScriptedItem] | None = None,
        *,
        default_content: str = "{}",
    ) -> None:
        self._responses: list[ScriptedItem] = list(responses or [])
        self.default_content = default_content
        self.requests: list[CompletionRequest] = []

    def queue(self, *items: ScriptedItem) -> None:
        self._responses.extend(items)

    @property
    def call_count(self) -> int:
        return len(self.requests)

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.requests.append(request)
        if not self._responses:
            return CompletionResponse(
                request_id=request.request_id,
                provider=self.name,
                model=request.model,
                content=self.default_content,
                latency_ms=0.0,
            )
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, CompletionResponse):
            return item.model_copy(update={"request_id": request.request_id})
        return CompletionResponse(
            request_id=request.request_id,
            provider=self.name,
            model=request.model,
            content=item,
            latency_ms=0.0,
        )
