"""Composable SPARQL endpoint and query profiles."""

from collections.abc import Mapping
from dataclasses import dataclass, field
import re
from types import MappingProxyType
from typing import Callable, Literal
from urllib.parse import urlsplit


@dataclass(frozen=True)
class SparqlTargetConfig:
    """HTTP endpoint and request policy for one SPARQL service."""

    endpoint: str
    timeout: float = 20.0
    rate_limit: float = 0.0
    headers: Mapping[str, str] = field(default_factory=dict)
    auth: tuple[str, str] | None = None
    method: Literal["GET", "POST"] = "POST"
    default_graph_uris: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("SPARQL endpoint must not be empty")
        if self.timeout <= 0 or self.rate_limit < 0:
            raise ValueError("Invalid SPARQL target timeout or rate limit")
        if not isinstance(self.method, str) or self.method.upper() not in {"GET", "POST"}:
            raise ValueError("SPARQL HTTP method must be GET or POST")
        if self.auth is not None and (len(self.auth) != 2 or not all(self.auth)):
            raise ValueError("SPARQL HTTP basic auth requires a username and password")
        graph_uris = tuple(self.default_graph_uris)
        if any(not isinstance(uri, str) or not uri.strip() for uri in graph_uris):
            raise ValueError("SPARQL default graph URIs must not be empty")
        object.__setattr__(self, "method", self.method.upper())
        object.__setattr__(self, "headers", MappingProxyType(dict(self.headers)))
        object.__setattr__(self, "default_graph_uris", graph_uris)


@dataclass(frozen=True)
class SparqlLabelResolver:
    """Resolve labels for related entity URIs returned by a search profile."""

    identifiers_variable: str
    output_variable: str
    where_pattern: str

    def __post_init__(self) -> None:
        variable_pattern = r"[A-Za-z_][A-Za-z0-9_]*"
        if not re.fullmatch(variable_pattern, self.identifiers_variable) or not re.fullmatch(
            variable_pattern, self.output_variable
        ):
            raise ValueError("SPARQL label resolver variables must be valid variable names")
        if not self.where_pattern.strip() or "{uris}" not in self.where_pattern:
            raise ValueError("SPARQL label resolver patterns must contain {uris}")


