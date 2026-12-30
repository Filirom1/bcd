"""Integration coverage for the Find a notice routing contract."""

import asyncio
import json
import threading
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.bcd_api.core.exceptions import ValidationError
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item
from src.bcd_api.models.system_settings import SystemSettings
from src.bcd_api.schemas.item import ItemCreate
from src.bcd_api.services.catalog import notice_lookup as notice_lookup_service
from src.bcd_api.services.catalog.commands import create_item
from src.bcd_api.services.catalog.notice_lookup import (
    external_sources_for,
    lookup_notice_source,
    search_local_notices,
    source_configuration,
)
from src.bcd_api.services.catalog.notice_lookup import (
    test_external_source as run_external_source_test,
)
from src.bcd_api.utils.catalog_input import classify_catalog_input


def _install_clients(monkeypatch, **clients):
    @asynccontextmanager
    async def use_client(source):
        yield clients[source]

    monkeypatch.setattr(notice_lookup_service, "use_catalog_client", use_client)


def _client(**methods):
    return SimpleNamespace(**methods)


def make_record(db, **values):
    record = BibliographicRecord(
        title=values.get("title", "Book"),
        isbn=values.get("isbn"),
        medium_type=values.get("medium_type", "Livre"),
        publisher=values.get("publisher"),
        publication_year=values.get("publication_year"),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def test_search_local_notice_does_not_call_external_sources(db_session, monkeypatch):
    """A matching local notice is returned before any provider is considered."""
    record = make_record(
        db_session,
        title="Wapiti",
        isbn="issn:0984-2314",
        medium_type="Périodique",
        publisher="Milan",
    )
    db_session.add_all(
        [
            Item(item_id="W-1", bibliographic_record_id=record.id, call_number="414"),
            Item(item_id="W-2", bibliographic_record_id=record.id, call_number="440"),
        ]
    )
    db_session.commit()
    external = Mock(side_effect=AssertionError("local lookup must not call a provider"))
    monkeypatch.setattr(notice_lookup_service, "use_catalog_client", external)

    items, total, classified = search_local_notices(db_session, "Wapiti")

    assert total == 1
    assert items[0]["notice_id"] == record.id
    assert items[0]["publisher"] == "Milan"
    assert items[0]["issues_present"] == ["414", "440"]
    assert classified.kind == "text"
    external.assert_not_called()


def test_unsupported_press_barcode_has_no_external_sources():
    classified = classify_catalog_input("3780237306003")

    assert classified.kind == "unsupported_barcode"
    assert classified.identifier_type is None
    assert external_sources_for(classified) == []


def test_free_text_routes_to_all_text_capable_providers():
    classified = classify_catalog_input("Le Petit Prince")

    assert classified.kind == "text"
    assert external_sources_for(classified) == ["bnf", "google_books", "sudoc", "wikidata"]
    assert classify_catalog_input(" ").raw == ""


def test_search_by_title_after_unsupported_barcode_finds_local_notice(db_session):
    make_record(db_session, title="Wapiti", isbn="issn:0984-2314", medium_type="Périodique")

    first, total, classified = search_local_notices(db_session, "3780237306003")
    results, title_total, title_classified = search_local_notices(db_session, "Wapiti")

    assert first == []
    assert total == 0
    assert classified.kind == "unsupported_barcode"
    assert title_total == 1
    assert results[0]["title"] == "Wapiti"
    assert title_classified.kind == "text"


def test_title_search_ignores_case_accents_spaces_and_hyphens(db_session):
    sorciere = make_record(db_session, title="La Sorcière")
    magazine = make_record(db_session, title="J-Magazine")

    without_accent, _, _ = search_local_notices(db_session, "sorciere")
    with_different_case, _, _ = search_local_notices(db_session, "SORCIÈRE")
    with_space, _, _ = search_local_notices(db_session, "j magazine")
    with_hyphen, _, _ = search_local_notices(db_session, "J-MAGAZINE")

    assert [item["notice_id"] for item in without_accent] == [sorciere.id]
    assert [item["notice_id"] for item in with_different_case] == [sorciere.id]
    assert [item["notice_id"] for item in with_space] == [magazine.id]
    assert [item["notice_id"] for item in with_hyphen] == [magazine.id]


def test_source_configuration_uses_shorter_default_timeouts(db_session):
    sources = source_configuration(db_session)

    assert {source["source"]: source["timeout"] for source in sources} == {
        "bnf": 2,
        "google_books": 2,
        "issn_portal": 5,
        "sudoc": 3,
        "wikidata": 5,
    }


@pytest.mark.asyncio
async def test_disabled_source_is_not_called(db_session, monkeypatch):
    settings = db_session.query(SystemSettings).first()
    settings.catalog_provider_settings = json.dumps({"bnf": {"enabled": False}})
    db_session.commit()
    provider = Mock(side_effect=AssertionError("disabled provider called"))
    monkeypatch.setattr(notice_lookup_service, "use_catalog_client", provider)

    result = await lookup_notice_source(db_session, "9782123456789", "bnf")

    assert result["status"] == "disabled"
    provider.assert_not_called()


@pytest.mark.asyncio
async def test_lookup_runs_local_db_search_in_threadpool(db_session, monkeypatch):
    make_record(db_session, title="Le Petit Prince", isbn="9782123456789")
    caller_thread = threading.current_thread()
    observed = []
    original = notice_lookup_service.search_local_notices

    def track_thread(*args, **kwargs):
        observed.append(threading.current_thread())
        return original(*args, **kwargs)

    monkeypatch.setattr(notice_lookup_service, "search_local_notices", track_thread)
    result = await lookup_notice_source(db_session, "9782123456789", "bnf")

    assert result["status"] == "local"
    assert observed and observed[0] is not caller_thread


@pytest.mark.asyncio
async def test_identifier_lookup_can_include_external_proposal_alongside_local_match(
    db_session, monkeypatch
):
    make_record(db_session, title="Local edition", isbn="9782123456789")
    provider = _client(
        search_by_isbn=AsyncMock(
            return_value={
                "title": "External edition",
                "isbn": "9782123456789",
            }
        )
    )
    _install_clients(monkeypatch, bnf=provider)

    result = await lookup_notice_source(
        db_session,
        "9782123456789",
        "bnf",
        include_external_on_local_match=True,
    )

    assert result["status"] == "found"
    assert result["data"]["title"] == "External edition"
    provider.search_by_isbn.assert_awaited_once_with("9782123456789", timeout=2)


@pytest.mark.asyncio
async def test_interactive_source_lookup_has_a_global_deadline(db_session, monkeypatch):
    settings = db_session.query(SystemSettings).first()
    settings.catalog_provider_settings = json.dumps({"bnf": {"timeout": 1}})
    db_session.commit()
    cancelled = asyncio.Event()

    async def slow_provider(*_args, **_kwargs):
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _install_clients(monkeypatch, bnf=_client(search_by_isbn=slow_provider))
    result = await lookup_notice_source(db_session, "9782123456789", "bnf")

    assert result["status"] == "error"
    assert "TimeoutError" in result["error"] or "deadline" in result["error"].lower()
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_source_timeout_setting_is_forwarded(db_session, monkeypatch):
    settings = db_session.query(SystemSettings).first()
    settings.catalog_provider_settings = json.dumps({"bnf": {"timeout": 11}})
    db_session.commit()
    provider = AsyncMock(return_value=None)
    _install_clients(monkeypatch, bnf=_client(search_by_isbn=provider))

    await lookup_notice_source(db_session, "9782123456789", "bnf")

    provider.assert_awaited_once_with("9782123456789", timeout=11)


@pytest.mark.asyncio
async def test_text_lookup_returns_candidates_from_requested_source(db_session, monkeypatch):
    candidates = [
        {"title": "Le Petit Prince", "cover_url": "https://books.example/cover.jpg"},
        {"title": "Le Petit Prince illustré"},
    ]
    provider = AsyncMock(return_value=candidates)
    _install_clients(monkeypatch, bnf=_client(search_by_text=provider))

    result = await lookup_notice_source(db_session, "Le Petit Prince", "bnf")

    assert result["status"] == "results"
    assert result["source"] == "bnf"
    assert result["total"] == 2
    assert result["items"][0]["cover_url"] == "https://books.example/cover.jpg"
    assert all(item["_source"] == "bnf" for item in result["items"])
    provider.assert_called_once_with("Le Petit Prince", timeout=2, limit=10)


@pytest.mark.parametrize("source", ["bnf", "google_books", "sudoc"])
@pytest.mark.asyncio
async def test_text_lookup_dispatches_to_each_external_provider(db_session, monkeypatch, source):
    candidate = {"title": "Le Petit Prince"}
    if source == "sudoc":
        candidate.update({"issn": "1163-7706", "medium_type": "Périodique"})
    provider = AsyncMock(return_value=[candidate])
    _install_clients(monkeypatch, **{source: _client(search_by_text=provider)})

    result = await lookup_notice_source(db_session, "Le Petit Prince", source)

    assert result["status"] == "results"
    assert result["items"][0]["_source"] == source
    if source == "sudoc":
        assert result["items"][0]["isbn"] == "issn:1163-7706"
        assert result["items"][0]["identifier_type"] == "issn"
    provider.assert_awaited_once_with(
        "Le Petit Prince", timeout={"bnf": 2, "google_books": 2, "sudoc": 3}[source], limit=10
    )


@pytest.mark.asyncio
async def test_text_lookup_returns_remote_candidates_even_when_local_match_exists(
    db_session, monkeypatch
):
    record = make_record(db_session, title="Le Petit Prince")
    provider = AsyncMock(return_value=[{"title": "Le Petit Prince nouvelle édition"}])
    _install_clients(monkeypatch, bnf=_client(search_by_text=provider))

    result = await lookup_notice_source(db_session, "Le Petit Prince", "bnf")
    local_items, local_total, _ = search_local_notices(db_session, "Le Petit Prince")

    assert local_total == 1
    assert local_items[0]["notice_id"] == record.id
    assert result["status"] == "results"
    assert result["items"][0]["title"] == "Le Petit Prince nouvelle édition"
    provider.assert_called_once_with("Le Petit Prince", timeout=2, limit=10)


@pytest.mark.asyncio
async def test_settings_test_button_calls_configured_source(db_session, monkeypatch):
    settings = db_session.query(SystemSettings).first()
    settings.catalog_provider_settings = json.dumps({"sudoc": {"timeout": 9}})
    db_session.commit()
    provider = AsyncMock(return_value={"title": "Wapiti"})
    _install_clients(monkeypatch, sudoc=_client(search_by_issn=provider))

    result = await run_external_source_test(db_session, "sudoc", "1163-7706")

    assert result["ok"] is True
    assert result["status"] == "reachable"
    provider.assert_awaited_once_with("1163-7706", timeout=9)


def test_periodical_item_requires_and_stores_explicit_issue_in_call_number(db_session):
    record = make_record(
        db_session, title="Wapiti", isbn="issn:0984-2314", medium_type="Périodique"
    )

    with pytest.raises(ValidationError):
        create_item(db_session, ItemCreate(item_id="BCD-1", bibliographic_record_id=record.id))

    item = create_item(
        db_session,
        ItemCreate(item_id="BCD-1", bibliographic_record_id=record.id, call_number="440"),
    )

    assert item.call_number == "440"
    assert item.item_id == "BCD-1"
