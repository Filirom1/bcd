"""Offline tests for the standalone BnF Z39.50/YAZ proof of concept."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.poc_bnf_z3950 import (
    AsyncBNFZ3950Client,
    BNFZ3950Error,
    _isbn_query,
    _iter_iso2709_records,
    _map_iso2709_record,
    _pqf_term,
    _title_author_query,
    _title_query,
)
from tests.unit.services.isbn_fixtures import valid_isbn13


@pytest.fixture(autouse=True)
def inline_mocked_yaz_pages(monkeypatch):
    """Keep subprocess-offload tests deterministic without creating executor threads."""

    async def run_inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr("scripts.poc_bnf_z3950.asyncio.to_thread", run_inline)


def _make_iso2709_record(fields: list[tuple[str, bytes]]) -> bytes:
    directory = bytearray()
    field_data = bytearray()
    for tag, content in fields:
        raw = content + b"\x1e"
        directory.extend(
            tag.encode("ascii") + f"{len(raw):04d}{len(field_data):05d}".encode("ascii")
        )
        field_data.extend(raw)
    directory.append(0x1E)
    base_address = 24 + len(directory)
    leader = bytearray(b"00000nam a2200000   4500")
    assert len(leader) == 24
    record_length = base_address + len(field_data) + 1
    leader[:5] = f"{record_length:05d}".encode("ascii")
    leader[12:17] = f"{base_address:05d}".encode("ascii")
    return bytes(leader + directory + field_data + b"\x1d")


@pytest.fixture
def unimarc_record() -> bytes:
    return _make_iso2709_record(
        [
            ("001", b"FRBNF123456789"),
            ("010", b"  " + b"\x1fa9782070612758"),
            (
                "200",
                b"1 " + b"\x1faLe Petit Prince\x1ffAntoine de Saint-Exupery",
            ),
            ("210", b"  " + b"\x1fcGallimard\x1fd1946"),
            ("700", b"  " + b"\x1faSaint-Exupery\x1fbAntoine de"),
            ("215", b"  " + b"\x1fa96 p.\x1fcill.\x1fd18 cm"),
        ]
    )


def test_iso2709_record_is_converted_to_existing_bcd_unimarc_parser(unimarc_record):
    mapped = _map_iso2709_record(unimarc_record)

    assert mapped["title"] == "Le Petit Prince"
    assert mapped["isbn"] == "9782070612758"
    assert mapped["publisher"] == "Gallimard"
    assert mapped["publication_year"] == 1946
    assert mapped["authors"] == ["Saint-Exupery, Antoine de"]
    assert mapped["page_count"] == 96
    assert mapped["has_illustrations"] is True
    assert mapped["dimensions"] == "18 cm"


def test_iso2709_stream_splits_records_using_leader_lengths(unimarc_record):
    assert _iter_iso2709_records(unimarc_record + unimarc_record) == [
        unimarc_record,
        unimarc_record,
    ]


def test_iso2709_stream_rejects_truncated_or_non_marc_bytes():
    with pytest.raises(BNFZ3950Error, match="leader"):
        _iter_iso2709_records(b"not a MARC record")
    with pytest.raises(BNFZ3950Error, match="Truncated"):
        _iter_iso2709_records(b"00050" + b"x" * 30)


def test_pqf_queries_use_documented_bnf_bib1_indexes():
    assert _isbn_query(["9782070612758"]) == '@attr 1=7 "9782070612758"'
    assert _title_query("Le Petit Prince") == '@attr 1=4 "Le Petit Prince"'
    assert _title_author_query("Le Petit Prince", "Saint-Exupery") == (
        '@and @attr 1=1003 "Saint-Exupery" @attr 1=4 "Le Petit Prince"'
    )
    assert _isbn_query([valid_isbn13(1), valid_isbn13(2)]).startswith("@or ")


def test_pqf_escapes_quotes_and_rejects_newline_injection():
    assert _pqf_term('Dune "édition"') == '"Dune \\"édition\\""'
    with pytest.raises(ValueError, match="control character"):
        _pqf_term("title\nquit")


@pytest.mark.asyncio
async def test_single_isbn_text_and_title_author_use_cases(unimarc_record, monkeypatch):
    client = AsyncBNFZ3950Client()
    calls = []

    def fake_fetch(query, start, count, timeout):
        calls.append((query, start, count, timeout))
        return 1, [{"title": "Matched"}]

    monkeypatch.setattr(client, "_fetch_page", fake_fetch)

    assert await client.search_by_isbn("isbn:978-2-0706-1275-8", timeout=4) == {"title": "Matched"}
    assert await client.search_by_isbn("bad-isbn") is None
    assert await client.search_by_text("Le Petit Prince", limit=30) == [{"title": "Matched"}]
    assert await client.search_by_title_author("Le Petit Prince", "Saint-Exupery") == [
        {"title": "Matched"}
    ]
    assert calls[0] == ('@attr 1=7 "9782070612758"', 1, 1, 4)
    assert calls[1][0] == _title_query("Le Petit Prince")
    assert calls[1][2] == 10
    assert calls[2][0] == _title_author_query("Le Petit Prince", "Saint-Exupery")


@pytest.mark.asyncio
async def test_bulk_and_stream_use_cases_batch_isbns(unimarc_record, monkeypatch):
    client = AsyncBNFZ3950Client(page_size=20)
    calls = []

    def fake_fetch(query, start, count, timeout):
        calls.append((query, start, count))
        return 1, [{"title": query}]

    monkeypatch.setattr(client, "_fetch_page", fake_fetch)
    isbns = [valid_isbn13(index) for index in range(3)]

    bulk = await client.search_many(isbns, batch_size=2, timeout=5)
    assert len(bulk) == 2
    assert calls[0][0] == _isbn_query(isbns[:2])
    assert calls[1][0] == _isbn_query(isbns[2:])
    assert calls[0][2] == 20

    calls.clear()
    streamed = [record async for record in client.iter_many(isbns, batch_size=2)]
    assert len(streamed) == 2
    assert [call[0] for call in calls] == [_isbn_query(isbns[:2]), _isbn_query(isbns[2:])]


@pytest.mark.asyncio
async def test_search_results_are_paginated(unimarc_record, monkeypatch):
    client = AsyncBNFZ3950Client(page_size=2)
    starts = []

    def fake_fetch(query, start, count, timeout):
        starts.append(start)
        remaining = 5 - start + 1
        result_count = min(count, remaining)
        return 5, [{"title": str(index)} for index in range(start, start + result_count)]

    monkeypatch.setattr(client, "_fetch_page", fake_fetch)
    records = [record async for record in client._iter_query_records("query", page_size=2)]
    assert [record["title"] for record in records] == ["1", "2", "3", "4", "5"]
    assert starts == [1, 3, 5]


@pytest.mark.asyncio
async def test_yaz_command_requests_unimarc_and_parses_marc_dump(unimarc_record, monkeypatch):
    client = AsyncBNFZ3950Client(
        host="test.example", database="TEST", username="test-user", password="test-pass"
    )
    captured = {}

    def fake_run(args, *, input, text, capture_output, timeout, check):
        captured["args"] = args
        captured["commands"] = input
        captured["timeout"] = timeout
        match = re.search(r"^set_marcdump (.+)$", input, re.MULTILINE)
        assert match
        Path(match.group(1)).write_bytes(unimarc_record)
        return SimpleNamespace(
            returncode=0,
            stdout="Search was a success.\\nNumber of hits: 1, setno 1\\n",
            stderr="",
        )

    monkeypatch.setattr("scripts.poc_bnf_z3950.subprocess.run", fake_run)
    total, records = client._fetch_page(_isbn_query(["9782070612758"]), 1, 1, 3)

    assert total == 1
    assert records[0]["title"] == "Le Petit Prince"
    assert captured["args"] == [
        "yaz-client",
        "test.example:2211/TEST",
        "-u",
        "test-user/test-pass",
    ]
    assert "format UNIMARC" in captured["commands"]
    assert 'find @attr 1=7 "9782070612758"' in captured["commands"]
    assert "show 1+1" in captured["commands"]
    assert captured["timeout"] == 3
