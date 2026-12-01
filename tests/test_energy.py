"""Tests for turning 15-minute readings into hourly and daily values."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from custom_components.mojelektro_energy.api import IntervalReading, ReadingType
from custom_components.mojelektro_energy.energy import (
    hourly_totals,
    last_complete_day,
    summarize_day,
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
