import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from src.bcd_api.api.v1 import catalog
from src.bcd_api.schemas.notice_enrichment import (
    NoticeEnrichmentApplyRequest,
    NoticeEnrichmentApplyResponse,
    NoticeEnrichmentPreviewRequest,
    NoticeEnrichmentPreviewResponse,
)


def test_preview_search_options_default_to_current_combined_strategy_and_are_validated():
    request = NoticeEnrichmentPreviewRequest(record_ids=[7], fields=["publisher"])
    assert request.use_identifiers is True
    assert request.use_title_author is True
    assert request.minimum_match_score == 0.75

    with pytest.raises(ValidationError, match="at least one search method"):
        NoticeEnrichmentPreviewRequest(
            record_ids=[7],
            fields=["publisher"],
            use_identifiers=False,
            use_title_author=False,
        )

    with pytest.raises(ValidationError):
        NoticeEnrichmentPreviewRequest(
            record_ids=[7], fields=["publisher"], minimum_match_score=1.01
        )
    with pytest.raises(ValidationError):
        NoticeEnrichmentPreviewRequest(record_ids=[7], fields=["publisher"], providers=[])
    with pytest.raises(ValidationError, match="providers must be unique"):
        NoticeEnrichmentPreviewRequest(
            record_ids=[7], fields=["publisher"], providers=["bnf", "bnf"]
        )


def test_bulk_enrichment_schemas_reject_medium_type():
    with pytest.raises(ValidationError) as preview_error:
        NoticeEnrichmentPreviewRequest(record_ids=[7], fields=["medium_type"])
    assert any(issue["loc"] == ("fields", 0) for issue in preview_error.value.errors())

    with pytest.raises(ValidationError, match="preferred_fields must be included in fields"):
        NoticeEnrichmentPreviewRequest(
            record_ids=[7], fields=["publisher"], preferred_fields=["description"]
        )

    with pytest.raises(ValidationError) as apply_error:
        NoticeEnrichmentApplyRequest(fields=["medium_type"])
    assert any(issue["loc"] == ("fields", 0) for issue in apply_error.value.errors())


