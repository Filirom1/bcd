# async-z3950

Async Z39.50 client and reusable MARC record readers/mappers for Python. The
package has no BCD dependency or runtime dependencies outside the standard
library.

> **Development API — not yet released.** Interfaces may evolve before the
> first release.

Install from a checkout for local development:

```bash
python -m pip install ./libs/async-z3950
```

Requires Python 3.11+.

## API model

- `Z3950TargetConfig`: endpoint, database, authentication, timeout and rate limit.
- `Z3950Profile`: composes a `Z3950RecordProfile`, an attribute-set OID and
  query-term encoding, plus optional `Z3950QueryProfile` convenience indexes
  and `Z3950CatalogPolicy` application operations. A record parser is optional
  for raw-byte searches.
- `SearchTerm` and `BooleanQuery`: caller-composed Type-1/RPN query trees.
  `AND`, `OR` and `AND_NOT` are the supported boolean operator constants.
- `AsyncZ3950Client`: thin `search(query) -> list[bytes]` client for callers
  that want full records with no MARC projection.
- `AsyncZ3950CatalogClient`: optional normalized mapping and semantic search
  conveniences. Both use the same pool, retry, rate-limit and pagination core;
  each association serializes its own APDU exchange.

Profiles and convenience helpers are optional. `search_by_query` sends the
provided query tree as-is; it does not silently split title terms or replace
attributes. `SearchTerm` accepts numeric attribute pairs and an optional
per-term attribute-set OID. An empty attribute tuple can leave index selection
to the server when that server permits it. `build_index_query` is an opt-in
helper: it uses an index declared by the profile and defaults to one term.
Word splitting, profile normalization and equivalent ISBN-10/13 terms are
explicit options. High-level methods such as `search_by_text` use their
configured profile defaults.

## Query a USMARC/MARC 21 endpoint

`MARC21_PROFILE` is the generic Bib-1 profile for USMARC/MARC 21. Supply an
endpoint; it can be used with Koha or any compatible MARC 21 Z39.50 server.

```python
import asyncio

from async_z3950 import AsyncZ3950CatalogClient, MARC21_PROFILE, Z3950TargetConfig

async def main():
    target = Z3950TargetConfig("127.0.0.1", 9998, "biblios", timeout=10)
    async with AsyncZ3950CatalogClient(target=target, profile=MARC21_PROFILE) as client:
        records = await client.search_by_text("Harry Potter", limit=5)
        print(records)

asyncio.run(main())
```

The record profile requests MARC 21 syntax OID `1.2.840.10003.5.10`, uses
leader-based encoding detection, and declares a Bib-1 parser. Record encoding
and query-term encoding are separate settings. Its optional query profile
supplies ISBN, ISSN, title and author indexes for convenience methods.
The mapper's default medium labels are `book` and `periodical`; applications can
replace the record profile's `parser_options` with their own vocabulary. The
MARC 21, UNIMARC and INTERMARC bibliographic parsers accept an optional
`text_normalizer` callback for provider-specific cleanup. Set it in
`Z3950RecordProfile.parser_options` to normalize mapped text without changing
generic defaults or raw ISO 2709 parsing.

## Compose a query and inspect MARC

Build terms with explicit profile settings where useful, combine them with the
public operators, and choose mapped or raw output:

```python
from async_z3950 import (
    AND,
    OR,
    AsyncZ3950CatalogClient,
    BooleanQuery,
    MARC21_PROFILE,
    Z3950TargetConfig,
    parse_iso2709_record,
)

async def search_catalogue(isbn, title, author):
    target = Z3950TargetConfig("127.0.0.1", 9998, "biblios", timeout=10)
    async with AsyncZ3950CatalogClient(target=target, profile=MARC21_PROFILE) as client:
        query = BooleanQuery(
            OR,
            client.build_index_query("isbn", isbn, expand_isbn_forms=True),
            BooleanQuery(
                AND,
                client.build_index_query("title", title, term_mode="and_words"),
                client.build_index_query("author", author, term_mode="first_word"),
            ),
        )
        mapped = await client.search_by_query(query, limit=10)
        raw = await client.search_raw_by_query(query, limit=10)
        all_marc_fields = [parse_iso2709_record(data) for data in raw]
        return mapped, all_marc_fields
```

For fully custom attributes, construct `SearchTerm(value, attributes,
attribute_set_oid=...)` directly. `AsyncZ3950Client.search` returns the original
record bytes; `AsyncZ3950CatalogClient.search_by_query` applies the record
profile parser, while `search_raw_by_query` bypasses it. `parse_iso2709_record`
exposes the complete leader, control/data fields, indicators and the original
ordered subfield sequence, including fields not mapped to normalized output.
A profile without a parser is valid for raw searches; mapped searches require a
parser argument.
Fixed control fields are not stripped, and the leader's directory map controls
entry widths. Auto decoding follows leader position 9. An unspecified coding
scheme with non-ASCII bytes raises an explicit error; MARC-8 decoding is not bundled.

## MARC API

The root `async_z3950` module exposes the supported API; callers need not import
implementation modules.

- `MARC21_RECORD_SYNTAX_OID`, `UNIMARC_RECORD_SYNTAX_OID`,
  `INTERMARC_RECORD_SYNTAX_OID`
- `parse_iso2709_record`, `ISO2709Record`, `MARCField`, ordered `MARCSubfields`
- `CatalogRecord` and `MARCFieldData`: TypedDicts for mapped records and
  authority field projections. Raw ISO 2709 remains available when a projection
  is insufficient.
- MARC 21: `MARC21_PROFILE`, `parse_marc21_iso2709`,
  `map_marc21_bibliographic_record`
- UNIMARC: `parse_unimarc_iso2709`, `parse_unimarc_record_xml`,
  `map_unimarc_bibliographic_record`, `parse_unimarc_authority_iso2709`,
  `map_unimarc_authority_record`
- INTERMARC: `parse_intermarc_bibliographic_iso2709`,
  `map_intermarc_bibliographic_record`, `parse_intermarc_authority_iso2709`,
  `map_intermarc_authority_record`
- `extract_isbns`: extract all repeated/qualified ISBN-10/13 values, validate
  their check digits, canonicalize and deduplicate them. Bibliographic mappers
  set `isbn` to the first value and return the complete ordered list as `isbns`.

Record parsers accept `encoding` and `strict_length`; set them in
`Z3950RecordProfile.encoding` and `parser_options`. Malformed records raise
format-specific errors when called directly. The client logs and skips one
malformed record without discarding the rest of its Present page. Mapped records
use the `CatalogRecord` TypedDict; callers can retain all source fields through
the raw-record path.

## Implemented protocol scope

The transport supports Z39.50 v3 Initialize, Type-1/RPN Search, Present and
Close, with recursive AND/OR/AND-NOT, configurable query-level/per-term
attribute sets, optional Open authentication and paginated records. Scan, Sort,
proximity operators, result-set deletion, CQL/CCL query types and extended
services are not implemented. This API describes that supported subset rather
than claiming full Z39.50 coverage.

## Tests

From the repository root:

```bash
PYTHONPATH=libs/async-z3950/src pytest libs/async-z3950/tests -q
```
