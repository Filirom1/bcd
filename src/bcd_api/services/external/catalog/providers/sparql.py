"""Map generic SPARQL results into BCD's asynchronous catalog contract."""

import re
from typing import Optional

import httpx
from async_sparql import (
    AsyncSparqlClient,
    SparqlProfile,
    SparqlResult,
    SparqlTargetConfig,
    SparqlTerm,
)
from marc_records import (
    isbn_search_terms,
    normalize_isbns,
    normalize_iso639_2,
    normalize_issn,
    parse_page_count,
)
from stdnum import isbn as stdnum_isbn
from stdnum.exceptions import ValidationError

from ..client import AsyncISBNBulkMixin


class AsyncSparqlCatalogClient(AsyncISBNBulkMixin):
    """Provider-neutral adapter for catalog sources backed by SPARQL profiles."""

    catalog_protocol = "sparql"

    def __init__(
        self,
        *,
        source: str,
        target: SparqlTargetConfig,
        profile: SparqlProfile,
        language: str = "",
        control_identifier_field: str | None = None,
        control_identifier_pattern: str | None = None,
        identifier_medium_types: dict[str, str] | None = None,
        max_concurrency: int = 2,
        max_attempts: int = 2,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        self.source_name = source
        self.profile = profile
        self.language = str(language or "").strip().lower()
        self.control_identifier_field = control_identifier_field
        self.control_identifier_pattern = (
            re.compile(control_identifier_pattern, re.IGNORECASE)
            if control_identifier_pattern
            else None
        )
        self.identifier_medium_types = dict(identifier_medium_types or {})
        self._sparql = AsyncSparqlClient(
            target=target,
            profile=profile,
            max_concurrency=max_concurrency,
            max_attempts=max_attempts,
            transport=transport,
            sleep=sleep,
        )

    @property
    def max_concurrency(self) -> int:
        return self._sparql.max_concurrency

    async def __aenter__(self) -> "AsyncSparqlCatalogClient":
        await self._sparql.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        await self._sparql.__aexit__(exc_type, exc_value, traceback)

    def set_language(self, language: str | None) -> None:
        """Change localized-field preference without reopening the HTTP client."""
        self.language = str(language or "").strip().lower()

    @staticmethod
    def _split_values(value: str, separator: str = " || ") -> list[str]:
        return list(dict.fromkeys(part.strip() for part in value.split(separator) if part.strip()))

    @staticmethod
    def _integer_value(term) -> int | None:
        if not term:
            return None
        try:
            value = float(term.value)
        except (TypeError, ValueError, OverflowError):
            return None
        return int(value) if value.is_integer() else None

    @staticmethod
    def _localized_value(row, field: str, languages: tuple[str, ...], fallback: str | None = None):
        for language in languages:
            term = row.get(f"{field}_{language}")
            if term and term.value and term.value.strip(" |"):
                return term
        return row.get(fallback) if fallback else None

    def _map_results(
        self,
        result,
        *,
        identifier_type: str | None = None,
        identifier_value: str | None = None,
    ) -> list[dict]:
        records = []
        records_by_item = {}
        items_with_preferred_title = set()
        localized_fields = (self.language,) if self.language else ()
        for row in result.bindings:
            item = row.get("item")
            preferred_title = row.get("title")
            label = next(
                (row.get(f"title_{lang}") for lang in localized_fields if row.get(f"title_{lang}")),
                preferred_title or row.get("label") or row.get("match"),
            )
            title = label.value if label else ""
            if not title:
                continue
            item_key = item.value if item and item.type == "uri" else None
            record = records_by_item.get(item_key) if item_key else None
            if record is None:
                record = {
                    "title": title,
                    "source_name": self.source_name,
                    "catalog_protocol": self.catalog_protocol,
                }
                records.append(record)
                if item_key:
                    records_by_item[item_key] = record
                    if preferred_title:
                        items_with_preferred_title.add(item_key)
            elif item_key:
                existing_has_preferred_title = item_key in items_with_preferred_title
                same_language_preference = bool(preferred_title) == existing_has_preferred_title
                if (preferred_title and not existing_has_preferred_title) or (
                    same_language_preference and len(title) > len(record["title"])
                ):
                    record["title"] = title
                    if preferred_title:
                        items_with_preferred_title.add(item_key)
            title_language = preferred_title.language if preferred_title else ""
            if title_language and not record.get("title_language"):
                record["title_language"] = title_language
            authors = self._localized_value(row, "authors", localized_fields, "authors")
            author_values = self._split_values(authors.value) if authors else []
            if author_values:
                record.setdefault("authors", [])
                for value in author_values:
                    if value not in record["authors"]:
                        record["authors"].append(value)
            if item_key:
                identifier_match = (
                    self.control_identifier_pattern.search(item_key)
                    if self.control_identifier_pattern
                    else None
                )
                if identifier_match and self.control_identifier_field:
                    record[self.control_identifier_field] = identifier_match.group(0)
                else:
                    record["reference_url"] = item_key

            cover_url = row.get("cover_url")
            if cover_url and cover_url.value and not record.get("cover_url"):
                record["cover_url"] = cover_url.value

            publisher = self._localized_value(row, "publisher", localized_fields, "publisher")
            if publisher and not record.get("publisher"):
                values = self._split_values(publisher.value)
                if values:
                    record["publisher"] = "; ".join(values)
            publication_year = self._integer_value(row.get("publication_year"))
            if publication_year and not record.get("publication_year"):
                record["publication_year"] = publication_year
            page_count = self._integer_value(row.get("page_count"))
            if page_count and not record.get("page_count"):
                record["page_count"] = page_count
            language = row.get("language")
            if language and not record.get("language"):
                language_value = language.value.rsplit("/", 1)[-1]
                record["language"] = normalize_iso639_2(language_value)
            description = self._localized_value(row, "description", localized_fields, "description")
            if description and description.value and not record.get("description"):
                record["description"] = description.value
            if description and not record.get("page_count"):
                page_count = parse_page_count(description.value)
                if page_count:
                    record["page_count"] = page_count
            keywords = self._localized_value(row, "keywords", localized_fields, "keywords")
            keyword_values = self._split_values(keywords.value) if keywords else []
            if keyword_values:
                record.setdefault("keywords", [])
                for value in keyword_values:
                    if value not in record["keywords"]:
                        record["keywords"].append(value)

            isbn_term = row.get("isbns") or row.get("isbn")
            isbn_values = []
            if isbn_term:
                for raw_value in self._split_values(isbn_term.value):
                    isbn_values.extend(normalize_isbns([raw_value], strict=False))
            if not isbn_values and identifier_type == "isbn" and identifier_value:
                isbn_values = normalize_isbns([identifier_value], strict=False)
            if isbn_values:
                record.setdefault("isbns", [])
                for value in isbn_values:
                    if value not in record["isbns"]:
                        record["isbns"].append(value)
                preferred_isbn = next(
                    (value for value in record["isbns"] if len(value) == 13),
                    record["isbns"][0],
                )
                record["isbn"] = preferred_isbn
            issn_term = row.get("issns") or row.get("issn")
            issn_values = self._split_values(issn_term.value) if issn_term else []
            if not issn_values and identifier_type == "issn" and identifier_value:
                issn_values = [identifier_value]
            if issn_values:
                record.setdefault("issns", [])
                for value in issn_values:
                    if value not in record["issns"]:
                        record["issns"].append(value)
                record["issn"] = record["issns"][0]
            if identifier_type in self.identifier_medium_types:
                record.setdefault("medium_type", self.identifier_medium_types[identifier_type])
        return records

    async def _search_field(
        self,
        field: str,
        value: str | tuple[str, ...],
        *,
        limit: int,
        timeout: Optional[float],
        identifier_type: str | None = None,
        identifier_value: str | None = None,
    ) -> list[dict]:
        if field not in self.profile.query.search_patterns:
            return []
        values = (value,) if isinstance(value, str) else value
        if not values or any(not term.strip() for term in values):
            return []
        result = await self._sparql.search(
            field, value, limit=limit, timeout=timeout, language=self.language or None
        )
        result = await self._resolve_profile_labels(result, timeout=timeout)
        return self._map_results(
            result,
            identifier_type=identifier_type,
            identifier_value=identifier_value,
        )

    async def search_by_isbn(self, isbn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        if "isbn" not in self.profile.query.search_patterns:
            return None
        try:
            normalized = normalize_isbns([isbn])
        except ValueError:
            return None
        if not normalized:
            return None
        search_terms = isbn_search_terms(normalized)
        for form in tuple(search_terms):
            try:
                formatted = stdnum_isbn.format(form)
            except ValidationError:
                continue
            if formatted not in search_terms:
                search_terms.append(formatted)
        records = await self._search_field(
            "isbn",
            tuple(search_terms),
            limit=1,
            timeout=timeout,
            identifier_type="isbn",
            identifier_value=normalized[0],
        )
        return records[0] if records else None

    async def search_by_issn(self, issn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        if "issn" not in self.profile.query.search_patterns:
            return None
        normalized = normalize_issn(issn or "")
        if not normalized:
            return None
        records = await self._search_field(
            "issn",
            normalized,
            limit=1,
            timeout=timeout,
            identifier_type="issn",
            identifier_value=normalized,
        )
        return records[0] if records else None

    async def search_by_text(
        self,
        query: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        field = next(
            (
                name
                for name in ("any", "title", "label")
                if name in self.profile.query.search_patterns
            ),
            None,
        )
        return await self._search_field(field, query, limit=limit, timeout=timeout) if field else []

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        fields = self.profile.query.search_patterns
        if not title.strip() or not author_lastname.strip():
            return []
        if not {"title", "author"}.issubset(fields):
            return []
        result = await self._sparql.search_by_fields(
            {"title": title, "author": author_lastname},
            limit=limit,
            timeout=timeout,
            language=self.language or None,
        )
        result = await self._resolve_profile_labels(result, timeout=timeout)
        return self._map_results(result)

    async def _resolve_profile_labels(self, result, *, timeout: Optional[float]):
        """Resolve related entity labels without assuming any fallback language."""
        if not self.language or not self.profile.query.label_resolvers or not result.bindings:
            return result
        resolved = [dict(row) for row in result.bindings]
        resolvers_by_pattern = {}
        for resolver in self.profile.query.label_resolvers:
            resolvers_by_pattern.setdefault(resolver.where_pattern, []).append(resolver)
        for resolvers in resolvers_by_pattern.values():
            entity_uris = tuple(
                dict.fromkeys(
                    uri
                    for row in resolved
                    for resolver in resolvers
                    for term in (row.get(resolver.identifiers_variable),)
                    if term
                    for uri in self._split_values(term.value)
                    if uri.startswith(("http://", "https://"))
                )
            )
            if not entity_uris:
                continue
            labels = await self._sparql.resolve_labels(
                resolvers[0],
                entity_uris,
                language=self.language,
                timeout=timeout,
            )
            for resolver in resolvers:
                for row in resolved:
                    identifiers = row.get(resolver.identifiers_variable)
                    if not identifiers:
                        continue
                    values = [
                        labels[uri]
                        for uri in self._split_values(identifiers.value)
                        if uri in labels
                    ]
                    if values:
                        row[resolver.output_variable] = SparqlTerm(
                            value=" || ".join(dict.fromkeys(values)), type="literal"
                        )
        return SparqlResult(
            variables=result.variables,
            bindings=tuple(resolved),
            boolean=result.boolean,
            raw_json=result.raw_json,
        )
