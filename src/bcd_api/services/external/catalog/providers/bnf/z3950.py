"""BnF Z39.50 client using the standalone asyncio library and INTERMARC records."""

import logging
import re
from dataclasses import replace
from typing import Optional

import httpx
from marc_records import normalize_issn
from async_z3950 import (
    AND,
    AsyncZ3950Connection,
    BooleanQuery,
    Z3950TargetConfig,
)

from ...adapters import BCDZ3950CatalogClient
from .covers import BNFCoverLookup
from .z3950_profiles import (
    _BNF_AUTHORITY_INDEXES,
    _MATERIAL_TYPES,
    _MAX_ISBN_BATCH_SIZE,
    BNF_INTERMARC_PROFILE,
    BNF_UNIMARC_PROFILE,
    BNFSearchIndex,
)

logger = logging.getLogger(__name__)

_DEFAULT_HOST = "z3950.bnf.fr"
_DEFAULT_PORT = 2211
_DEFAULT_DATABASE = "TOUT-UTF8"
_DEFAULT_USERNAME = "Z3950"
_DEFAULT_PASSWORD = "Z3950_BNF"
_DEFAULT_TIMEOUT = 20.0
_MAX_RESULTS = 10
_MAX_PAGE_SIZE = 1000
_MAX_PAGES = 100
_DEFAULT_RECORD_ENCODING = "utf-8"
_SUPPORTED_RECORD_ENCODINGS = frozenset({"utf-8", "iso-8859-1"})
_DATABASE_ENCODINGS = {
    "TOUT": "iso-5426",
    "TOUT-ANA1": "iso-5426",
    "TOUT-UTF8": "utf-8",
    "TOUT-ANA1-UTF8": "utf-8",
    "TOUT-LATIN1": "iso-8859-1",
    "TOUT-ANA1-LATIN1": "iso-8859-1",
}
_HOST_PATTERN = re.compile(r"[A-Za-z0-9.-]+")


def _validate_bnf_target_encoding(target: Z3950TargetConfig, record_encoding: str) -> None:
    if not _HOST_PATTERN.fullmatch(target.host):
        raise ValueError("Invalid BnF Z39.50 host")
    if not target.database or any(char.isspace() or char == "/" for char in target.database):
        raise ValueError("Invalid BnF Z39.50 database")
    if record_encoding not in _SUPPORTED_RECORD_ENCODINGS:
        raise ValueError(
            f"Unsupported BnF Z39.50 record encoding {record_encoding!r}; "
            f"choose one of {', '.join(sorted(_SUPPORTED_RECORD_ENCODINGS))}"
        )
    expected_encoding = _DATABASE_ENCODINGS.get(target.database)
    if expected_encoding == "iso-5426":
        raise ValueError("BnF ISO 5426 databases are not supported by the current record decoders")
    if expected_encoding is not None and expected_encoding != record_encoding:
        raise ValueError(
            f"BnF database {target.database!r} requires record encoding {expected_encoding!r}"
        )


