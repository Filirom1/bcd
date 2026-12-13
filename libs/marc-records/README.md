# marc-records

Provider-independent MARC structures, format mappers, and identifier helpers.

The package provides lossless ISO 2709 structures and parsing, namespace-
agnostic MARCXML and MarcXchange reading, MARC 21/UNIMARC/INTERMARC mappers,
common MARC text and identifier helpers. It contains no network client or
catalogue database model.

```python
from marc_records import extract_isbns, parse_iso2709_record, parse_marcxml_record

record = parse_iso2709_record(raw_iso2709, encoding="utf-8")
isbns = extract_isbns(record.values("010", "a"))
marc_record = parse_marcxml_record(sru_record_xml)
```
