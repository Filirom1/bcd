"""Notice lookup façade for cataloging and cover downloads."""

from typing import Optional

from sqlalchemy.orm import Session

from .notice_lookup import (
    EXTERNAL_SOURCES,
    classify_catalog_input,
    lookup_notice_source,
    search_local_notices,
    source_configuration,
    test_external_source,
)


def _download_cover(identifier: Optional[str], db: Optional[Session] = None) -> Optional[str]:
    """Download a cover through the cover service when available."""
    if not identifier:
        return None

    from ..external.covers.service import (
        download_cover as cover_download_cover,
    )
    from ..external.covers.service import (
        snapshot_cover_source_settings,
    )

    source_settings = None
    if db is not None:
        from ...models.system_settings import SystemSettings

        settings = db.query(SystemSettings).filter(SystemSettings.id == 1).first()
        source_settings = snapshot_cover_source_settings(settings)

    return cover_download_cover(identifier, covers_dir=None, source_settings=source_settings)


__all__ = [
    "EXTERNAL_SOURCES",
    "classify_catalog_input",
    "lookup_notice_source",
    "search_local_notices",
    "source_configuration",
    "test_external_source",
    "_download_cover",
]