class AsyncBNFIntermarcClient(BCDZ3950CatalogClient):
    """BnF adapter for profile-specific operations over the shared Z39.50 client."""

    profile_definition = BNF_INTERMARC_PROFILE
    source_name = "bnf"
    catalog_protocol = "z3950-intermarc"

    def __init__(
        self,
        *,
        target: Optional[Z3950TargetConfig] = None,
        record_encoding: Optional[str] = None,
        query_encoding: Optional[str] = None,
        timeout: Optional[float] = None,
        rate_limit: Optional[float] = None,
        max_concurrency: int = 1,
        batch_size: int = _MAX_ISBN_BATCH_SIZE,
        page_size: int = _MAX_PAGE_SIZE,
        max_pages: int = _MAX_PAGES,
        max_attempts: int = 2,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30.0,
        cover_transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        if target is None:
            target = Z3950TargetConfig(
                host=_DEFAULT_HOST,
                port=_DEFAULT_PORT,
                database=_DEFAULT_DATABASE,
                authentication=f"{_DEFAULT_USERNAME}/{_DEFAULT_PASSWORD}",
                timeout=_DEFAULT_TIMEOUT if timeout is None else timeout,
                rate_limit=0.0 if rate_limit is None else rate_limit,
            )
        else:
            target = replace(
                target,
                timeout=target.timeout if timeout is None else timeout,
                rate_limit=target.rate_limit if rate_limit is None else rate_limit,
            )
        if not 1 <= batch_size <= _MAX_ISBN_BATCH_SIZE:
            raise ValueError(f"batch_size must be between 1 and {_MAX_ISBN_BATCH_SIZE}")

        encoding = record_encoding or self.profile_definition.record.encoding
        effective_query_encoding = query_encoding or encoding
        _validate_bnf_target_encoding(target, encoding)
        profile = self.profile_definition
        if (
            profile.record.encoding != encoding
            or profile.query_encoding != effective_query_encoding
        ):
            profile = replace(
                profile,
                record=replace(profile.record, encoding=encoding),
                query_encoding=effective_query_encoding,
            )
        super().__init__(
            target=target,
            profile=profile,
            timeout=target.timeout,
            rate_limit=target.rate_limit,
            max_concurrency=max_concurrency,
            page_size=page_size,
            max_pages=max_pages,
            max_results=_MAX_RESULTS,
            max_attempts=max_attempts,
            batch_size=batch_size,
            retry_base_delay=retry_base_delay,
            retry_max_delay=retry_max_delay,
            connection_factory=AsyncZ3950Connection,
        )
        self._cover_lookup = BNFCoverLookup(timeout=self.timeout, transport=cover_transport)

    async def __aenter__(self) -> "AsyncBNFIntermarcClient":
        await super().__aenter__()
        try:
            await self._cover_lookup.__aenter__()
        except BaseException:
            await super().__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        try:
            await super().__aexit__(exc_type, exc_value, traceback)
        finally:
            await self._cover_lookup.__aexit__(None, None, None)

    async def find_covers(self, isbn: str, *, timeout: Optional[float] = None) -> list[str]:
        """Return a BnF cover URL only when the image API confirms an image."""
        notice = await self.search_by_isbn(isbn, timeout=timeout)
        ark = notice.get("ark") if notice else None
        if not ark:
            return []
        cover_url = await self.find_cover_by_ark(ark, timeout=timeout)
        return [cover_url] if cover_url else []

    async def find_cover_by_ark(
        self, ark: str, *, timeout: Optional[float] = None
    ) -> Optional[str]:
        return await self._cover_lookup.find_cover_by_ark(ark, timeout=timeout)

    async def search_by_issn(self, issn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Look up one periodical through the BnF ISSN Z39.50 index."""
        normalized = normalize_issn(issn or "")
        if not normalized:
            logger.warning("Invalid ISSN for BnF lookup: %r", issn)
            return None
        records = await self.search_by_bnf_index(
            BNFSearchIndex.ISSN,
            normalized,
            limit=1,
            timeout=timeout,
        )
        return records[0] if records else None

    async def search_by_bnf_index(
        self,
        index: BNFSearchIndex | str,
        term: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
        material_type: Optional[str] = None,
    ) -> list[dict]:
        """Keep the public BnF index enum while delegating query mechanics."""
        try:
            search_index = BNFSearchIndex(index)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Unsupported BnF search index: {index!r}") from exc
        if material_type is not None:
            if search_index.value in _BNF_AUTHORITY_INDEXES:
                raise ValueError("Material type can only be combined with bibliographic indexes")
            normalized_type = " ".join((material_type or "").split()).lower()
            if normalized_type not in _MATERIAL_TYPES:
                raise ValueError(
                    f"Unsupported BnF material type {material_type!r}; expected one of "
                    f"{', '.join(sorted(_MATERIAL_TYPES))}"
                )
            query = BooleanQuery(
                AND,
                self.build_index_query(search_index.value, term),
                self.build_index_query("material_type", normalized_type),
            )
        else:
            query = self.build_index_query(search_index.value, term)

        authority_search = search_index.value in _BNF_AUTHORITY_INDEXES
        return await self.search_by_query(
            query,
            limit=limit,
            timeout=timeout,
            record_filter=(
                (lambda record: bool(record.get("label")))
                if authority_search
                else (lambda record: bool(record.get("title")))
            ),
            record_parser=self.profile.record.authority_parser if authority_search else None,
        )


class AsyncBNFUnimarcClient(AsyncBNFIntermarcClient):
    """BnF UNIMARC profile adapter, sharing BnF query and target behavior."""

    profile_definition = BNF_UNIMARC_PROFILE
    catalog_protocol = "z3950-unimarc"
