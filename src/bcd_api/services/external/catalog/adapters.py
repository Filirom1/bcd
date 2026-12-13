"""Application-level metadata adapters for provider catalogue clients."""

from __future__ import annotations

from dataclasses import replace
from typing import Optional

from async_z3950 import AsyncZ3950CatalogClient, Z3950Profile


class BCDZ3950CatalogClient:
    """Attach BCD source metadata outside the generic Z39.50 library."""

    source_name: Optional[str] = None
    catalog_protocol = "z3950"

    def __init__(self, *, target, profile: Z3950Profile, **options) -> None:
        profile = replace(
            profile,
            record=replace(
                profile.record,
                parser=(
                    with_source(
                        profile.record.parser,
                        protocol=self.catalog_protocol,
                        source=self.source_name,
                    )
                    if profile.record.parser is not None
                    else None
                ),
                authority_parser=(
                    with_source(
                        profile.record.authority_parser,
                        protocol=self.catalog_protocol,
                        source=self.source_name,
                    )
                    if profile.record.authority_parser is not None
                    else None
                ),
            ),
        )
        self._catalog = AsyncZ3950CatalogClient(target=target, profile=profile, **options)

    def __getattr__(self, name: str):
        client = self.__dict__.get("_catalog")
        if client is None:
            raise AttributeError(name)
        return getattr(client, name)

    async def __aenter__(self) -> "BCDZ3950CatalogClient":
        await self._catalog.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        await self._catalog.__aexit__(exc_type, exc_value, traceback)


def with_source(parser, *, protocol: str, source: Optional[str]):
    """Decorate a provider parser with BCD catalogue provenance."""

    def wrapped(raw, **options):
        record = parser(raw, **options)
        if record:
            record["catalog_protocol"] = protocol
            if source:
                record["source_name"] = source
        return record

    return wrapped


class BCDSudocZ3950CatalogClient(BCDZ3950CatalogClient):
    """Sudoc adapter with application source metadata."""

    source_name = "sudoc"
    catalog_protocol = "z3950-sudoc"
