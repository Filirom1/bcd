import httpx
import pytest
from async_z3950 import BooleanQuery, SearchTerm

from src.bcd_api.core.config import settings
from src.bcd_api.services.external import bnf_z3950
from src.bcd_api.services.external.bnf_z3950 import (
    AsyncBNFIntermarcClient,
    BNFSearchIndex,
    BNFZ3950Error,
    _parse_intermarc_authority_record,
    _parse_intermarc_record,
)
from src.bcd_api.services.external.catalog_clients import create_catalog_client


def _iso2709_record(fields):
    directory = bytearray()
    data = bytearray()
    for tag, indicators, subfields in fields:
        if tag < "010":
            field_data = bytearray(subfields[0][1].encode("utf-8"))
        else:
            field_data = bytearray(indicators.encode("ascii"))
            for code, value in subfields:
                field_data.extend(b"\x1f")
                field_data.extend(code.encode("ascii"))
                field_data.extend(value.encode("utf-8"))
        field_data.extend(b"\x1e")
        directory.extend(f"{tag}{len(field_data):04d}{len(data):05d}".encode("ascii"))
        data.extend(field_data)

    directory.append(0x1E)
    base_address = 24 + len(directory)
    leader = bytearray(b"00000nam  2200000   4500")
    record = leader + directory + data + b"\x1d"
    record[:5] = f"{len(record):05d}".encode("ascii")
    record[12:17] = f"{base_address:05d}".encode("ascii")
    return bytes(record)


def _intermarc_008():
    field = [" "] * 46
    field[0:6] = "130422"
    field[6] = "s"
    field[7:11] = "2013"
    field[29:31] = "fr"
    field[31:34] = "fre"
    return "".join(field)


def _install_fake_connection(monkeypatch, observed, records):
    class FakeConnection:
        def __init__(self, **options):
            observed["connection_options"] = options

        async def search(self, query, **options):
            observed.setdefault("searches", []).append((query, options))
            return records

        async def close(self):
            observed["closed"] = True

    monkeypatch.setattr(bnf_z3950, "AsyncZ3950Connection", FakeConnection)


@pytest.fixture
def intermarc_record():
    return _iso2709_record(
        [
            ("003", "", [("_", "http://catalogue.bnf.fr/ark:/12148/cb43576310s")]),
            ("008", "", [("_", _intermarc_008())]),
            ("020", "  ", [("a", "978-2-07-064948-8"), ("b", "rel.")]),
            ("100", "  ", [("a", "Quénot"), ("m", "Katherine")]),
            (
                "245",
                "1 ",
                [
                    ("a", "Le Petit Prince et Coppelius"),
                    ("d", "Texte imprimé"),
                    ("e", "Une nouvelle aventure"),
                    ("f", "adaptation de Katherine Quenot"),
                ],
            ),
            ("700", "  ", [("a", "Damien"), ("m", "Elsa"), ("4", "0680")]),
            ("701", "  ", [("a", "Wermuth"), ("m", "Thierry"), ("4", "1110")]),
            ("702", "  ", [("a", "Lemoine"), ("m", "Vincent"), ("4", "9999")]),
            (
                "856",
                "4 ",
                [("q", "Première de couverture"), ("u", "https://example.test/cover.jpg")],
            ),
            ("260", "  ", [("c", "Gallimard jeunesse"), ("d", "DL 2013")]),
            (
                "280",
                "  ",
                [("a", "1 vol. (28 p.)"), ("c", "ill. en coul."), ("d", "23 cm")],
            ),
            ("290", "1 ", [("a", "Le Petit Prince"), ("v", "14")]),
            ("830", "  ", [("a", "Résumé du document")]),
            ("676", "  ", [("i", "809")]),
            ("680", "  ", [("a", "999")]),
            ("606", "  ", [("a", "Albums jeunesse")]),
            ("608", "  ", [("a", "Albums illustrés")]),
            ("689", "  ", [("q", "Albums")]),
        ]
    )