def test_bulk_cover_approval_requires_a_validated_selection_and_snapshot():
    with pytest.raises(ValidationError, match="validated cover selection"):
        NoticeEnrichmentApplyRequest(
            fields=["cover_image"],
            records=[
                {
                    "record_id": 7,
                    "candidate_id": "bnf:cover",
                    "values": {
                        "cover_image": {
                            "value": "https://openapi.bnf.fr/cover.jpg",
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

    with pytest.raises(ValidationError, match="current-value snapshot"):
        NoticeEnrichmentApplyRequest(
            fields=["cover_image"],
            records=[
                {
                    "record_id": 7,
                    "candidate_id": "bnf:cover",
                    "values": {
                        "cover_image": {
                            "value": "https://openapi.bnf.fr/cover.jpg",
                            "source": "bnf",
                            "identifier_type": "isbn",
                            "match_score": 1,
                            "apply_mode": "fill_missing",
                            "cover_selection": {
                                "source": "bnf",
                                "identifier_type": "isbn",
                                "identifier": "9782010000003",
                                "cover_url": "https://openapi.bnf.fr/cover.jpg",
                            },
                        }
                    },
                }
            ],
        )

    with pytest.raises(ValidationError, match="must match the selected cover URL"):
        NoticeEnrichmentApplyRequest(
            fields=["cover_image"],
            records=[
                {
                    "record_id": 7,
                    "candidate_id": "bnf:cover",
                    "values": {
                        "cover_image": {
                            "value": "https://openapi.bnf.fr/cover-a.jpg",
                            "expected_current": None,
                            "source": "bnf",
                            "identifier_type": "isbn",
                            "match_score": 1,
                            "apply_mode": "fill_missing",
                            "cover_selection": {
                                "source": "bnf",
                                "identifier_type": "isbn",
                                "identifier": "9782010000003",
                                "cover_url": "https://openapi.bnf.fr/cover-b.jpg",
                            },
                        }
                    },
                }
            ],
        )


@pytest.mark.asyncio
async def test_non_stream_notice_preview_has_a_global_deadline(monkeypatch):
    async def slow_preview(*_args, **_kwargs):
        await asyncio.sleep(1)

    monkeypatch.setattr(catalog.settings, "catalog_enrichment_preview_timeout_seconds", 0.001)
    monkeypatch.setattr(catalog.catalog_service, "preview_notice_enrichment", slow_preview)
    request = NoticeEnrichmentPreviewRequest(record_ids=[7], fields=["publisher"])

    with pytest.raises(HTTPException) as error:
        await catalog.preview_notice_enrichment_endpoint(request, db="session")

    assert error.value.status_code == 504


@pytest.mark.asyncio
async def test_catalog_notice_enrichment_preview_delegates_to_catalog_service(monkeypatch):
    expected = SimpleNamespace(requested_records=1, records=[])
    preview = AsyncMock(return_value=expected)
    monkeypatch.setattr(catalog.catalog_service, "preview_notice_enrichment", preview)
    request = NoticeEnrichmentPreviewRequest(
        record_ids=[7],
        fields=["publisher"],
        preferred_fields=[],
        providers=["google_books"],
        use_identifiers=False,
        use_title_author=True,
        minimum_match_score=0.85,
    )

    result = await catalog.preview_notice_enrichment_endpoint(request, db="session")

    assert result is expected
    preview.assert_awaited_once_with(
        "session",
        [7],
        ["publisher"],
        preferred_fields=[],
        providers=["google_books"],
        use_identifiers=False,
        use_title_author=True,
        minimum_match_score=0.85,
    )


@pytest.mark.asyncio
async def test_catalog_notice_enrichment_preview_streams_progress_and_result(monkeypatch):
    expected = NoticeEnrichmentPreviewResponse(
        requested_records=1,
        records=[
            {
                "record_id": 7,
                "title": "Book",
                "status": "found",
                "candidates": [
                    {
                        "candidate_id": "google_books:isbn:1",
                        "title": "Book",
                        "source": "google_books",
                        "cover_url": "https://books.google.com/books/content?id=google-volume",
                        "field_count": 0,
                    }
                ],
            }
        ],
    )

    async def preview(
        _db,
        _record_ids,
        _fields,
        progress_callback,
        preferred_fields,
        providers,
        use_identifiers,
        use_title_author,
        minimum_match_score,
    ):
        assert preferred_fields == ["description"]
        assert providers == ["bnf"]
        assert (use_identifiers, use_title_author, minimum_match_score) == (False, True, 0.85)
        progress_callback({"phase": "identifier", "provider": "bnf", "status": "searching"})
        return expected

    session = SimpleNamespace()
    monkeypatch.setattr(catalog.catalog_service, "preview_notice_enrichment", preview)
    request = NoticeEnrichmentPreviewRequest(
        record_ids=[7],
        fields=["publisher", "description"],
        preferred_fields=["description"],
        providers=["bnf"],
        use_identifiers=False,
        use_title_author=True,
        minimum_match_score=0.85,
    )

    response = await catalog.stream_notice_enrichment_preview_endpoint(request, db=session)
    chunks = [chunk async for chunk in response.body_iterator]
    body = "".join(chunk.decode() if isinstance(chunk, bytes) else chunk for chunk in chunks)

    assert response.media_type == "text/event-stream"
    assert body.index("event: progress") < body.index("event: result")
    assert '"provider": "bnf"' in body
    assert '"requested_records": 1' in body
    assert "https://books.google.com/books/content?id=google-volume" in body


@pytest.mark.asyncio
async def test_catalog_notice_enrichment_stream_does_not_expose_internal_error(monkeypatch):
    session = SimpleNamespace()

    async def fail_preview(*_args, **_kwargs):
        raise RuntimeError("secret database password")

    monkeypatch.setattr(catalog.catalog_service, "preview_notice_enrichment", fail_preview)
    request = NoticeEnrichmentPreviewRequest(record_ids=[7], fields=["publisher"])
    response = await catalog.stream_notice_enrichment_preview_endpoint(request, db=session)
    chunks = [chunk async for chunk in response.body_iterator]
    body = "".join(chunk.decode() if isinstance(chunk, bytes) else chunk for chunk in chunks)

    assert "Notice enrichment preview failed." in body
    assert "secret database password" not in body


@pytest.mark.asyncio
async def test_catalog_notice_enrichment_apply_delegates_to_catalog_service(monkeypatch):
    expected = NoticeEnrichmentApplyResponse(records_updated=1, fields_updated=1)
    apply = AsyncMock(return_value=expected)
    monkeypatch.setattr(catalog.catalog_service, "apply_notice_enrichment", apply)
    request = NoticeEnrichmentApplyRequest(
        fields=["publisher"],
        records=[
            {
                "record_id": 7,
                "candidate_id": "bnf:isbn:test",
                "values": {
                    "publisher": {
                        "value": "External",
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

    result = await catalog.apply_notice_enrichment_endpoint(request, db="session")

    assert result is expected
    apply.assert_awaited_once_with("session", request)
