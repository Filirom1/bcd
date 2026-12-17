"""BnF data.bnf.fr SPARQL endpoint profile."""

import re

from ..profile import (
    SparqlProfile,
    SparqlQueryProfile,
    SparqlTargetConfig,
    sparql_string_literal,
)


def _virtuoso_full_text_literal(value: str) -> str:
    """Encode search words as a Virtuoso full-text AND expression."""
    words = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if not words:
        raise ValueError("BnF full-text searches require at least one word")
    expression = " AND ".join(f"'{word}'" for word in words)
    return sparql_string_literal(expression)


BNF_TARGET = SparqlTargetConfig(
    "https://data.bnf.fr/sparql",
    default_graph_uris=("http://data.bnf.fr",),
)

_BIBLIOGRAPHIC_FIELDS = """
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT STR(?isbn_value); SEPARATOR=" || ") AS ?isbns)
    WHERE {
      { ?item bnf-onto:ean ?isbn_value . }
      UNION
      { ?item bnf-onto:isbn ?isbn_value . }
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT STR(?issn_value); SEPARATOR=" || ") AS ?issns)
    WHERE { ?item bibo:issn ?issn_value . }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (SAMPLE(?title_value) AS ?title)
    WHERE { ?item dcterms:title ?title_value . }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT STR(?author_value); SEPARATOR=" || ") AS ?authors)
    WHERE {
      ?item rdarelationships:expressionManifested ?author_expression .
      ?author_expression marcrel:aut ?author_item .
      ?author_item foaf:name ?author_name .
      OPTIONAL { ?author_item foaf:familyName ?author_family . }
      OPTIONAL { ?author_item foaf:givenName ?author_given . }
      BIND(
        IF(BOUND(?author_family),
          CONCAT(STR(?author_family), IF(BOUND(?author_given), CONCAT(", ", STR(?author_given)), "")),
          STR(?author_name)
        ) AS ?author_value
      )
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT STR(?publisher_value); SEPARATOR=" || ") AS ?publisher)
    WHERE { ?item rda:publishersName ?publisher_value . }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (MAX(REPLACE(STR(?date_value), "^([0-9]{4}).*$", "$1")) AS ?publication_year)
    WHERE { ?item dcterms:date ?date_value . }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (SAMPLE(?language_value) AS ?language)
    WHERE {
      ?item rdarelationships:expressionManifested ?language_expression .
      ?language_expression dcterms:language ?language_uri .
      BIND(REPLACE(STR(?language_uri), "^.*/", "") AS ?language_value)
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (MAX(STR(?description_value)) AS ?description)
    WHERE { ?item dcterms:description ?description_value . }
    GROUP BY ?item
  }
}
"""

_BNF_SELECT = (
    "?item ?title ?isbns ?issns ?authors ?publisher ?publication_year ?language ?description"
)

BNF_PROFILE = SparqlProfile(
    name="bnf",
    query=SparqlQueryProfile(
        prefixes={
            "bif": "bif:",
            "bnf-onto": "http://data.bnf.fr/ontology/bnf-onto/",
            "bibo": "http://purl.org/ontology/bibo/",
            "dcterms": "http://purl.org/dc/terms/",
            "foaf": "http://xmlns.com/foaf/0.1/",
            "marcrel": "http://id.loc.gov/vocabulary/relators/",
            "rda": "http://rdvocab.info/Elements/",
            "rdarelationships": "http://rdvocab.info/RDARelationshipsWEMI/",
        },
        result_pattern=_BIBLIOGRAPHIC_FIELDS,
        select_clause=_BNF_SELECT,
        search_term_encoders={
            "title": _virtuoso_full_text_literal,
            "author": _virtuoso_full_text_literal,
            "any": _virtuoso_full_text_literal,
        },
        search_patterns={
            "isbn": ("{ ?item bnf-onto:ean {term} . } UNION " "{ ?item bnf-onto:isbn {term} . }"),
            "issn": "?item bibo:issn {term} .",
            "title": "?item dcterms:title ?search_title . ?search_title bif:contains {term} .",
            "author": (
                "?item rdarelationships:expressionManifested ?expression . "
                "?expression marcrel:aut ?person . ?person foaf:name ?search_author . "
                "?search_author bif:contains {term} ."
            ),
            "any": (
                "{ ?item dcterms:title ?match . ?match bif:contains {term} . } UNION "
                "{ ?item rdarelationships:expressionManifested ?expression . "
                "?expression marcrel:aut ?person . ?person foaf:name ?match . "
                "?match bif:contains {term} . }"
            ),
        },
    ),
)

__all__ = ["BNF_PROFILE", "BNF_TARGET"]
