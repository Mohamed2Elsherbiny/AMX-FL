"""Provider-independent model interfaces and typed provider errors."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Literal

from pydantic import Field

from amxfl.core.contracts import StrictModel, TokenUsage, new_id
from amxfl.core.errors import AMXFLError, FailureCode


class ProviderError(AMXFLError):
    """Base error raised by model providers."""

    code = "provider_error"
    failure_code: FailureCode = FailureCode.AGENT_ERROR

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, details=details)
        self.retryable = retryable
        self.status_code = status_code


class ProviderConfigurationError(ProviderError):
    code = "provider_configuration"
    failure_code = FailureCode.PROVIDER_CONFIGURATION


class ProviderTimeoutError(ProviderError):
    code = "provider_timeout"
    failure_code = FailureCode.PROVIDER_TIMEOUT

    def __init__(self, message: str = "Provider request timed out", **kwargs: Any) -> None:
        super().__init__(message, retryable=True, **kwargs)


class ProviderRateLimitError(ProviderError):
    code = "provider_rate_limited"
    failure_code = FailureCode.PROVIDER_RATE_LIMITED

    def __init__(self, message: str = "Provider rate limit exceeded", **kwargs: Any) -> None:
        super().__init__(message, retryable=True, **kwargs)


class ProviderAuthError(ProviderError):
    code = "provider_auth_failed"
    failure_code = FailureCode.PROVIDER_AUTH_FAILED

    def __init__(self, message: str = "Provider authentication failed", **kwargs: Any) -> None:
        super().__init__(message, retryable=False, **kwargs)


class ProviderResponseError(ProviderError):
    code = "provider_malformed"
    failure_code = FailureCode.PROVIDER_MALFORMED


class ChatMessage(StrictModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str


class CompletionRequest(StrictModel):
    request_id: str = Field(default_factory=lambda: new_id("cmp"))
    model: str = Field(min_length=1)
    messages: tuple[ChatMessage, ...] = Field(min_length=1)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_s: float = Field(default=30.0, gt=0.0)
    metadata: dict[str, str] = Field(default_factory=dict)


class CompletionResponse(StrictModel):
    request_id: str
    provider: str
    model: str
    content: str
    finish_reason: str | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)
    latency_ms: float = Field(ge=0.0)


class ModelProvider(ABC):
    """Provider-neutral async completion interface."""

    name: ClassVar[str]

    @abstractmethod
    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        """Perform one completion request or raise a typed ProviderError."""
