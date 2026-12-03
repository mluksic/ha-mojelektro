"""Tests for turning 15-minute readings into hourly and daily values."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from custom_components.mojelektro_energy.api import (
    AgreedPower,
    IntervalReading,
    ReadingType,
)
from custom_components.mojelektro_energy.energy import (
    assign_blocks,
    hourly_power,
    hourly_totals,
    last_complete_day,
    summarize_day,
    summarize_month,
    top_peaks,
)

TZ = ZoneInfo("Europe/Ljubljana")


def test_hourly_totals_uses_interval_start(readings: dict) -> None:
    """The reading stamped 01:00 belongs to the hour starting at 00:00."""
    hours = hourly_totals(readings[ReadingType.ENERGY_IMPORT])

    assert len(hours) == 72
    first_hour, first_total = hours[0]
    # 28 Nov 00:00 in Ljubljana (UTC+1) is 27 Nov 23:00 UTC.
    assert first_hour == datetime(2026, 11, 27, 23, tzinfo=UTC)
    # Fixture values cycle 0.1, 0.2, 0.3, 0.4 within each hour.
    assert first_total == Decimal("1.0")


def test_last_complete_day(readings: dict) -> None:
    """The last reading ends at midnight, so its day is complete."""
    assert last_complete_day(readings[ReadingType.ENERGY_IMPORT], TZ) == date(
        2026, 11, 30
    )


def test_last_complete_day_partial() -> None:
    """If data stops mid-day, that day is not complete yet."""
    reading = IntervalReading(
        end=datetime(2026, 11, 30, 10, 15, tzinfo=TZ),
        value=Decimal(1),
        quality_codes=(),
    )
    assert last_complete_day([reading], TZ) == date(2026, 11, 29)


def test_summarize_day(readings: dict) -> None:
    """Totals, peak power and the number of estimated intervals for one day."""
    summary = summarize_day(
        date(2026, 11, 30),
        readings[ReadingType.ENERGY_IMPORT],
        readings[ReadingType.ENERGY_EXPORT],
        TZ,
    )
    # 24 hours x 1.0 kWh, plus one interval raised from 0.1 to 1.5 kWh.
    assert summary.energy_import_kwh == Decimal("25.4")
    # Export fixture: 0.05 kWh per interval from 10:00 to 14:00.
    assert summary.energy_export_kwh == Decimal("0.8")
    # 1.5 kWh in 15 minutes is an average of 6 kW.
    assert summary.peak_power_kw == Decimal("6.0")
    assert summary.peak_power_at == datetime(2026, 11, 30, 18, 0, tzinfo=TZ)
    # From 10:15 on, the meter was not read and values are estimates.
    assert summary.estimated_intervals == 56


def test_dst_day_has_25_hours() -> None:
    """On 25 Oct 2026 clocks go back: the local day has 100 intervals."""
    start = datetime(2026, 10, 24, 22, 0, tzinfo=UTC)  # local midnight, UTC+2
    readings = [
        IntervalReading(
            end=start + timedelta(minutes=15 * (i + 1)),
            value=Decimal("0.25"),
            quality_codes=(),
        )
        for i in range(100)
    ]

    assert len(hourly_totals(readings)) == 25
    assert last_complete_day(readings, TZ) == date(2026, 10, 25)
    summary = summarize_day(date(2026, 10, 25), readings, [], TZ)
    assert summary.energy_import_kwh == Decimal(25)


def _agreed(kw: str) -> AgreedPower:
    return AgreedPower(
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
        blocks=(Decimal(kw),) * 5,
        minimum=None,
        is_valid=True,
        entered=None,
    )


def _reading(local_start: datetime, kw: str) -> IntervalReading:
    """A 15-minute reading with the given average power."""
    return IntervalReading(
        end=local_start + timedelta(minutes=15),
        value=Decimal(kw) / 4,
        quality_codes=(),
    )


def test_excess_power_is_root_of_sum_of_squares() -> None:
    """Agreed 6 kW, overshoots of 0.2, 0.3 and 0.3 kW: sqrt(0.22) = 0.469 kW."""
    tz = TZ
    # Tuesday 1 Dec 2026, 08:00-09:00 is block 1 on a high-season working day.
    readings = [
        _reading(datetime(2026, 12, 1, 8, 0, tzinfo=tz), "6.2"),
        _reading(datetime(2026, 12, 1, 8, 15, tzinfo=tz), "6.3"),
        _reading(datetime(2026, 12, 1, 8, 30, tzinfo=tz), "6.3"),
        _reading(datetime(2026, 12, 1, 8, 45, tzinfo=tz), "5.0"),
        # Previous month: ignored.
        _reading(datetime(2026, 11, 30, 8, 0, tzinfo=tz), "9.0"),
    ]
    month = summarize_month(date(2026, 12, 15), readings, lambda _: _agreed("6"), tz)

    assert month.month == date(2026, 12, 1)
    assert set(month.blocks) == {1}
    stats = month.blocks[1]
    assert stats.peak_power_kw == Decimal("6.3")
    assert stats.peak_power_at == datetime(2026, 12, 1, 8, 15, tzinfo=tz)
    assert stats.overshoot_intervals == 3
    assert stats.max_overshoot_kw == Decimal("0.3")
    assert float(stats.excess_power_kw) == pytest.approx(0.4690, abs=1e-4)
    assert month.overshoot_intervals == 3


def test_summarize_month_without_agreed_power() -> None:
    """Without agreed power there are peaks but no overshoots."""
    readings = [_reading(datetime(2026, 12, 1, 8, 0, tzinfo=TZ), "9.0")]
    stats = summarize_month(date(2026, 12, 1), readings, lambda _: None, TZ).blocks[1]
    assert stats.peak_power_kw == Decimal("9.0")
    assert stats.agreed_power_kw is None
    assert stats.overshoot_intervals == 0
    assert stats.excess_power_kw == 0


def test_assign_blocks_and_top_peaks() -> None:
    """Peaks are grouped per block, highest first, ties in time order."""
    readings = [
        # Tuesday 1 Dec 2026: 08:00 is block 1, 06:00 is block 2.
        _reading(datetime(2026, 12, 1, 8, 30, tzinfo=TZ), "3.0"),
        _reading(datetime(2026, 12, 1, 8, 0, tzinfo=TZ), "3.0"),
        _reading(datetime(2026, 12, 1, 8, 15, tzinfo=TZ), "5.0"),
        _reading(datetime(2026, 12, 1, 6, 0, tzinfo=TZ), "1.0"),
    ]
    intervals = assign_blocks(readings, lambda _: _agreed("4"), TZ)
    assert [i.block for i in intervals] == [1, 1, 1, 2]
    assert intervals[2].overshoot_kw == Decimal("1.0")
    assert intervals[0].overshoot_kw == 0

    peaks = top_peaks(intervals, limit=2)
    assert list(peaks) == [1, 2]
    assert [(p.reading.start.astimezone(TZ).minute, p.power_kw) for p in peaks[1]] == [
        (15, Decimal("5.0")),
        (0, Decimal("3.0")),
    ]


def test_hourly_power(readings: dict) -> None:
    """Mean, min and max of the four 15-minute averages per hour."""
    hours = hourly_power(readings[ReadingType.ENERGY_IMPORT])
    hour, mean, low, high = hours[0]
    assert hour == datetime(2026, 11, 27, 23, tzinfo=UTC)
    # 0.1, 0.2, 0.3, 0.4 kWh per quarter = 0.4, 0.8, 1.2, 1.6 kW.
    assert (mean, low, high) == (Decimal("1.0"), Decimal("0.4"), Decimal("1.6"))