@dataclass(frozen=True)
class SparqlQueryProfile:
    """Prefixes and reusable WHERE patterns for named search fields.

    Patterns are trusted profile configuration and may contain ``{term}`` or
    ``{terms}``, replaced with correctly escaped SPARQL string literals. A
    profile can also use ``{language}`` for a quoted language value and
    ``{language_tag}`` for a validated RDF language tag. Profiles can add
    shared ``result_pattern`` clauses and customize ``select_clause`` and
    ``group_by`` for provider-specific result aggregation; defaults retain
    ``SELECT *`` behavior. ``limit_candidates`` applies a bounded distinct
    ``?item`` subquery before result enrichment to limit join growth.
    ``search_term_encoders`` can provide a field-specific encoder that returns
    a valid SPARQL string literal for endpoint-specific search syntax.
    """

    prefixes: Mapping[str, str] = field(default_factory=dict)
    search_patterns: Mapping[str, str] = field(default_factory=dict)
    result_pattern: str = ""
    select_clause: str = "*"
    group_by: tuple[str, ...] = ()
    limit_candidates: bool = False
    enrichment_pattern: str = ""
    enrichment_select_clause: str = ""
    label_resolvers: tuple[SparqlLabelResolver, ...] = ()
    search_term_encoders: Mapping[str, Callable[[str], str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        prefixes = dict(self.prefixes)
        if any(
            not isinstance(name, str) or not name or not isinstance(iri, str) or not iri
            for name, iri in prefixes.items()
        ):
            raise ValueError("SPARQL prefix names and IRIs must not be empty")
        patterns = dict(self.search_patterns)
        if any(
            not isinstance(name, str)
            or not name
            or not isinstance(pattern, str)
            or not any(placeholder in pattern for placeholder in ("{term}", "{terms}"))
            for name, pattern in patterns.items()
        ):
            raise ValueError("SPARQL search patterns must be named and contain {term} or {terms}")
        term_encoders = dict(self.search_term_encoders)
        if any(
            field_name not in patterns or not callable(encoder)
            for field_name, encoder in term_encoders.items()
        ):
            raise ValueError("SPARQL term encoders must reference known search fields")
        if not isinstance(self.select_clause, str) or not self.select_clause.strip():
            raise ValueError("SPARQL SELECT clause must not be empty")
        if not isinstance(self.result_pattern, str):
            raise ValueError("SPARQL result pattern must be a string")
        if not isinstance(self.enrichment_pattern, str):
            raise ValueError("SPARQL enrichment pattern must be a string")
        if not isinstance(self.enrichment_select_clause, str):
            raise ValueError("SPARQL enrichment SELECT clause must be a string")
        if bool(self.enrichment_pattern) != bool(self.enrichment_select_clause.strip()):
            raise ValueError("SPARQL enrichment patterns and SELECT clauses must be configured together")
        if self.enrichment_pattern and "{item_uris}" not in self.enrichment_pattern:
            raise ValueError("SPARQL enrichment patterns must contain {item_uris}")
        if not isinstance(self.limit_candidates, bool):
            raise ValueError("SPARQL candidate limiting must be a boolean")
        group_by = tuple(self.group_by)
        label_resolvers = tuple(self.label_resolvers)
        if any(
            not isinstance(expression, str) or not expression.strip() for expression in group_by
        ):
            raise ValueError("SPARQL GROUP BY expressions must not be empty")
        object.__setattr__(self, "prefixes", MappingProxyType(prefixes))
        object.__setattr__(self, "search_patterns", MappingProxyType(patterns))
        object.__setattr__(self, "search_term_encoders", MappingProxyType(term_encoders))
        object.__setattr__(self, "group_by", group_by)
        object.__setattr__(self, "label_resolvers", label_resolvers)


@dataclass(frozen=True)
class SparqlProfile:
    """Provider-specific query conventions for a generic SPARQL endpoint."""

    name: str
    query: SparqlQueryProfile = field(default_factory=SparqlQueryProfile)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("SPARQL profile must define a name")

    def build_search_query(
        self,
        field: str | Mapping[str, str],
        value: str | tuple[str, ...] | list[str] | None = None,
        *,
        limit: int = 20,
        offset: int = 0,
        language: str | None = None,
    ) -> str:
        """Build a bounded SELECT query for one or more named search fields.

        A mapping combines its field patterns with AND semantics. Profiles
        should bind their shared result entity to ``?item`` for conjunctions.
        """
        if isinstance(field, str):
            if value is None:
                raise TypeError("A value is required for a single SPARQL search field")
            terms = [(field, value)]
        else:
            if value is not None:
                raise TypeError("Pass either one field/value pair or a field mapping")
            terms = list(field.items())
            if not terms:
                raise ValueError("At least one SPARQL search field is required")

        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("SPARQL limit must be a positive integer")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("SPARQL offset must be a non-negative integer")
        uses_language = any(
            "{language}" in value or "{language_tag}" in value
            for value in (
                *self.query.search_patterns.values(),
                self.query.result_pattern,
                self.query.select_clause,
                *self.query.group_by,
            )
        )
        language_value = str(language or "").strip()
        if uses_language and not re.fullmatch(
            r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", language_value
        ):
            raise ValueError(f"{self.name} SPARQL searches require a valid language tag")
        language_value = language_value.lower()

        def apply_language(pattern: str) -> str:
            pattern = pattern.replace("{language_tag}", language_value)
            if "{language}" in pattern:
                pattern = pattern.replace("{language}", sparql_string_literal(language_value))
            return pattern

        patterns = []
        for name, search_value in terms:
            if name not in self.query.search_patterns:
                raise ValueError(f"Unknown {self.name} SPARQL search field: {name}")
            values = (search_value,) if isinstance(search_value, str) else tuple(search_value)
            if not values or any(not item.strip() for item in values):
                raise ValueError("SPARQL search values must not be empty")
            encoder = self.query.search_term_encoders.get(name, sparql_string_literal)

            def encode_term(item: str) -> str:
                encoded = encoder(item)
                if not isinstance(encoded, str) or not encoded.strip():
                    raise ValueError(f"SPARQL term encoder for {name} returned an empty value")
                return encoded

            pattern = self.query.search_patterns[name]
            if "{terms}" in pattern:
                literals = " ".join(encode_term(item) for item in values)
                patterns.append(apply_language(pattern.replace("{terms}", literals)))
            else:
                variants = [
                    apply_language(pattern.replace("{term}", encode_term(item)))
                    for item in values
                ]
                patterns.append(
                    variants[0]
                    if len(variants) == 1
                    else "\nUNION\n".join(f"{{\n{variant}\n}}" for variant in variants)
                )
        search_pattern = (
            patterns[0] if len(patterns) == 1 else "\n".join(f"{{\n{item}\n}}" for item in patterns)
        )
        if self.query.limit_candidates:
            candidate_limit = limit + offset
            pattern = (
                "{ SELECT DISTINCT ?item WHERE {\n"
                f"{search_pattern}\n"
                f"}} LIMIT {candidate_limit} }}"
            )
        else:
            pattern = search_pattern
        if self.query.result_pattern:
            pattern = f"{pattern}\n{apply_language(self.query.result_pattern)}"
        prefixes = "\n".join(f"PREFIX {name}: <{iri}>" for name, iri in self.query.prefixes.items())
        select_clause = apply_language(self.query.select_clause)
        group_expressions = tuple(apply_language(expr) for expr in self.query.group_by)
        group_by = f"\nGROUP BY {' '.join(group_expressions)}" if group_expressions else ""
        return (
            f"{prefixes}\nSELECT {select_clause} WHERE {{\n{pattern}\n}}"
            f"{group_by}\nLIMIT {limit} OFFSET {offset}"
        )

    def build_enrichment_query(
        self,
        entity_uris: tuple[str, ...] | list[str],
        *,
        language: str | None = None,
    ) -> str:
        """Build a bounded query to enrich already selected entity URIs."""
        if not self.query.enrichment_pattern:
            raise ValueError(f"{self.name} SPARQL profile has no enrichment query")
        language_value = str(language or "").strip()
        if not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", language_value):
            raise ValueError(f"{self.name} SPARQL enrichment requires a valid language tag")
        uris = tuple(dict.fromkeys(entity_uris))
        if not uris:
            raise ValueError("At least one entity URI is required for SPARQL enrichment")
        iri_values = " ".join(sparql_iri_reference(uri) for uri in uris)
        pattern = self.query.enrichment_pattern.replace("{item_uris}", iri_values)
        normalized_language = language_value.lower()
        pattern = pattern.replace(
            "{language_tag}", normalized_language
        ).replace("{language}", sparql_string_literal(normalized_language))
        prefixes = "\n".join(f"PREFIX {name}: <{iri}>" for name, iri in self.query.prefixes.items())
        return (
            f"{prefixes}\nSELECT {self.query.enrichment_select_clause} WHERE {{\n"
            f"{pattern}\n}}"
        )

    def build_label_resolution_query(
        self,
        resolver: SparqlLabelResolver,
        entity_uris: tuple[str, ...] | list[str],
        *,
        language: str,
    ) -> str:
        """Build a bounded query preferring the selected language per entity.

        The fallback label is sampled because no other language should receive
        a fixed preference. Provider patterns can exclude unusable labels.
        """
        if resolver not in self.query.label_resolvers:
            raise ValueError("The label resolver does not belong to this SPARQL profile")
        if not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", language.strip()):
            raise ValueError("SPARQL label resolution requires a valid language tag")
        uris = tuple(dict.fromkeys(entity_uris))
        if not uris:
            raise ValueError("At least one entity URI is required for label resolution")
        iri_values = " ".join(sparql_iri_reference(uri) for uri in uris)
        where_pattern = resolver.where_pattern.replace("{uris}", iri_values)
        language_literal = sparql_string_literal(language.strip().lower())
        where_pattern = where_pattern.replace("{language}", language_literal)
        prefixes = "\n".join(f"PREFIX {name}: <{iri}>" for name, iri in self.query.prefixes.items())
        return (
            f"{prefixes}\nSELECT ?entity "
            f'(MAX(IF(LANGMATCHES(LANG(?label), {language_literal}), STR(?label), "")) AS ?preferred) '
            "(SAMPLE(STR(?label)) AS ?fallback) "
            f"WHERE {{\n{where_pattern}\n}} GROUP BY ?entity"
        )


def sparql_string_literal(value: str) -> str:
    """Encode an input as a SPARQL double-quoted string literal."""
    if not isinstance(value, str):
        raise TypeError("SPARQL search value must be a string")
    if not value.strip():
        raise ValueError("SPARQL search value must not be empty")
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def sparql_iri_reference(value: str) -> str:
    """Validate an absolute IRI before placing it in a SPARQL IRI reference."""
    if (
        not isinstance(value, str)
        or not urlsplit(value).scheme
        or any(ord(character) <= 0x20 or character in '<>"{}|^`\\' for character in value)
    ):
        raise ValueError("SPARQL entity identifiers must be absolute IRIs")
    return f"<{value}>"
