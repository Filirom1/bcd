import json
from dataclasses import asdict
from pathlib import Path

import pytest

from src.bcd_api.services.cql import (
    Boolean,
    ParsedCQL,
    Term,
    parse_cql,
    prepare_cql_query,
)

CASES_PATH = Path(__file__).parents[2] / "src" / "shared" / "cql_parser_cases.json"
CASES = json.loads(CASES_PATH.read_text(encoding="utf-8"))


def normalize(expression):
    if isinstance(expression, Term):
        normalized = {"type": "term", **asdict(expression)}
        if not normalized["modifiers"]:
            normalized.pop("modifiers")
        else:
            normalized["modifiers"] = [asdict(modifier) for modifier in expression.modifiers]
        return normalized
    if isinstance(expression, Boolean):
        return {
            "type": "boolean",
            "operator": expression.operator,
            "left": normalize(expression.left),
            "right": normalize(expression.right),
        }
    raise TypeError(f"Unsupported CQL expression: {type(expression)!r}")


def normalize_query(query):
    if isinstance(query, ParsedCQL):
        return {
            "expression": normalize(query.expression),
            "sort": [
                {
                    "index": spec.index,
                    "modifiers": [modifier.name for modifier in spec.modifiers],
                }
                for spec in query.sort_specs
            ],
        }
    return query


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_shared_cql_parser_case_matches_normalized_ast(case):
    actual = normalize_query(parse_cql(case["source"]))
    assert actual["expression"] == case["expected_expression"]
    assert actual["sort"] == case.get("expected_sort", [])


def test_prepare_cql_query_ignores_field_syntax_inside_escaped_quoted_values():
    prepared = prepare_cql_query(
        r'dc.title all "Bande \"dessinée\" avec dc.unknown = texte"',
        known_fields={"dc.title"},
    )

    assert prepared is not None
    assert prepared.parsed.expression == Term(
        "dc.title",
        "all",
        'Bande "dessinée" avec dc.unknown = texte',
    )


def test_prepare_cql_query_does_not_find_fields_inside_words():
    prepared = prepare_cql_query(
        "ecolebcd.fr contact",
        known_fields={"cql.serverChoice"},
    )

    assert prepared is not None
    assert prepared.parsed.expression == Term(
        "cql.serverChoice",
        "all",
        "ecolebcd.fr contact",
    )