@pytest.fixture
def intermarc_authority_record():
    return _iso2709_record(
        [
            ("001", "", [("_", "FRBNF139669437")]),
            ("003", "", [("_", "http://catalogue.bnf.fr/ark:/12148/cb13966943k")]),
            (
                "008",
                "",
                [("_", "940812940812yylat mo        ....      ....                   1   ")],
            ),
            (
                "100",
                "  ",
                [
                    ("3", "13890680"),
                    ("1", "ISNI0000000121261574"),
                    ("w", ".0..b....."),
                    ("a", "Allegri"),
                    ("m", "Gregorio"),
                    ("d", "1582-1652"),
                ],
            ),
            ("144", "1 ", [("w", "....b....."), ("a", "Repleti sunt omnes")]),
            ("400", "  ", [("a", "Alegri, Grégorio")]),
        ]
    )


def test_parse_intermarc_record_maps_catalog_fields(intermarc_record):
    result = _parse_intermarc_record(intermarc_record)

    assert result == {
        "isbn": "9782070649488",
        "title": "Le Petit Prince et Coppelius",
        "ark": "ark:/12148/cb43576310s",
        "subtitle": "Une nouvelle aventure",
        "authors": ["Quénot, Katherine"],
        "publisher": "Gallimard jeunesse",
        "publication_year": 2013,
        "country_code": "FR",
        "language": "fr",
        "binding_type": "hardcover",
        "page_count": 28,
        "has_illustrations": True,
        "dimensions": "23 cm",
        "physical_size": "1 vol. (28 p.), ill. en coul., 23 cm",
        "collection": "Le Petit Prince",
        "series_number": "14",
        "description": "Résumé du document",
        "dewey_number": "809",
        "keywords": ["Albums jeunesse", "Albums illustrés", "Albums"],
        "medium_type": "Livre",
        "target_audience": "child",
    }


def test_parse_intermarc_record_maps_issn_and_periodical_type():
    record = _iso2709_record(
        [
            ("245", "1 ", [("a", "Guide national de l'enseignement privé")]),
            ("022", "1 ", [("a", "1163-7706")]),
        ]
    )

    result = _parse_intermarc_record(record)

    assert result["issn"] == "1163-7706"
    assert result["medium_type"] == "Périodique"


def test_parse_intermarc_record_uses_author_function_codes():
    record = _iso2709_record(
        [
            ("245", "1 ", [("a", "Le droit public en 20 leçons"), ("f", "Quillien")]),
            ("700", "  ", [("a", "Tchen"), ("m", "Vincent"), ("4", "0070")]),
            ("700", "  ", [("a", "Artozqui"), ("m", "Santiago"), ("4", "0680")]),
            ("701", "  ", [("a", "Actor"), ("4", "1110")]),
        ]
    )

    result = _parse_intermarc_record(record)

    assert result["authors"] == ["Tchen, Vincent"]


@pytest.mark.asyncio
async def test_issn_search_queries_bnf_issn_index(monkeypatch):
    observed = {}
    periodical_record = _iso2709_record(
        [
            ("245", "1 ", [("a", "Guide national de l'enseignement privé")]),
            ("022", "1 ", [("a", "1163-7706")]),
        ]
    )
    _install_fake_connection(monkeypatch, observed, [periodical_record])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        result = await client.search_by_issn("1163-7706")

    assert result["issn"] == "1163-7706"
    assert result["medium_type"] == "Périodique"
    assert result["_source"] == "bnf"
    query, options = observed["searches"][0]
    assert query == SearchTerm("1163-7706", ((1, 8), (2, 3), (3, 3), (4, 2)))
    assert options == {
        "limit": 1,
        "page_size": 1000,
        "max_pages": 100,
        "timeout": 20.0,
    }


def test_parse_intermarc_rejects_malformed_iso2709_record():
    with pytest.raises(BNFZ3950Error, match="malformed ISO 2709"):
        _parse_intermarc_record(b"not a record")


def test_z3950_configure_defaults_to_no_client_side_pacing(monkeypatch):
    for attribute in (
        "_host",
        "_port",
        "_database",
        "_username",
        "_password",
        "_minimum_request_interval",
    ):
        monkeypatch.setattr(bnf_z3950, attribute, getattr(bnf_z3950, attribute))

    bnf_z3950.configure()

    assert bnf_z3950._minimum_request_interval == 0


def test_parse_intermarc_authority_preserves_authority_fields(intermarc_authority_record):
    result = _parse_intermarc_authority_record(intermarc_authority_record)

    assert result["record_type"] == "authority"
    assert result["authority_id"] == "FRBNF139669437"
    assert result["ark"] == "ark:/12148/cb13966943k"
    assert result["label"] == "Allegri"
    assert result["preferred_forms"] == ["Allegri", "Repleti sunt omnes"]
    assert result["rejected_forms"] == ["Alegri, Grégorio"]
    assert result["fields"][3]["subfields"]["m"] == ["Gregorio"]


