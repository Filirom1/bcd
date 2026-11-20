"""Canonical date windows shared by collection report services."""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ...models.system_settings import SystemSettings


@dataclass(frozen=True)
class ReportPeriodWindow:
    name: str
    start_date: date | None
    end_date_exclusive: date | None
    observed_at: date
    direction: str

    def as_dict(self) -> dict[str, str | None]:
        """Serialize both inclusive display dates and exclusive query bounds."""
        return {
            "name": self.name,
            "start_date": self.start_date.isoformat() if self.start_date else None,
            "end_date": (
                (self.end_date_exclusive - timedelta(days=1)).isoformat()
                if self.end_date_exclusive
                else None
            ),
            "end_date_exclusive": (
                self.end_date_exclusive.isoformat() if self.end_date_exclusive else None
            ),
            "observed_at": self.observed_at.isoformat(),
            "direction": self.direction,
        }


def shift_back_one_year(day: date) -> date:
    """Shift a date back one calendar year, clamping leap day to February 28."""
    try:
        return day.replace(year=day.year - 1)
    except ValueError:
        return day.replace(year=day.year - 1, day=28)


def previous_year_window(window: ReportPeriodWindow) -> ReportPeriodWindow:
    """Return the same inclusive date range one calendar year earlier."""
    if window.start_date is None or window.end_date_exclusive is None:
        raise ValueError("A complete report period is required for a previous-year window")
    end_date = window.end_date_exclusive - timedelta(days=1)
    previous_end = shift_back_one_year(end_date)
    return ReportPeriodWindow(
        "previous_period",
        shift_back_one_year(window.start_date),
        previous_end + timedelta(days=1),
        window.observed_at,
        "same_calendar_dates_previous_year",
    )


def get_academic_year_start_month(db: Session) -> int:
    settings = db.query(SystemSettings.academic_year_start_month).first()
    return int(settings[0]) if settings else 9


def _academic_year_start(observed_at: date, start_month: int) -> date:
    start_year = observed_at.year if observed_at.month >= start_month else observed_at.year - 1
    return date(start_year, start_month, 1)


def resolve_report_period(
    db: Session,
    name: str,
    start_date: date | None = None,
    end_date: date | None = None,
    *,
    observed_at: date | None = None,
    _academic_year_start_month: int | None = None,
) -> ReportPeriodWindow:
    """Resolve a supported report preset to a half-open date interval."""
    observed = observed_at or date.today()
    if name == "custom":
        if start_date is None or end_date is None or start_date > end_date:
            raise ValueError("Custom report period requires start_date on or before end_date")
        return ReportPeriodWindow(
            name, start_date, end_date + timedelta(days=1), observed, "custom_interval"
        )
    if start_date is not None or end_date is not None:
        raise ValueError("start_date and end_date are only valid for a custom report period")

    if name == "all":
        return ReportPeriodWindow(name, None, None, observed, "all_history")

    rolling_days = {
        "last_7_days": 7,
        "last_30_days": 30,
        "last_365_days": 365,
        "last_730_days": 730,
    }
    if name in rolling_days:
        days = rolling_days[name]
        return ReportPeriodWindow(
            name,
            observed - timedelta(days=days - 1),
            observed + timedelta(days=1),
            observed,
            "through_observation",
        )

    if name == "calendar_year_to_date":
        return ReportPeriodWindow(
            name,
            date(observed.year, 1, 1),
            observed + timedelta(days=1),
            observed,
            "through_observation",
        )

    if name == "school_year_to_date":
        start_month = (
            _academic_year_start_month
            if _academic_year_start_month is not None
            else get_academic_year_start_month(db)
        )
        return ReportPeriodWindow(
            name,
            _academic_year_start(observed, start_month),
            observed + timedelta(days=1),
            observed,
            "through_observation",
        )

    raise ValueError(f"Unsupported report period: {name}")
