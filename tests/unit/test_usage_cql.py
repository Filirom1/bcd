import json
from datetime import date
from math import nextafter
from pathlib import Path

import pytest

from src.bcd_api.services.report.usage.cql import (
    compile_hybrid_usage_cql,
    compile_usage_cql,
    usage_cql_schema,
)
from src.shared.hybrid_search import translate_hybrid_search

SHARED_CQL_CASES = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "cql_shared_semantics.json").read_text()
)


@pytest.mark.parametrize("case", SHARED_CQL_CASES, ids=lambda case: case["name"])
def test_shared_catalog_and_usage_cql_cases(case):
    if case["kind"] == "free_text":
        assert compile_hybrid_usage_cql(case["query"]) == {"search": case["query"]}
    elif case["kind"] == "free_boolean":
        expected = {
            "Unfielded AND": {
                "search_field_conditions": [
                    {"field": "*", "relation": "all", "values": ["Petit"]},
                    {"field": "*", "relation": "all", "values": ["Ponti"]},
                ]
            },
            "Unfielded OR": {
                "search_any_groups": [{"relation": "all", "values": ["Absent", "Ponti"]}]
            },
            "Unfielded NOT": {"search": "Petit", "search_fields_none": {"*": ["absent"]}},
        }
        assert compile_hybrid_usage_cql(case["query"]) == expected[case["name"]]
    elif case["kind"] == "quoted_value":
        assert compile_usage_cql(case["query"]) == {"search_fields_all": {"title": ["ET OU"]}}
    elif case["kind"] == "isbn":
        assert compile_usage_cql(case["query"]) == {
            "search_fields_all": {"identifier": ["isbn:9782070612758"]}
        }
    elif case["kind"] == "valid_cql":
        assert compile_usage_cql(case["query"])
    elif case["kind"] == "mixed_cql":
        expected = {
            "French word between CQL clauses remains text": {
                "search_fields_all": {"title": ["Livre"]},
                "medium_type": ["BD"],
                "search_fields_exact": {"type": ["BD"]},
                "search": "OU",
            },
            "French word after free text and before a CQL clause remains text": {
                "search_fields_all": {"creator": ["Ponti"]},
                "search": "Petit Prince OU",
            },
        }
        assert compile_hybrid_usage_cql(case["query"]) == expected[case["name"]]
    else:
        pytest.fail(f"Unknown shared CQL test kind: {case['kind']}")


def test_any_relation_targets_individual_metadata_fields():
    assert compile_usage_cql('editeur any "Éditions jeunesse"') == {
        "search_fields_any": {"publisher": ["Éditions jeunesse"]}
    }
    assert compile_usage_cql('dc.title any "Harry Potter"') == {
        "search_fields_any": {"title": ["Harry Potter"]}
    }
    assert compile_usage_cql('dc.subtitle all "Harry Potter"') == {
        "search_fields_all": {"subtitle": ["Harry Potter"]}
    }
    assert compile_usage_cql('dc.title all "Harry Potter"') == {
        "search_fields_all": {"title": ["Harry Potter"]}
    }
    assert compile_usage_cql('bcd.callNumber any "800 999"') == {
        "search_fields_any": {"call_number": ["800 999"]}
    }


def test_usage_not_normalizes_hyphenated_isbn10_ending_in_x():
    assert compile_usage_cql(
        'dc.title all "Le Petit Prince" NOT dc.identifier == "2-07-061275-X"'
    ) == {
        "search_fields_all": {"title": ["Le Petit Prince"]},
        "search_fields_exact_none": {"identifier": ["isbn:207061275X"]},
    }


def test_usage_last_inventoried_rejects_text_relations():
    index = next(
        entry for entry in usage_cql_schema()["indexes"] if entry["index"] == "bcd.lastInventoried"
    )
    assert index["relations"] == ["=", "==", "exact", "<>"]
    with pytest.raises(ValueError, match="bcd.lastInventoried supports"):
        compile_usage_cql('bcd.lastInventoried all "__missing__"')


