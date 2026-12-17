"""Async Google Books API client and Google volume normalization.

This provider implements the shared :class:`AsyncCatalogClient` contract while
keeping Google Books query construction, ranking, and JSON parsing local to its
own client implementation.
"""

import logging
import re
from typing import Optional

import httpx
from marc_records import normalize_isbns

from src.bcd_api.services._catalog_utils import token_overlap as _token_overlap
from src.shared.catalog_providers import CatalogProviderDefinition
from src.shared.constants import MediumType, TargetAudience

from ..client import AsyncHTTPProviderClient

logger = logging.getLogger(__name__)

CATALOG_PROVIDER = CatalogProviderDefinition(
    source="google_books",
    default_timeout=2,
    identifier_types=frozenset({"isbn"}),
    profile_id="google_books",
    label_key="cataloging.source_google_books",
    coverage_label="International",
    test_query="9782070612758",
    cover_setting_fields=("cover_google_books_enabled",),
)

GOOGLE_BOOKS_URL = "https://www.googleapis.com/books/v1/volumes"
_MIN_REQUEST_INTERVAL = 1.0
_api_key: Optional[str] = None


def configure(api_key: Optional[str] = None, rate_limit: int = 1) -> None:
    """Apply Google Books settings before opening the shared async client."""
    global _api_key, _MIN_REQUEST_INTERVAL
    _api_key = api_key or None
    _MIN_REQUEST_INTERVAL = 1.0 / max(rate_limit, 1)


def _parse_year(date_str: Optional[str]) -> Optional[int]:
    """Extract year from a Google Books publishedDate."""
    if not date_str:
        return None
    match = re.search(r"(\d{4})", date_str)
    return int(match.group(1)) if match else None


def _extract_isbn(identifiers: list) -> Optional[str]:
    """Prefer ISBN-13, falling back to ISBN-10."""
    if not identifiers:
        return None
    by_type = {entry.get("type"): entry.get("identifier") for entry in identifiers}
    return by_type.get("ISBN_13") or by_type.get("ISBN_10")


def _parse_volume(volume: dict) -> dict:
    """Convert a Google Books volumeInfo object to BCD bibliographic data."""
    info = volume.get("volumeInfo", {})
    authors = []
    for author in info.get("authors", []):
        parts = author.rsplit(" ", 1)
        authors.append(f"{parts[1]}, {parts[0]}" if len(parts) == 2 else author)

    result: dict = {
        "title": info.get("title", ""),
        "medium_type": MediumType.LIVRE.value,
        "target_audience": TargetAudience.CHILD.value,
        "language": info.get("language", ""),
    }
    if info.get("subtitle"):
        result["subtitle"] = info["subtitle"]
    if authors:
        result["authors"] = authors
    if info.get("publisher"):
        result["publisher"] = info["publisher"]
    year = _parse_year(info.get("publishedDate"))
    if year:
        result["publication_year"] = year
    if info.get("description"):
        result["description"] = re.sub(r"<[^>]+>", "", info["description"])
    if info.get("pageCount"):
        result["page_count"] = info["pageCount"]
    if info.get("categories"):
        result["keywords"] = info["categories"]
    isbn = _extract_isbn(info.get("industryIdentifiers", []))
    if isbn:
        result["isbn"] = isbn.replace("-", "")
    thumbnail = info.get("imageLinks", {}).get("thumbnail")
    if thumbnail:
        result["cover_url"] = thumbnail
    return result


