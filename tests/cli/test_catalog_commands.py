from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from bcd_cli.commands.catalog import catalog


def test_catalog_search_builds_filters_and_displays_results():
    client = MagicMock()
    client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: {
            "total": 2,
            "items": [
                {"id": 1, "title": "Book", "authors": ["Author"], "isbn": "123", "total_items": 3}
            ],
        },
    )
    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(
            catalog, ["search", "--title", "Book", "--author", "Author", "--limit", "1"]
        )
    assert result.exit_code == 0
    assert client.get.call_args.kwargs["params"] == {
        "title": "Book",
        "author": "Author",
        "limit": 1,
    }
    assert "Found 2 records" in result.output
    assert "Showing 1 of 2" in result.output


def test_catalog_search_empty_result():
    client = MagicMock()
    client.get.return_value = MagicMock(status_code=200, json=lambda: {"total": 0, "items": []})
    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(catalog, ["search"])
    assert result.exit_code == 0
    assert "No records found" in result.output


def test_catalog_search_api_error():
    client = MagicMock()
    client.get.return_value = MagicMock(status_code=500)
    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(catalog, ["search"])
    assert result.exit_code != 0
    assert "Search failed" in result.output


def _response(status_code, data=None, text=""):
    response = MagicMock(status_code=status_code, text=text)
    response.json.return_value = data or {}
    return response


def test_catalog_add_uses_bnf_metadata_and_manual_values_override():
    client = MagicMock()
    client.post.side_effect = [
        _response(
            200, {"status": "found", "data": {"title": "BnF title", "authors": ["BnF author"]}}
        ),
        _response(201, {"id": 12, "title": "CLI title", "authors": ["CLI author"]}),
    ]

    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(
            catalog,
            ["add", "--isbn", "9782070612758", "--title", "CLI title", "--author", "CLI author"],
        )

    assert result.exit_code == 0, result.output
    assert client.post.call_args_list[0].args[0] == "/api/v1/catalog/notices/lookup"
    assert client.post.call_args_list[0].kwargs["json"] == {
        "query": "9782070612758",
        "source": "bnf",
    }
    assert client.post.call_args_list[1].args[0] == "/api/v1/catalog/bibliographic"
    assert client.post.call_args_list[1].kwargs["json"] == {
        "title": "CLI title",
        "authors": ["CLI author"],
        "isbn": "9782070612758",
    }


def test_catalog_add_falls_back_to_google_books():
    client = MagicMock()
    client.post.side_effect = [
        _response(200, {"status": "error", "error": "BnF unavailable"}),
        _response(
            200,
            {
                "status": "found",
                "data": {
                    "title": "Google title",
                    "_source": "google_books",
                    "unsupported": "ignored",
                },
            },
        ),
        _response(201, {"id": 13, "title": "Google title"}),
    ]

    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(catalog, ["add", "--isbn", "9782070612758"])

    assert result.exit_code == 0, result.output
    assert [call.args[0] for call in client.post.call_args_list] == [
        "/api/v1/catalog/notices/lookup",
        "/api/v1/catalog/notices/lookup",
        "/api/v1/catalog/bibliographic",
    ]
    assert client.post.call_args_list[1].kwargs["json"]["source"] == "google_books"
    assert client.post.call_args_list[2].kwargs["json"] == {
        "title": "Google title",
        "isbn": "9782070612758",
    }


def test_catalog_add_handles_empty_local_match_items_without_index_error():
    client = MagicMock()
    client.post.return_value = _response(200, {"status": "local", "items": []})

    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(catalog, ["add", "--isbn", "9782070612758"])

    assert result.exit_code != 0
    assert "already exists" in result.output
    assert "unknown" in result.output


def test_catalog_add_reports_existing_local_notice_without_creating():
    client = MagicMock()
    client.post.return_value = _response(200, {"status": "local", "items": [{"notice_id": 42}]})

    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(catalog, ["add", "--isbn", "9782070612758"])

    assert result.exit_code != 0
    assert "already exists" in result.output
    client.post.assert_called_once()


def test_catalog_add_requires_title_if_no_provider_finds_isbn():
    client = MagicMock()
    client.post.side_effect = [
        _response(200, {"status": "not_found"}),
        _response(200, {"status": "disabled"}),
    ]

    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(catalog, ["add", "--isbn", "9782070612758"])

    assert result.exit_code != 0
    assert "Provide --title" in result.output
    assert client.post.call_count == 2


def test_catalog_add_creates_manual_record_when_no_provider_finds_isbn():
    client = MagicMock()
    client.post.side_effect = [
        _response(200, {"status": "not_found"}),
        _response(200, {"status": "not_found"}),
        _response(201, {"id": 14, "title": "Manual title"}),
    ]

    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(
            catalog, ["add", "--isbn", "9782070612758", "--title", "Manual title"]
        )

    assert result.exit_code == 0, result.output
    assert client.post.call_args_list[2].kwargs["json"] == {
        "isbn": "9782070612758",
        "title": "Manual title",
    }


def test_catalog_add_manual_entry_skips_external_lookup():
    client = MagicMock()
    client.post.return_value = _response(201, {"id": 15, "title": "Manual title"})

    with patch("bcd_cli.commands.catalog.get_client", return_value=client):
        result = CliRunner().invoke(catalog, ["add", "--title", "Manual title"])

    assert result.exit_code == 0, result.output
    client.post.assert_called_once_with(
        "/api/v1/catalog/bibliographic", json={"title": "Manual title"}
    )


def test_catalog_transform_writes_dublin_core(tmp_path):
    source = tmp_path / "input.csv"
    target = tmp_path / "output.csv"
    source.write_text("title,author\nBook,Author\n", encoding="cp1252")
    with patch(
        "src.bcd_api.services.csv_transform.transform_bcd_to_dublin_core",
        return_value="dc.title,dc.creator\nBook,Author\n",
    ):
        result = CliRunner().invoke(catalog, ["transform", str(source), str(target)])
    assert result.exit_code == 0
    assert target.read_text() == "dc.title,dc.creator\nBook,Author\n"
