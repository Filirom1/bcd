"""
Catalog command

Catalog management including import, search, and add operations.
"""

from pathlib import Path
from typing import Optional

import click

from ..client import get_client
from ..utils.display import (
    console,
    print_error,
    print_header,
    print_warning,
)

_EXTERNAL_RECORD_FIELDS = frozenset(
    {
        "isbn",
        "title",
        "subtitle",
        "authors",
        "illustrators",
        "publisher",
        "publication_year",
        "collection",
        "series_number",
        "language",
        "country_code",
        "binding_type",
        "level",
        "medium_type",
        "target_audience",
        "keywords",
        "description",
        "dewey_number",
        "page_count",
        "has_illustrations",
        "dimensions",
        "physical_size",
        "cover_image",
    }
)


@click.group(name="catalog")
def catalog():
    """
    Catalog management commands.

    \b
    Examples:
        bcd-cli catalog import-dc catalog_dc.csv
        bcd-cli catalog search --cql 'dc.title all "Harry Potter"'
        bcd-cli catalog add --isbn 978-2-8006-8734-6
    """
    pass


@catalog.command(name="search")
@click.option("--cql", required=True, help="CQL expression or free-text search")
@click.option("--limit", default=20, help="Maximum results to show")
@click.option(
    "--api-url",
    default="http://localhost:8888",
    help="API server URL",
    envvar="BCD_API_URL",
)
def search(
    cql: str,
    limit: int,
    api_url: str,
):
    """
    Search bibliographic records.

    \b
    Examples:
        bcd-cli catalog search --cql 'dc.title all "Harry Potter"'
        bcd-cli catalog search --cql 'auteur = Ponti'
        bcd-cli catalog search --cql 9782070612758
    """
    try:
        client = get_client(base_url=api_url)

        print_header("Catalog Search")

        response = client.post(
            "/api/v1/catalog/bibliographic/search",
            json={"cql": cql, "limit": limit},
        )

        if response.status_code != 200:
            print_error(f"Search failed: {response.status_code}")
            raise click.Abort()

        data = response.json()
        records = data.get("items", [])
        total = data.get("total", 0)

        console.print(f"[cyan]Found {total} records[/cyan]")
        console.print()

        if not records:
            console.print("[yellow]No records found[/yellow]")
            return

        # Display results
        from rich.table import Table

        table = Table(show_header=True, header_style="bold cyan")
        table.add_column("ID", width=6, style="cyan")
        table.add_column("Title", style="white")
        table.add_column("Author(s)", style="green")
        table.add_column("ISBN", width=15, style="yellow")
        table.add_column("Items", width=6, justify="right", style="magenta")

        for record in records:
            authors = ", ".join(record.get("authors", []))[:40]
            isbn_str = record.get("isbn", "") or ""
            items_count = record.get("total_items", 0)

            table.add_row(
                str(record["id"]),
                record["title"][:50],
                authors,
                isbn_str,
                str(items_count),
            )

        console.print(table)

        if total > limit:
            console.print()
            console.print(f"[yellow]Showing {len(records)} of {total} results[/yellow]")
            console.print("[dim]Use --limit to show more results[/dim]")

    except click.Abort:
        raise
    except Exception as e:
        print_error(f"Search failed: {str(e)}")
        raise click.Abort()


