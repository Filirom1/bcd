"""Unit tests for the bounded BnF SRU bulk benchmark PoC."""

import sqlite3
from pathlib import Path

import pytest

from scripts.poc_bnf_sru_bulk import (
    build_query,
    isbn13_equivalent,
    load_catalog_isbns,
    parse_sru_page,
)


def test_build_query_creates_cql_any_query_for_a_batch() -> None:
    query = build_query(["9782010000003", "2010000005"])

    assert query == 'bib.isbn any "9782010000003 2010000005"'


def test_build_query_rejects_non_normalized_isbn() -> None:
    with pytest.raises(ValueError, match="invalid normalized ISBN"):
        build_query(["978-2-01-000000-0"])


def test_isbn10_and_isbn13_share_the_same_comparison_key():
    assert isbn13_equivalent("isbn:2-01-000000-5") == "9782010000003"
    assert isbn13_equivalent("978-2-01-000000-3") == "9782010000003"
    assert isbn13_equivalent("2-01-000000-X") is None


def test_load_catalog_isbns_reads_only_and_skips_invalid_values(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE bibliographic_record (isbn TEXT)")
        connection.executemany(
            "INSERT INTO bibliographic_record (isbn) VALUES (?)",
            [("ISBN: 978-2-01-000000-3",), ("2010000005",), ("unknown",)],
        )

    isbns, skipped = load_catalog_isbns(database)

    assert isbns == ["9782010000003"]
    assert skipped == 1
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        assert connection.execute("SELECT COUNT(*) FROM bibliographic_record").fetchone()[0] == 3


def test_parse_sru_page_extracts_all_records_and_isbns() -> None:
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/"
        xmlns:mxc="info:lc/xmlns/marcxchange-v2">
      <srw:numberOfRecords>2</srw:numberOfRecords>
      <srw:records>
        <srw:record><srw:recordData><mxc:record>
          <mxc:datafield tag="010"><mxc:subfield code="a">978-2-01-000000-3</mxc:subfield></mxc:datafield>
          <mxc:datafield tag="200"><mxc:subfield code="a">Titre un</mxc:subfield></mxc:datafield>
        </mxc:record></srw:recordData></srw:record>
        <srw:record><srw:recordData><mxc:record>
          <mxc:datafield tag="010"><mxc:subfield code="a">2-01-000000-5</mxc:subfield></mxc:datafield>
          <mxc:datafield tag="200"><mxc:subfield code="a">Titre deux</mxc:subfield></mxc:datafield>
        </mxc:record></srw:recordData></srw:record>
      </srw:records>
    </srw:searchRetrieveResponse>"""

    page = parse_sru_page(xml)

    assert page.total_records == 2
    assert page.record_count == 2
    assert page.returned_isbns == {"9782010000003"}
    assert page.parsed_records == 2
    assert page.invalid_records == 0


def test_parse_sru_page_rejects_response_without_record_count() -> None:
    with pytest.raises(ValueError, match="lacks numberOfRecords"):
        parse_sru_page(b'<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/" />')