class AsyncGoogleBooksClient(AsyncHTTPProviderClient):
    """Google Books implementation of the common async catalog contract."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        rate_limit: Optional[float] = None,
        max_concurrency: int = 2,
        timeout: float = 10,
        max_attempts: int = 1,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30,
        language: str | None = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        configured_rate = 1 / _MIN_REQUEST_INTERVAL
        super().__init__(
            rate_limit=configured_rate if rate_limit is None else rate_limit,
            max_concurrency=max_concurrency,
            timeout=timeout,
            max_attempts=max_attempts,
            retry_base_delay=retry_base_delay,
            retry_max_delay=retry_max_delay,
            transport=transport,
            sleep=sleep,
        )
        self.api_key = _api_key if api_key is None else api_key or None
        self.set_language(language)

    def set_language(self, language: str | None) -> None:
        """Set the configured language used to filter text search results."""
        value = str(language or "").strip().lower()
        self.language = value.split("-", 1)[0]

    def _language_params(self, params: dict) -> dict:
        """Add Google Books' language restriction when a setting is available."""
        result = dict(params)
        if self.language:
            result["langRestrict"] = self.language
        return result

    async def _get_data(self, params: dict, timeout: Optional[float]) -> Optional[dict]:
        request_params = dict(params)
        if self.api_key:
            request_params["key"] = self.api_key
        try:
            response = await self._get(GOOGLE_BOOKS_URL, params=request_params, timeout=timeout)
            return response.json()
        except httpx.TimeoutException:
            logger.error("Google Books API timeout")
            raise
        except httpx.HTTPStatusError as exc:
            logger.error("Google Books API HTTP error: %s", exc.response.status_code)
            raise
        except httpx.HTTPError as exc:
            logger.error("Google Books API error: %s", exc)
            raise

    async def search_by_isbn(self, isbn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Look up one edition by ISBN."""
        try:
            normalized_values = normalize_isbns([isbn])
        except ValueError:
            logger.warning("Invalid ISBN: %s", isbn)
            return None
        if not normalized_values:
            return None
        normalized = normalized_values[0]
        logger.info("Searching Google Books for ISBN: %s", normalized)
        data = await self._get_data({"q": f"isbn:{normalized}", "maxResults": 1}, timeout)
        if not data or data.get("totalItems", 0) == 0:
            logger.info("ISBN %s not found in Google Books", normalized)
            return None
        items = data.get("items", [])
        return _parse_volume(items[0]) if items else None

    async def find_covers(self, isbn: str, *, timeout: Optional[float] = None) -> list[str]:
        """Expose this notice's cover through the shared cover-provider contract."""
        notice = await self.search_by_isbn(isbn, timeout=timeout)
        cover_url = notice.get("cover_url") if notice else None
        return [cover_url] if cover_url else []

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Search and score title/author candidates, returning at most one match."""
        if limit < 1:
            raise ValueError("limit must be positive")
        if not title:
            return []
        clean_title = re.sub(r'["\']', " ", title).strip()
        clean_author = re.sub(r'["\']', " ", author_lastname).strip()
        query = f"intitle:{clean_title}"
        if clean_author:
            query += f" inauthor:{clean_author}"
        data = await self._get_data(self._language_params({"q": query, "maxResults": 5}), timeout)
        if not data or data.get("totalItems", 0) == 0:
            return []

        best_score = 0.0
        best_item = None
        for item in data.get("items", []):
            info = item.get("volumeInfo", {})
            found_title = info.get("title", "")
            found_authors = " ".join(info.get("authors", []))
            title_score = _token_overlap(title, found_title)
            author_score = (
                _token_overlap(author_lastname, found_authors) if author_lastname else 0.5
            )
            score = (
                title_score * 0.85 + author_score * 0.15
                if title_score >= 1.0
                else title_score * 0.65 + author_score * 0.35
            )
            if score > best_score:
                best_score, best_item = score, item

        if best_item is None or best_score < 0.45:
            logger.info(
                "No confident Google Books match for '%s' (best score: %.2f)",
                title,
                best_score,
            )
            return []
        result = _parse_volume(best_item)
        result["_confidence"] = "high" if best_score >= 0.75 else "low"
        result["_score"] = round(best_score, 3)
        return [result]

    async def search_by_text(
        self,
        query: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Search titles in the configured language and return bounded records."""
        clean_query = re.sub(r'["\\]', " ", (query or "")).strip()
        if not clean_query:
            return []
        result_limit = min(max(int(limit), 1), 10)
        data = await self._get_data(
            self._language_params({"q": clean_query, "maxResults": result_limit}),
            timeout,
        )
        if not data:
            return []
        results = []
        for item in data.get("items", []):
            result = _parse_volume(item)
            if result.get("title"):
                results.append(result)
                if len(results) == result_limit:
                    break
        return results
