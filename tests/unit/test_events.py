from __future__ import annotations

import pytest

from amxfl.core.events import Event, EventBus, EventType


@pytest.mark.asyncio
async def test_event_bus_orders_handlers_and_supports_unsubscribe() -> None:
    bus = EventBus()
    seen: list[str] = []

    async def first(event: Event) -> None:
        seen.append("first")

    async def second(event: Event) -> None:
        seen.append("second")

    unsubscribe = bus.subscribe(EventType.TURN_RECEIVED, first)
    bus.subscribe(EventType.TURN_RECEIVED, second)
    event = Event(type=EventType.TURN_RECEIVED, source="test", session_id="s1", trace_id="tr1")
    report = await bus.publish(event)
    assert seen == ["first", "second"]
    assert report.delivered_count == 2
    assert report.failures == ()

    unsubscribe()
    seen.clear()
    report2 = await bus.publish(event)
    assert seen == ["second"]
    assert report2.delivered_count == 1


@pytest.mark.asyncio
async def test_event_bus_reports_handler_failures_explicitly() -> None:
    bus = EventBus()

    async def ok(event: Event) -> None:
        return None

    async def broken(event: Event) -> None:
        raise RuntimeError("handler failed")

    bus.subscribe(EventType.AGENT_FAILED, ok)
    bus.subscribe(EventType.AGENT_FAILED, broken)
    report = await bus.publish(
        Event(type=EventType.AGENT_FAILED, source="test", session_id="s1", trace_id="tr1")
    )
    assert report.delivered_count == 1
    assert len(report.failures) == 1
    assert report.failures[0].error_type == "RuntimeError"
    assert report.failures[0].message == "handler failed"
    assert report.failures[0].handler.endswith("broken")
