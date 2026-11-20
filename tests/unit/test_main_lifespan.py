"""FastAPI lifecycle tests for shared analytics resources."""

import pytest

from src.bcd_api import main


@pytest.mark.asyncio
async def test_lifespan_disposes_usage_analytics_engines_on_shutdown(monkeypatch):
    events = []

    async def fake_startup(_settings, _is_portable):
        events.append("startup")

    async def fake_stop_mdns():
        events.append("mdns")

    def fake_close_analytics_engines():
        events.append("analytics")

    monkeypatch.setattr(main, "run_startup_tasks", fake_startup)
    monkeypatch.setattr(main.mdns, "stop_mdns", fake_stop_mdns)
    monkeypatch.setattr(main, "close_usage_analytics_engines", fake_close_analytics_engines)

    async with main.lifespan(main.app):
        events.append("serving")

    assert events == ["startup", "serving", "mdns", "analytics"]
