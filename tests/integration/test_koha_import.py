import asyncio
import io
import json

import pytest
from fastapi import UploadFile

from src.bcd_api.api.v1.catalog import import_catalog, list_importers
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item
from src.bcd_api.services.export_service import ExportService

KOHA_MARCXML = """<?xml version="1.0" encoding="UTF-8"?>
<collection xmlns="http://www.loc.gov/MARC21/slim">
  <record>
    <leader>00000nam a2200000 i 4500</leader>
    <controlfield tag="001">KTEST1</controlfield>
    <datafield tag="020" ind1=" " ind2=" ">
      <subfield code="a">9782070612758</subfield>
    </datafield>
    <datafield tag="100" ind1="1" ind2=" ">
      <subfield code="a">Saint-Exupéry, Antoine de</subfield>
    </datafield>
    <datafield tag="245" ind1="1" ind2="0">
      <subfield code="a">Le Petit Prince</subfield>
    </datafield>
    <datafield tag="264" ind1=" " ind2="1">
      <subfield code="b">Gallimard</subfield>
      <subfield code="c">1943</subfield>
    </datafield>
    <datafield tag="521" ind1="0" ind2=" ">
      <subfield code="a">CE2</subfield>
    </datafield>
    <datafield tag="521" ind1=" " ind2=" ">
      <subfield code="a">child</subfield>
    </datafield>
    <datafield tag="650" ind1=" " ind2="7">
      <subfield code="a">Amitié</subfield>
    </datafield>
    <datafield tag="655" ind1=" " ind2="7">
      <subfield code="a">Livre</subfield>
      <subfield code="2">local</subfield>
    </datafield>
    <datafield tag="952" ind1=" " ind2=" ">
      <subfield code="p">.KOHA001</subfield>
      <subfield code="o">ROM PRIN</subfield>
      <subfield code="c">ROMANS</subfield>
      <subfield code="d">2024-01-15</subfield>
      <subfield code="7">0</subfield>
    </datafield>
    <datafield tag="952" ind1=" " ind2=" ">
      <subfield code="p">.KOHA002</subfield>
      <subfield code="o">ROM PRIN</subfield>
      <subfield code="c">ROMANS</subfield>
      <subfield code="7">1</subfield>
    </datafield>
  </record>
</collection>
""".encode(
    "utf-8"
)


def _import(content: bytes, filename: str, db_session):
    return asyncio.run(
        import_catalog(
            file=UploadFile(filename=filename, file=io.BytesIO(content)),
            format="koha",
            db=db_session,
        )
    )


def test_koha_importer_is_listed_and_imports_marcxml_records(db_session):
    assert "koha" in {entry["name"] for entry in list_importers()["importers"]}

    result = _import(KOHA_MARCXML, "koha-export.xml", db_session)

    assert result["records_created"] == 1
    assert result["items_created"] == 2
    assert result["errors"] == []
    record = db_session.query(BibliographicRecord).one()
    assert record.title == "Le Petit Prince"
    assert record.isbn == "isbn:9782070612758"
    assert record.publisher == "Gallimard"
    assert record.publication_year == 1943
    assert record.level == "CE2"
    assert record.target_audience == "child"
    assert json.loads(record.keywords) == ["Amitié"]
    items = db_session.query(Item).order_by(Item.item_id).all()
    assert [item.item_id for item in items] == ["KOHA001", "KOHA002"]
    assert items[0].shelf_location == "ROMANS"
    assert items[0].call_number == "ROM PRIN"
    assert items[0].acquisition_date.isoformat() == "2024-01-15"
    assert items[0].loanable is True
    assert items[1].loanable is False


def test_koha_importer_ignores_unrecognized_target_audience_and_binding(db_session):
    content = (
        KOHA_MARCXML.decode("utf-8")
        .replace(
            '<subfield code="a">child</subfield>',
            '<subfield code="a">Suitable for all readers</subfield>',
        )
        .replace(
            '    <datafield tag="650" ind1=" " ind2="7">',
            '    <datafield tag="563" ind1=" " ind2=" ">\n'
            '      <subfield code="a">Cloth over boards</subfield>\n'
            "    </datafield>\n"
            '    <datafield tag="650" ind1=" " ind2="7">',
        )
        .encode("utf-8")
    )

    result = _import(content, "koha-export.xml", db_session)

    assert result["records_created"] == 1
    assert result["errors"] == []
    record = db_session.query(BibliographicRecord).one()
    assert record.target_audience is None
    assert record.binding_type is None


@pytest.mark.parametrize("marc_format", ["marc21", "unimarc"])
def test_koha_importer_round_trips_bcd_marc_export(db_session, marc_format):
    record = BibliographicRecord(
        title="Notice BCD exportée",
        isbn="isbn:9782070612758",
        authors='["Auteur Test"]',
        publisher="Éditions BCD",
        publication_year=2024,
        medium_type="Livre",
        level="CE2",
        target_audience="child",
        collection="Collection école",
        series_number="2",
        binding_type="paperback",
        dewey_number="843",
        dimensions="21 x 29 cm",
        physical_size="21 cm",
        keywords='["Lecture"]',
    )
    db_session.add(record)
    db_session.flush()
    item = Item(
        item_id=f"BCD-{marc_format.upper()}",
        bibliographic_record_id=record.id,
        shelf_location="ROMANS",
        call_number="843 TES",
        loanable=False,
        funding_source="Budget école",
    )
    db_session.add(item)
    db_session.commit()

    exported, record_count, item_count, skipped = ExportService(db_session).export_catalog_to_marc(
        [record.id], marc_format
    )
    assert (record_count, item_count, skipped) == (1, 1, [])

    db_session.delete(item)
    db_session.delete(record)
    db_session.commit()
    result = _import(exported, "catalog-export.mrc", db_session)

    assert result["records_created"] == 1
    assert result["items_created"] == 1
    assert result["errors"] == []
    imported_record = db_session.query(BibliographicRecord).one()
    imported_item = db_session.query(Item).one()
    assert imported_record.title == "Notice BCD exportée"
    assert imported_record.isbn == "isbn:9782070612758"
    assert imported_record.collection == "Collection école"
    assert imported_record.level == "CE2"
    assert imported_record.target_audience == "child"
    assert imported_item.item_id == f"BCD-{marc_format.upper()}"
    assert imported_item.shelf_location == "ROMANS"
    assert imported_item.call_number == "843 TES"
    assert imported_item.loanable is False
    assert imported_item.funding_source == "Budget école"