@pytest.mark.asyncio
async def test_isbn_search_runs_authenticated_intermarc_query(
    monkeypatch, intermarc_record, caplog
):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [intermarc_record])
    monkeypatch.setattr(bnf_z3950, "_host", "z3950.example.test")
    caplog.set_level("INFO", logger="src.bcd_api.services.external.bnf_z3950")

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        result = await client.search_by_isbn("978-2-07-064948-8")

    assert result["title"] == "Le Petit Prince et Coppelius"
    assert result["_catalog_protocol"] == "z3950-intermarc"
    assert "BnF Z39.50/INTERMARC search started" in caplog.text
    assert observed["connection_options"] == {
        "host": "z3950.example.test",
        "port": 2211,
        "database": "TOUT-UTF8",
        "authentication": "Z3950/Z3950_BNF",
        "timeout": 20.0,
    }
    query, options = observed["searches"][0]
    assert query == BooleanQuery(
        "or",
        SearchTerm("9782070649488", ((1, 7), (2, 3), (3, 3), (4, 2))),
        SearchTerm("2070649482", ((1, 7), (2, 3), (3, 3), (4, 2))),
    )
    assert options == {
        "limit": 1,
        "page_size": 1000,
        "max_pages": 1,
        "timeout": 20.0,
    }
    assert observed["closed"] is True


@pytest.mark.asyncio
async def test_text_search_preserves_index_term_punctuation(monkeypatch, intermarc_record):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [intermarc_record])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        results = await client.search_by_text('Le Petit\nPrince"; quit')

    assert results[0]["title"] == "Le Petit Prince et Coppelius"
    assert observed["searches"][0][0] == SearchTerm('Le Petit Prince"; quit', ((1, 4), (4, 2)))


@pytest.mark.asyncio
async def test_text_search_uses_title_words_not_all_bibliographic_words(monkeypatch):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        await client.search_by_text("feroe")

    query = observed["searches"][0][0]
    assert query == SearchTerm("feroe", ((1, 4), (4, 2)))


@pytest.mark.asyncio
async def test_bnf_profile_search_indices_encode_exact_bib1_attributes(monkeypatch):
    expected = {
        BNFSearchIndex.TITLE_WORDS: ((1, 4), (4, 2)),
        BNFSearchIndex.TITLE_PREFIX: ((1, 4),),
        BNFSearchIndex.SERIES_WORDS: ((1, 5), (2, 3), (4, 2)),
        BNFSearchIndex.SERIES_PREFIX: ((1, 5), (2, 3), (4, 1)),
        BNFSearchIndex.ISBN: ((1, 7), (2, 3), (3, 3), (4, 2)),
        BNFSearchIndex.ISSN: ((1, 8), (2, 3), (3, 3), (4, 2)),
        BNFSearchIndex.ISMN: ((1, 9), (2, 3), (3, 3), (4, 2)),
        BNFSearchIndex.INTERNAL_NUMBER: ((1, 12), (2, 3), (3, 3), (4, 2)),
        BNFSearchIndex.DEWEY: ((1, 13),),
        BNFSearchIndex.SUBJECT_HEADING: ((1, 21), (4, 6)),
        BNFSearchIndex.PUBLICATION_DATE: ((1, 31), (2, 3), (3, 3), (4, 2)),
        BNFSearchIndex.LANGUAGE: ((1, 54), (5, 1)),
        BNFSearchIndex.GEOGRAPHIC_AREA: ((1, 55), (2, 3), (4, 2)),
        BNFSearchIndex.AUTHOR_WORDS: ((1, 1003), (4, 2)),
        BNFSearchIndex.AUTHOR_PREFIX: ((1, 1003), (4, 1)),
        BNFSearchIndex.PERSONAL_AUTHOR: ((1, 1004), (2, 3), (3, 3), (4, 2)),
        BNFSearchIndex.CORPORATE_AUTHOR: ((1, 1005), (2, 3), (3, 2), (4, 6)),
        BNFSearchIndex.PERSONAL_AUTHOR_PREFIX: ((1, 1004), (2, 3), (3, 3), (4, 1)),
        BNFSearchIndex.CORPORATE_AUTHOR_PREFIX: ((1, 1005), (2, 3), (3, 2), (4, 1)),
        BNFSearchIndex.ANY_BIBLIOGRAPHIC_WORD: ((1, 1016),),
        BNFSearchIndex.PUBLISHER: ((1, 1018),),
        BNFSearchIndex.ARK: ((1, 1032), (2, 3), (3, 3), (4, 2)),
        BNFSearchIndex.ISRC: ((1, 1091), (2, 3), (3, 3), (4, 2)),
        BNFSearchIndex.URN: ((1, 1209), (2, 3), (3, 3), (4, 3)),
        BNFSearchIndex.EAN: ((1, 1214),),
        BNFSearchIndex.AUTHORITY_WORDS: ((1, 2016),),
        BNFSearchIndex.AUTHORITY_FORM: ((1, 2017),),
    }
    observed = {}
    _install_fake_connection(monkeypatch, observed, [])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        for index in BNFSearchIndex:
            await client.search_by_bnf_index(index, "term")

    assert {
        index: query.attributes for index, (query, _) in zip(expected, observed["searches"])
    } == (expected)
    assert set(expected) == set(BNFSearchIndex)


