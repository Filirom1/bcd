"""Settings Service

Business logic for managing system settings.
"""

import json
from datetime import datetime
from typing import Any, Dict

from sqlalchemy.orm import Session

from ...core.exceptions import NotFoundError
from ...models.system_settings import SystemSettings

DEFAULT_SHELF_LOCATIONS = json.dumps(
    [
        {"label": "Romans", "color": "#c0392b"},
        {"label": "Albums", "color": "#e67e22"},
        {"label": "Bandes dessinées", "color": "#2980b9"},
        {"label": "Documentaires", "color": "#27ae60"},
        {"label": "Périodiques", "color": "#16a085"},
        {"label": "Contes", "color": "#f39c12"},
        {"label": "Poésie", "color": "#8e44ad"},
    ]
)

DEFAULT_CALL_NUMBER_RULES = '[{"medium_type":null,"shelf_location":"Albums","pattern":"A {AUT1}"},{"medium_type":null,"shelf_location":"Romans","pattern":"R {AUT3}"},{"medium_type":null,"shelf_location":"Contes","pattern":"C {AUT1}"},{"medium_type":null,"shelf_location":"Poésie","pattern":"P {AUT1}"},{"medium_type":null,"shelf_location":"Bandes dessinées","pattern":"BD {SER1}"},{"medium_type":null,"shelf_location":"Documentaires*","pattern":"{DEWEY} {AUT3}"},{"medium_type":null,"shelf_location":null,"pattern":"{AUT3}"}]'


def initialize_default_settings(db: Session) -> SystemSettings:
    """Create default system settings if they don't exist.

    Args:
        db: Database session

    Returns:
        SystemSettings object (existing or newly created)
    """
    # Check if settings already exist
    settings = db.query(SystemSettings).first()
    if settings:
        return settings

    # Create default settings
    settings = SystemSettings(
        id=1,
        library_name="Bibliothèque que Claude a Développée",
        library_code=None,
        language="fr",
        date_format="DD/MM/YYYY",
        academic_year_current="2025-2026",
        academic_year_start_month=9,
        loan_duration_days=14,
        loan_limit_default=3,
        loan_limit_warning=1,
        loan_limit_teacher=10,
        renewal_limit=1,
        hold_expiration_days=7,
        hold_queue_enabled=False,
        max_holds_per_borrower=1,
        barcode_type="code39",
        id_format="numeric",
        id_validation_regex=r"^\d+$",
        id_length_min=4,
        id_length_max=10,
        catalog_shelf_locations=DEFAULT_SHELF_LOCATIONS,
        catalog_call_number_rules=DEFAULT_CALL_NUMBER_RULES,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )

    db.add(settings)
    db.commit()
    db.refresh(settings)

    return settings


def get_settings(db: Session) -> SystemSettings:
    """Get system settings.

    Args:
        db: Database session

    Returns:
        SystemSettings object

    Raises:
        NotFoundError: If settings not found (should never happen with proper init)
    """
    settings = db.query(SystemSettings).first()
    if not settings:
        raise NotFoundError("SystemSettings", "default")

    # Missing defaults are repaired during startup/migrations, not in a read path.
    return settings


