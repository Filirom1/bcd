# async-z3950

A dependency-free, asyncio-native Z39.50 client package. It owns only the
protocol concerns; catalog-specific query profiles and record mapping belong in
the consuming application.

Install the package independently with `python -m pip install ./libs/async-z3950`
or add its `src` directory to the consumer's Python path. It requires Python
3.11+ and has no runtime dependencies, native bindings, or subprocesses.

The initial BCD proof of concept implements the BnF profile's Version 3
Initialize, Type-1 RPN Search, paginated Present, and Close flow. It requests
the `TOUT-UTF8` database with the profile's Open authentication, INTERMARC
syntax, and element set `F`. The stream association is opened on first use and
reused until `close()`. Other Z39.50 authentication choices are not implemented.

The BCD adapter exposes the primary search indexes documented in the November
2016 BnF profile through `BNFSearchIndex` and `search_by_bnf_index()`. This
includes bibliographic indexes for title, series, identifiers, subjects,
publication data, author, publisher, and all bibliographic words, as well as
authority indexes `2016` and `2017`. The material-type attribute `1031` is
available only through `search_by_title_material_type()`, because the profile
defines it as a secondary criterion. Authority results use a separate parser
and return the authority identifier, ARK, preferred/rejected forms, and the
complete parsed INTERMARC fields.

Convenience methods remain available for ISBN, title-word, title-plus-author,
all-word, authority, and title-plus-material-type searches. Search-term
punctuation is preserved; only whitespace and control characters are
normalized, which allows identifiers such as ARKs and URNs to be queried
without rewriting them.

This is not a general Z39.50 implementation or complete coverage of every
service in the BnF profile. Scan, sort, result-set deletion, alternative query
types, alternative record syntaxes, resource-control, and extended services
are not implemented. Adapter tests check the exact Bib-1 attributes against
the local BnF reference corpus, including the distinct authority-record
mapping.