@pytest.mark.asyncio
async def test_any_word_search_uses_bnf_bibliographic_any_index(monkeypatch):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        await client.search_by_any_word("feroe")

    assert observed["searches"][0][0] == SearchTerm("feroe", ((1, 1016),))


@pytest.mark.asyncio
async def test_title_material_type_search_uses_secondary_profile_criterion(monkeypatch):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        await client.search_by_title_material_type("feroe", "e")

    assert observed["searches"][0][0] == BooleanQuery(
        "and",
        SearchTerm("feroe", ((1, 4), (4, 2))),
        SearchTerm("e", ((1, 1031),)),
    )


@pytest.mark.asyncio
async def test_title_material_type_rejects_values_outside_bnf_profile(monkeypatch):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        with pytest.raises(ValueError, match="Unsupported BnF material type"):
            await client.search_by_title_material_type("feroe", "x")

    assert "searches" not in observed


@pytest.mark.asyncio
async def test_material_type_can_filter_any_bibliographic_primary_index(monkeypatch):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        await client.search_by_bnf_index(BNFSearchIndex.ARK, "ark:/12148/cb123", material_type="e")

    assert observed["searches"][0][0] == BooleanQuery(
        "and",
        SearchTerm("ark:/12148/cb123", ((1, 1032), (2, 3), (3, 3), (4, 2))),
        SearchTerm("e", ((1, 1031),)),
    )


@pytest.mark.asyncio
async def test_material_type_cannot_filter_authority_indexes(monkeypatch):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        with pytest.raises(ValueError, match="only be combined with bibliographic"):
            await client.search_by_bnf_index(
                BNFSearchIndex.AUTHORITY_WORDS, "Allegri", material_type="e"
            )

    assert "searches" not in observed


@pytest.mark.asyncio
async def test_authority_search_uses_authority_index_and_parser(
    monkeypatch, intermarc_authority_record
):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [intermarc_authority_record])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        results = await client.search_by_authority_words("miserere allegri")

    assert results[0]["label"] == "Allegri"
    assert results[0]["record_type"] == "authority"
    assert observed["searches"][0][0] == SearchTerm("miserere allegri", ((1, 2016),))


@pytest.mark.asyncio
async def test_title_author_search_uses_bnf_title_and_author_indexes(monkeypatch, intermarc_record):
    observed = {}
    _install_fake_connection(monkeypatch, observed, [intermarc_record])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        results = await client.search_by_title_author("Le Petit Prince", "Quénot", limit=3)

    assert results[0]["title"] == "Le Petit Prince et Coppelius"
    assert observed["searches"][0][0] == BooleanQuery(
        "and",
        SearchTerm("Le Petit Prince", ((1, 4), (4, 2))),
        SearchTerm("Quénot", ((1, 1003), (4, 2))),
    )
    assert observed["searches"][0][1]["limit"] == 3


