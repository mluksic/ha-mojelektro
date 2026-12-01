"""Pure functions that turn 15-minute readings into what Home Assistant needs.

Nothing here talks to the network or to Home Assistant, which keeps the
time arithmetic easy to unit test.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from decimal import Decimal

from .api import IntervalReading


@dataclass(frozen=True, slots=True)
class DailySummary:
    """Totals for one calendar day (Slovenian time)."""

    day: date
    energy_import_kwh: Decimal
    energy_export_kwh: Decimal
    peak_power_kw: Decimal | None
    peak_power_at: datetime | None  # start of the 15-minute interval
    estimated_intervals: int


def hourly_totals(
    readings: Sequence[IntervalReading],
) -> list[tuple[datetime, Decimal]]:
    """Sum 15-minute readings into hours, keyed by the hour's start in UTC.

    A reading is stamped with the END of its interval, so the reading at
    01:00 belongs to the hour 00:00-01:00. Bucketing on the interval start
    avoids that off-by-one. Working in UTC keeps the DST change days right:
    the local clock repeats or skips an hour, UTC does not.
    """
    totals: dict[datetime, Decimal] = {}
    for reading in readings:
        start = reading.start.astimezone(UTC)
        hour = start.replace(minute=0, second=0, microsecond=0)
        totals[hour] = totals.get(hour, Decimal(0)) + reading.value
    return sorted(totals.items())


def last_complete_day(readings: Sequence[IntervalReading], tz: tzinfo) -> date | None:
    """Return the latest local day whose readings reach midnight at its end."""
    if not readings:
        return None
    last_end = readings[-1].end.astimezone(tz)
    if last_end.time() == datetime.min.time():
        return (last_end - timedelta(minutes=15)).date()
    return last_end.date() - timedelta(days=1)


def summarize_day(
    day: date,
    imports: Sequence[IntervalReading],
    exports: Sequence[IntervalReading],
    tz: tzinfo,
) -> DailySummary:
    """Compute the totals and the import power peak for one local day."""

    def on_day(reading: IntervalReading) -> bool:
        return reading.start.astimezone(tz).date() == day

    day_imports = [r for r in imports if on_day(r)]
    day_exports = [r for r in exports if on_day(r)]
    peak = max(day_imports, key=lambda r: r.value, default=None)
    return DailySummary(
        day=day,
        energy_import_kwh=sum((r.value for r in day_imports), Decimal(0)),
        energy_export_kwh=sum((r.value for r in day_exports), Decimal(0)),
        peak_power_kw=peak.average_power_kw if peak else None,
        peak_power_at=peak.start.astimezone(tz) if peak else None,
        estimated_intervals=sum(1 for r in day_imports if r.is_estimated),
    )
