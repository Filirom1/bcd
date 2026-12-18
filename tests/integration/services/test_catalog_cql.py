import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.borrower import Borrower
from src.bcd_api.models.hold import Hold
from src.bcd_api.models.item import Item
from src.bcd_api.models.system_settings import SystemSettings
from src.bcd_api.services.catalog.cql import (
    catalog_cql_schema,
    catalog_cql_values,
    compile_catalog_cql,
)
from src.bcd_api.services.catalog.queries import search_catalog_cql


@pytest.fixture
def cql_catalog(db_session):
    ponti = BibliographicRecord(
        title="Le Petit Prince",
        subtitle="Un grand voyage",
        isbn="isbn:9782070612758",
        authors=json.dumps(["Ponti, Claude"]),
        medium_type="Bande dessinée",
        publication_year=2010,
        language="fr",
        level="CE2",
    )
    other_author = BibliographicRecord(
        title="Un autre livre",
        authors=json.dumps(["Mr Tan"]),
        medium_type="Bande dessinée",
        publication_year=2020,
        language="fr",
        level="CM1",
    )
    no_author = BibliographicRecord(
        title="Notice sans auteur",
        authors="[]",
        medium_type="Livre",
        publication_year=2000,
        language="en",
    )
    db_session.add_all([ponti, other_author, no_author])
    db_session.flush()
    db_session.add(Item(item_id="1234", bibliographic_record_id=ponti.id))
    db_session.commit()
    return db_session, ponti, other_author, no_author


def _titles(db_session, cql):
    records, _ = search_catalog_cql(db_session, cql)
    return {record.title for record in records}


def test_catalog_cql_searches_notice_metadata_and_json_array_terms(cql_catalog):
    db_session, ponti, other_author, _ = cql_catalog

    assert _titles(db_session, 'dc.creator = "Ponti"') == {"Le Petit Prince"}
    assert _titles(db_session, 'dc.creator == "Mr Tan"') == {"Un autre livre"}
    assert _titles(db_session, 'dc.creator <> "Ponti"') == {
        "Un autre livre",
        "Notice sans auteur",
    }
    assert _titles(db_session, 'cql.serverChoice all "petit"') == {"Le Petit Prince"}
    records, total = search_catalog_cql(
        db_session,
        f"bcd.recordId == {ponti.id} OR bcd.recordId == {other_author.id}",
    )
    assert total == 2
    assert {record.title for record in records} == {"Le Petit Prince", "Un autre livre"}
    records, total = search_catalog_cql(
        db_session,
        f'bcd.recordId any "{ponti.id} {other_author.id}"',
    )
    assert total == 2
    assert {record.title for record in records} == {"Le Petit Prince", "Un autre livre"}


def test_catalog_free_search_preserves_titles_containing_boolean_words(cql_catalog):
    db_session, *_ = cql_catalog
    titles = [
        "La ruée vers l'or",
        "Boucle d'or et les trois ours",
        "Un cœur en or",
        "Or noir",
        "En or massif",
        "Not a Box",
        "And Tango Makes Three",
        "To be or not to be",
    ]
    db_session.add_all(
        BibliographicRecord(title=title, authors="[]", medium_type="Livre") for title in titles
    )
    db_session.commit()

    for title in titles:
        assert _titles(db_session, title) == {title}


def test_catalog_cql_boolean_or_not_and_numeric_ranges(cql_catalog):
    db_session, _, _, _ = cql_catalog

    assert _titles(
        db_session,
        'dc.type = "Bande dessinée" AND dc.creator <> "Mr Tan"',
    ) == {"Le Petit Prince"}
    assert _titles(
        db_session,
        'dc.title = "Le Petit Prince" OR dc.creator = "Mr Tan"',
    ) == {"Le Petit Prince", "Un autre livre"}
    assert _titles(db_session, 'dc.date within "2010 2020"') == {
        "Le Petit Prince",
        "Un autre livre",
    }
    assert _titles(db_session, "dc.date > 2010") == {"Un autre livre"}


