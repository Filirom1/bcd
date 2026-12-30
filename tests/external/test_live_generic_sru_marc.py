"""Opt-in live checks for generic SRU search and MARC parsing."""

import os

import pytest
from async_sru import (
    AsyncSRUClient,
    SRUProfile,
    SRUQueryProfile,
    SRURecordProfile,
    SRUTargetConfig,
)

_LIVE_TESTS_ENABLED = os.getenv("BCD_RUN_EXTERNAL_SRU_TESTS") == "1"
pytestmark = [
    pytest.mark.external,
    pytest.mark.skipif(
        not _LIVE_TESTS_ENABLED,
        reason="set BCD_RUN_EXTERNAL_SRU_TESTS=1 to contact public SRU servers",
    ),
]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_marc21_summary(record_data):
    """Extract enough MARC21 fields to verify the live record mapping path."""
    fields = {"titles": [], "authors": [], "isbns": []}
    field_map = {
        "020": ("isbns", {"a"}),
        "100": ("authors", {"a", "b"}),
        "110": ("authors", {"a", "b"}),
        "700": ("authors", {"a", "b"}),
        "710": ("authors", {"a", "b"}),
        "245": ("titles", {"a", "b"}),
    }
    for field in record_data.iter():
        if _local_name(field.tag) != "datafield":
            continue
        spec = field_map.get(field.get("tag", ""))
        if spec is None:
            continue
        key, accepted_codes = spec
        for subfield in field:
            if (
                _local_name(subfield.tag) != "subfield"
                or subfield.get("code") not in accepted_codes
            ):
                continue
            value = " ".join((subfield.text or "").split())
            if value:
                fields[key].append(value)
    return fields


@pytest.mark.asyncio
async def test_dnb_live_explain_search_and_marc21_mapping():
    profile = SRUProfile(
        name="dnb-live",
        record=SRURecordProfile(
            name="MARC21-xml",
            record_schema="MARC21-xml",
            parser=_parse_marc21_summary,
        ),
        query=SRUQueryProfile(indexes={"title": "dnb.tit"}),
    )
    target = SRUTargetConfig(
        endpoint="https://services.dnb.de/sru/dnb",
        version="1.1",
        timeout=20,
        rate_limit=1,
    )

    async with AsyncSRUClient(target=target, profile=profile, max_attempts=1) as client:
        explain = await client.explain()
        assert explain is not None
        assert explain.supports_index("dnb.tit")
        assert any(schema.name == "MARC21-xml" for schema in explain.schemas)

        records = await client.search_by_index("title", "Harry Potter", limit=3)

    assert records
    assert any("harry potter" in " ".join(record["titles"]).casefold() for record in records)


@pytest.mark.asyncio
async def test_k10plus_live_explain_search_and_marcxml_mapping():
    profile = SRUProfile(
        name="k10plus-live",
        record=SRURecordProfile(
            name="marcxml",
            record_schema="marcxml",
            parser=_parse_marc21_summary,
        ),
        query=SRUQueryProfile(indexes={"title": "dc.title"}),
    )
    target = SRUTargetConfig(
        endpoint="https://sru.k10plus.de/opac-de-627",
        version="1.2",
        timeout=20,
        rate_limit=1,
    )

    async with AsyncSRUClient(target=target, profile=profile, max_attempts=1) as client:
        explain = await client.explain()
        assert explain is not None
        assert explain.supports_index("dc.title")
        assert any(schema.name == "marcxml" for schema in explain.schemas)

        records = await client.search_by_index("title", "Harry Potter", limit=3)

    assert records
    assert any("harry potter" in " ".join(record["titles"]).casefold() for record in records)
