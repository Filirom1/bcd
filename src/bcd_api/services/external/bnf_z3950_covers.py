"""BnF-only ARK cover lookup, separate from Z39.50 search and parsing."""

import logging
from typing import Optional

import httpx

from .bnf import _BNF_ARK_PATTERN, _bnf_cover_image_url

logger = logging.getLogger(__name__)


class BNFCoverLookup:
    def __init__(
        self,
        *,
        timeout: float,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.timeout = timeout
        self._transport = transport
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self) -> "BNFCoverLookup":
        self._client = httpx.AsyncClient(
            timeout=self.timeout,
            follow_redirects=True,
            transport=self._transport,
        )
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        client = self._client
        self._client = None
        if client is not None:
            await client.aclose()

    async def find_cover_by_ark(
        self, ark: str, *, timeout: Optional[float] = None
    ) -> Optional[str]:
        if self._client is None:
            raise RuntimeError("Use the BnF cover lookup inside 'async with'")
        match = _BNF_ARK_PATTERN.search(ark)
        if match is None:
            logger.warning("Ignoring invalid BnF ARK for cover lookup: %r", ark)
            return None
        ark = match.group(0)
        cover_url = _bnf_cover_image_url(ark)
        try:
            async with self._client.stream(
                "GET",
                cover_url,
                headers={"Range": "bytes=0-0"},
                timeout=self.timeout if timeout is None else timeout,
            ) as response:
                if response.status_code not in (200, 206):
                    logger.debug(
                        "BnF cover image unavailable for ARK %s (HTTP %s)",
                        ark,
                        response.status_code,
                    )
                    return None
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip()
                if not content_type.casefold().startswith("image/"):
                    logger.warning(
                        "BnF cover endpoint returned unexpected content type for %s: %s",
                        ark,
                        content_type or "missing",
                    )
                    return None
        except httpx.HTTPError as exc:
            logger.warning("BnF cover lookup failed for ARK %s: %s", ark, exc)
            return None
        return cover_url
