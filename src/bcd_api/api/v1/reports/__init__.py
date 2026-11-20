"""Composed report API router."""

from fastapi import APIRouter

from . import operational, usage

router = APIRouter(prefix="/reports", tags=["reports"])
router.include_router(usage.router)
router.include_router(operational.router)
__all__ = ["router"]
