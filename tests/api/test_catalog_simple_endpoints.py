import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.bcd_api.api.v1 import catalog


def test_get_shelf_locations_returns_sorted_query_values():
    db = MagicMock()
    query = db.query.return_value
    query.filter.return_value.distinct.return_value.order_by.return_value.all.return_value = [
        ("A",),
        ("B",),
    ]
    assert catalog.get_shelf_locations(db) == {"locations": ["A", "B"]}


@pytest.mark.asyncio
async def test_manual_bibliographic_creation_runs_in_threadpool(monkeypatch):
    caller_thread = threading.current_thread()
    observed = []
    expected = SimpleNamespace(id=2, title="Manual")

    def create_sync(**_kwargs):
        observed.append(threading.current_thread())
        return expected

    monkeypatch.setattr(catalog.catalog_service, "create_bibliographic_record", create_sync)
    result = await catalog.create_bibliographic_record(
        SimpleNamespace(title="Manual", isbn=None), db=object()
    )

    assert result is expected
    assert observed and observed[0] is not caller_thread
