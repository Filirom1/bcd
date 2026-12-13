"""Contract tests proving one Z39.50 client can use distinct provider profiles."""

import asyncio

import pytest
from async_z3950 import (
    AND,
    AsyncZ3950CatalogClient,
    AsyncZ3950Client,
    BooleanQuery,
    SearchTerm,
    Z3950CatalogPolicy,
    Z3950Profile,
    Z3950QueryProfile,
    Z3950RecordProfile,
    Z3950TargetConfig,
)


def _profile(
    name,
    syntax_oid,
    indexes,
    parser,
    *,
    attribute_set_oid="1.2.840.10003.3.1",
    element_set="F",
    record_encoding="utf-8",
    query_encoding="utf-8",
    authority_parser=None,
    query_options=None,
    catalog=None,
):
    return Z3950Profile(
        name=name,
        record=Z3950RecordProfile(
            syntax_oid=syntax_oid,
            parser=parser,
            encoding=record_encoding,
            element_set=element_set,
            authority_parser=authority_parser,
        ),
        attribute_set_oid=attribute_set_oid,
        query_encoding=query_encoding,
        query=Z3950QueryProfile(index_attributes=indexes, **(query_options or {})),
        catalog=catalog or Z3950CatalogPolicy(),
    )


@pytest.mark.asyncio
async def test_transport_passes_idpass_credentials_and_message_sizes_to_connection():
    observed = {}

    class FakeConnection:
        def __init__(self, **options):
            observed.update(options)

        async def search(self, _query, **_options):
            return []

        async def close(self):
            pass

    target = Z3950TargetConfig(
        "z3950.example.test",
        210,
        "public",
        user_id="alice",
        group_id="readers",
        password="secret",
        max_message_size=8_000_000,
        preferred_message_size=4_000_000,
        maximum_record_size=8_000_000,
    )
    profile = _profile(
        "auth-test",
        "1.2.840.10003.5.1",
        {"title": ((1, 4),)},
        lambda _raw, **_options: {},
    )
    client = AsyncZ3950Client(target=target, profile=profile, connection_factory=FakeConnection)

    async with client:
        assert await client.search(SearchTerm("Title", ((1, 4),))) == []

    assert observed["user_id"] == "alice"
    assert observed["group_id"] == "readers"
    assert observed["password"] == "secret"
    assert observed["max_message_size"] == 8_000_000
    assert observed["preferred_message_size"] == 4_000_000
    assert observed["maximum_record_size"] == 8_000_000


@pytest.mark.asyncio
async def test_connection_queue_alone_bounds_transport_concurrency():
    active = 0
    peak_active = 0

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, _query, **_options):
            nonlocal active, peak_active
            active += 1
            peak_active = max(peak_active, active)
            await asyncio.sleep(0.005)
            active -= 1
            return []

        async def close(self):
            pass

    client = AsyncZ3950Client(
        target=Z3950TargetConfig("z3950.example.test", 210, "public"),
        profile=_profile(
            "queue-test",
            "1.2.840.10003.5.1",
            {"title": ((1, 4),)},
            lambda _raw, **_options: {},
        ),
        max_concurrency=2,
        connection_factory=FakeConnection,
    )
    async with client:
        await asyncio.gather(
            *(client.search(SearchTerm(f"title {index}", ((1, 4),))) for index in range(8))
        )

    assert peak_active == 2


