"""Backward-compatible imports for the catalog notice-enrichment service."""

from src.bcd_api.services.catalog.enrichment import (
    apply_notice_enrichment,
    preview_notice_enrichment,
)

__all__ = ["preview_notice_enrichment", "apply_notice_enrichment"]