@pytest.mark.asyncio
async def test_find_covers_returns_url_when_bnf_image_endpoint_confirms_image(
    monkeypatch, intermarc_record
):
    _install_fake_connection(monkeypatch, {}, [intermarc_record])
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "image/jpeg"},
            content=b"cover",
            request=request,
        )

    async with AsyncBNFIntermarcClient(
        rate_limit=0, cover_transport=httpx.MockTransport(handler)
    ) as client:
        covers = await client.find_covers("9782070649488")

    assert covers == [
        "https://openapi.bnf.fr/couverture/image/image/recupererImage"
        "?idArk=ark%3A%2F12148%2Fcb43576310s&couverture=1"
    ]
    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert requests[0].headers["range"] == "bytes=0-0"
    assert requests[0].url.params["idArk"] == "ark:/12148/cb43576310s"


@pytest.mark.asyncio
async def test_find_covers_omits_non_image_response(monkeypatch, intermarc_record):
    _install_fake_connection(monkeypatch, {}, [intermarc_record])

    async def handler(request):
        return httpx.Response(
            500,
            headers={"content-type": "text/html"},
            content=b"not found",
            request=request,
        )

    async with AsyncBNFIntermarcClient(
        rate_limit=0, cover_transport=httpx.MockTransport(handler)
    ) as client:
        assert await client.find_covers("9782070649488") == []


@pytest.mark.asyncio
async def test_bulk_isbn_search_batches_and_returns_results_in_input_order(
    monkeypatch, intermarc_record
):
    second_record = _iso2709_record(
        [
            ("020", "  ", [("a", "2800687347")]),
            ("245", "1 ", [("a", "Second title")]),
        ]
    )
    observed = {}
    _install_fake_connection(monkeypatch, observed, [second_record, intermarc_record])

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        results = [
            record
            async for record in client.iter_many(
                ["978-2-07-064948-8", "978-2-8006-8734-7"], batch_size=2
            )
        ]

    assert [record["isbn"] for record in results] == [
        "9782070649488",
        "2800687347",
    ]
    assert [term.value for term in _query_terms(observed["searches"][0][0])] == [
        "9782070649488",
        "2070649482",
        "9782800687347",
        "2800687347",
    ]
    assert observed["searches"][0][1]["limit"] is None
    assert observed["searches"][0][1]["page_size"] == 1000
    assert observed["searches"][0][1]["max_pages"] == 100


@pytest.mark.asyncio
async def test_bulk_isbn_search_splits_large_public_batches_to_supported_pqf_size(
    monkeypatch,
):
    queries = []
    observed = {}
    _install_fake_connection(monkeypatch, observed, [])
    isbns = [f"9780000000{index:03d}" for index in range(26)]

    async with AsyncBNFIntermarcClient(rate_limit=0) as client:
        results = [record async for record in client.iter_many(isbns, batch_size=26)]

    assert results == []
    queries = [query for query, _options in observed["searches"]]
    assert len(queries) == 3
    assert [len(_query_terms(query)) for query in queries] == [24, 24, 4]


@pytest.mark.asyncio
async def test_retries_transient_native_connection_failures(monkeypatch):
    calls = 0

    async def execute_query(_query, _limit, _timeout, _max_pages, _record_filter, _record_parser):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise bnf_z3950.Z3950Error("connection lost", retryable=True)
        return []

    async with AsyncBNFIntermarcClient(
        rate_limit=0,
        max_attempts=2,
        retry_base_delay=0,
        retry_max_delay=0,
    ) as client:
        monkeypatch.setattr(client, "_execute_query", execute_query)
        assert await client.search_by_text("query") == []

    assert calls == 2


def test_catalog_factory_selects_intermarc_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "bnf_catalog_protocol", "z3950-intermarc")

    client = create_catalog_client("bnf")

    assert isinstance(client, AsyncBNFIntermarcClient)
    assert client.max_attempts == 1


def test_adapter_exposes_bnf_profile_search_modes():
    client = AsyncBNFIntermarcClient()

    assert {name for name in dir(client) if name.startswith("search_by_")} == {
        "search_by_any_word",
        "search_by_authority_form",
        "search_by_authority_words",
        "search_by_bnf_index",
        "search_by_isbn",
        "search_by_issn",
        "search_by_title_material_type",
        "search_by_text",
        "search_by_title_author",
    }


def _query_terms(query):
    if isinstance(query, SearchTerm):
        return [query]
    return _query_terms(query.left) + _query_terms(query.right)
