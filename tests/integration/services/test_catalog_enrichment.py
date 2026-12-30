"""Integration tests for identifier and title/author notice enrichment."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.system_settings import SystemSettings
from src.bcd_api.schemas.notice_enrichment import (
    NoticeEnrichmentApplyRequest,
    NoticeEnrichmentApprovedRecord,
    NoticeEnrichmentApprovedValue,
)
from src.bcd_api.services.catalog import enrichment

ISBN_13 = "9782010000003"
ISBN_10 = "2010000005"
ISBN_OTHER = "9780306406157"
ISSN = "1147-3371"


def _record(db, identifier, *, title="Local title", **values):
    record = BibliographicRecord(
        isbn=identifier,
        title=title,
        medium_type=values.pop("medium_type", "Livre"),
        **values,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def _install_sources(monkeypatch, clients, settings=None):
    @asynccontextmanager
    async def use_bulk_client(source):
        yield clients[source]

    monkeypatch.setattr(enrichment, "use_bulk_catalog_client", use_bulk_client)
    if settings is not None:
        configured = {
            source: settings.get(source, (False, provider.default_timeout))
            for source, provider in enrichment.CATALOG_PROVIDER_DEFINITIONS.items()
        }
        monkeypatch.setattr(enrichment, "source_settings", lambda _db, source: configured[source])


def _selected(preview_record):
    return next(
        candidate
        for candidate in preview_record.candidates
        if candidate.candidate_id == preview_record.selected_candidate_id
    )


def test_apply_schema_rejects_mixed_document_provenance_for_one_notice():
    with pytest.raises(ValidationError, match="one candidate document"):
        NoticeEnrichmentApprovedRecord(
            record_id=1,
            candidate_id="mixed",
            values={
                "publisher": NoticeEnrichmentApprovedValue(
                    value="Publisher",
                    expected_current=None,
                    source="bnf",
                    identifier_type="isbn",
                    match_score=1,
                    apply_mode="fill_missing",
                ),
                "description": NoticeEnrichmentApprovedValue(
                    value="Summary",
                    expected_current=None,
                    source="google_books",
                    identifier_type="title_author",
                    match_score=0.9,
                    apply_mode="fill_missing",
                ),
            },
        )


def test_isbn_matching_uses_all_format_level_isbns_and_keeps_the_matched_identifier():
    primary = "9780747568971"
    alternate = "9781582348261"
    notices = enrichment._map_notices_to_isbns(
        [{"isbn": primary, "isbns": [primary, alternate], "title": "Koha title"}],
        {alternate},
    )

    assert notices[alternate]["isbn"] == primary
    assert notices[alternate]["_matched_isbn"] == alternate
    assert enrichment._candidate_identifier(notices[alternate]) == alternate


def test_isbn10_and_isbn13_normalize_to_same_valid_key():
    assert enrichment._isbn13_key(ISBN_10) == ISBN_13
    assert enrichment._isbn13_key(ISBN_13) == ISBN_13
    assert enrichment._isbn13_key("2010000006") is None
    assert enrichment._valid_issn(ISSN)
    assert not enrichment._valid_issn("1147-3370")


def test_remote_cover_preview_rejects_non_http_and_credentialed_urls():
    assert enrichment._normalise_cover_url("javascript:alert(1)") is None
    assert enrichment._normalise_cover_url("data:image/png;base64,AAAA") is None
    assert enrichment._normalise_cover_url("https://user:pass@books.google.com/cover") is None


@pytest.mark.asyncio
async def test_bulk_enrichment_previews_cover_against_local_filename(db_session, monkeypatch):
    record = _record(db_session, f"isbn:{ISBN_13}", cover_image="local-cover.jpg")
    cover_url = "https://openapi.bnf.fr/couverture/image/cover"
    ark = "ark:/12148/cb123456789"
    bnf = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[
                {
                    "isbn": ISBN_13,
                    "title": "External title",
                    "ark": ark,
                }
            ]
        ),
        find_cover_by_ark=AsyncMock(return_value=cover_url),
        search_by_title_author=AsyncMock(side_effect=AssertionError("exact candidate has a cover")),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(side_effect=AssertionError("BnF exact candidate found")),
        search_by_title_author=AsyncMock(),
    )
    sudoc = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_issn=AsyncMock(),
        search_by_title_author=AsyncMock(),
    )
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(db_session, [record.id], ["cover_image"])

    result = preview.records[0]
    candidate = _selected(result)
    assert result.current_cover_image == "local-cover.jpg"
    assert str(candidate.cover_url) == cover_url
    assert candidate.fields["cover_image"].current == "local-cover.jpg"
    assert candidate.fields["cover_image"].proposed == cover_url
    bnf.find_cover_by_ark.assert_awaited_once_with(ark, timeout=2)


@pytest.mark.asyncio
async def test_title_author_candidate_exposes_cover_without_an_isbn(db_session, monkeypatch):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="Book title",
        authors='["Example, Author"]',
    )
    cover_url = "http://books.google.com/books/content?id=volume"
    bnf = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_title_author=AsyncMock(return_value=[]),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "Book title",
                    "authors": ["Example, Author"],
                    "cover_url": cover_url,
                }
            ]
        ),
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(db_session, [record.id], ["cover_image"])

    candidate = _selected(preview.records[0])
    assert candidate.source == "google_books"
    assert candidate.external_identifier is None
    assert candidate.fields["cover_image"].proposed == cover_url


@pytest.mark.asyncio
async def test_bnf_title_author_candidate_resolves_cover_from_notice_ark(db_session, monkeypatch):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="Book title",
        authors='["Example, Author"]',
    )
    cover_url = "https://openapi.bnf.fr/couverture/image/cover"
    ark = "ark:/12148/cb123456789"
    bnf = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "Book title",
                    "authors": ["Example, Author"],
                    "ark": ark,
                    "isbn": ISBN_13,
                }
            ]
        ),
        find_cover_by_ark=AsyncMock(return_value=cover_url),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(return_value=[]), search_by_title_author=AsyncMock(return_value=[])
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session, [record.id], ["cover_image"], use_identifiers=False
    )

    candidate = _selected(preview.records[0])
    assert str(candidate.cover_url) == cover_url
    assert candidate.fields["cover_image"].proposed == cover_url
    bnf.find_cover_by_ark.assert_awaited_once_with(ark, timeout=2)


@pytest.mark.asyncio
async def test_apply_revalidates_title_author_cover_when_candidate_has_no_isbn(
    db_session, monkeypatch, tmp_path
):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="Book title",
        authors='["Example, Author"]',
    )
    cover_url = "http://books.google.com/books/content?id=volume"
    saved_path = tmp_path / "title-author-cover.jpg"
    save_cover = AsyncMock(return_value=saved_path)
    monkeypatch.setattr(enrichment, "save_selected_enrichment_cover", save_cover)
    request = NoticeEnrichmentApplyRequest(
        fields=["cover_image"],
        records=[
            {
                "record_id": record.id,
                "candidate_id": "google:title-author",
                "values": {
                    "cover_image": {
                        "value": cover_url,
                        "expected_current": None,
                        "source": "google_books",
                        "identifier_type": "title_author",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                        "cover_selection": {
                            "source": "google_books",
                            "identifier_type": "title_author",
                            "cover_url": cover_url,
                        },
                    }
                },
            }
        ],
    )

    result = await enrichment.apply_notice_enrichment(db_session, request)
    db_session.refresh(record)

    save_cover.assert_awaited_once()
    assert save_cover.await_args.args[1:3] == ("Book title", "Example")
    assert save_cover.await_args.args[3].cover_url == cover_url
    assert record.cover_image == saved_path.name
    assert result.fields_updated == 1


@pytest.mark.asyncio
async def test_bulk_enrichment_hides_cover_selection_when_google_cover_source_is_disabled(
    db_session, monkeypatch
):
    record = _record(db_session, f"isbn:{ISBN_13}")
    settings = db_session.query(SystemSettings).filter_by(id=1).first()
    settings.cover_google_books_enabled = False
    db_session.commit()
    google = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[
                {
                    "isbn": ISBN_13,
                    "title": "External title",
                    "publisher": "External publisher",
                    "cover_url": "https://books.google.com/books/content?id=volume",
                }
            ]
        ),
        search_by_title_author=AsyncMock(side_effect=AssertionError("exact result has publisher")),
    )
    bnf = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_title_author=AsyncMock(),
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session, [record.id], ["publisher", "cover_image"]
    )

    candidate = _selected(preview.records[0])
    assert "publisher" in candidate.fields
    assert "cover_image" not in candidate.fields
    assert str(candidate.cover_url) == "https://books.google.com/books/content?id=volume"


@pytest.mark.asyncio
async def test_identifier_candidate_is_deduplicated_and_keeps_field_provenance(
    db_session, monkeypatch
):
    first = _record(db_session, f"isbn:{ISBN_13}", authors='["Existing Author"]')
    second = _record(db_session, f"isbn:{ISBN_13}")
    bnf = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[
                {
                    "isbn": ISBN_13,
                    "title": "External title",
                    "publisher": "External publisher",
                    "authors": ["External Author"],
                    "cover_url": (
                        "https://openapi.bnf.fr/couverture/image/image/recupererImage"
                        "?idArk=ark%3A%2F12148%2Fcb44216916w&couverture=1"
                    ),
                    "medium_type": "Livre",
                    "target_audience": "child",
                    "catalog_protocol": "z3950-intermarc",
                }
            ]
        ),
        search_by_title_author=AsyncMock(
            side_effect=AssertionError("all searchable values were found")
        ),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_title_author=AsyncMock(side_effect=AssertionError("no fallback needed")),
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session,
        [first.id, second.id],
        ["publisher", "authors"],
    )

    assert preview.requested_records == 2
    assert [entry.status for entry in preview.records] == ["found", "found"]
    assert len(preview.records[0].candidates) == 1
    first_candidate = _selected(preview.records[0])
    assert first_candidate.source == "bnf"
    assert first_candidate.catalog_protocol == "z3950-intermarc"
    assert (
        preview.model_dump(mode="json")["records"][0]["candidates"][0]["catalog_protocol"]
        == "z3950-intermarc"
    )
    assert first_candidate.fields["authors"].current == ["Existing Author"]
    assert first_candidate.fields["authors"].proposed == ["External Author"]
    assert first_candidate.fields["authors"].identifier_type == "isbn"
    assert first_candidate.fields["authors"].match_score == 1
    assert first_candidate.fields["publisher"].proposed == "External publisher"
    assert str(first_candidate.cover_url) == (
        "https://openapi.bnf.fr/couverture/image/image/recupererImage"
        "?idArk=ark%3A%2F12148%2Fcb44216916w&couverture=1"
    )
    assert "medium_type" not in first_candidate.fields
    assert "target_audience" not in first_candidate.fields
    assert "level" not in first_candidate.fields
    bnf.search_many.assert_awaited_once_with([ISBN_13], batch_size=1, timeout=2)
    google.search_many.assert_awaited_once_with([ISBN_13], batch_size=1, timeout=2)


@pytest.mark.asyncio
async def test_bnf_failure_does_not_block_google_isbn_search(db_session, monkeypatch):
    first = _record(db_session, f"isbn:{ISBN_13}")
    second = _record(db_session, f"isbn:{ISBN_OTHER}")
    bnf_sizes = []

    async def fail_bnf_batch(isbns, *, batch_size=None, timeout=None):
        bnf_sizes.append(len(isbns))
        raise RuntimeError("batch temporarily unavailable")

    google = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[
                {"isbn": ISBN_13, "title": "One", "publisher": "Publisher one"},
                {"isbn": ISBN_OTHER, "title": "Two", "publisher": "Publisher two"},
            ]
        ),
        search_by_title_author=AsyncMock(
            side_effect=AssertionError("identifier candidate is complete")
        ),
    )
    bnf = SimpleNamespace(search_many=fail_bnf_batch, search_by_title_author=AsyncMock())
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session, [first.id, second.id], ["publisher"]
    )

    assert bnf_sizes == [2]
    google.search_many.assert_awaited_once_with([ISBN_13, ISBN_OTHER], batch_size=2, timeout=2)
    first_candidate = _selected(preview.records[0])
    second_candidate = _selected(preview.records[1])
    assert first_candidate.fields["publisher"].proposed == "Publisher one"
    assert second_candidate.fields["publisher"].proposed == "Publisher two"
    assert all(
        candidate.source == "google_books"
        for row in preview.records
        for candidate in row.candidates
    )


@pytest.mark.asyncio
async def test_parallel_google_candidate_is_kept_when_bnf_returns_no_result(
    db_session, monkeypatch
):
    record = _record(db_session, f"isbn:{ISBN_13}")
    bnf = SimpleNamespace(
        search_many=AsyncMock(return_value=[]), search_by_title_author=AsyncMock()
    )
    google = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[
                {
                    "isbn": ISBN_13,
                    "title": "Google",
                    "description": "Description",
                    "cover_url": "https://books.google.com/books/content?id=google-volume",
                }
            ]
        ),
        search_by_title_author=AsyncMock(
            side_effect=AssertionError("identifier candidate is complete")
        ),
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    progress = []
    preview = await enrichment.preview_notice_enrichment(
        db_session,
        [record.id],
        ["description"],
        progress_callback=progress.append,
    )

    statuses = [(event["phase"], event["provider"], event["status"]) for event in progress]
    assert ("identifier", "bnf", "not_found") in statuses
    assert ("identifier", "google_books", "found") in statuses
    candidate = _selected(preview.records[0])
    assert candidate.source == "google_books"
    assert candidate.fields["description"].proposed == "Description"
    assert candidate.fields["description"].identifier_type == "isbn"
    assert str(candidate.cover_url) == "https://books.google.com/books/content?id=google-volume"
    google.search_many.assert_awaited_once()


@pytest.mark.asyncio
async def test_provider_failure_is_not_retried_by_title_author_fallback(db_session, monkeypatch):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="The Little Book",
        authors='["Doe, Jane"]',
    )
    bnf = SimpleNamespace(
        search_many=AsyncMock(side_effect=RuntimeError("BnF unavailable")),
        search_by_title_author=AsyncMock(
            side_effect=AssertionError("failed BnF must not be called again")
        ),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[{"isbn": ISBN_13, "title": "The Little Book", "publisher": "Google"}]
        ),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "The Little Book",
                    "authors": ["Doe, Jane"],
                    "description": "Google description",
                }
            ]
        ),
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    progress = []
    preview = await enrichment.preview_notice_enrichment(
        db_session, [record.id], ["publisher", "description"], progress_callback=progress.append
    )

    bnf_error = next(
        event
        for event in progress
        if event["phase"] == "identifier"
        and event["provider"] == "bnf"
        and event["status"] == "error"
    )
    assert bnf_error["error"] == "BnF unavailable"
    bnf.search_many.assert_awaited_once()
    bnf.search_by_title_author.assert_not_awaited()
    google.search_many.assert_awaited_once()
    google.search_by_title_author.assert_awaited_once()
    assert any(
        candidate.source == "google_books"
        and candidate.fields.get("description")
        and candidate.fields["description"].proposed == "Google description"
        for candidate in preview.records[0].candidates
    )
    assert preview.records[0].status == "found"
    assert preview.records[0].error is None


@pytest.mark.asyncio
async def test_preview_preserves_requested_order_when_some_records_are_missing(
    db_session, monkeypatch
):
    first = _record(db_session, f"isbn:{ISBN_13}", authors='["Doe, Jane"]')
    second = _record(db_session, f"isbn:{ISBN_OTHER}", authors='["Roe, John"]')
    bnf = SimpleNamespace(search_many=AsyncMock())
    google = SimpleNamespace(search_many=AsyncMock())
    sudoc = SimpleNamespace(search_by_issn=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (False, 2), "google_books": (False, 2), "sudoc": (False, 3)},
    )

    progress = []
    preview = await enrichment.preview_notice_enrichment(
        db_session,
        [999, second.id, 998, first.id],
        ["publisher"],
        progress_callback=progress.append,
    )

    assert [(event["provider"], event["status"]) for event in progress] == [
        (source, "disabled") for source in enrichment._providers_for_identifier("isbn")
    ]
    assert [record.record_id for record in preview.records] == [999, second.id, 998, first.id]
    assert [record.status for record in preview.records] == [
        "missing_record",
        "disabled",
        "missing_record",
        "disabled",
    ]


@pytest.mark.asyncio
async def test_issn_candidate_uses_sudoc_and_exact_identifier_provenance(db_session, monkeypatch):
    record = _record(db_session, f"issn:{ISSN}", medium_type="")
    bnf = SimpleNamespace(search_many=AsyncMock(), search_by_title_author=AsyncMock())
    google = SimpleNamespace(search_many=AsyncMock(), search_by_title_author=AsyncMock())
    sudoc = SimpleNamespace(
        search_by_issn=AsyncMock(
            return_value={
                "issn": ISSN,
                "title": "Magazine",
                "publisher": "SUDOC",
                "catalog_protocol": "z3950-sudoc",
            }
        ),
        search_by_title_author=AsyncMock(
            side_effect=AssertionError("identifier candidate is complete")
        ),
    )
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(db_session, [record.id], ["publisher"])

    candidate = _selected(preview.records[0])
    assert candidate.source == "sudoc"
    assert candidate.catalog_protocol == "z3950-sudoc"
    assert candidate.fields["publisher"].identifier_type == "issn"
    assert "medium_type" not in candidate.fields
    google.search_many.assert_not_awaited()
    bnf.search_many.assert_not_awaited()

    sudoc.search_by_issn.return_value = {"issn": "0317-8471", "title": "Wrong periodical"}
    mismatched = await enrichment.preview_notice_enrichment(db_session, [record.id], ["publisher"])
    assert mismatched.records[0].status == "no_author"


@pytest.mark.asyncio
async def test_title_author_fallback_ranks_one_whole_document_and_keeps_provenance(
    db_session, monkeypatch
):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="The Little Book",
        authors='["Doe, Jane"]',
    )
    started_sources = set()
    both_sources_started = asyncio.Event()

    async def bnf_identifier_lookup(*_args, **_kwargs):
        assert not db_session.in_transaction()
        return [{"isbn": ISBN_13, "title": "The Little Book", "publisher": "ID publisher"}]

    async def bnf_title_author_lookup(*_args, **_kwargs):
        started_sources.add("bnf")
        if len(started_sources) == 2:
            both_sources_started.set()
        await asyncio.wait_for(both_sources_started.wait(), timeout=0.2)
        return [
            {
                "title": "The Little Book",
                "authors": ["Doe, Jane"],
                "description": "BnF description",
                "keywords": ["BnF keyword"],
            }
        ]

    bnf = SimpleNamespace(
        search_many=AsyncMock(side_effect=bnf_identifier_lookup),
        search_by_title_author=AsyncMock(side_effect=bnf_title_author_lookup),
    )

    async def google_title_author_lookup(*_args, **_kwargs):
        started_sources.add("google_books")
        if len(started_sources) == 2:
            both_sources_started.set()
        await asyncio.wait_for(both_sources_started.wait(), timeout=0.2)
        return [
            {
                "isbn": "9781111111113",
                "title": "The Little Book",
                "authors": ["Doe, Jane"],
                "description": "Google description",
                "keywords": ["Books"],
                "publisher": "Google publisher",
            }
        ]

    google = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_title_author=AsyncMock(side_effect=google_title_author_lookup),
    )
    sudoc = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_issn=AsyncMock(),
        search_by_title_author=AsyncMock(),
    )
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session, [record.id], ["publisher", "description", "keywords"]
    )

    row = preview.records[0]
    assert started_sources == {"bnf", "google_books"}
    assert len(row.candidates) == 3
    selected = _selected(row)
    # Equal high scores are resolved by the number of requested fields provided.
    assert selected.source == "google_books"
    assert selected.field_count == 3
    assert selected.fields["description"].identifier_type == "title_author"
    assert selected.fields["description"].match_score == 1
    assert selected.fields["description"].proposed == "Google description"
    assert all(field.source == selected.source for field in selected.fields.values())


@pytest.mark.asyncio
async def test_preferred_fields_choose_the_best_candidate_that_supplies_them(
    db_session, monkeypatch
):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="The Local Book",
        authors='["Doe, Jane"]',
    )
    bnf = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[{"isbn": ISBN_13, "title": "The Local Book", "publisher": "Exact"}]
        ),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "The Local Book",
                    "authors": ["Doe, Jane"],
                    "publisher": "BnF title match",
                    "keywords": ["fiction"],
                }
            ]
        ),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "The Local Book",
                    "authors": ["Doe, Jane"],
                    "description": "Google description",
                }
            ]
        ),
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )
    fields = ["publisher", "description", "keywords"]

    default_preview = await enrichment.preview_notice_enrichment(db_session, [record.id], fields)
    preferred_preview = await enrichment.preview_notice_enrichment(
        db_session, [record.id], fields, preferred_fields=["description"]
    )

    default_candidate = _selected(default_preview.records[0])
    preferred_candidate = _selected(preferred_preview.records[0])
    assert default_candidate.source == "bnf"
    assert "description" not in default_candidate.fields
    assert preferred_candidate.source == "google_books"
    assert preferred_candidate.fields["description"].proposed == "Google description"
    assert set(preferred_candidate.fields) == {"description"}


@pytest.mark.asyncio
async def test_title_author_mode_can_be_used_alone_with_a_configurable_threshold(
    db_session, monkeypatch
):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="The Local Book",
        authors='["Doe, Jane"]',
    )
    bnf = SimpleNamespace(
        search_many=AsyncMock(),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "The Local Book",
                    "authors": ["Doe, Jane"],
                    "publisher": "BnF title match",
                }
            ]
        ),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(), search_by_title_author=AsyncMock(return_value=[])
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )
    monkeypatch.setattr(enrichment, "_candidate_score", lambda *_args: 0.8)

    accepted = await enrichment.preview_notice_enrichment(
        db_session,
        [record.id],
        ["publisher"],
        use_identifiers=False,
        use_title_author=True,
        minimum_match_score=0.75,
    )
    rejected = await enrichment.preview_notice_enrichment(
        db_session,
        [record.id],
        ["publisher"],
        use_identifiers=False,
        use_title_author=True,
        minimum_match_score=0.85,
    )

    bnf.search_many.assert_not_awaited()
    google.search_many.assert_not_awaited()
    assert _selected(accepted.records[0]).fields["publisher"].match_score == 0.8
    assert rejected.records[0].status == "low_confidence"
    assert rejected.records[0].candidates == []


@pytest.mark.asyncio
async def test_identifier_only_mode_skips_title_author_fallback(db_session, monkeypatch):
    record = _record(db_session, f"isbn:{ISBN_13}", title="The Local Book")
    bnf = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[{"isbn": ISBN_13, "title": "The Local Book", "publisher": "Exact"}]
        ),
        search_by_title_author=AsyncMock(),
    )
    google = SimpleNamespace(search_many=AsyncMock(), search_by_title_author=AsyncMock())
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session,
        [record.id],
        ["publisher"],
        use_identifiers=True,
        use_title_author=False,
    )

    assert _selected(preview.records[0]).fields["publisher"].identifier_type == "isbn"
    bnf.search_by_title_author.assert_not_awaited()
    google.search_many.assert_awaited_once()
    google.search_by_title_author.assert_not_awaited()
    sudoc.search_by_title_author.assert_not_awaited()


@pytest.mark.asyncio
async def test_isbn_providers_search_in_parallel_and_rank_preferred_candidate(
    db_session, monkeypatch
):
    record = _record(db_session, f"isbn:{ISBN_13}", title="The Local Book")
    started_sources = set()
    both_sources_started = asyncio.Event()

    async def wait_for_other_source(source, result):
        started_sources.add(source)
        if len(started_sources) == 2:
            both_sources_started.set()
        await asyncio.wait_for(both_sources_started.wait(), timeout=1)
        return [result]

    async def search_bnf(*_args, **_kwargs):
        return await wait_for_other_source(
            "bnf", {"isbn": ISBN_13, "title": "The Local Book", "publisher": "BnF publisher"}
        )

    async def search_google(*_args, **_kwargs):
        return await wait_for_other_source(
            "google_books",
            {
                "isbn": ISBN_13,
                "title": "The Local Book",
                "publisher": "Google publisher",
                "description": "Google description",
            },
        )

    bnf = SimpleNamespace(
        search_many=AsyncMock(side_effect=search_bnf), search_by_title_author=AsyncMock()
    )
    google = SimpleNamespace(
        search_many=AsyncMock(side_effect=search_google), search_by_title_author=AsyncMock()
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session,
        [record.id],
        ["publisher", "description"],
        preferred_fields=["description"],
        use_identifiers=True,
        use_title_author=False,
    )

    google.search_many.assert_awaited_once()
    assert started_sources == {"bnf", "google_books"}
    assert {candidate.source for candidate in preview.records[0].candidates} == {
        "bnf",
        "google_books",
    }
    selected = _selected(preview.records[0])
    assert selected.source == "google_books"
    assert selected.fields["description"].proposed == "Google description"


@pytest.mark.asyncio
async def test_selected_provider_limits_exact_and_title_author_searches(db_session, monkeypatch):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="The Local Book",
        authors='["Doe, Jane"]',
    )
    bnf = SimpleNamespace(
        search_many=AsyncMock(side_effect=AssertionError("unselected BnF must not run")),
        search_by_title_author=AsyncMock(side_effect=AssertionError("unselected BnF must not run")),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[
                {
                    "isbn": ISBN_13,
                    "title": "The Local Book",
                    "publisher": "Google publisher",
                }
            ]
        ),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "The Local Book",
                    "authors": ["Doe, Jane"],
                    "description": "Google description",
                }
            ]
        ),
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session,
        [record.id],
        ["publisher", "description"],
        providers=["google_books"],
    )

    bnf.search_many.assert_not_awaited()
    bnf.search_by_title_author.assert_not_awaited()
    google.search_many.assert_awaited_once()
    google.search_by_title_author.assert_awaited_once()
    assert {candidate.source for candidate in preview.records[0].candidates} == {"google_books"}


@pytest.mark.asyncio
async def test_google_isbn_provider_runs_even_when_bnf_has_preferred_field(db_session, monkeypatch):
    record = _record(db_session, f"isbn:{ISBN_13}", title="The Local Book")
    bnf = SimpleNamespace(
        search_many=AsyncMock(
            return_value=[
                {
                    "isbn": ISBN_13,
                    "title": "The Local Book",
                    "description": "BnF description",
                }
            ]
        ),
        search_by_title_author=AsyncMock(),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(return_value=[]), search_by_title_author=AsyncMock()
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(
        db_session,
        [record.id],
        ["description"],
        preferred_fields=["description"],
        use_identifiers=True,
        use_title_author=False,
    )

    google.search_many.assert_awaited_once()
    assert _selected(preview.records[0]).source == "bnf"


@pytest.mark.asyncio
async def test_title_author_low_score_is_not_proposed(db_session, monkeypatch):
    record = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="The Local Book",
        authors='["Doe, Jane"]',
    )
    bnf = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "The Local Book",
                    "authors": ["Other Person"],
                    "description": "Wrong",
                }
            ]
        ),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_title_author=AsyncMock(return_value=[]),
    )
    sudoc = SimpleNamespace(
        search_many=AsyncMock(return_value=[]),
        search_by_issn=AsyncMock(),
        search_by_title_author=AsyncMock(),
    )
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(db_session, [record.id], ["description"])

    assert preview.records[0].status == "low_confidence"
    assert preview.records[0].candidates == []


@pytest.mark.asyncio
async def test_title_author_search_requires_a_local_author_and_high_score(db_session, monkeypatch):
    record = _record(db_session, f"isbn:{ISBN_13}", title="Book without author")
    bnf = SimpleNamespace(
        search_many=AsyncMock(return_value=[]), search_by_title_author=AsyncMock()
    )
    google = SimpleNamespace(
        search_many=AsyncMock(return_value=[]), search_by_title_author=AsyncMock()
    )
    sudoc = SimpleNamespace(search_by_issn=AsyncMock(), search_by_title_author=AsyncMock())
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(db_session, [record.id], ["description"])
    assert preview.records[0].status == "no_author"
    bnf.search_by_title_author.assert_not_awaited()
    google.search_by_title_author.assert_not_awaited()


@pytest.mark.asyncio
async def test_provider_errors_are_reported_and_disabled_sources_are_not_called(
    db_session, monkeypatch
):
    record = _record(db_session, f"issn:{ISSN}", medium_type="Périodique", authors='["Doe, Jane"]')
    bnf = SimpleNamespace(search_many=AsyncMock())
    google = SimpleNamespace(search_many=AsyncMock())
    sudoc = SimpleNamespace(
        search_by_issn=AsyncMock(side_effect=RuntimeError("SUDOC offline")),
        search_by_title_author=AsyncMock(return_value=[]),
    )
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (False, 2), "google_books": (False, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(db_session, [record.id], ["publisher"])
    assert preview.records[0].status == "error"
    assert "SUDOC offline" in preview.records[0].error

    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (False, 2), "google_books": (False, 2), "sudoc": (False, 3)},
    )
    disabled = await enrichment.preview_notice_enrichment(db_session, [record.id], ["publisher"])
    assert disabled.records[0].status == "disabled"
    sudoc.search_by_issn.assert_awaited_once()


@pytest.mark.asyncio
async def test_apply_honors_fill_and_overwrite_modes_and_preserves_provenance(db_session):
    record = _record(db_session, f"isbn:{ISBN_13}", publisher="Local publisher")
    record.updated_at = datetime(2000, 1, 1)
    db_session.commit()
    request = NoticeEnrichmentApplyRequest(
        fields=["publisher", "description", "authors"],
        records=[
            NoticeEnrichmentApprovedRecord(
                record_id=record.id,
                candidate_id="bnf:isbn:test",
                values={
                    "publisher": {
                        "value": "External publisher",
                        "expected_current": "Local publisher",
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    },
                    "description": {
                        "value": "External summary",
                        "expected_current": None,
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    },
                    "authors": {
                        "value": ["Author, Example"],
                        "expected_current": [],
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    },
                },
            )
        ],
    )

    result = await enrichment.apply_notice_enrichment(db_session, request)
    db_session.refresh(record)

    assert result.records_updated == 1
    assert result.fields_updated == 2
    assert result.fields_skipped_changed == 0
    assert result.fields_skipped_existing == 1
    assert result.records_not_found == 0
    assert record.publisher == "Local publisher"
    assert record.description == "External summary"
    assert record.authors == '["Author, Example"]'
    assert record.updated_at.year > 2000
    assert db_session.execute(
        text("SELECT 1 FROM catalog_search_fts WHERE catalog_search_fts MATCH :query"),
        {"query": '"External summary"'},
    ).first()

    overwrite = NoticeEnrichmentApplyRequest(
        fields=["publisher"],
        records=[
            NoticeEnrichmentApprovedRecord(
                record_id=record.id,
                candidate_id="google_books:title_author:test",
                values={
                    "publisher": {
                        "value": "Google publisher",
                        "expected_current": "Local publisher",
                        "source": "google_books",
                        "identifier_type": "title_author",
                        "match_score": 0.9,
                        "apply_mode": "overwrite",
                    }
                },
            )
        ],
    )
    result = await enrichment.apply_notice_enrichment(db_session, overwrite)
    db_session.refresh(record)
    assert result.fields_updated == 1
    assert record.publisher == "Google publisher"


@pytest.mark.asyncio
async def test_cover_download_failure_keeps_cover_but_applies_other_approved_fields(
    db_session, monkeypatch, tmp_path
):
    successful = _record(db_session, f"isbn:{ISBN_13}", title="Successful", publisher=None)
    failed = _record(
        db_session,
        f"isbn:{ISBN_13}",
        title="Failed cover",
        publisher=None,
        cover_image="existing-cover.jpg",
    )
    cover_url = "https://books.google.com/books/content?id=volume"
    downloaded_file = tmp_path / "saved-cover.jpg"

    async def save_cover(record_id, record_isbn, selection, provider_settings):
        assert record_isbn == f"isbn:{ISBN_13}"
        assert selection.cover_url == cover_url
        assert provider_settings["cover_google_books_enabled"] is True
        if record_id == failed.id:
            raise OSError("provider download failed")
        downloaded_file.write_bytes(b"validated local image")
        return downloaded_file

    monkeypatch.setattr(enrichment, "save_selected_cover", save_cover)

    def approved_values(expected_cover, apply_mode):
        return {
            "publisher": {
                "value": "Approved publisher",
                "expected_current": None,
                "source": "google_books",
                "identifier_type": "isbn",
                "match_score": 1,
                "apply_mode": "fill_missing",
            },
            "cover_image": {
                "value": cover_url,
                "expected_current": expected_cover,
                "source": "google_books",
                "identifier_type": "isbn",
                "match_score": 1,
                "apply_mode": apply_mode,
                "cover_selection": {
                    "source": "google_books",
                    "identifier_type": "isbn",
                    "identifier": ISBN_13,
                    "cover_url": cover_url,
                },
            },
        }

    request = NoticeEnrichmentApplyRequest(
        fields=["publisher", "cover_image"],
        records=[
            {
                "record_id": successful.id,
                "candidate_id": "google:successful",
                "values": approved_values(None, "fill_missing"),
            },
            {
                "record_id": failed.id,
                "candidate_id": "google:failed",
                "values": approved_values("existing-cover.jpg", "overwrite"),
            },
        ],
    )

    result = await enrichment.apply_notice_enrichment(db_session, request)
    db_session.refresh(successful)
    db_session.refresh(failed)

    assert successful.cover_image == downloaded_file.name
    assert successful.publisher == "Approved publisher"
    assert failed.cover_image == "existing-cover.jpg"
    assert failed.publisher == "Approved publisher"
    assert downloaded_file.exists()
    assert result.fields_updated == 3
    assert [(item.record_id, item.field, item.reason) for item in result.rejected] == [
        (failed.id, "cover_image", "cover_download_failed")
    ]
    applied_cover = next(
        item.values["cover_image"] for item in result.applied if item.record_id == successful.id
    )
    assert applied_cover == downloaded_file.name
    assert cover_url not in {successful.cover_image, failed.cover_image}


@pytest.mark.asyncio
async def test_cover_snapshot_change_skips_download_but_applies_other_fields(
    db_session, monkeypatch
):
    record = _record(db_session, f"isbn:{ISBN_13}", cover_image="newer-cover.jpg", publisher=None)
    save_cover = AsyncMock(side_effect=AssertionError("stale cover must not be downloaded"))
    monkeypatch.setattr(enrichment, "save_selected_cover", save_cover)
    cover_url = "https://books.google.com/books/content?id=volume"
    request = NoticeEnrichmentApplyRequest(
        fields=["publisher", "cover_image"],
        records=[
            {
                "record_id": record.id,
                "candidate_id": "google:stale",
                "values": {
                    "publisher": {
                        "value": "Approved publisher",
                        "expected_current": None,
                        "source": "google_books",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    },
                    "cover_image": {
                        "value": cover_url,
                        "expected_current": "older-cover.jpg",
                        "source": "google_books",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "overwrite",
                        "cover_selection": {
                            "source": "google_books",
                            "identifier_type": "isbn",
                            "identifier": ISBN_13,
                            "cover_url": cover_url,
                        },
                    },
                },
            }
        ],
    )

    result = await enrichment.apply_notice_enrichment(db_session, request)
    db_session.refresh(record)

    save_cover.assert_not_awaited()
    assert record.cover_image == "newer-cover.jpg"
    assert record.publisher == "Approved publisher"
    assert result.fields_skipped_changed == 1
    assert result.fields_updated == 1


@pytest.mark.asyncio
async def test_cover_fill_missing_preserves_an_existing_cover_without_downloading(
    db_session, monkeypatch
):
    record = _record(
        db_session, f"isbn:{ISBN_13}", cover_image="existing-cover.jpg", publisher=None
    )
    save_cover = AsyncMock(
        side_effect=AssertionError("fill-missing must not replace an existing cover")
    )
    monkeypatch.setattr(enrichment, "save_selected_cover", save_cover)
    cover_url = "https://books.google.com/books/content?id=volume"
    request = NoticeEnrichmentApplyRequest(
        fields=["publisher", "cover_image"],
        records=[
            {
                "record_id": record.id,
                "candidate_id": "google:fill-only",
                "values": {
                    "publisher": {
                        "value": "Approved publisher",
                        "expected_current": None,
                        "source": "google_books",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    },
                    "cover_image": {
                        "value": cover_url,
                        "expected_current": "existing-cover.jpg",
                        "source": "google_books",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                        "cover_selection": {
                            "source": "google_books",
                            "identifier_type": "isbn",
                            "identifier": ISBN_13,
                            "cover_url": cover_url,
                        },
                    },
                },
            }
        ],
    )

    result = await enrichment.apply_notice_enrichment(db_session, request)
    db_session.refresh(record)

    save_cover.assert_not_awaited()
    assert record.cover_image == "existing-cover.jpg"
    assert record.publisher == "Approved publisher"
    assert result.fields_skipped_existing == 1
    assert result.fields_updated == 1


@pytest.mark.asyncio
async def test_changed_field_accounting_counts_fields_and_distinct_records(db_session):
    record = _record(
        db_session, f"isbn:{ISBN_13}", publisher="Local publisher", description="Local summary"
    )
    request = NoticeEnrichmentApplyRequest(
        fields=["publisher", "description"],
        records=[
            {
                "record_id": record.id,
                "candidate_id": "bnf:isbn:test",
                "values": {
                    field: {
                        "value": f"External {field}",
                        "expected_current": "Preview value",
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "overwrite",
                    }
                    for field in ("publisher", "description")
                },
            }
        ],
    )

    result = await enrichment.apply_notice_enrichment(db_session, request)

    assert result.fields_skipped_changed == 2
    assert result.records_skipped_changed == 1
    assert result.records_updated == 0
    assert record.publisher == "Local publisher"
    assert record.description == "Local summary"


@pytest.mark.asyncio
async def test_legacy_apply_requests_only_fill_empty_fields_without_snapshots(db_session):
    empty_record = _record(db_session, f"isbn:{ISBN_13}")
    existing_record = _record(db_session, f"isbn:{ISBN_OTHER}", publisher="Local publisher")

    legacy_fill = NoticeEnrichmentApplyRequest(
        fields=["publisher"],
        records=[
            {
                "record_id": record.id,
                "candidate_id": "bnf:isbn:legacy",
                "values": {
                    "publisher": {
                        "value": "External publisher",
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    }
                },
            }
            for record in (empty_record, existing_record)
        ],
    )

    result = await enrichment.apply_notice_enrichment(db_session, legacy_fill)

    assert result.records_updated == 1
    assert result.fields_updated == 1
    assert result.fields_skipped_changed == 0
    assert result.fields_skipped_existing == 1
    assert result.records_skipped_changed == 0
    assert empty_record.publisher == "External publisher"
    assert existing_record.publisher == "Local publisher"

    legacy_overwrite = NoticeEnrichmentApplyRequest(
        fields=["publisher"],
        records=[
            {
                "record_id": existing_record.id,
                "candidate_id": "bnf:isbn:legacy",
                "values": {
                    "publisher": {
                        "value": "Unsafe replacement",
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "overwrite",
                    }
                },
            }
        ],
    )
    result = await enrichment.apply_notice_enrichment(db_session, legacy_overwrite)
    db_session.refresh(existing_record)

    assert result.fields_updated == 0
    assert result.rejected[0].reason == "missing_snapshot"
    assert existing_record.publisher == "Local publisher"


@pytest.mark.asyncio
@pytest.mark.asyncio
async def test_preview_enforces_fixed_lot_size_without_writing(db_session):
    record = _record(db_session, f"isbn:{ISBN_13}")
    oversized_ids = [record.id, *range(record.id + 1, record.id + 11)]

    with pytest.raises(ValueError, match="fixed limit of 10"):
        await enrichment.preview_notice_enrichment(db_session, oversized_ids, ["publisher"])

    db_session.refresh(record)
    assert record.publisher is None


@pytest.mark.asyncio
async def test_invalid_identifier_can_use_title_author_fallback(db_session, monkeypatch):
    record = _record(
        db_session,
        "legacy identifier",
        title="The Local Book",
        authors='["Doe, Jane"]',
    )
    bnf = SimpleNamespace(
        search_many=AsyncMock(),
        search_by_title_author=AsyncMock(
            return_value=[
                {
                    "title": "The Local Book",
                    "authors": ["Doe, Jane"],
                    "publisher": "BnF Publisher",
                }
            ]
        ),
    )
    google = SimpleNamespace(
        search_many=AsyncMock(), search_by_title_author=AsyncMock(return_value=[])
    )
    sudoc = SimpleNamespace(
        search_by_issn=AsyncMock(), search_by_title_author=AsyncMock(return_value=[])
    )
    _install_sources(
        monkeypatch,
        {"bnf": bnf, "google_books": google, "sudoc": sudoc},
        {"bnf": (True, 2), "google_books": (True, 2), "sudoc": (True, 3)},
    )

    preview = await enrichment.preview_notice_enrichment(db_session, [record.id], ["publisher"])

    assert preview.records[0].status == "found"
    assert _selected(preview.records[0]).fields["publisher"].proposed == "BnF Publisher"
    bnf.search_by_title_author.assert_awaited_once()


def test_external_candidate_values_are_normalized_and_identifiers_are_strict(db_session):
    record = _record(db_session, f"isbn:{ISBN_13}")
    base = {
        "record_id": record.id,
        "title": record.title,
        "identifier": record.isbn,
        "authors": [],
        "values": {"publisher": None, "publication_year": None, "page_count": None},
    }
    candidate = enrichment._build_candidate(
        base,
        {"title": "External", "publisher": "Publisher", "publication_year": "2200"},
        "bnf",
        "isbn",
        1,
        ["publisher", "publication_year", "page_count"],
        0,
    )

    assert candidate is not None
    assert candidate.publication_year is None
    assert "publication_year" not in candidate.fields
    assert enrichment._normalise_external_value("page_count", 0) is None
    assert enrichment._isbn13_key("1234567890128") is None
    assert enrichment._issn_key("ISSN 1147 - 3371") == "11473371"


def test_apply_schema_reports_invalid_fields_without_a_misleading_cross_field_error():
    with pytest.raises(ValidationError) as error:
        NoticeEnrichmentApplyRequest(
            fields=["level"],
            records=[
                {
                    "record_id": 1,
                    "candidate_id": "bnf:exact:test",
                    "values": {
                        "publisher": {
                            "value": "Publisher",
                            "expected_current": None,
                            "source": "bnf",
                            "identifier_type": "isbn",
                            "match_score": 1,
                            "apply_mode": "fill_missing",
                        }
                    },
                }
            ],
        )

    assert any(item["loc"] == ("fields", 0) for item in error.value.errors())
    assert all("record values must be included" not in item["msg"] for item in error.value.errors())


@pytest.mark.asyncio
async def test_apply_reports_missing_changed_and_invalid_fields_without_overwriting(db_session):
    record = _record(db_session, f"isbn:{ISBN_13}", publisher="New local publisher")
    request = NoticeEnrichmentApplyRequest(
        fields=["publisher", "page_count"],
        records=[
            {
                "record_id": record.id,
                "candidate_id": "bnf:exact:test",
                "values": {
                    "publisher": {
                        "value": "External publisher",
                        "expected_current": "Old preview publisher",
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "overwrite",
                    },
                    "page_count": {
                        "value": 0,
                        "expected_current": None,
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    },
                },
            },
            {
                "record_id": 999999,
                "candidate_id": "bnf:missing:test",
                "values": {
                    "publisher": {
                        "value": "External publisher",
                        "expected_current": None,
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    }
                },
            },
        ],
    )

    result = await enrichment.apply_notice_enrichment(db_session, request)
    db_session.refresh(record)

    assert result.records_not_found == 1
    assert result.fields_skipped_changed == 1
    assert result.records_skipped_changed == 1
    assert result.fields_updated == 0
    assert [item.model_dump() for item in result.rejected] == [
        {"record_id": record.id, "field": "page_count", "reason": "invalid_value"}
    ]
    assert record.publisher == "New local publisher"
    assert record.page_count is None