def test_new_record_and_item_text_indexes_compile_to_snapshot_fields():
    fields = {
        "dc.subtitle": "subtitle",
        "dc.identifier": "identifier",
        "dc.contributor": "contributor",
        "dc.publisher": "publisher",
        "dc.subject": "subject",
        "dc.description": "description",
        "dc.coverage": "country_code",
        "bcd.bindingType": "binding_type",
        "bcd.deweyNumber": "dewey_number",
        "bcd.dimensions": "dimensions",
        "bcd.physicalSize": "physical_size",
        "bcd.seriesNumber": "series_number",
        "bcd.status": "status",
        "bcd.fundingSource": "funding_source",
    }

    for index, key in fields.items():
        assert compile_usage_cql(f'{index} any "sample value"') == {
            "search_fields_any": {key: ["sample value"]}
        }

    for index, key in {
        "dc.creator": "creator",
        "dc.contributor": "contributor",
        "dc.publisher": "publisher",
        "bcd.fundingSource": "funding_source",
    }.items():
        expected = {"search_fields_exact": {key: ["Sample Value"]}}
        if index == "dc.creator":
            expected["author"] = ["Sample Value"]
        assert compile_usage_cql(f'{index} exact "Sample Value"') == {**expected}
        assert compile_usage_cql(f'{index} == "Sample Value"') == {**expected}
        assert compile_usage_cql(f'{index} = "Sample Value"') == {
            "search_fields_all": {key: ["Sample Value"]}
        }


def test_server_choice_any_remains_a_cross_field_search():
    assert compile_usage_cql('cql.serverChoice any "Harry Potter"') == {
        "search_any_groups": [{"relation": "any", "values": ["Harry", "Potter"]}]
    }
    assert compile_usage_cql('cql.serverChoice = "Harry Potter"') == {
        "search_any_groups": [{"relation": "=", "values": ["Harry Potter"]}]
    }
    assert compile_usage_cql('cql.serverChoice exact "Harry Potter"') == {
        "search_any_groups": [{"relation": "exact", "values": ["Harry Potter"]}]
    }
    assert compile_usage_cql(
        'cql.serverChoice any "Harry Potter" OR cql.serverChoice any "Hermione"'
    ) == {"search_any_groups": [{"relation": "any", "values": ["Harry", "Potter", "Hermione"]}]}
    assert compile_usage_cql('cql.serverChoice all "Harry Potter"') == {"search": "Harry Potter"}
    assert compile_usage_cql('cql.serverChoice = "a" AND cql.serverChoice = "b"') == {
        "search_any_groups": [
            {"relation": "=", "values": ["a"]},
            {"relation": "=", "values": ["b"]},
        ]
    }


def test_any_clauses_joined_by_and_remain_separate_groups():
    assert compile_usage_cql('dc.subject any "chat" AND dc.subject any "chien"') == {
        "search_fields_any_groups": [
            {"subject": ["chat"]},
            {"subject": ["chien"]},
        ]
    }
    assert compile_usage_cql('bcd.shelf == "CP-CE1" NOT bcd.shelf == "CP"') == {
        "shelf": ["CP-CE1"],
        "search_fields_exact": {"shelf": ["CP-CE1"]},
        "search_fields_exact_none": {"shelf": ["CP"]},
    }
    assert compile_usage_cql('cql.serverChoice any "chat" AND cql.serverChoice any "chien"') == {
        "search_any_groups": [
            {"relation": "any", "values": ["chat"]},
            {"relation": "any", "values": ["chien"]},
        ]
    }


def test_text_indexes_advertise_consistent_relations_and_localized_aliases():
    schema = usage_cql_schema("fr")
    indexes = {field["index"]: field for field in schema["indexes"]}

    text_relations = ["=", "==", "exact", "<>", "all", "any"]
    assert indexes["dc.title"]["relations"] == text_relations
    assert indexes["dc.subtitle"]["relations"] == text_relations
    assert indexes["dc.publisher"]["relations"] == text_relations
    assert indexes["dc.contributor"]["relations"] == text_relations
    assert indexes["bcd.callNumber"]["relations"] == text_relations
    assert indexes["dc.title"]["searchKey"] == "title"
    assert indexes["dc.title"]["optionField"] == "dc.title"
    assert indexes["dc.subtitle"]["optionField"] == "dc.subtitle"
    assert indexes["dc.type"]["searchKey"] == "type"
    assert indexes["dc.type"]["relations"] == text_relations
    assert indexes["dc.creator"]["relations"] == text_relations
    assert schema["aliases"]["editeur"] == "dc.publisher"
    assert schema["aliases"]["sous_titre"] == "dc.subtitle"
    assert schema["aliases"]["cote"] == "bcd.callNumber"