def test_catalog_compiler_preserves_boolean_precedence_and_parentheses(cql_catalog):
    db_session, ponti, _, _ = cql_catalog
    roman = BibliographicRecord(
        title="A Roman Without Ponti",
        authors="[]",
        medium_type="Roman",
        language="en",
    )
    alpha = BibliographicRecord(
        title="Alpha",
        authors="[]",
        medium_type="Livre",
        language="fr",
    )
    beta = BibliographicRecord(
        title="Beta",
        authors="[]",
        medium_type="Livre",
        language="en",
    )
    db_session.add_all([roman, alpha, beta])
    db_session.commit()

    assert _titles(
        db_session,
        'dc.creator = "Ponti" AND (dc.type = "Bande dessinée" OR dc.type = "Roman")',
    ) == {ponti.title}
    assert _titles(
        db_session,
        'dc.language == "fr" AND dc.title all "Alpha" OR dc.title all "Beta"',
    ) == {"Alpha", "Beta"}


def test_catalog_cql_item_filters_keep_copy_predicates_on_the_same_item(cql_catalog):
    db_session, ponti, _, _ = cql_catalog
    db_session.add(
        Item(
            item_id="5678",
            bibliographic_record_id=ponti.id,
            status="on_loan",
            condition="damaged",
            loanable=False,
            acquisition_date=date(2021, 5, 1),
            shelf_location="BD",
        )
    )
    db_session.commit()

    assert _titles(
        db_session,
        '(bcd.status == "on_loan" AND bcd.condition == "damaged" '
        'AND bcd.loanable == "false" AND bcd.acquired >= "2021-01-01")',
    ) == {"Le Petit Prince"}
    assert (
        _titles(
            db_session,
            '(bcd.status == "available" AND bcd.condition == "damaged")',
        )
        == set()
    )
    assert (
        _titles(
            db_session,
            'dc.title all "Le Petit" AND bcd.status == "available" AND bcd.condition == "damaged"',
        )
        == set()
    )
    assert (
        _titles(
            db_session,
            'dc.title all "Le Petit" AND bcd.barcode exact ".1234" AND bcd.condition == "damaged"',
        )
        == set()
    )
    assert _titles(
        db_session,
        'dc.title all "Le Petit" AND bcd.barcode exact ".5678" AND bcd.condition == "damaged"',
    ) == {"Le Petit Prince"}
    assert (
        _titles(
            db_session,
            'bcd.availability == "available" AND bcd.status == "on_loan"',
        )
        == set()
    )
    assert _titles(db_session, 'bcd.shelf == "BD"') == {"Le Petit Prince"}

    borrower = Borrower(
        borrower_id="STUDENT-1",
        first_name="Ari",
        last_name="Test",
        full_name="Ari Test",
        role="student",
    )
    db_session.add(borrower)
    db_session.flush()
    db_session.add(
        Hold(
            borrower_id=borrower.id,
            bibliographic_record_id=ponti.id,
            queue_position=1,
            status="waiting",
        )
    )
    db_session.commit()
    assert _titles(db_session, 'bcd.availability == "reserved"') == {"Le Petit Prince"}


def test_catalog_cql_hybrid_search_recognizes_isbn_and_prefixed_barcode(cql_catalog):
    db_session, _, _, _ = cql_catalog

    assert _titles(db_session, "9782070612758") == {"Le Petit Prince"}
    assert _titles(db_session, ".1234") == {"Le Petit Prince"}
    assert _titles(db_session, "1234") == {"Le Petit Prince"}
    assert _titles(db_session, 'cql.serverChoice all "234"') == {"Le Petit Prince"}
    assert _titles(db_session, 'cql.serverChoice all "Bande dessinée"') == set()
    assert _titles(db_session, 'bcd.barcode = ".1234"') == {"Le Petit Prince"}
    assert _titles(db_session, 'dc.identifier == "978-2-07-061275-8"') == {"Le Petit Prince"}
    assert _titles(db_session, 'dc.identifier = "978-2-07-061275-8"') == {"Le Petit Prince"}
    assert "Le Petit Prince" not in _titles(db_session, 'dc.identifier <> "978-2-07-061275-8"')
    assert _titles(db_session, 'Petit Prince et auteur = "Ponti"') == {"Le Petit Prince"}
    for query in (
        'Petit Prince ET auteur = "Ponti"',
        'Petit Prince OU auteur = "Ponti"',
        'auteur = "Ponti" SAUF titre = "X"',
    ):
        assert compile_catalog_cql(query, db=db_session) is not None
    assert _titles(db_session, "Petit AND Ponti") == {"Le Petit Prince"}
    assert _titles(db_session, "Absent OR Ponti") == {"Le Petit Prince"}
    assert _titles(db_session, "Petit NOT absent") == {"Le Petit Prince"}
    assert compile_catalog_cql("ecolebcd.fr contact", db=db_session) is not None
    assert compile_catalog_cql(r'dc.title all "Bande \"dessinée\""', db=db_session) is not None
    assert _titles(db_session, 'cql.serverChoice all "et ou"') == set()
    assert _titles(
        db_session,
        'bcd.barcode exact ".1234" AND dc.language == "fr"',
    ) == {"Le Petit Prince"}
    with pytest.raises(ValueError, match="Invalid CQL"):
        search_catalog_cql(db_session, 'dc.title all "Petit" AND')


