# Live SRU checks

These tests contact public catalogues over standard HTTP/HTTPS ports. Pytest's
default configuration excludes the `external` marker, and an environment
variable provides a second opt-in guard.

Run them explicitly with:

```sh
BCD_RUN_EXTERNAL_SRU_TESTS=1 pytest -o addopts='' -m external tests/external -vv -s
```

The suite currently checks live Explain, `Harry Potter` searches, and record
mapping against BnF, Sudoc, DNB, and K10plus. Each test asserts a result whose
parsed title contains `Harry Potter`, so a service outage or material change
fails the explicitly requested live run while leaving ordinary test runs
offline and deterministic.