def test_not_equal_compiles_for_text_numeric_date_and_boolean_fields():
    assert compile_usage_cql('dc.creator <> "Ponti"') == {
        "search_fields_none": {"creator": ["Ponti"]}
    }
    assert compile_usage_cql('dc.type = "Livre" NOT dc.creator = "Jean"') == {
        "search_fields_all": {"type": ["Livre"]},
        "search_fields_none": {"creator": ["Jean"]},
    }
    assert compile_usage_cql('dc.type == "Livre" NOT dc.creator == "Jean"') == {
        "medium_type": ["Livre"],
        "search_fields_exact": {"type": ["Livre"]},
        "search_fields_exact_none": {"creator": ["Jean"]},
    }
    assert compile_usage_cql('dc.type <> "Bande dessinée"') == {
        "search_fields_none": {"type": ["Bande dessinée"]}
    }
    assert compile_usage_cql("dc.date <> 2020") == {"publication_year_not_equal": [2020.0]}
    assert compile_usage_cql('bcd.acquired <> "2020-01-01"') == {
        "acquired_from": None,
        "acquired_to": None,
        "acquired_not_equal": [date(2020, 1, 1)],
    }
    assert compile_usage_cql("bcd.readerAge <> 8") == {"reader_age_not_equal": [8]}
    assert compile_usage_cql("stats.copyCount <> 2") == {"metric_not_equal": {"copy_count": [2.0]}}
    assert compile_usage_cql("bcd.missingPublicationYear <> false") == {
        "include_missing_publication_year": True
    }


def test_repeated_text_constraints_deduplicate_and_allow_distinct_relations():
    assert compile_usage_cql('dc.type =="Livre"') == {
        "medium_type": ["Livre"],
        "search_fields_exact": {"type": ["Livre"]},
    }
    assert compile_usage_cql('dc.type == "Livre" AND dc.type == "Livre"') == {
        "medium_type": ["Livre"],
        "search_fields_exact": {"type": ["Livre"]},
    }
    assert compile_usage_cql('dc.type = "livre" AND dc.type == "Livre"') == {
        "search_fields_all": {"type": ["livre"]},
        "medium_type": ["Livre"],
        "search_fields_exact": {"type": ["Livre"]},
    }


def test_ui_facets_compile_to_restorable_filter_fields_including_missing_values():
    assert compile_usage_cql('bcd.shelf == "BD" OR bcd.shelf == "CP"') == {
        "shelf": ["BD", "CP"],
        "search_fields_exact": {"shelf": ["BD", "CP"]},
    }
    assert compile_usage_cql('bcd.shelf ==/ignorecase "bd-a"') == {
        "shelf": ["bd-a"],
    }
    assert compile_usage_cql(
        'bcd.shelf ==/ignorecase "BD-A" OR bcd.shelf ==/ignorecase "bd-b"'
    ) == {"shelf": ["BD-A", "bd-b"]}
    assert compile_usage_cql('dc.type == "Livre"') == {
        "medium_type": ["Livre"],
        "search_fields_exact": {"type": ["Livre"]},
    }
    assert compile_usage_cql('dc.language == "__missing__"') == {"language": "__missing__"}
    assert compile_usage_cql('bcd.condition == "__missing__"') == {"condition": "__missing__"}


def test_missing_publication_year_combines_with_year_range_only_through_or():
    assert compile_usage_cql('dc.date within "2000 2001" OR bcd.missingPublicationYear = true') == {
        "publication_year_min": 2000,
        "publication_year_max": 2001,
        "include_missing_publication_year": True,
    }
    with pytest.raises(ValueError, match="Use OR, not AND"):
        compile_usage_cql('dc.date within "2000 2001" AND bcd.missingPublicationYear = true')
    assert compile_usage_cql("dc.date >= 2010 OR bcd.missingPublicationYear = false") == {
        "only_present_publication_year": True
    }
    assert (
        compile_usage_cql("dc.date >= 2000 OR dc.date <= 2010 OR bcd.missingPublicationYear = true")
        == {}
    )


def test_server_choice_exact_and_grouped_all_relations_survive_ui_rebuild():
    exact_query = (
        'cql.serverChoice exact "a" AND cql.serverChoice exact "b" '
        "sortBy stats.loanCount/sort.descending"
    )
    assert compile_usage_cql(exact_query) == {
        "search_any_groups": [
            {"relation": "exact", "values": ["a"]},
            {"relation": "exact", "values": ["b"]},
        ],
        "_cql_sort_by": "loans",
        "_cql_direction": "desc",
    }
    all_query = (
        '(cql.serverChoice all "a" OR cql.serverChoice all "b") AND '
        '(cql.serverChoice all "c" OR cql.serverChoice all "d")'
    )
    assert compile_usage_cql(all_query) == {
        "search_field_conditions": [
            {"field": "*", "relation": "all", "values": ["a", "b"]},
            {"field": "*", "relation": "all", "values": ["c", "d"]},
        ]
    }


