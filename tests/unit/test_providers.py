from __future__ import annotations

import asyncio
from typing import Any

import pytest

from amxfl.core.contracts import TokenUsage
from amxfl.providers.base import (
    ChatMessage,
    CompletionRequest,
    CompletionResponse,
    ProviderAuthError,
    ProviderConfigurationError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from amxfl.providers.fake import FakeProvider
from amxfl.providers.openai_compatible import OpenAICompatibleProvider


def _request(model: str = "test-model") -> CompletionRequest:
    return CompletionRequest(
        model=model,
        messages=(ChatMessage(role="user", content="hello"),),
    )


@pytest.mark.asyncio
async def test_fake_provider_records_requests_and_errors() -> None:
    provider = FakeProvider(["first"], default_content="fallback")
    first = await provider.complete(_request())
    assert first.content == "first"
    assert provider.call_count == 1
    assert provider.requests[0].messages[0].content == "hello"
    second = await provider.complete(_request())
    assert second.content == "fallback"

    provider.queue(ProviderTimeoutError())
    with pytest.raises(ProviderTimeoutError):
        await provider.complete(_request())


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any] | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeAsyncClient:
    def __init__(self, responses: list[Any], calls: list[dict[str, Any]]) -> None:
        self._responses = responses
        self._calls = calls

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def post(
        self, url: str, *, headers: dict[str, str], json: dict[str, Any]
    ) -> Any:
        self._calls.append({"url": url, "headers": headers, "json": json})
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _provider(
    monkeypatch: pytest.MonkeyPatch,
    responses: list[Any],
    calls: list[dict[str, Any]],
    sleeps: list[float],
    **kwargs: Any,
) -> OpenAICompatibleProvider:
    monkeypatch.setenv("TEST_PROVIDER_KEY", "secret-test-key")

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def factory(*, timeout: float) -> _FakeAsyncClient:
        return _FakeAsyncClient(responses, calls)

    return OpenAICompatibleProvider(
        base_url="https://example.invalid/v1",
        api_key_env="TEST_PROVIDER_KEY",
        default_model="test-model",
        client_factory=factory,
        sleep=fake_sleep,
        **kwargs,
    )


@pytest.mark.asyncio
async def test_openai_compatible_success_and_no_key_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    sleeps: list[float] = []
    provider = _provider(
        monkeypatch,
        [
            _FakeResponse(
                200,
                {
                    "model": "test-model",
                    "choices": [
                        {
                            "message": {"content": "hello"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
                },
            )
        ],
        calls,
        sleeps,
    )
    assert "secret-test-key" not in repr(provider)
    result = await provider.complete(_request())
    assert result.content == "hello"
    assert result.usage == TokenUsage(prompt_tokens=3, completion_tokens=1, total_tokens=4)
    assert calls[0]["url"] == "https://example.invalid/v1/chat/completions"
    assert calls[0]["headers"]["Authorization"] == "Bearer secret-test-key"
    assert "secret-test-key" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_openai_compatible_retries_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    sleeps: list[float] = []
    provider = _provider(
        monkeypatch,
        [
            _FakeResponse(429, {}),
            _FakeResponse(
                200,
                {"choices": [{"message": {"content": "after-retry"}}]},
            ),
        ],
        calls,
        sleeps,
        max_retries=2,
    )
    result = await provider.complete(_request())
    assert result.content == "after-retry"
    assert len(calls) == 2
    assert sleeps == [0.5]


@pytest.mark.asyncio
async def test_openai_compatible_auth_error_is_non_retryable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    sleeps: list[float] = []
    provider = _provider(monkeypatch, [_FakeResponse(401, {})], calls, sleeps, max_retries=3)
    with pytest.raises(ProviderAuthError) as exc_info:
        await provider.complete(_request())
    assert exc_info.value.retryable is False
    assert len(calls) == 1
    assert sleeps == []


@pytest.mark.asyncio
async def test_openai_compatible_timeout_maps_to_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    sleeps: list[float] = []
    provider = _provider(
        monkeypatch,
        [asyncio.TimeoutError()],
        calls,
        sleeps,
        max_retries=0,
    )
    with pytest.raises(ProviderTimeoutError) as exc_info:
        await provider.complete(_request())
    assert exc_info.value.retryable is True


def test_openai_compatible_missing_key_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_PROVIDER_KEY", raising=False)
    with pytest.raises(ProviderConfigurationError):
        OpenAICompatibleProvider(
            base_url="https://example.invalid/v1",
            api_key_env="TEST_PROVIDER_KEY",
            default_model="m",
        )