@pytest.mark.parametrize(
    "case",
    json.loads(
        (Path(__file__).resolve().parents[2] / "fixtures" / "cql_shared_semantics.json").read_text()
    ),
    ids=lambda case: case["name"],
)
def test_shared_catalog_and_usage_cql_cases(cql_catalog, case):
    db_session, *_ = cql_catalog
    if case["kind"] == "free_text":
        assert _titles(db_session, case["query"]) == set()
    elif case["kind"] == "free_boolean":
        assert _titles(db_session, case["query"]) == {"Le Petit Prince"}
    elif case["kind"] == "quoted_value":
        assert compile_catalog_cql(case["query"], db=db_session) is not None
    elif case["kind"] == "isbn":
        assert _titles(db_session, case["query"]) == {"Le Petit Prince"}
    elif case["kind"] == "valid_cql":
        assert compile_catalog_cql(case["query"], db=db_session) is not None
    elif case["kind"] == "mixed_cql":
        assert compile_catalog_cql(case["query"], db=db_session) is not None
    else:
        pytest.fail(f"Unknown shared CQL test kind: {case['kind']}")


def test_catalog_barcode_search_supports_alphanumeric_ids_and_empty_prefix(cql_catalog):
    db_session, ponti, *_ = cql_catalog
    db_session.add(Item(item_id="BK001", bibliographic_record_id=ponti.id))
    db_session.commit()

    assert _titles(db_session, ".BK001") == {"Le Petit Prince"}
    predicate = compile_catalog_cql(
        'bcd.barcode exact "BK001"',
        db=db_session,
        barcode_prefix=None,
        item_id_validation_regex=r"^\d{1,6}$",
    )
    assert db_session.query(BibliographicRecord).filter(predicate).one().title == "Le Petit Prince"


def test_catalog_barcode_any_compiles_for_postgresql(cql_catalog, monkeypatch):
    db_session, *_ = cql_catalog
    monkeypatch.setattr(
        db_session,
        "get_bind",
        lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")),
    )

    predicate = compile_catalog_cql('bcd.barcode any ".1234 .5678"', db=db_session)
    sql = str(select(BibliographicRecord).where(predicate).compile(dialect=postgresql.dialect()))

    assert "item.item_id IN" in sql
    assert "json_each" not in sql


@pytest.mark.parametrize(
    "query",
    [
        'bcd.barcode = "1234"',
        'bcd.callNumber = "BD"',
        "stats.loanCount = 1",
        'dc.unknown = "value"',
    ],
)
def test_catalog_cql_rejects_unavailable_fields_and_unprefixed_barcodes(cql_catalog, query):
    db_session, _, _, _ = cql_catalog

    with pytest.raises(ValueError):
        search_catalog_cql(db_session, query)