@catalog.command(name="import-dc")
@click.argument("file_path", type=click.Path(exists=True))
@click.option(
    "--api-url",
    default="http://localhost:8888",
    help="API server URL",
    envvar="BCD_API_URL",
)
@click.option(
    "--yes",
    "-y",
    is_flag=True,
    default=False,
    help="Skip confirmation prompt (for automated/non-interactive use)",
)
@click.option(
    "--format",
    "source_format",
    default="dublin_core",
    show_default=True,
    help="Source format registered by the API, for example bibliopuce",
)
def import_dublin_core(file_path: str, api_url: str, yes: bool, source_format: str):
    """
    Import bibliographic records from Dublin Core CSV file.

    Dublin Core is a standard metadata format used by libraries worldwide.
    \b
    Catalogue CSV Format (comma-separated):
    Use canonical headers such as dc.title, dc.identifier, and bcd.barcode.

    \b
    Examples:
        bcd-cli catalog import-dc catalog_dublin_core.csv
        bcd-cli catalog import-dc ~/Downloads/catalog_dc.csv --api-url http://server:8888
    """
    try:
        client = get_client(base_url=api_url)

        print_header("Dublin Core Import")

        # Read file
        file_path_obj = Path(file_path)
        if not file_path_obj.exists():
            print_error(f"File not found: {file_path}")
            raise click.Abort()

        file_size = file_path_obj.stat().st_size
        console.print(f"[cyan]File:[/cyan] {file_path_obj.name}")
        console.print(f"[cyan]Size:[/cyan] {file_size:,} bytes")
        console.print(f"[cyan]Format:[/cyan] {source_format}")
        console.print()

        # Confirm import (unless --yes flag)
        if not yes:
            console.print(
                "[bold yellow]Warning:[/bold yellow] This will import data into the database."
            )
            if not click.confirm("Do you want to proceed?", default=True):
                console.print("[yellow]Import cancelled[/yellow]")
                return

        console.print()
        console.print("[cyan]Importing Dublin Core CSV...[/cyan]")
        console.print()

        # Upload file
        with open(file_path_obj, "rb") as f:
            files = {"file": (file_path_obj.name, f, "text/csv")}
            response = client.post(
                "/api/v1/catalog/import",
                files=files,
                params={"format": source_format},
            )

        if response.status_code != 200:
            print_error(f"Import failed: {response.status_code}")
            if response.text:
                console.print(f"[red]{response.text}[/red]")
            raise click.Abort()

        result = response.json()

        # Display results
        console.print("[bold green]Dublin Core Import Complete[/bold green]")
        console.print()

        # Summary table
        from rich.table import Table

        table = Table(title="Import Summary", show_header=True, header_style="bold cyan")
        table.add_column("Metric", style="cyan")
        table.add_column("Count", justify="right", style="green")

        table.add_row("Bibliographic Records Created", str(result["records_created"]))
        table.add_row("Items Created", str(result["items_created"]))
        table.add_row("Records Skipped (duplicates)", str(result["records_skipped"]))
        table.add_row("Items Skipped (duplicates)", str(result["items_skipped"]))
        table.add_row("Total Rows Processed", str(result["total_rows"]))

        console.print(table)
        console.print()

        # Errors
        if result.get("errors"):
            print_warning(f"{len(result['errors'])} errors occurred during import")
            console.print()

            error_table = Table(title="Errors", show_header=True, header_style="bold red")
            error_table.add_column("Row", style="yellow", width=6)
            error_table.add_column("Error", style="red")

            for error in result["errors"][:10]:  # Show first 10 errors
                error_table.add_row(str(error["row"]), error["error"])

            if len(result["errors"]) > 10:
                error_table.add_row("...", f"and {len(result['errors']) - 10} more errors")

            console.print(error_table)
        else:
            console.print("[green]No errors[/green]")

    except click.Abort:
        raise
    except Exception as e:
        print_error(f"Import failed: {str(e)}")
        raise click.Abort()