def test_not_missing_facet_value_uses_missing_bucket_semantics():
    assert compile_usage_cql('bcd.level <> "__missing__"') == {
        "exclude_filters": {"level": ["__missing__"]}
    }
    rebuilt = 'dc.title all "test" NOT bcd.level == "__missing__"'
    assert compile_usage_cql(rebuilt) == {
        "search_fields_all": {"title": ["test"]},
        "exclude_filters": {"level": ["__missing__"]},
    }


def test_explicit_identifier_exact_match_uses_catalog_isbn_storage_format():
    assert compile_usage_cql('dc.identifier == "978-2-07-061275-8"') == {
        "search_fields_exact": {"identifier": ["isbn:9782070612758"]}
    }


def test_identifier_equal_and_not_equal_normalize_hyphenated_isbns():
    assert compile_usage_cql('dc.identifier = "978-2-07-061275-8"') == {
        "search_fields_all": {"identifier": ["isbn:9782070612758"]}
    }
    assert compile_usage_cql('dc.identifier <> "978-2-07-061275-8"') == {
        "search_fields_none": {"identifier": ["isbn:9782070612758"]}
    }


def test_usage_cql_keeps_repeated_text_conditions_and_year_or_values_separate():
    assert compile_usage_cql("sujet = chat AND sujet = chien") == {
        "search_field_conditions": [
            {"field": "subject", "relation": "=", "values": ["chat"]},
            {"field": "subject", "relation": "=", "values": ["chien"]},
        ]
    }
    assert compile_usage_cql("dc.date = 2010 OR dc.date = 2015") == {
        "search_field_conditions": [
            {"field": "publication_year", "relation": "year", "values": [2010, 2015]}
        ]
    }


def test_repeated_barcode_conditions_keep_prefix_normalization():
    assert compile_hybrid_usage_cql(
        'bcd.barcode = ".101" AND bcd.barcode = ".102"',
        item_barcode_prefix=".",
    ) == {"barcode_constraints": [["101"], ["102"]]}
    with pytest.raises(ValueError, match="bcd.barcode = requires valid item barcodes"):
        compile_hybrid_usage_cql(
            'bcd.barcode = ".not-valid?"',
            item_barcode_prefix=".",
        )


def test_hybrid_search_translates_free_text_and_mixed_cql():
    assert compile_hybrid_usage_cql("Chien pourri") == {"search": "Chien pourri"}
    assert compile_hybrid_usage_cql("L'école : tome 2") == {"search": "L'école : tome 2"}
    assert compile_hybrid_usage_cql("Chien pourri et titre = livre") == {
        "search": "Chien pourri et",
        "search_fields_all": {"title": ["livre"]},
    }
    assert compile_hybrid_usage_cql(
        'Chien et titre = comics AND statut = "disponible ET prêté"'
    ) == {
        "search_fields_all": {"title": ["comics"], "status": ["disponible ET prêté"]},
        "search": "Chien et",
    }
    assert compile_hybrid_usage_cql(
        'Chien ET titre = comics AND statut = "disponible ET prêté"'
    ) == {
        "search_fields_all": {"title": ["comics"], "status": ["disponible ET prêté"]},
        "search": "Chien ET",
    }
    assert compile_hybrid_usage_cql("foo = bar") == {"search": "foo = bar"}


def test_hybrid_search_groups_compound_operands_and_rejects_free_text_parentheses():
    assert translate_hybrid_search(
        "Ponti OR 9780306406157 Prince",
        known_fields={"cql.serverChoice", "dc.identifier"},
    ) == (
        'cql.serverChoice all "Ponti" OR '
        '(cql.serverChoice all "Prince" AND dc.identifier exact "isbn:9780306406157")'
    )
    with pytest.raises(ValueError, match="Parentheses are only supported in valid CQL"):
        compile_hybrid_usage_cql("loup AND (chat OR chien)")
    with pytest.raises(ValueError, match="CQL NOT requires one free-text or identifier value"):
        compile_hybrid_usage_cql("Petit NOT absent 9780306406157")


def test_usage_sort_and_rebuilt_barcode_lists_compile_with_prefixes():
    assert compile_hybrid_usage_cql(
        'bcd.barcode any "101 102" sortBy stats.loanCount/sort.descending',
        item_barcode_prefix=".",
    ) == {
        "barcode_constraints": [["101", "102"]],
        "_cql_sort_by": "loans",
        "_cql_direction": "desc",
    }