def test_catalog_cql_schema_and_value_suggestions_only_expose_supported_fields(cql_catalog):
    db_session, _, _, _ = cql_catalog
    schema = catalog_cql_schema(".", "fr")

    indexes = {field["index"] for field in schema["indexes"]}
    assert "bcd.barcode" in indexes
    barcode_field = next(field for field in schema["indexes"] if field["index"] == "bcd.barcode")
    assert barcode_field["relations"] == ["=", "==", "exact", "<>", "any"]
    assert "bcd.shelf" in indexes
    assert "bcd.status" in indexes
    assert "bcd.availability" in indexes
    assert "bcd.acquired" in indexes
    assert "bcd.recordId" in indexes
    assert "bcd.callNumber" not in indexes
    assert "cote" not in schema["aliases"]
    assert "dc.subjects" not in schema["aliases"]
    assert not any(index.startswith("stats.") for index in indexes)
    assert schema["aliases"]["auteur"] == "dc.creator"
    assert "author" not in schema["aliases"]
    with pytest.raises(ValueError, match="Unknown CQL field"):
        compile_catalog_cql('dc.subjects any "chat"', db=db_session)
    english_schema = catalog_cql_schema(".", "en")
    assert english_schema["aliases"]["author"] == "dc.creator"
    assert "dc.subjects" not in english_schema["aliases"]
    assert "auteur" not in english_schema["aliases"]
    assert catalog_cql_values(db_session, "bcd.availability", "res") == [
        {"key": "reserved", "label": "reserved"}
    ]
    assert catalog_cql_values(db_session, "dc.title", "Petit") == [
        {"key": "Le Petit Prince", "label": "Le Petit Prince"}
    ]
    assert catalog_cql_values(db_session, "dc.subtitle", "grand") == [
        {"key": "Un grand voyage", "label": "Un grand voyage"}
    ]
    assert catalog_cql_values(db_session, "dc.creator") == [
        {"key": "Mr Tan", "label": "Mr Tan"},
        {"key": "Ponti, Claude", "label": "Ponti, Claude"},
    ]


def test_catalog_cql_title_suggestions_match_harry_with_relation_spacing(db_session):
    title = "Harry Potter à l'école des sorciers — Folio junior, 899"
    db_session.add(
        BibliographicRecord(
            title=title,
            authors=json.dumps(["J. K. Rowling"]),
            medium_type="Livre",
        )
    )
    db_session.flush()

    assert catalog_cql_values(db_session, "dc.title", "Harry") == [{"key": title, "label": title}]


def test_catalog_cql_search_uses_the_configured_language_aliases(cql_catalog):
    db_session, _, _, _ = cql_catalog
    settings = db_session.query(SystemSettings).first()
    if settings is None:
        settings = SystemSettings(language="en")
        db_session.add(settings)
    else:
        settings.language = "en"
    db_session.commit()

    records, total = search_catalog_cql(db_session, 'author = "Ponti, Claude"')

    assert total == 1
    assert [record.title for record in records] == ["Le Petit Prince"]
    settings.language = "fr"
    db_session.commit()
    records, total = search_catalog_cql(db_session, 'auteur = "Ponti, Claude"')

    assert total == 1
    assert [record.title for record in records] == ["Le Petit Prince"]


def test_catalog_and_inventory_cql_accept_localized_item_values(cql_catalog):
    db_session, ponti, *_ = cql_catalog
    borrowed_item = Item(
        item_id="5678",
        bibliographic_record_id=ponti.id,
        status="on_loan",
        condition="damaged",
        loanable=False,
    )
    db_session.add(borrowed_item)
    db_session.commit()

    assert _titles(db_session, 'statut == "disponible"') == {"Le Petit Prince"}
    assert _titles(db_session, 'empruntable == "oui"') == {"Le Petit Prince"}

    inventory_predicate = compile_catalog_cql(
        'statut == "emprunte" AND etat == "abime"',
        db=db_session,
        item_scope=True,
    )
    assert db_session.query(Item).filter(inventory_predicate).all() == [borrowed_item]


def test_catalog_cql_value_search_filters_before_the_suggestion_limit(cql_catalog):
    db_session, _, _, _ = cql_catalog
    db_session.add_all(
        [
            BibliographicRecord(
                title=f"Book {number:02}",
                authors=json.dumps([f"Author {number:02}"]),
                medium_type="Book",
            )
            for number in range(60)
        ]
    )
    db_session.add(
        BibliographicRecord(
            title="Matching book",
            authors=json.dumps(["Target author"]),
            medium_type="Book",
        )
    )
    db_session.commit()

    assert catalog_cql_values(db_session, "dc.creator", "TARGET") == [
        {"key": "Target author", "label": "Target author"}
    ]


def test_catalog_cql_value_suggestions_respect_other_cql_filters(cql_catalog):
    db_session, _, _, _ = cql_catalog
    db_session.add(
        BibliographicRecord(
            title="Livre indépendant",
            authors=json.dumps(["Livre Author"]),
            medium_type="Livre",
        )
    )
    db_session.commit()

    assert catalog_cql_values(db_session, "dc.creator", cql='dc.type == "Bande dessinée"') == [
        {"key": "Mr Tan", "label": "Mr Tan"},
        {"key": "Ponti, Claude", "label": "Ponti, Claude"},
    ]