@catalog.command(name="add")
@click.option("--isbn", help="ISBN for catalog lookup (BnF, then Google Books)")
@click.option("--title", help="Title (for manual entry)")
@click.option("--author", help="Author (for manual entry)")
@click.option("--publisher", help="Publisher")
@click.option("--year", type=int, help="Publication year")
@click.option("--category", help="Category")
@click.option(
    "--api-url",
    default="http://localhost:8888",
    help="API server URL",
    envvar="BCD_API_URL",
)
def add(
    isbn: Optional[str],
    title: Optional[str],
    author: Optional[str],
    publisher: Optional[str],
    year: Optional[int],
    category: Optional[str],
    api_url: str,
):
    """
    Add a new bibliographic record.

    \b
    Examples:
        # Look up metadata by ISBN in BnF, then Google Books
        bcd-cli catalog add --isbn 978-2-8006-8734-6

        # Manual entry
        bcd-cli catalog add --title "Test Book" --author "Smith, John" --year 2024
    """
    try:
        client = get_client(base_url=api_url)

        print_header("Add Bibliographic Record")

        # Validate input
        if not isbn and not title:
            print_error("Either --isbn or --title is required")
            raise click.Abort()

        # User-provided values take precedence over metadata from external catalogs.
        manual_data = {}
        if isbn:
            manual_data["isbn"] = isbn
        if title:
            manual_data["title"] = title
        if author:
            manual_data["authors"] = [author]
        if publisher:
            manual_data["publisher"] = publisher
        if year:
            manual_data["publication_year"] = year
        if category:
            manual_data["category"] = category

        console.print(f"[cyan]Mode:[/cyan] {'ISBN Lookup' if isbn else 'Manual Entry'}")
        if isbn:
            console.print(f"[cyan]ISBN:[/cyan] {isbn}")
            console.print()

            external_data = None
            for source in ("bnf", "google_books"):
                lookup_response = client.post(
                    "/api/v1/catalog/notices/lookup",
                    json={"query": isbn, "source": source},
                )
                if lookup_response.status_code != 200:
                    print_error(
                        f"ISBN lookup failed ({lookup_response.status_code}): "
                        f"{lookup_response.text}"
                    )
                    raise click.Abort()

                lookup_result = lookup_response.json()
                lookup_status = lookup_result.get("status")
                if lookup_status == "local":
                    local_items = lookup_result.get("items") or []
                    local_record = local_items[0] if local_items else {}
                    print_error(
                        f"ISBN already exists in the local catalog "
                        f"(record {local_record.get('notice_id', 'unknown')})."
                    )
                    raise click.Abort()
                if lookup_status == "found":
                    candidate_data = lookup_result.get("data") or {}
                    external_data = {
                        field: value
                        for field, value in candidate_data.items()
                        if field in _EXTERNAL_RECORD_FIELDS
                    }
                    console.print(f"[green]Metadata found via {source}.[/green]")
                    break
                if lookup_status == "error":
                    print_warning(
                        f"{source} lookup failed: {lookup_result.get('error', 'unknown error')}"
                    )

            data = {**(external_data or {}), **manual_data}
            if not data.get("title"):
                print_error(
                    "No catalog found this ISBN. Provide --title to create the record manually."
                )
                raise click.Abort()
        else:
            data = manual_data

        # Create the record through the regular manual-entry endpoint.
        response = client.post("/api/v1/catalog/bibliographic", json=data)

        if response.status_code != 201:
            print_error(f"Failed to create record: {response.status_code}")
            if response.text:
                console.print(f"[red]{response.text}[/red]")
            raise click.Abort()

        record = response.json()

        # Display result
        console.print("[bold green]Record Created[/bold green]")
        console.print()
        console.print(f"[cyan]ID:[/cyan] {record['id']}")
        console.print(f"[cyan]Title:[/cyan] {record['title']}")
        if record.get("authors"):
            console.print(f"[cyan]Author(s):[/cyan] {', '.join(record['authors'])}")
        if record.get("publisher"):
            console.print(f"[cyan]Publisher:[/cyan] {record['publisher']}")
        if record.get("publication_year"):
            console.print(f"[cyan]Year:[/cyan] {record['publication_year']}")
        if record.get("isbn"):
            console.print(f"[cyan]ISBN:[/cyan] {record['isbn']}")

    except click.Abort:
        raise
    except Exception as e:
        print_error(f"Failed to add record: {str(e)}")
        raise click.Abort()
