# async-sru

Generic asyncio SRU client with configurable CQL indexes, record schemas,
record parsers, pagination, retry/rate limiting, and Explain support.

```python
from async_sru import (
    AsyncSRUClient,
    SRUProfile,
    SRUQueryProfile,
    SRURecordProfile,
    SRUTargetConfig,
)

profile = SRUProfile(
    name="example-catalogue",
    record=SRURecordProfile(name="marcxml", record_schema="marcxml"),
    query=SRUQueryProfile(indexes={"title": "dc.title", "isbn": "bath.isbn"}),
)
target = SRUTargetConfig("https://catalogue.example/sru", rate_limit=1)

async with AsyncSRUClient(target=target, profile=profile) as client:
    explain = await client.explain()
    if explain and explain.supports_index("dc.title"):
        cql = client.build_cql_query("title", 'L\'été "bleu"')
        records = await client.search_raw_by_query(cql, limit=10)
```

`search_retrieve` exposes one raw SRU page. `search_raw_by_query` follows
pagination and returns each schema identifier, record position, XML element,
and serialized XML. `search_by_query` invokes the parser configured on the
record profile; parser callbacks receive the SRU `recordData` XML element and any declared
`parser_options`. Parsers run synchronously on the event loop, so keep them
short. Without a parser, callers can still inspect every MARC field through
the raw record path.

The predefined `MARC21_RECORD_PROFILE`, `MARCXML_RECORD_PROFILE`, and
`UNIMARC_RECORD_PROFILE` provide common SRU schema identifiers. The BnF
gateway schemas have explicit `BNF_UNIMARCXCHANGE_RECORD_PROFILE` and
`BNF_INTERMARCXCHANGE_RECORD_PROFILE` names. Supply a
parser on a derived `SRURecordProfile` to map a provider's flavor of MARC XML.
The Explain result retains its raw XML and exposes server/database metadata,
advertised indexes and schemas; `refresh=True` bypasses the per-client cache.

The target can use GET or POST requests. Search requests support `sortKeys`,
`recordPacking`, and validated `x-*` extension parameters. Requests use bounded
concurrency, optional pacing, retryable HTTP/transport failures, and SRU
diagnostic `1/2` retries. Queries passed to `search_retrieve` are sent as-is;
`build_cql_query` safely quotes a literal value for a named profile index.
