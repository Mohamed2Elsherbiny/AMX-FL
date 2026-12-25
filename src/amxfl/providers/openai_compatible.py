"""Configurable OpenAI-compatible HTTP provider (no hardcoded vendor)."""
from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Callable
from typing import Any

from amxfl.providers.base import (
    CompletionRequest,
    CompletionResponse,
    ModelProvider,
    ProviderAuthError,
    ProviderConfigurationError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from amxfl.core.contracts import TokenUsage


class OpenAICompatibleProvider(ModelProvider):
    """Provider for any OpenAI-compatible `/chat/completions` endpoint.

    Supplies base URL, environment variable name for API key, and model via
    configuration. The API key is never stored in serialized models or logs.
    """

    name = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        api_key_env: str,
        default_model: str,
        timeout_s: float = 30.0,
        max_retries: int = 2,
        backoff_base_s: float = 0.5,
        backoff_cap_s: float = 8.0,
        client_factory: Callable[..., Any] | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        if not base_url:
            raise ProviderConfigurationError("base_url must be configured")
        if not api_key_env:
            raise ProviderConfigurationError("api_key_env must be configured")
        api_key = os.getenv(api_key_env)
        if not api_key:
            raise ProviderConfigurationError(
                f"Environment variable {api_key_env!r} is not set"
            )
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.default_model = default_model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.backoff_base_s = backoff_base_s
        self.backoff_cap_s = backoff_cap_s
        self._client_factory = client_factory
        self._sleep = sleep

    def __repr__(self) -> str:
        return (
            f"OpenAICompatibleProvider(base_url={self.base_url!r}, "
            f"default_model={self.default_model!r})"
        )

    def _client(self, timeout_s: float) -> Any:
        if self._client_factory is not None:
            return self._client_factory(timeout=timeout_s)
        try:
            import httpx
        except ImportError as exc:  # explicit dependency error
            raise ProviderConfigurationError(
                "httpx is required for OpenAICompatibleProvider; install amxfl[http]"
            ) from exc
        return httpx.AsyncClient(timeout=timeout_s)

    async def _single(self, request: CompletionRequest) -> CompletionResponse:
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": request.model or self.default_model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": request.temperature,
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        started = time.perf_counter()
        try:
            client = self._client(request.timeout_s)
            async with client as http_client:
                response = await http_client.post(url, headers=headers, json=payload)
        except ProviderError:
            raise
        except Exception as exc:
            name = type(exc).__name__
            if isinstance(exc, TimeoutError) or name in {
                "TimeoutException",
                "ConnectTimeout",
                "ReadTimeout",
                "PoolTimeout",
                "WriteTimeout",
            }:
                raise ProviderTimeoutError(
                    f"Provider request timed out: {type(exc).__name__}"
                ) from exc
            raise ProviderError(
                f"Provider transport error: {type(exc).__name__}",
                retryable=True,
            ) from exc

        status = int(getattr(response, "status_code", 0))
        latency_ms = (time.perf_counter() - started) * 1000.0
        if status in (401, 403):
            raise ProviderAuthError(
                "Provider authentication failed", status_code=status
            )
        if status == 429:
            raise ProviderRateLimitError(
                "Provider rate limit exceeded", status_code=status
            )
        if status >= 500:
            raise ProviderError(
                f"Provider server error (HTTP {status})",
                retryable=True,
                status_code=status,
            )
        if status < 200 or status >= 300:
            raise ProviderResponseError(
                f"Provider returned HTTP {status}", status_code=status
            )
        try:
            body = response.json()
            choice = body["choices"][0]
            content = choice["message"].get("content") or ""
            usage_raw = body.get("usage") or {}
            usage = TokenUsage(
                prompt_tokens=int(usage_raw.get("prompt_tokens", 0)),
                completion_tokens=int(usage_raw.get("completion_tokens", 0)),
                total_tokens=int(usage_raw.get("total_tokens", 0)),
            )
            finish_reason = choice.get("finish_reason")
            model = str(body.get("model") or payload["model"])
        except Exception as exc:
            raise ProviderResponseError(
                f"Malformed provider response: {type(exc).__name__}",
                status_code=status,
            ) from exc
        return CompletionResponse(
            request_id=request.request_id,
            provider=self.name,
            model=model,
            content=content,
            finish_reason=finish_reason,
            usage=usage,
            latency_ms=latency_ms,
        )

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        last_error: ProviderError | None = None
        attempts = self.max_retries + 1
        for attempt in range(attempts):
            try:
                return await self._single(request)
            except ProviderError as exc:
                last_error = exc
                if not exc.retryable or attempt >= attempts - 1:
                    raise
                delay = min(self.backoff_base_s * (2**attempt), self.backoff_cap_s)
                await self._sleep(delay)
        assert last_error is not None
        raise last_error
