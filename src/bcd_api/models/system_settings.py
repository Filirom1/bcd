"""SystemSettings model - stores configurable system parameters (singleton table)."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, Integer, String, Text
from sqlalchemy.orm import validates

from src.bcd_api.core.database import Base
from src.shared.constants import (
    ACADEMIC_YEAR_START_MONTH,
    DEFAULT_HOLD_EXPIRATION_DAYS,
    DEFAULT_LOAN_DURATION_DAYS,
    DEFAULT_LOAN_LIMIT,
    DEFAULT_LOAN_LIMIT_TEACHER,
    DEFAULT_LOAN_LIMIT_WARNING,
    DEFAULT_RENEWAL_LIMIT,
    BarcodeType,
    IDFormat,
    Language,
)
from src.shared.field_constraints import persisted_max_length


class SystemSettings(Base):
    """Stores configurable system parameters (singleton table - only one row)."""

    __tablename__ = "system_settings"

    id = Column(Integer, primary_key=True, nullable=False)

    # ID format configuration
    id_format = Column(
        String(persisted_max_length("system_settings", "id_format")),
        nullable=False,
        default=IDFormat.NUMERIC.value,
    )
    id_validation_regex = Column(
        String(persisted_max_length("system_settings", "id_validation_regex")),
        nullable=False,
        default=r"^\d{1,6}$",
    )
    id_length_min = Column(Integer, nullable=False, default=1)
    id_length_max = Column(Integer, nullable=False, default=10)

    # Barcode configuration
    barcode_type = Column(
        String(persisted_max_length("system_settings", "barcode_type")),
        nullable=False,
        default=BarcodeType.CODE39.value,
    )
    borrower_barcode_prefix = Column(
        String(persisted_max_length("system_settings", "borrower_barcode_prefix")),
        nullable=False,
        default="%",
    )
    item_barcode_prefix = Column(
        String(persisted_max_length("system_settings", "item_barcode_prefix")),
        nullable=False,
        default=".",
    )

    # Circulation policies
    loan_limit_default = Column(Integer, nullable=False, default=DEFAULT_LOAN_LIMIT)
    loan_limit_warning = Column(Integer, nullable=False, default=DEFAULT_LOAN_LIMIT_WARNING)
    loan_limit_teacher = Column(Integer, nullable=False, default=DEFAULT_LOAN_LIMIT_TEACHER)
    loan_duration_days = Column(Integer, nullable=False, default=DEFAULT_LOAN_DURATION_DAYS)
    renewal_limit = Column(Integer, nullable=False, default=DEFAULT_RENEWAL_LIMIT)

    # Hold policies
    hold_expiration_days = Column(Integer, nullable=False, default=DEFAULT_HOLD_EXPIRATION_DAYS)
    hold_queue_enabled = Column(Boolean, nullable=False, default=True)
    max_holds_per_borrower = Column(Integer, nullable=False, default=1)

    # Inventory policies
    inventory_search_result_limit = Column(Integer, nullable=False, default=200)

    # Localization
    language = Column(
        String(persisted_max_length("system_settings", "language")),
        nullable=False,
        default=Language.FRENCH.value,
    )
    date_format = Column(
        String(persisted_max_length("system_settings", "date_format")),
        nullable=False,
        default="DD/MM/YYYY",
    )

    # Academic year
    academic_year_start_month = Column(Integer, nullable=False, default=ACADEMIC_YEAR_START_MONTH)
    academic_year_current = Column(
        String(persisted_max_length("system_settings", "academic_year_current")),
        nullable=False,
        default="2025-2026",
    )

    # System information
    library_name = Column(
        String(persisted_max_length("system_settings", "library_name")),
        nullable=False,
        default="Bibliothèque que Claude a Développée",
    )
    library_code = Column(
        String(persisted_max_length("system_settings", "library_code")), nullable=True
    )

    # Catalog vocabulary lists (CSV strings)
    catalog_medium_types = Column(
        Text, nullable=True, default="Livre, Périodique, Audio, Vidéo, Jeu, Numérique, Autre"
    )
    catalog_languages = Column(Text, nullable=True, default="fr, en, es, de, ar")
    catalog_levels = Column(
        Text, nullable=True, default="CP, CE1, CE2, CM1, CM2, 6e, 5e, 4e, 3e, Lycée, Adulte"
    )

    # External catalog sources used by the Find a notice workflow.  These are
    # per-school settings rather than environment-only switches so a librarian
    # can disable a slow source without editing deployment files.
    bnf_enabled = Column(Boolean, nullable=False, default=True)
    bnf_timeout = Column(Integer, nullable=False, default=2)
    google_books_enabled = Column(Boolean, nullable=False, default=True)
    google_books_timeout = Column(Integer, nullable=False, default=2)
    sudoc_enabled = Column(Boolean, nullable=False, default=True)
    sudoc_timeout = Column(Integer, nullable=False, default=3)

    # Cover providers used when downloading and caching cover images.
    cover_custom_url_enabled = Column(Boolean, nullable=False, default=True)
    cover_custom_url_timeout = Column(Integer, nullable=False, default=2)
    cover_image_url_pattern = Column(Text, nullable=True, default=None)
    cover_amazon_enabled = Column(Boolean, nullable=False, default=True)
    cover_amazon_timeout = Column(Integer, nullable=False, default=2)
    cover_openlibrary_enabled = Column(Boolean, nullable=False, default=True)
    cover_openlibrary_timeout = Column(Integer, nullable=False, default=2)
    cover_google_books_enabled = Column(Boolean, nullable=False, default=True)
    cover_google_books_timeout = Column(Integer, nullable=False, default=2)
    cover_geobib_enabled = Column(Boolean, nullable=False, default=True)
    cover_geobib_timeout = Column(Integer, nullable=False, default=2)
    cover_download_delay_seconds = Column(Integer, nullable=False, default=60)

    # Dewey classification colors (JSON array of 10 hex strings or null, index = class 0–9)
    dewey_colors_enabled = Column(Boolean, nullable=False, default=True)
    dewey_colors = Column(
        Text,
        nullable=True,
        default='["#000000","#9e6633","#f20000","#ff9813","#ffee00","#409d42","#0fafe9","#98238b","#d3d5d4","#ffffff"]',
    )

    # Shelf locations (JSON array of {label, color|null})
    catalog_shelf_locations = Column(
        Text,
        nullable=True,
        default='[{"label":"Romans","color":"#c0392b"},{"label":"Albums","color":"#e67e22"},{"label":"Bandes dessinées","color":"#2980b9"},{"label":"Documentaires","color":"#27ae60"},{"label":"Périodiques","color":"#16a085"},{"label":"Contes","color":"#f39c12"},{"label":"Poésie","color":"#8e44ad"}]',
    )

    # Call number rules (JSON array of {medium_type|null, shelf_location|null, pattern})
    catalog_call_number_rules = Column(
        Text,
        nullable=True,
        default='[{"medium_type":null,"shelf_location":"Albums","pattern":"A {AUT1}"},{"medium_type":null,"shelf_location":"Romans","pattern":"R {AUT3}"},{"medium_type":null,"shelf_location":"Contes","pattern":"C {AUT1}"},{"medium_type":null,"shelf_location":"Poésie","pattern":"P {AUT1}"},{"medium_type":null,"shelf_location":"Bandes dessinées","pattern":"BD {SER1}"},{"medium_type":null,"shelf_location":"Documentaires*","pattern":"{DEWEY} {AUT3}"},{"medium_type":null,"shelf_location":null,"pattern":"{AUT3}"}]',
    )

    # Audit timestamps
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Constraints
    __table_args__ = (
        CheckConstraint("id = 1", name="singleton_settings"),
        CheckConstraint(
            f"id_format IN ('{IDFormat.NUMERIC.value}', '{IDFormat.ALPHANUMERIC.value}')",
            name="check_id_format",
        ),
        CheckConstraint(
            f"barcode_type IN ('{BarcodeType.CODE39.value}', '{BarcodeType.CODE128.value}')",
            name="check_barcode_type",
        ),
        CheckConstraint(
            f"language IN ('{Language.FRENCH.value}', '{Language.ENGLISH.value}')",
            name="check_language",
        ),
        CheckConstraint(
            "loan_limit_default > 0 AND loan_limit_default <= 10",
            name="check_loan_limit_default_range",
        ),
        CheckConstraint(
            "loan_limit_warning >= 0 AND loan_limit_warning <= 10",
            name="check_loan_limit_warning_range",
        ),
        CheckConstraint(
            "loan_duration_days > 0 AND loan_duration_days <= 365", name="check_loan_duration_range"
        ),
        CheckConstraint(
            "academic_year_start_month >= 1 AND academic_year_start_month <= 12",
            name="check_academic_year_start_month",
        ),
        CheckConstraint(
            "bnf_timeout >= 1 AND bnf_timeout <= 60 AND "
            "google_books_timeout >= 1 AND google_books_timeout <= 60 AND "
            "sudoc_timeout >= 1 AND sudoc_timeout <= 60",
            name="check_external_catalog_timeouts",
        ),
        CheckConstraint(
            "cover_custom_url_timeout >= 1 AND cover_custom_url_timeout <= 60 AND "
            "cover_amazon_timeout >= 1 AND cover_amazon_timeout <= 60 AND "
            "cover_openlibrary_timeout >= 1 AND cover_openlibrary_timeout <= 60 AND "
            "cover_google_books_timeout >= 1 AND cover_google_books_timeout <= 60 AND "
            "cover_geobib_timeout >= 1 AND cover_geobib_timeout <= 60",
            name="check_cover_source_timeouts",
        ),
        CheckConstraint(
            "cover_download_delay_seconds >= 0 AND cover_download_delay_seconds <= 300",
            name="check_cover_download_delay",
        ),
    )

    @validates("id")
    def validate_singleton_id(self, key, value):
        """Ensure only one row exists with id=1."""
        if value != 1:
            raise ValueError("SystemSettings must have id=1 (singleton pattern)")
        return value

    def __repr__(self):
        return f"<SystemSettings(id={self.id}, library_name={self.library_name})>"
