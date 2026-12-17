"""Wikidata Query Service SPARQL profile."""

from ..profile import (
    SparqlProfile,
    SparqlQueryProfile,
    SparqlTargetConfig,
)


def _entity_search_pattern(output_variable: str, *, limit: int = 10) -> str:
    """Build a language-aware search-index query for a Wikidata entity."""
    return (
        "SERVICE wikibase:mwapi { "
        'bd:serviceParam wikibase:api "EntitySearch" ; '
        'wikibase:endpoint "www.wikidata.org" ; '
        "mwapi:language {language} ; "
        "mwapi:search {term} ; "
        f'wikibase:limit "{limit}" . '
        f"?{output_variable} wikibase:apiOutputItem mwapi:item . "
        "}"
    )


_BOOK_ENTITY_PATTERN = """
{
  { ?item wdt:P31/wdt:P279* wd:Q571 . }
  UNION
  { ?item wdt:P31 wd:Q7725634 . }
  UNION
  {
    ?item wdt:P31 wd:Q3331189 .
    ?item wdt:P629 ?literary_work .
    {
      { ?literary_work wdt:P31/wdt:P279* wd:Q571 . }
      UNION
      { ?literary_work wdt:P31 wd:Q7725634 . }
    }
  }
}
"""


_BIBLIOGRAPHIC_FIELDS = """
VALUES ?item { {item_uris} }
OPTIONAL {
  { SELECT ?item (MAX(?title_value) AS ?title)
    WHERE {
      VALUES ?item { {item_uris} }
      ?item rdfs:label ?title_value .
      FILTER(LANGMATCHES(LANG(?title_value), {language}))
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT STR(?isbn_value); SEPARATOR=" || ") AS ?isbns)
    WHERE {
      VALUES ?item { {item_uris} }
      { ?item wdt:P212 ?isbn_value . }
      UNION
      { ?item wdt:P957 ?isbn_value . }
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT STR(?issn_value); SEPARATOR=" || ") AS ?issns)
    WHERE {
      VALUES ?item { {item_uris} }
      ?item wdt:P236 ?issn_value .
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (SAMPLE(REPLACE(STR(?cover_image), "^http:", "https:")) AS ?cover_url)
    WHERE {
      VALUES ?item { {item_uris} }
      ?item wdt:P18 ?cover_image .
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT ?author_label; SEPARATOR=" || ") AS ?authors)
    WHERE {
      {
        SELECT ?item ?author_item
          (MAX(IF(LANGMATCHES(LANG(?author_name), {language}), STR(?author_name), "")) AS ?author_preferred)
          (SAMPLE(STR(?author_name)) AS ?author_fallback)
        WHERE {
          VALUES ?item { {item_uris} }
          { ?item wdt:P50 ?author_item . }
          UNION
          { ?item wdt:P629 ?author_work_item . ?author_work_item wdt:P50 ?author_item . }
          ?author_item rdfs:label ?author_name .
        }
        GROUP BY ?item ?author_item
      }
      BIND(IF(?author_preferred != "", ?author_preferred, ?author_fallback) AS ?author_label)
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT STR(?publisher_value); SEPARATOR=" || ") AS ?publisher)
    WHERE {
      VALUES ?item { {item_uris} }
      ?item wdt:P123 ?publisher_item .
      ?publisher_item rdfs:label ?publisher_label .
      FILTER(LANGMATCHES(LANG(?publisher_label), {language}))
      BIND(STR(?publisher_label) AS ?publisher_value)
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (MAX(YEAR(?publication_date)) AS ?publication_year)
    WHERE {
      VALUES ?item { {item_uris} }
      ?item wdt:P577 ?publication_date .
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (MAX(?page_value) AS ?page_count)
    WHERE {
      VALUES ?item { {item_uris} }
      ?item wdt:P1104 ?page_value .
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (SAMPLE(?language_value) AS ?language)
    WHERE {
      VALUES ?item { {item_uris} }
      ?item wdt:P407 ?language_item . ?language_item wdt:P424 ?language_value .
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (GROUP_CONCAT(DISTINCT ?keyword_label; SEPARATOR=" || ") AS ?keywords)
    WHERE {
      {
        SELECT ?item ?keyword_item
          (MAX(IF(LANGMATCHES(LANG(?keyword_name), {language}), STR(?keyword_name), "")) AS ?keyword_preferred)
          (SAMPLE(STR(?keyword_name)) AS ?keyword_fallback)
        WHERE {
          VALUES ?item { {item_uris} }
          {
            { ?item wdt:P136 ?keyword_item . }
            UNION
            { ?item wdt:P921 ?keyword_item . }
          }
          UNION
          {
            ?item wdt:P629 ?keyword_work_item .
            {
              { ?keyword_work_item wdt:P136 ?keyword_item . }
              UNION
              { ?keyword_work_item wdt:P921 ?keyword_item . }
            }
          }
          ?keyword_item rdfs:label ?keyword_name .
        }
        GROUP BY ?item ?keyword_item
      }
      BIND(IF(?keyword_preferred != "", ?keyword_preferred, ?keyword_fallback) AS ?keyword_label)
    }
    GROUP BY ?item
  }
}
OPTIONAL {
  { SELECT ?item (MAX(STR(?description_value)) AS ?description)
    WHERE {
      VALUES ?item { {item_uris} }
      ?item schema:description ?description_value .
      FILTER(LANGMATCHES(LANG(?description_value), {language}))
    }
    GROUP BY ?item
  }
}
"""

_WIKIDATA_SELECT = """
?item ?title ?isbns ?issns ?authors ?publisher ?publication_year
?page_count ?language ?keywords ?description ?cover_url
"""

WIKIDATA_TARGET = SparqlTargetConfig(
    "https://query.wikidata.org/sparql",
    rate_limit=1,
    headers={"User-Agent": "BCD-async-sparql/0.1 (https://github.com/Filirom1/bcd)"},
    method="POST",
)

WIKIDATA_PROFILE = SparqlProfile(
    name="wikidata",
    query=SparqlQueryProfile(
        prefixes={
            "bd": "http://www.bigdata.com/rdf#",
            "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
            "schema": "http://schema.org/",
            "wd": "http://www.wikidata.org/entity/",
            "wikibase": "http://wikiba.se/ontology#",
            "wdt": "http://www.wikidata.org/prop/direct/",
            "mwapi": "https://www.mediawiki.org/ontology#API/",
        },
        enrichment_pattern=_BIBLIOGRAPHIC_FIELDS,
        enrichment_select_clause=_WIKIDATA_SELECT,
        select_clause="DISTINCT ?item",
        group_by=(),
        limit_candidates=False,
        search_patterns={
            "isbn": (
                "VALUES ?isbn_search { {terms} } "
                "{ { ?item wdt:P212 ?isbn_search . } UNION "
                "{ ?item wdt:P957 ?isbn_search . } }"
            ),
            "issn": "?item wdt:P236 {term} .",
            "title": _entity_search_pattern("item", limit=50) + _BOOK_ENTITY_PATTERN,
            "author": (
                _entity_search_pattern("person")
                + " "
                "{ { ?item wdt:P50 ?person . } UNION "
                "{ ?item wdt:P629 ?work . ?work wdt:P50 ?person . } } "
                + _BOOK_ENTITY_PATTERN
            ),
        },
    ),
)

__all__ = ["WIKIDATA_PROFILE", "WIKIDATA_TARGET"]
