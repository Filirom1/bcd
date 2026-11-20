"""Operational reports: overdue items, circulation, holds and active loans."""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ....core.deps import get_db
from ....services import report as report_service

router = APIRouter()


@router.get("/overdue")
def get_overdue_report(
    class_name: Optional[str] = Query(None, description="Filter by class name"),
    academic_year: Optional[str] = Query(None, description="Filter by academic year"),
    limit: int = Query(default=50, ge=1, le=500, description="Number of items per page"),
    offset: int = Query(default=0, ge=0, description="Number of items to skip"),
    db: Session = Depends(get_db),
):
    """
    Get overdue items report.

    Args:
        class_name: Optional filter by class
        academic_year: Optional filter by academic year
        limit: Number of items per page (default: 50, max: 500)
        offset: Number of items to skip (default: 0)
        db: Database session

    Returns:
        List of overdue items with borrower and item details
    """
    overdue_items, total_count = report_service.get_overdue_items(
        db, class_name=class_name, academic_year=academic_year, limit=limit, offset=offset
    )

    return {
        "total_overdue": total_count,
        "items": overdue_items,
        "limit": limit,
        "offset": offset,
    }


@router.get("/overdue/by-class")
def get_overdue_summary_by_class(
    academic_year: Optional[str] = Query(None, description="Filter by academic year"),
    db: Session = Depends(get_db),
):
    """
    Get overdue summary grouped by class.

    Args:
        academic_year: Optional filter by academic year
        db: Database session

    Returns:
        List of classes with overdue counts
    """
    summary = report_service.get_overdue_summary_by_class(db, academic_year=academic_year)
    return {
        "classes": summary,
        "total_overdue": sum(c["overdue_count"] for c in summary),
    }


@router.get("/statistics")
def get_circulation_statistics(
    period: str = Query("year", pattern="^(month|year|all-time)$"),
    db: Session = Depends(get_db),
):
    """
    Get overall circulation statistics.

    Args:
        period: Time period (month, year, all-time)
        db: Database session

    Returns:
        Dictionary with various statistics
    """
    stats = report_service.get_circulation_statistics(db, period=period)
    return stats


@router.get("/borrower/{borrower_id}/statistics")
def get_borrower_statistics(
    borrower_id: int,
    db: Session = Depends(get_db),
):
    """
    Get statistics for a specific borrower.

    Args:
        borrower_id: Borrower database ID
        db: Database session

    Returns:
        Dictionary with borrower statistics
    """
    stats = report_service.get_borrower_statistics(db, borrower_id=borrower_id)
    return stats


@router.get("/holds")
def get_holds_report(
    status: Optional[str] = Query(
        None,
        pattern="^(waiting|ready|expired|fulfilled|cancelled)$",
        description="Filter by hold status",
    ),
    class_name: Optional[str] = Query(None, description="Filter by class name"),
    limit: int = Query(default=50, ge=1, le=500, description="Number of items per page"),
    offset: int = Query(default=0, ge=0, description="Number of items to skip"),
    db: Session = Depends(get_db),
):
    """
    Get holds/reservations report.

    Args:
        status: Optional filter by status (waiting, ready, expired, fulfilled, cancelled)
        class_name: Optional filter by class
        limit: Number of items per page (default: 50, max: 500)
        offset: Number of items to skip (default: 0)
        db: Database session

    Returns:
        List of holds with borrower and bibliographic record details
    """
    holds, total_count = report_service.get_holds_report_page(
        db, status=status, class_name=class_name, limit=limit, offset=offset
    )

    return {
        "total_holds": total_count,
        "items": holds,
        "limit": limit,
        "offset": offset,
    }


@router.get("/active-loans")
def get_active_loans_report(
    class_name: Optional[str] = Query(None, description="Filter by class name"),
    limit: int = Query(default=50, ge=1, le=500, description="Number of items per page"),
    offset: int = Query(default=0, ge=0, description="Number of items to skip"),
    db: Session = Depends(get_db),
):
    """
    Get active loans (currently checked out items) report.

    Args:
        class_name: Optional filter by class
        limit: Number of items per page (default: 50, max: 500)
        offset: Number of items to skip (default: 0)
        db: Database session

    Returns:
        List of active loans with borrower and item details
    """
    loans, total_count = report_service.get_active_loans_page(
        db, class_name=class_name, limit=limit, offset=offset
    )

    return {
        "total_active_loans": total_count,
        "items": loans,
        "limit": limit,
        "offset": offset,
    }
