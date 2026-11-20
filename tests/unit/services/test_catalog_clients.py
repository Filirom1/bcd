import pytest

from src.bcd_api.services.external.catalog_clients import create_catalog_client


@pytest.mark.parametrize("source", ["bnf", "google_books", "sudoc"])
def test_interactive_catalog_clients_do_not_retry_the_same_provider(source):
    client = create_catalog_client(source)

    assert client.max_attempts == 1