def test_unknown_cql_field_detection_ignores_quoted_values():
    assert compile_hybrid_usage_cql('dc.title all "dc.foo = x"') == {
        "search_fields_all": {"title": ["dc.foo = x"]}
    }
    assert compile_hybrid_usage_cql("bcd.fr contact") == {"search": "bcd.fr contact"}
    assert compile_hybrid_usage_cql("dc.comics batman") == {"search": "dc.comics batman"}


def test_known_cql_errors_are_not_silently_downgraded_to_free_text():
    with pytest.raises(ValueError, match="OR can combine values from one field only"):
        compile_hybrid_usage_cql("auteur = Ponti OR titre = X")
    with pytest.raises(ValueError, match="Invalid CQL"):
        compile_hybrid_usage_cql('dc.title all "Petit" AND')
    with pytest.raises(ValueError, match="Unknown CQL field"):
        compile_hybrid_usage_cql('dc.unknown = "value"')
    with pytest.raises(ValueError, match="Unknown CQL relation"):
        compile_hybrid_usage_cql('dc.title around "value"')


def test_strict_integer_ranges_use_adjacent_whole_values_and_decimal_metadata():
    assert compile_usage_cql("dc.date > 2020") == {
        "publication_year_min": 2021,
        "publication_year_max": None,
    }
    assert compile_usage_cql("dc.date < 2020") == {
        "publication_year_min": None,
        "publication_year_max": 2019,
    }
    assert compile_usage_cql(
        "stats.rotation > 2",
        include_ui_metadata=True,
    ) == {
        "rotation_min": nextafter(2.0, float("inf")),
        "rotation_max": None,
        "_cql_strict_bounds": {"rotation_min": {"relation": ">", "value": 2.0}},
    }


def test_server_choice_any_keeps_numeric_terms_as_text_after_rebuild():
    assert compile_hybrid_usage_cql(
        'cql.serverChoice any "1984" OR cql.serverChoice any "orwell"'
    ) == {"search_any_groups": [{"relation": "any", "values": ["1984", "orwell"]}]}


def test_hybrid_search_recognizes_status_aliases_and_valid_isbns():
    assert compile_hybrid_usage_cql("statut = disponible") == {
        "search_fields_all": {"status": ["available"]}
    }
    assert compile_hybrid_usage_cql("9780306406157") == {
        "search_fields_exact": {"identifier": ["isbn:9780306406157"]}
    }
    assert compile_hybrid_usage_cql("author = Ponti", language="fr") == {
        "search_fields_all": {"creator": ["Ponti"]}
    }
    assert compile_hybrid_usage_cql("auteur = Ponti", language="en") == {
        "search_fields_all": {"creator": ["Ponti"]}
    }


def test_french_boolean_words_remain_search_text_and_are_not_operators():
    assert compile_hybrid_usage_cql("chien et pourri") == {"search": "chien et pourri"}
    assert compile_hybrid_usage_cql("et ou") == {"search": "et ou"}
    assert compile_hybrid_usage_cql('cql.serverChoice all "et ou"') == {"search": "et ou"}
    assert compile_hybrid_usage_cql("auteur = Ponti OU auteur = Claude") == {
        "search_field_conditions": [
            {"field": "creator", "relation": "=", "values": ["Ponti"]},
            {"field": "creator", "relation": "=", "values": ["Claude"]},
        ],
        "search": "OU",
    }
    assert compile_hybrid_usage_cql("rayon == BD SAUF") == {
        "shelf": ["BD"],
        "search_fields_exact": {"shelf": ["BD"]},
        "search": "SAUF",
    }


def test_hybrid_search_batches_prefixed_barcodes_and_keeps_invalid_values_as_text():
    assert compile_hybrid_usage_cql(
        ".101\n.102",
        item_barcode_prefix=".",
    ) == {"barcode_constraints": [["101", "102"]]}


def test_barcode_constraints_allow_imported_codes_without_a_prefix():
    assert compile_usage_cql(
        'bcd.barcode any "BK001"',
        item_barcode_prefix=None,
        item_id_validation_regex=r"^\d{1,6}$",
    ) == {"barcode_constraints": [["BK001"]]}
    mixed = compile_hybrid_usage_cql("1984 et auteur = Orwell")
    assert "barcode_constraints" not in mixed
    assert compile_hybrid_usage_cql("9780306406158") == {"search": "9780306406158"}
    assert compile_hybrid_usage_cql(
        'bcd.barcode any ".101 .102"',
        item_barcode_prefix=".",
    ) == {"barcode_constraints": [["101", "102"]]}
