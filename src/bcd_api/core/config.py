"""Application configuration using Pydantic Settings."""

from typing import List, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.shared.version import get_version

# Import portable mode helpers
try:
    from src.bcd_api.core.portable import get_config_dir, get_data_dir, is_portable
except ImportError:
    # Fallback for development/testing when module might not be in path
    from pathlib import Path

    def is_portable() -> bool:
        return False

    def get_data_dir() -> Path:
        return Path("./data")

    def get_config_dir() -> Path:
        return Path(".")


# Determine env_file path based on mode
def _get_env_file_path() -> str:
    """Get path to .env file based on portable mode."""
    if is_portable():
        return str(get_config_dir() / ".env")
    return ".env"


# Determine database URL based on mode
def _get_database_url() -> str:
    """Get default database URL based on portable mode."""
    import os

    env_db_url = os.environ.get("DATABASE_URL")
    if env_db_url:
        return env_db_url
    if is_portable():
        db_path = get_data_dir() / "bcd.db"
        return f"sqlite:///{db_path}"
    return "sqlite:///./data/bcd.db"


def _get_analytics_database_url() -> str:
    """Get the default URL for the separately stored analytics database."""
    import os

    env_url = os.environ.get("ANALYTICS_DATABASE_URL")
    if env_url:
        return env_url
    if is_portable():
        return f"sqlite:///{get_data_dir() / 'bcd_analytics.db'}"
    return "sqlite:///./data/bcd_analytics.db"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=_get_env_file_path(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Paths Configurable (overridable in .env)
    # Default behavior fallback to get_data_dir(), get_config_dir() or standard paths
    # Set these in your .env to override default ./data, ./config, ./logs, ./data/covers, and ./backups directories.
    # Useful for packaging under Linux (e.g., /var/lib/bcd, /var/log/bcd, /etc/bcd)
    data_dir_path: str = ""  # Defaults to ./data (or app_dir/data in portable mode)
    config_dir_path: str = ""  # Defaults to . (or app_dir/config in portable mode)
    log_dir_path: str = ""  # Defaults to ./logs (or app_dir/logs in portable mode)
    covers_dir_path: str = ""  # Defaults to ./data/covers
    models_dir_path: str = ""  # Defaults to ./data/models
    backups_dir_path: str = ""  # Defaults to ./backups

    # Database
    database_url: str = _get_database_url()
    analytics_database_url: str = _get_analytics_database_url()

    # API Server
    api_host: str = "127.0.0.1"
    api_port: int = 8888

    # CORS
    cors_origins: List[str] = ["http://localhost:3000", "http://localhost:8888"]
    cors_allow_credentials: bool = True
    cors_allow_methods: List[str] = ["*"]
    cors_allow_headers: List[str] = ["*"]

    # Logging
    log_level: str = "INFO"

    # Application
    environment: str = "development"
    app_name: str = "BCD Library System"
    # Version is read from pyproject.toml (single source of truth)
    app_version: str = get_version()

    # Bounded preview endpoint deadline, independent of the progress-stream route.
    catalog_enrichment_preview_timeout_seconds: float = 30.0

    # Target Koha values used in MARC item fields; item types may vary by medium.
    koha_export_branch_code: str = "CPL"
    koha_export_default_item_type: str = "BK"
    koha_export_item_type_map: dict[str, str] = Field(default_factory=dict)

    # BNF API
    bnf_api_url: str = "https://catalogue.bnf.fr/api/SRU"
    bnf_rate_limit: int = 1  # requests per second
    bnf_z3950_rate_limit: int = 0  # requests per second per connection; 0 disables pacing
    bnf_z3950_record_encoding: Literal["utf-8", "iso-8859-1"] = "utf-8"
    bnf_catalog_protocol: Literal["sru", "z3950-intermarc", "z3950-unimarc"] = "z3950-intermarc"
    bnf_z3950_host: str = "z3950.bnf.fr"
    bnf_z3950_port: int = 2211
    bnf_z3950_database: str = "TOUT-UTF8"
    bnf_z3950_username: str = "Z3950"
    bnf_z3950_password: str = "Z3950_BNF"

    # Google Books API
    google_books_api_key: str = ""  # optional — empty = no key (~1 000 req/day)
    google_books_rate_limit: int = 1  # requests per second

    # Legacy fallback for the database-configured cover URL template.
    cover_image_url_pattern: str = ""

    # SUDOC catalog: keep SRU/PICA+ as default; Z39.50 UNIMARC is opt-in.
    sudoc_catalog_protocol: Literal["sru", "z3950-unimarc"] = "sru"
    sudoc_api_url: str = "https://www.sudoc.abes.fr/cbs/sru/"
    sudoc_rate_limit: int = 1  # requests per second
    sudoc_z3950_host: str = "carmin.sudoc.abes.fr"
    sudoc_z3950_port: int = 10646
    sudoc_z3950_database: str = "abes-z39-public"
    sudoc_z3950_timeout: float = 10.0

    # Pagination
    default_page_size: int = 50
    max_page_size: int = 100

    # UI Mode (portable mode only)
    # UI_MODE: "webview" (native window), "browser" (system browser), or "kids" (launch Kids client)
    ui_mode: str = "webview"

    # Web Assets Mode
    # WEB_ASSETS_MODE: "source" (development ESM) or "build" (Vite production build)
    web_assets_mode: Literal["source", "build"] = "source"

    # Client Only Mode
    # If True, does not start the local API server, only launches the specified UI client
    client_only: bool = False

    # Auto-update (portable mode only)
    auto_update: bool = True

    # Path to Kids client executable (used when ui_mode=kids)
    # Can be absolute path or relative to the BCD executable directory
    # Examples: "BCD-Kids.exe", "./kids/BCD-Kids.x86_64", "C:\\Programs\\BCD-Kids\\BCD-Kids.exe"
    kids_client_path: str = ""

    # Authentication (HTTP Basic or Digest Auth)
    # If both auth_username and auth_password are set, authentication is enabled
    # Otherwise, no authentication is required
    auth_username: str = ""
    auth_password: str = ""
    auth_scheme: str = "basic"  # "basic" or "digest"


# Global settings instance
settings = Settings()