def update_settings(
    db: Session,
    updates: Dict[str, Any],
) -> SystemSettings:
    """Update system settings.

    Args:
        db: Database session
        updates: Dictionary of setting key-value pairs to update

    Returns:
        Updated SystemSettings object

    Raises:
        NotFoundError: If settings not found
    """
    settings = get_settings(db)

    # Update allowed fields
    allowed_fields = {
        "library_name",
        "library_code",
        "language",
        "date_format",
        "academic_year_current",
        "academic_year_start_month",
        "loan_duration_days",
        "loan_limit_default",
        "loan_limit_warning",
        "loan_limit_teacher",
        "renewal_limit",
        "hold_expiration_days",
        "hold_queue_enabled",
        "max_holds_per_borrower",
        "barcode_type",
        "borrower_barcode_prefix",
        "item_barcode_prefix",
        "id_format",
        "id_validation_regex",
        "id_length_min",
        "id_length_max",
        "catalog_medium_types",
        "catalog_languages",
        "catalog_levels",
        "catalog_provider_order",
        "catalog_provider_settings",
        "catalog_endpoints",
        "cover_custom_url_enabled",
        "cover_custom_url_timeout",
        "cover_image_url_pattern",
        "cover_amazon_enabled",
        "cover_amazon_timeout",
        "cover_openlibrary_enabled",
        "cover_openlibrary_timeout",
        "cover_google_books_enabled",
        "cover_google_books_timeout",
        "cover_geobib_enabled",
        "cover_geobib_timeout",
        "cover_download_delay_seconds",
        "inventory_search_result_limit",
        "dewey_colors_enabled",
        "dewey_colors",
        "catalog_shelf_locations",
        "catalog_call_number_rules",
    }

    for key, value in updates.items():
        if key in allowed_fields and hasattr(settings, key):
            if key in (
                "dewey_colors",
                "catalog_shelf_locations",
                "catalog_call_number_rules",
                "catalog_provider_order",
                "catalog_provider_settings",
                "catalog_endpoints",
            ) and (isinstance(value, list) or isinstance(value, dict)):
                value = json.dumps(
                    value,
                    default=lambda item: (
                        item.model_dump() if hasattr(item, "model_dump") else str(item)
                    ),
                )
            setattr(settings, key, value)

    db.commit()
    db.refresh(settings)

    return settings


def reset_to_defaults(db: Session) -> SystemSettings:
    """Reset all settings to default values.

    Args:
        db: Database session

    Returns:
        Reset SystemSettings object
    """
    settings = get_settings(db)
    from ...services.external.catalog.configuration import CATALOG_PROVIDER_DEFINITIONS

    # Reset to defaults
    settings.library_name = "Bibliothèque que Claude a Développée"
    settings.library_code = None
    settings.language = "fr"
    settings.date_format = "DD/MM/YYYY"
    settings.academic_year_current = "2025-2026"
    settings.academic_year_start_month = 9
    settings.loan_duration_days = 14
    settings.loan_limit_default = 2
    settings.loan_limit_warning = 1
    settings.loan_limit_teacher = 5
    settings.renewal_limit = 2
    settings.hold_expiration_days = 3
    settings.hold_queue_enabled = True
    settings.max_holds_per_borrower = 1
    settings.barcode_type = "code39"
    settings.id_format = "numeric"
    settings.id_validation_regex = r"^\d+$"
    settings.id_length_min = 1
    settings.id_length_max = 10
    settings.catalog_medium_types = "Livre, Périodique, Audio, Vidéo, Jeu, Numérique, Autre"
    settings.catalog_provider_order = json.dumps(list(CATALOG_PROVIDER_DEFINITIONS))
    settings.catalog_provider_settings = json.dumps(
        {
            source: {
                "enabled": provider.enabled_by_default_for_language(settings.language),
                "timeout": provider.default_timeout,
            }
            for source, provider in CATALOG_PROVIDER_DEFINITIONS.items()
        }
    )
    settings.catalog_endpoints = None
    settings.cover_custom_url_enabled = True
    settings.cover_custom_url_timeout = 2
    settings.cover_image_url_pattern = None
    settings.cover_amazon_enabled = True
    settings.cover_amazon_timeout = 2
    settings.cover_openlibrary_enabled = True
    settings.cover_openlibrary_timeout = 2
    settings.cover_google_books_enabled = True
    settings.cover_google_books_timeout = 2
    settings.cover_geobib_enabled = True
    settings.cover_geobib_timeout = 2
    settings.cover_download_delay_seconds = 60
    settings.dewey_colors_enabled = True
    settings.catalog_call_number_rules = DEFAULT_CALL_NUMBER_RULES

    db.commit()
    db.refresh(settings)

    return settings