@pytest.mark.asyncio
async def test_profile_client_uses_target_transport_options_and_profile_parser():
    observed = {}

    class FakeConnection:
        def __init__(self, **options):
            observed["connection"] = options

        async def search(self, query, **options):
            observed["query"] = query
            observed["search_options"] = options
            return [b"notice payload"]

        async def close(self):
            observed["closed"] = True

    def parse_notice(raw, *, encoding):
        observed["record_encoding"] = encoding
        return {"title": raw.decode(encoding)}

    profile = _profile(
        "fixture-unimarc",
        "1.2.840.10003.5.1",
        {"isbn": ((1, 77),), "title": ((1, 44),), "author": ((1, 1003),)},
        parse_notice,
        element_set="B",
    )
    target = Z3950TargetConfig(
        host="catalog.example.test",
        port=210,
        database="public",
        authentication=None,
        timeout=7,
        rate_limit=0,
    )
    client = AsyncZ3950CatalogClient(
        target=target,
        profile=profile,
        connection_factory=FakeConnection,
    )

    async with client:
        results = await client.search_by_text("Example title")

    assert results == [
        {
            "title": "notice payload",
        }
    ]
    assert observed["connection"] == {
        "host": "catalog.example.test",
        "port": 210,
        "database": "public",
        "authentication": None,
        "user_id": None,
        "group_id": None,
        "password": None,
        "timeout": 7,
        "max_message_size": 16777216,
        "preferred_message_size": 16777216,
        "maximum_record_size": 16777216,
        "record_syntax_oid": "1.2.840.10003.5.1",
        "attribute_set_oid": "1.2.840.10003.3.1",
        "query_encoding": "utf-8",
        "element_set": "B",
    }
    assert observed["query"] == SearchTerm("Example title", ((1, 44),))
    assert observed["record_encoding"] == "utf-8"
    assert observed["search_options"] == {
        "limit": 10,
        "page_size": 1000,
        "max_pages": 100,
        "timeout": 7,
    }
    assert observed["closed"] is True


@pytest.mark.asyncio
async def test_profile_search_by_index_uses_configured_provider_attributes():
    observed = {}

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, query, **options):
            observed["query"] = query
            observed["options"] = options
            return [b"notice"]

        async def close(self):
            return None

    profile = _profile(
        "identifier-index",
        "1.2.840.10003.5.1",
        {"issn": ((1, 8),)},
        lambda _raw, *, encoding: {"title": "Journal"},
    )
    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig(host="catalog.test", port=210, database="public"),
        profile=profile,
        connection_factory=FakeConnection,
    )

    async with client:
        results = await client.search_by_index("issn", "1163-7706", limit=1)

    assert results[0]["title"] == "Journal"
    assert observed["query"] == SearchTerm("1163-7706", ((1, 8),))
    assert observed["options"]["limit"] == 1


@pytest.mark.asyncio
async def test_profile_dispatches_authority_parser_and_material_type_query():
    observed = []

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, query, **options):
            observed.append(query)
            return [b"record"]

        async def close(self):
            return None

    profile = _profile(
        "authority-and-material",
        "1.2.840.10003.5.1",
        {
            "title": ((1, 4),),
            "authority_words": ((1, 2016),),
            "material_type": ((1, 1031),),
        },
        lambda _raw, *, encoding: {"title": "Book"},
        authority_parser=lambda _raw, *, encoding: {"label": "Authority"},
    )
    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig(host="catalog.test", port=210, database="public"),
        profile=profile,
        connection_factory=FakeConnection,
    )

    async with client:
        authority = await client.search_by_query(
            client.build_index_query("authority_words", "author"),
            limit=1,
            record_parser=client.profile.record.authority_parser,
            record_filter=lambda record: bool(record.get("label")),
        )
        material_query = BooleanQuery(
            AND,
            client.build_index_query("title", "book"),
            client.build_index_query("material_type", "am"),
        )
        bibliography = await client.search_by_query(material_query, limit=1)

    assert authority[0]["label"] == "Authority"
    assert bibliography[0]["title"] == "Book"
    assert observed == [
        SearchTerm("author", ((1, 2016),)),
        BooleanQuery(
            AND,
            SearchTerm("book", ((1, 4),)),
            SearchTerm("am", ((1, 1031),)),
        ),
    ]


