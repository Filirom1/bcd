# Find a notice API/client contract

The cataloging client searches the local catalog before it requests external
sources. External providers are selected from their declared identifier
capabilities and the current settings:

- `isbn` → enabled providers configured for ISBN, in provider priority order
- `issn` or `ean977` → enabled ISSN-capable providers with periodical lookup on
- `unsupported_barcode` → local search/manual entry only
- free text → enabled text-search providers

## Local search

```http
GET /api/v1/catalog/notices/search?q=Wapiti&limit=20&offset=0
```

This endpoint never calls external catalog providers. The response contains
`items`, `total`, `input_type`, `identifier_type`, `normalized_identifier`,
`derived_from_ean`, and `external_sources`. Notice items include the
identifier, publisher, publication year, medium type, copy count, authors, and
`issues_present` for periodicals.

## One external source

```http
POST /api/v1/catalog/notices/lookup
Content-Type: application/json

{"query":"9782070612758","source":"bnf"}
```

`source` is a registered catalog provider. The service rechecks the local
catalog and provider settings before making the request. It returns `found`, `not_found`,
`disabled`, `error`, or `local` in `status`; external responses include
`elapsed_ms` and `data` when available. An ISBN request is sent only to
providers that support ISBN and have ISBN lookup enabled. SUDOC can receive ISBN
requests when enabled in its provider settings.

The aliases `GET /api/v1/catalog/external-sources` and
`POST /api/v1/catalog/external-sources/{source}/test` expose source status and
the Settings test action. The Settings page also uses
`POST /api/v1/admin/settings/external-sources/{source}/test`.

## Source settings

The admin settings response/update contains a generic configuration for each
registered catalog provider:

```json
{
  "catalog_provider_settings": {
    "bnf": {"enabled": true, "timeout": 4, "identifier_types": ["isbn"]},
    "google_books": {"enabled": true, "timeout": 4, "identifier_types": ["isbn"]},
    "sudoc": {"enabled": true, "timeout": 5, "identifier_types": ["issn"]}
  }
}
```

Timeouts are in seconds and are bounded to 1–60. `identifier_types` can only
contain types declared by that provider; an empty list disables its identifier
lookups. The Settings page exposes independent ISBN and ISSN switches for each
provider that supports those identifier types. Disabled providers, providers
with no enabled endpoint, and disabled identifier types are omitted from
automatic source selection. A direct request to a disabled provider returns
`disabled`.

BnF supports both ISBN and ISSN lookup, with ISSN disabled by default. Google
Books currently exposes ISBN lookup only.

## Periodical copies

The client displays an explicit **Issue number** field for periodical notices.
For compatibility with the existing schema and imports, its value is sent as
`call_number` when creating an item:

```json
{
  "item_id":"BCD-440",
  "bibliographic_record_id":12,
  "call_number":"440"
}
```

No `issue_number` database or API field is added. The internal BCD barcode is a
separate value from the press barcode used to find the notice.
