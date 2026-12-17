# async-sparql

Generic asyncio client for SPARQL 1.1 endpoints. The HTTP target, provider
query profile, and result decoding are separate so callers can use raw SPARQL
or the named field searches declared by a provider profile.

```python
from async_sparql import AsyncSparqlClient, WIKIDATA_PROFILE, WIKIDATA_TARGET

language = system_settings.language
async with AsyncSparqlClient(
    target=WIKIDATA_TARGET,
    profile=WIKIDATA_PROFILE,
) as client:
    results = await client.search(
        "isbn", "978-2-07-061275-8", limit=10, language=language
    )
    for row in results.bindings:
        entity = row.get("item")
        if entity:
            print(entity.value)
```

`query` executes any SELECT or ASK query and returns RDF terms with their
datatype and language metadata. `select` and `ask` check the response form.
Provider profiles expose `build_search_query` and `search` for one field, and
`search_by_fields` combines multiple fields with AND semantics. Profiles use
the shared `?item` variable to relate those fields. Search values are escaped
as SPARQL string literals; the patterns themselves are trusted profile
configuration. Profiles may use `{language}` for a safely escaped language
literal and `{language_tag}` for a validated RDF language tag. Results are
paged with `limit` and `offset`. Profiles that set `limit_candidates` apply the
search before enrichment to keep property joins bounded.

The client uses form encoded POST requests by default, supports GET endpoints,
default graphs, basic authentication, bounded concurrency, optional request
pacing, and retries for temporary HTTP or transport errors. The built-in
profiles are:

* `BNF_PROFILE` / `BNF_TARGET`: BnF data.bnf.fr ISBN, ISSN, title, author, and
  any text search. The target selects BnF's named graph, `http://data.bnf.fr`.
* `WIKIDATA_PROFILE` / `WIKIDATA_TARGET`: Wikidata ISBN, ISSN, label, and
  author searches. Pass the configured language to `search` or
  `search_by_fields`; title matching uses exact labels and author matching
  uses Wikidata's indexed entity search.

SPARQL coverage is specific to each RDF dataset and will not necessarily
match a catalogue's SRU records. BnF's endpoint exposes linked BnF data, and
Wikidata is community maintained. For ISBN searches, pass the ISBN in the
lexical form stored by that RDF source. BnF accepts normalized ISBN-13 through
its EAN property; ISBN-10 values should retain BnF's punctuation. Wikidata
ISBN searches use Wikidata's stored lexical form.
