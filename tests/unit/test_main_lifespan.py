"""FastAPI lifecycle tests for shared analytics resources."""

import pytest

from src.bcd_api import main


@pytest.mark.asyncio
async def test_lifespan_disposes_usage_analytics_engines_on_shutdown(monkeypatch):
    events = []

    async def fake_startup(_settings, _is_portable):
        events.append("startup")

    async def fake_start_clients():
        events.append("clients")

    async def fake_close_clients():
        events.append("close_clients")

    async def fake_stop_mdns():
        events.append("mdns")

    def fake_close_analytics_engines():
        events.append("analytics")

    monkeypatch.setattr(main, "run_startup_tasks", fake_startup)
    monkeypatch.setattr(main, "start_shared_clients", fake_start_clients)
    monkeypatch.setattr(main, "close_shared_clients", fake_close_clients)
    monkeypatch.setattr(main.mdns, "stop_mdns", fake_stop_mdns)
    monkeypatch.setattr(main, "close_usage_analytics_engines", fake_close_analytics_engines)

    async with main.lifespan(main.app):
        events.append("serving")

    assert events == ["startup", "clients", "serving", "close_clients", "mdns", "analytics"]


@pytest.mark.asyncio
async def test_lifespan_cleans_up_if_shared_client_startup_fails(monkeypatch):
    events = []

    async def fake_startup(_settings, _is_portable):
        events.append("startup")

    async def fail_start_clients():
        events.append("clients")
        raise RuntimeError("provider initialization failed")

    async def fake_close_clients():
        events.append("close_clients")

    async def fake_stop_mdns():
        events.append("mdns")

    def fake_close_analytics_engines():
        events.append("analytics")

    monkeypatch.setattr(main, "run_startup_tasks", fake_startup)
    monkeypatch.setattr(main, "start_shared_clients", fail_start_clients)
    monkeypatch.setattr(main, "close_shared_clients", fake_close_clients)
    monkeypatch.setattr(main.mdns, "stop_mdns", fake_stop_mdns)
    monkeypatch.setattr(main, "close_usage_analytics_engines", fake_close_analytics_engines)

    with pytest.raises(RuntimeError, match="provider initialization failed"):
        async with main.lifespan(main.app):
            pytest.fail("lifespan must not enter serving state")

    assert events == ["startup", "clients", "close_clients", "mdns", "analytics"]
