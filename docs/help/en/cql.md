# Search with CQL

CQL lets you narrow a search with a field, a relation and a value. You can also
search for a title, author, ISBN or barcode without writing a CQL query.

## Write a search

The general form is `field relation value`. Suggestions while typing show the
fields and relations available on the current page. Put values with spaces in
double quotes.

```cql
dc.title all "Harry Potter"
dc.creator = "Ponti"
dc.date >= 2010
```

Names such as `dc.title` are the field names used in a query. Autocomplete may
also offer translated aliases.

## Common relations

| Relation | What it does |
|---|---|
| `=` or `all` | Every word in the value must match. Text search ignores case and accents. |
| `any` | At least one word in the value must match. |
| `==` or `exact` | The whole value must match; case and accents matter. |
| `<>` | Excludes the matching value. |
| `>`, `>=`, `<`, `<=` | Compares numbers or dates. |
| `within` | Searches an inclusive range. Put both bounds in one quoted value. |

Examples:

```cql
dc.title = "little prince"
dc.creator == "Ponti, Claude"
dc.date within "2010 2020"
```

## Combine criteria

Use `AND`, `OR` and `NOT` between CQL criteria. Parentheses make the order clear:

```cql
dc.type = "Graphic novel" AND dc.date >= 2010
(dc.type = "Graphic novel" OR dc.type = "Novel") AND dc.date >= 2010
```

`ET`, `OU` and `SAUF` are not CQL operators. In a free-text search they are
searched as words, so use the English operators.

You can still search without a field, for example `potter`. To make that search
explicit, write `cql.serverChoice all "potter"`.

## Barcodes

To find several copies, use `bcd.barcode any` with space-separated barcodes:

```cql
bcd.barcode any ".123 .456"
```

Barcodes must use a prefix configured in BCD. You can also paste prefixed
barcodes, one per line, in **Multiline** mode.

## Fields depend on the page

Catalog and Inventory search bibliographic records and copies. **Collection
usage** reports search an analytics snapshot and also offer measures such as
`stats.loanCount` and `stats.rotation`. Available fields and relations can
therefore differ by page.

Choose an autocomplete suggestion to see which fields are available. In
**Collection usage**, `OR` is limited to values of the same field and sorting
uses the report controls. Catalog and Inventory allow parentheses to combine
criteria from different fields.
