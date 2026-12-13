"""Identifier normalization helpers for async catalogue searches."""

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Iterable
from typing import Optional

logger = logging.getLogger(__name__)
_ISBN_CANDIDATE_RE = re.compile(r"(?<![0-9X])(?:[0-9Xx][0-9Xx .-]{8,16}[0-9Xx])(?![0-9X])")


def _has_valid_isbn_checksum(value: str) -> bool:
    if len(value) == 10:
        total = sum((10 - index) * int(digit) for index, digit in enumerate(value[:9]))
        check_digit = 10 if value[-1] == "X" else int(value[-1])
        return (total + check_digit) % 11 == 0
    if len(value) == 13:
        total = sum(
            int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(value[:12])
        )
        return (10 - total % 10) % 10 == int(value[-1])
    return False


def extract_isbns(values: Iterable[str]) -> list[str]:
    """Extract, canonicalize and deduplicate ISBNs from catalogue field values.

    MARC fields often append format/market qualifiers to an ISBN and can repeat
    it in ISBN-10 and ISBN-13 forms. The returned values are canonical ISBN-13
    where possible, preserving first-seen order.
    """
    if isinstance(values, str):
        values = (values,)
    normalized = []
    seen = set()
    for value in values:
        for match in _ISBN_CANDIDATE_RE.finditer(str(value or "")):
            compact = re.sub(r"[-.\s]", "", match.group(0)).upper()
            if not _has_valid_isbn_checksum(compact):
                continue
            candidate = canonical_isbn(compact)
            if candidate and candidate not in seen:
                seen.add(candidate)
                normalized.append(candidate)
    return normalized


def normalize_isbns(isbns: Iterable[str], *, strict: bool = True) -> list[str]:
    """Normalize and deduplicate ISBN-10/13 values without provider assumptions."""
    if isinstance(isbns, str):
        raise ValueError("Pass an iterable of ISBNs, not a single string")

    normalized = []
    seen = set()
    invalid_count = 0
    for isbn in isbns:
        raw = str(isbn or "").strip()
        if not raw:
            continue
        if raw.lower().startswith("isbn:"):
            raw = raw[5:]
        value = re.sub(r"[-.\s]", "", raw).upper()
        if not re.fullmatch(r"(?:[0-9]{9}[0-9X]|[0-9]{13})", value):
            invalid_count += 1
            if strict:
                raise ValueError(f"Invalid ISBN: {isbn!r}")
            continue
        if value not in seen:
            seen.add(value)
            normalized.append(value)

    if invalid_count:
        logger.warning("Skipped %d invalid ISBN value(s) in bulk catalog lookup", invalid_count)
    return normalized


def isbn10_to_isbn13(isbn10: str) -> str:
    if len(isbn10) != 10:
        return isbn10
    base = "978" + isbn10[:9]
    total = sum((3 if index % 2 else 1) * int(digit) for index, digit in enumerate(base))
    return base + str((10 - total % 10) % 10)


def isbn13_to_isbn10(isbn13: str) -> Optional[str]:
    if len(isbn13) != 13 or not isbn13.startswith("978"):
        return None
    base = isbn13[3:12]
    total = sum((10 - index) * int(digit) for index, digit in enumerate(base))
    check = (11 - total % 11) % 11
    return base + ("X" if check == 10 else str(check))


def isbn_forms(isbn: str) -> tuple[Optional[str], Optional[str]]:
    try:
        normalized_values = normalize_isbns([isbn])
    except ValueError:
        return None, None
    if not normalized_values:
        return None, None
    normalized = normalized_values[0]
    if len(normalized) == 10:
        return normalized, isbn10_to_isbn13(normalized)
    if normalized.startswith("978"):
        return isbn13_to_isbn10(normalized), normalized
    return None, normalized


def isbn_search_forms(isbn: str) -> list[str]:
    """Return equivalent ISBN-10/13 search terms, retaining the supplied form."""
    isbn10, isbn13 = isbn_forms(isbn)
    return list(dict.fromkeys(form for form in (isbn, isbn10, isbn13) if form))


def canonical_isbn(isbn: str) -> Optional[str]:
    """Return a canonical ISBN-13 where possible, otherwise normalized ISBN-10."""
    isbn10, isbn13 = isbn_forms(isbn)
    return isbn13 or isbn10


class AsyncISBNBulkMixin:
    """Bounded ordered ISBN lookup for clients without native bulk search.

    Subclasses provide ``search_by_isbn`` and ``max_concurrency``. Results are
    yielded in input-window order; the window bounds queued work, while a
    semaphore bounds active provider requests.
    """

    max_concurrency = 2

    async def iter_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[dict]:
        normalized = normalize_isbns(isbns, strict=False)
        window_size = max(1, self.max_concurrency * 4) if batch_size is None else batch_size
        if window_size < 1:
            raise ValueError("batch_size must be positive")
        semaphore = asyncio.Semaphore(max(1, self.max_concurrency))

        async def lookup(isbn: str) -> Optional[dict]:
            async with semaphore:
                return await self.search_by_isbn(isbn, timeout=timeout)

        for offset in range(0, len(normalized), window_size):
            tasks = [
                asyncio.create_task(lookup(isbn))
                for isbn in normalized[offset : offset + window_size]
            ]
            try:
                records = await asyncio.gather(*tasks)
            except BaseException:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            for record in records:
                if record:
                    yield record

    async def search_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Collect matches for ISBNs using bounded windows."""
        return [
            record async for record in self.iter_many(isbns, batch_size=batch_size, timeout=timeout)
        ]