@pytest.mark.asyncio
async def test_profile_batches_isbn_queries_using_profile_limit_and_groups_results():
    observed = []
    returned_isbns = iter([b"9782070649488", b"9782800687346"])

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, query, **options):
            observed.append(query)
            return [next(returned_isbns)]

        async def close(self):
            return None

    profile = _profile(
        "batched-isbn",
        "1.2.840.10003.5.1",
        {"isbn": ((1, 7),)},
        lambda raw, *, encoding: {"isbn": raw.decode(), "title": "Book"},
        catalog=Z3950CatalogPolicy(isbn_query_batch_limit=2, isbn_bulk_batch_size=10),
    )
    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig(host="catalog.test", port=210, database="public"),
        profile=profile,
        connection_factory=FakeConnection,
    )

    async with client:
        records = await client.search_many(["9782070649488", "9782800687346"])

    assert [record["isbn"] for record in records] == ["9782070649488", "9782800687346"]
    assert len(observed) == 2
    assert all(isinstance(query, BooleanQuery) and query.operator == "or" for query in observed)


@pytest.mark.asyncio
async def test_profile_rejects_a_lookup_without_a_configured_semantic_index():
    profile = _profile(
        "title-only",
        "1.2.840.10003.5.1",
        {"title": ((1, 4),)},
        lambda _raw, *, encoding: {"title": "unused"},
    )
    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig(host="catalog.example.test", port=210, database="catalog"),
        profile=profile,
    )

    with pytest.raises(ValueError, match="does not define the 'isbn' search index"):
        await client.search_by_isbn("9782070612758")


@pytest.mark.asyncio
async def test_two_profiles_build_different_queries_and_decode_independently():
    observed = []

    class FakeConnection:
        def __init__(self, **options):
            self.options = options

        async def search(self, query, **options):
            observed.append((self.options, query))
            return (
                [b"UNIMARC title"]
                if "provider-a" in self.options["host"]
                else ["MARC21 café".encode("iso-8859-1")]
            )

        async def close(self):
            return None

    profiles = [
        _profile(
            "provider-a",
            "1.2.840.10003.5.1",
            {"title": ((1, 4),)},
            lambda raw, *, encoding: {"title": raw.decode(encoding)},
        ),
        _profile(
            "provider-b",
            "1.2.840.10003.5.10",
            {"title": ((1, 4), (4, 2))},
            lambda raw, *, encoding: {"title": raw.decode(encoding)},
            element_set="B",
            record_encoding="iso-8859-1",
            query_encoding="iso-8859-1",
        ),
    ]

    results = []
    for profile in profiles:
        client = AsyncZ3950CatalogClient(
            target=Z3950TargetConfig(
                host=f"{profile.name}.example.test", port=210, database="catalog"
            ),
            profile=profile,
            connection_factory=FakeConnection,
        )
        async with client:
            results.append(await client.search_by_text("A title"))

    assert [result[0]["title"] for result in results] == ["UNIMARC title", "MARC21 café"]
    assert observed == [
        (
            {
                "host": "provider-a.example.test",
                "port": 210,
                "database": "catalog",
                "authentication": None,
                "user_id": None,
                "group_id": None,
                "password": None,
                "timeout": 20.0,
                "max_message_size": 16777216,
                "preferred_message_size": 16777216,
                "maximum_record_size": 16777216,
                "record_syntax_oid": "1.2.840.10003.5.1",
                "attribute_set_oid": "1.2.840.10003.3.1",
                "query_encoding": "utf-8",
                "element_set": "F",
            },
            SearchTerm("A title", ((1, 4),)),
        ),
        (
            {
                "host": "provider-b.example.test",
                "port": 210,
                "database": "catalog",
                "authentication": None,
                "user_id": None,
                "group_id": None,
                "password": None,
                "timeout": 20.0,
                "max_message_size": 16777216,
                "preferred_message_size": 16777216,
                "maximum_record_size": 16777216,
                "record_syntax_oid": "1.2.840.10003.5.10",
                "attribute_set_oid": "1.2.840.10003.3.1",
                "query_encoding": "iso-8859-1",
                "element_set": "B",
            },
            SearchTerm("A title", ((1, 4), (4, 2))),
        ),
    ]
