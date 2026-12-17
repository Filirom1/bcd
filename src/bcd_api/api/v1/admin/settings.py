"""System settings administration endpoints."""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ....core.deps import get_db
from ....schemas.cataloging import ExternalSourceTestRequest
from ....schemas.system_settings import (
    CatalogEndpointSettings,
    SystemSettingsResponse,
    SystemSettingsUpdate,
)

logger = logging.getLogger(__name__)
router = APIRouter()


class SettingsUpdate(BaseModel):
    """Envelope for a partial system-settings update.

    The envelope is kept for compatibility with the web client. The actual
    fields are validated by ``SystemSettingsUpdate`` before they reach the
    service layer.
    """

    updates: SystemSettingsUpdate


class CatalogEndpointTestRequest(BaseModel):
    """Endpoint details and timeout used by the settings test action."""

    endpoint: CatalogEndpointSettings
    timeout: int = Field(default=5, ge=1, le=60)


@router.get("/env")
def get_env_file_content():
    """Read the contents of the current .env file."""
    from ....core.config import _get_env_file_path

    path = Path(_get_env_file_path())
    if not path.exists():
        return {"content": ""}
    return {"content": path.read_text(encoding="utf-8")}


@router.put("/env")
def update_env_file_content(payload: dict):
    """Overwrite the contents of the current .env file."""
    from ....core.config import _get_env_file_path

    path = Path(_get_env_file_path())
    content = payload.get("content", "")
    path.write_text(content, encoding="utf-8")
    return {"content": content}


@router.get("/settings", response_model=SystemSettingsResponse)
def get_settings(db: Session = Depends(get_db)):
    """Get the current system settings."""
    from . import settings_service

    return settings_service.get_settings(db)


@router.put("/settings", response_model=SystemSettingsResponse)
async def update_settings(
    settings_update: SettingsUpdate,
    db: Session = Depends(get_db),
):
    """Validate and update system settings, restarting mDNS if needed."""
    from . import app_settings, mdns_module, settings_service

    updates = settings_update.updates.model_dump(exclude_unset=True)
    settings = settings_service.update_settings(db, updates)

    if "catalog_endpoints" in updates:
        from ....services.external.catalog.configuration import effective_catalog_endpoints
        from ....services.external.catalog.registry import reconfigure_shared_clients

        await reconfigure_shared_clients(
            effective_catalog_endpoints(settings), language=settings.language
        )
    elif "language" in updates:
        from ....services.external.catalog.registry import configure_catalog_language

        configure_catalog_language(settings.language)

    if "library_code" in updates:
        try:
            new_library_code = getattr(settings, "library_code", None)
            port = mdns_module.get_server_port(app_settings.api_port)
            await mdns_module.restart_mdns(new_library_code, port)
        except Exception as exc:
            logger.warning("mDNS restart after settings update failed (non-fatal): %s", exc)

    return settings


@router.post("/settings/external-sources/{source}/test")
async def test_external_catalog_source(
    source: str,
    request: ExternalSourceTestRequest | None = None,
    db: Session = Depends(get_db),
):
    """Test one external catalog source from the Settings page."""
    from ....services import catalog as catalog_service

    return await catalog_service.test_external_source(
        db, source, request.query if request else None
    )


@router.post("/settings/external-sources/{source}/endpoints/test")
async def test_external_catalog_endpoint(
    source: str,
    request: CatalogEndpointTestRequest,
):
    """Test one endpoint from the current form values without saving them."""
    from ....services.external.catalog.registry import test_catalog_endpoint

    return await test_catalog_endpoint(
        source,
        request.endpoint.model_dump(exclude_none=True),
        timeout=request.timeout,
    )


@router.post("/settings/cover-sources/{source}/test")
def test_cover_image_source(
    source: str,
    settings_update: SystemSettingsUpdate | None = None,
    db: Session = Depends(get_db),
):
    """Test one cover provider with current form settings and a sample ISBN."""
    from ....services.external.covers.service import snapshot_cover_source_settings
    from ....services.external.covers.service import test_cover_source as test_cover_provider
    from . import settings_service

    settings = settings_service.get_settings(db)
    source_settings = snapshot_cover_source_settings(settings)
    if settings_update is not None:
        source_settings.update(settings_update.model_dump(exclude_unset=True))
    return test_cover_provider(source, source_settings)


@router.post("/settings/reset", response_model=SystemSettingsResponse)
async def reset_settings(db: Session = Depends(get_db)):
    """Reset all settings to their default values."""
    from . import settings_service

    settings = settings_service.reset_to_defaults(db)
    from ....services.external.catalog.configuration import effective_catalog_endpoints
    from ....services.external.catalog.registry import reconfigure_shared_clients

    await reconfigure_shared_clients(
        effective_catalog_endpoints(settings), language=settings.language
    )
    return settings
