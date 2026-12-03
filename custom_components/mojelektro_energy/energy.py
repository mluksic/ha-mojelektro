"""Pure functions that turn 15-minute readings into what Home Assistant needs.

Nothing here talks to the network or to Home Assistant, which keeps the
time arithmetic easy to unit test.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from decimal import Decimal
from typing import Any

from .api import AgreedPower, IntervalReading
from .tariff import block_at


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


def hourly_power(
    readings: Sequence[IntervalReading],
) -> list[tuple[datetime, Decimal, Decimal, Decimal]]:
    """Return (hour start in UTC, mean, min, max) power in kW for each hour.

    Mean power over an hour equals the hour's energy (kWh / 1 h). Min and max
    come from the four 15-minute averages, so max is the hour's peak as the
    network operator sees it.
    """
    hours: dict[datetime, list[Decimal]] = {}
    for reading in readings:
        start = reading.start.astimezone(UTC)
        hour = start.replace(minute=0, second=0, microsecond=0)
        hours.setdefault(hour, []).append(reading.average_power_kw)
    return [
        (hour, sum(values, Decimal(0)) / len(values), min(values), max(values))
        for hour, values in sorted(hours.items())
    ]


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


@dataclass(frozen=True, slots=True)
class BlockInterval:
    """A 15-minute import reading with its time block and the agreed power then."""

    reading: IntervalReading
    block: int
    agreed_power_kw: Decimal | None  # None if the API has no agreed power for the day

    @property
    def power_kw(self) -> Decimal:
        """Average import power over the interval."""
        return self.reading.average_power_kw

    @property
    def overshoot_kw(self) -> Decimal:
        """How far the power was above agreed power; 0 if it was not."""
        if self.agreed_power_kw is None:
            return Decimal(0)
        return max(self.power_kw - self.agreed_power_kw, Decimal(0))


def assign_blocks(
    readings: Sequence[IntervalReading],
    agreed_power_for: Callable[[date], AgreedPower | None],
    tz: tzinfo,
) -> list[BlockInterval]:
    """Tag each reading with its time block and the agreed power that applied.

    An interval belongs to the block of its start time. Agreed power is
    looked up once per local day, which keeps a year of readings cheap.
    """
    agreed_by_day: dict[date, AgreedPower | None] = {}
    intervals: list[BlockInterval] = []
    for reading in readings:
        day = reading.start.astimezone(tz).date()
        if day not in agreed_by_day:
            agreed_by_day[day] = agreed_power_for(day)
        agreed = agreed_by_day[day]
        block = block_at(reading.start, tz)
        intervals.append(
            BlockInterval(
                reading=reading,
                block=block,
                agreed_power_kw=agreed.blocks[block - 1] if agreed else None,
            )
        )
    return intervals


def top_peaks(
    intervals: Sequence[BlockInterval], limit: int
) -> dict[int, list[BlockInterval]]:
    """Return the highest intervals of each block, highest first.

    Equal values are ordered by time, earliest first, so the result does not
    depend on the order of the input.
    """
    by_block: dict[int, list[BlockInterval]] = {}
    for interval in intervals:
        by_block.setdefault(interval.block, []).append(interval)
    return {
        block: sorted(items, key=lambda i: (-i.power_kw, i.reading.start))[:limit]
        for block, items in sorted(by_block.items())
    }


def kw(value: Decimal | None) -> float | None:
    """Convert to a float for JSON, without binary noise like 2.8000000001."""
    return None if value is None else round(float(value), 3)


def interval_as_dict(interval: BlockInterval, tz: tzinfo) -> dict[str, Any]:
    """Describe one interval in plain JSON types.

    The sensor attributes, the actions and the dashboard card all use this
    shape, so the card can show either source the same way.
    """
    return {
        "start": interval.reading.start.astimezone(tz).isoformat(),
        "block": interval.block,
        "power_kw": kw(interval.power_kw),
        "agreed_power_kw": kw(interval.agreed_power_kw),
        "over_kw": kw(interval.overshoot_kw),
        "estimated": interval.reading.is_estimated,
    }


@dataclass(frozen=True, slots=True)
class BlockMonthStats:
    """Peaks and overshoots of agreed power in one time block for a month."""

    block: int
    intervals: int  # 15-minute intervals of this block in the month
    peak_power_kw: Decimal
    peak_power_at: datetime  # start of the 15-minute interval
    agreed_power_kw: Decimal | None
    overshoot_intervals: int
    max_overshoot_kw: Decimal
    # What the overshoot charge is based on: the square root of the sum of
    # the squared overshoots of all intervals, so one big overshoot weighs
    # more than several small ones.
    excess_power_kw: Decimal
    top_peaks: tuple[BlockInterval, ...]  # highest intervals, highest first


@dataclass(frozen=True, slots=True)
class MonthSummary:
    """Per-block peaks for one calendar month (Slovenian time)."""

    month: date  # first day of the month
    blocks: dict[int, BlockMonthStats]
    time_zone: tzinfo  # the zone the month and its days are counted in

    @property
    def overshoot_intervals(self) -> int:
        """Overshoots across all blocks."""
        return sum(stats.overshoot_intervals for stats in self.blocks.values())


def summarize_month(
    month: date,
    readings: Sequence[IntervalReading],
    agreed_power_for: Callable[[date], AgreedPower | None],
    tz: tzinfo,
    peaks_per_block: int = 5,
) -> MonthSummary:
    """Compute peaks and overshoots per time block for a month.

    Each 15-minute interval is compared with the agreed power valid on its
    day. Blocks that do not occur in the month (e.g. block 1 in the low
    season) are left out.
    """

    def in_month(reading: IntervalReading) -> bool:
        day = reading.start.astimezone(tz).date()
        return (day.year, day.month) == (month.year, month.month)

    month_readings = [r for r in readings if in_month(r)]
    by_block: dict[int, list[BlockInterval]] = {}
    for interval in assign_blocks(month_readings, agreed_power_for, tz):
        by_block.setdefault(interval.block, []).append(interval)

    blocks: dict[int, BlockMonthStats] = {}
    for block, items in sorted(by_block.items()):
        highest = top_peaks(items, peaks_per_block)[block]
        peak = highest[0]
        overshoots = [i.overshoot_kw for i in items if i.overshoot_kw > 0]
        blocks[block] = BlockMonthStats(
            block=block,
            intervals=len(items),
            peak_power_kw=peak.power_kw,
            peak_power_at=peak.reading.start.astimezone(tz),
            # Agreed power can change within a month only in theory; show
            # the value that applied at the peak.
            agreed_power_kw=peak.agreed_power_kw,
            overshoot_intervals=len(overshoots),
            max_overshoot_kw=max(overshoots, default=Decimal(0)),
            excess_power_kw=sum((o * o for o in overshoots), Decimal(0)).sqrt(),
            top_peaks=tuple(highest),
        )
    return MonthSummary(month=month.replace(day=1), blocks=blocks, time_zone=tz)
