"""Stats Reports (Internal)

Handles aggregated library collection statistics, circulation statistics,
and individual borrower metrics.
"""

import logging
from datetime import datetime, timedelta
from typing import Any, Dict

from sqlalchemy import func
from sqlalchemy.orm import Session

from ...models.circulation import CirculationTransaction

logger = logging.getLogger(__name__)


def get_circulation_statistics(
    db: Session,
    period: str = "year",
) -> Dict[str, Any]:
    """
    Get overall circulation statistics.
    """
    from sqlalchemy import and_

    today = datetime.utcnow()
    if period == "month":
        cutoff_date = today - timedelta(days=30)
        period_label = "Last 30 days"
    elif period == "year":
        cutoff_date = today - timedelta(days=365)
        period_label = "Last year"
    else:
        cutoff_date = None
        period_label = "All time"

    base_query = db.query(CirculationTransaction)
    if cutoff_date:
        base_query = base_query.filter(CirculationTransaction.checkout_date >= cutoff_date)

    total_checkouts = base_query.count()

    items_on_loan = (
        db.query(CirculationTransaction)
        .filter(CirculationTransaction.return_date.is_(None))
        .count()
    )

    overdue_count = (
        db.query(CirculationTransaction)
        .filter(
            and_(
                CirculationTransaction.return_date.is_(None),
                CirculationTransaction.due_date < datetime.utcnow().date(),
            )
        )
        .count()
    )

    active_borrowers = (
        db.query(func.count(func.distinct(CirculationTransaction.borrower_id)))
        .filter(CirculationTransaction.return_date.is_(None))
        .scalar()
    )

    avg_loans_per_day = None
    if cutoff_date:
        days = (today - cutoff_date).days
        if days > 0:
            avg_loans_per_day = round(total_checkouts / days, 2)

    renewals_count = base_query.filter(CirculationTransaction.renewal_count > 0).count()

    late_returns = db.query(CirculationTransaction).filter(
        and_(
            CirculationTransaction.return_date.isnot(None),
            CirculationTransaction.return_date > CirculationTransaction.due_date,
        )
    )
    if cutoff_date:
        late_returns = late_returns.filter(CirculationTransaction.checkout_date >= cutoff_date)
    late_returns_count = late_returns.count()

    returned_items = db.query(CirculationTransaction).filter(
        CirculationTransaction.return_date.isnot(None)
    )
    if cutoff_date:
        returned_items = returned_items.filter(CirculationTransaction.checkout_date >= cutoff_date)
    returned_count = returned_items.count()

    late_return_rate = (
        round((late_returns_count / returned_count) * 100, 1) if returned_count > 0 else 0
    )

    return {
        "period": period_label,
        "total_checkouts": total_checkouts,
        "items_on_loan": items_on_loan,
        "overdue_items": overdue_count,
        "active_borrowers": active_borrowers,
        "average_loans_per_day": avg_loans_per_day,
        "renewals": renewals_count,
        "late_returns": late_returns_count,
        "late_return_rate": late_return_rate,
        "returned_items": returned_count,
    }


def get_borrower_statistics(
    db: Session,
    borrower_id: int,
) -> Dict[str, Any]:
    """
    Get statistics for a specific borrower.
    """
    from sqlalchemy import and_

    total_checkouts = (
        db.query(CirculationTransaction)
        .filter(CirculationTransaction.borrower_id == borrower_id)
        .count()
    )

    current_loans = (
        db.query(CirculationTransaction)
        .filter(
            and_(
                CirculationTransaction.borrower_id == borrower_id,
                CirculationTransaction.return_date.is_(None),
            )
        )
        .count()
    )

    overdue = (
        db.query(CirculationTransaction)
        .filter(
            and_(
                CirculationTransaction.borrower_id == borrower_id,
                CirculationTransaction.return_date.is_(None),
                CirculationTransaction.due_date < datetime.utcnow().date(),
            )
        )
        .count()
    )

    total_renewals = (
        db.query(func.sum(CirculationTransaction.renewal_count))
        .filter(CirculationTransaction.borrower_id == borrower_id)
        .scalar()
        or 0
    )

    late_returns = (
        db.query(CirculationTransaction)
        .filter(
            and_(
                CirculationTransaction.borrower_id == borrower_id,
                CirculationTransaction.return_date.isnot(None),
                CirculationTransaction.return_date > CirculationTransaction.due_date,
            )
        )
        .count()
    )

    returned = (
        db.query(CirculationTransaction)
        .filter(
            and_(
                CirculationTransaction.borrower_id == borrower_id,
                CirculationTransaction.return_date.isnot(None),
            )
        )
        .count()
    )

    late_return_rate = round((late_returns / returned) * 100, 1) if returned > 0 else 0

    return {
        "total_checkouts": total_checkouts,
        "current_loans": current_loans,
        "overdue_items": overdue,
        "total_renewals": int(total_renewals),
        "late_returns": late_returns,
        "late_return_rate": late_return_rate,
    }
