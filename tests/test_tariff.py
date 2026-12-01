"""Tests for the tariff time blocks."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.mojelektro_energy.tariff import (
    BlockPeriod,
    DayType,
    Season,
    block_at,
    block_state,
    day_periods,
    day_type,
    easter_sunday,
    hourly_blocks,
    season,
)

TZ = ZoneInfo("Europe/Ljubljana")

# Block per hour 0-23, as published for each schedule. Written out in full
# (not as ranges like the module) so the two independently check each other.
BLOCKS_2026 = {
    (Season.HIGH, DayType.WORKDAY): [3, 3, 3, 3, 3, 3, 2, 1, 1, 1, 1, 1, 1, 1, 2, 2, 1, 1, 1, 1, 2, 2, 3, 3],
    (Season.HIGH, DayType.WORK_FREE): [4, 4, 4, 4, 4, 4, 3, 2, 2, 2, 2, 2, 2, 2, 3, 3, 2, 2, 2, 2, 3, 3, 4, 4],
    (Season.LOW, DayType.WORKDAY): [4, 4, 4, 4, 4, 4, 3, 2, 2, 2, 2, 2, 2, 2, 3, 3, 2, 2, 2, 2, 3, 3, 4, 4],
    (Season.LOW, DayType.WORK_FREE): [5, 5, 5, 5, 5, 5, 4, 3, 3, 3, 3, 3, 3, 3, 4, 4, 3, 3, 3, 3, 4, 4, 5, 5],
}  # fmt: skip
BLOCKS_2027 = {
    (Season.HIGH, DayType.WORKDAY): [3, 3, 3, 3, 3, 3, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 1, 1, 1, 2, 2, 3, 3],
    (Season.HIGH, DayType.WORK_FREE): [4, 4, 4, 4, 4, 4, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 3, 3, 3, 3, 3, 4, 4],
    (Season.LOW, DayType.WORKDAY): [5, 5, 5, 5, 5, 5, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 3, 3, 3, 3, 3, 5, 5],
    (Season.LOW, DayType.WORK_FREE): [5, 5, 5, 5, 5, 5, 4, 4, 4, 4, 4, 4, 5, 5, 5, 5, 5, 4, 4, 4, 4, 4, 5, 5],
}  # fmt: skip

# One plain day of each kind per schedule.
DAYS = [
    (date(2026, 12, 1), BLOCKS_2026[Season.HIGH, DayType.WORKDAY]),  # Tuesday
    (date(2026, 12, 5), BLOCKS_2026[Season.HIGH, DayType.WORK_FREE]),  # Saturday
    (date(2026, 6, 10), BLOCKS_2026[Season.LOW, DayType.WORKDAY]),  # Wednesday
    (date(2026, 6, 14), BLOCKS_2026[Season.LOW, DayType.WORK_FREE]),  # Sunday
    (date(2027, 1, 5), BLOCKS_2027[Season.HIGH, DayType.WORKDAY]),  # Tuesday
    (date(2027, 1, 9), BLOCKS_2027[Season.HIGH, DayType.WORK_FREE]),  # Saturday
    (date(2027, 6, 9), BLOCKS_2027[Season.LOW, DayType.WORKDAY]),  # Wednesday
    (date(2027, 6, 13), BLOCKS_2027[Season.LOW, DayType.WORK_FREE]),  # Sunday
]


def _hours(periods: list[BlockPeriod]) -> float:
    """Total length in real hours.

    Subtracting two datetimes that share a tzinfo object compares wall-clock
    times and ignores DST, so convert to UTC first.
    """
    return (
        sum(
            (p.end.astimezone(UTC) - p.start.astimezone(UTC)).total_seconds()
            for p in periods
        )
        / 3600
    )


def local(*args: int) -> datetime:
    """Build a Slovenian local time."""
    return datetime(*args, tzinfo=TZ)


@pytest.mark.parametrize(("day", "expected"), DAYS)
def test_hourly_blocks_match_published_tables(day: date, expected: list[int]) -> None:
    """Each schedule gives the published block for every hour."""
    assert list(hourly_blocks(day)) == expected
    assert [
        block_at(local(day.year, day.month, day.day, h), TZ) for h in range(24)
    ] == expected


def test_low_season_2027_has_no_block_2() -> None:
    """From 2027 block 2 only exists on high-season working days."""
    low = (
        BLOCKS_2027[Season.LOW, DayType.WORKDAY]
        + BLOCKS_2027[Season.LOW, DayType.WORK_FREE]
    )
    assert 2 not in low


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 2, 28), Season.HIGH),
        (date(2026, 3, 1), Season.LOW),
        (date(2026, 10, 31), Season.LOW),
        (date(2026, 11, 1), Season.HIGH),
    ],
)
def test_season(day: date, expected: Season) -> None:
    """High season is November to February."""
    assert season(day) is expected


@pytest.mark.parametrize(
    ("year", "expected"),
    [(2025, date(2025, 4, 20)), (2026, date(2026, 4, 5)), (2027, date(2027, 3, 28))],
)
def test_easter_sunday(year: int, expected: date) -> None:
    """Easter dates match the calendar."""
    assert easter_sunday(year) == expected


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 12, 1), DayType.WORKDAY),  # Tuesday
        (date(2026, 12, 5), DayType.WORK_FREE),  # Saturday
        (date(2026, 12, 25), DayType.WORK_FREE),  # Christmas, a Friday
        (date(2026, 4, 6), DayType.WORK_FREE),  # Easter Monday
        (date(2026, 4, 7), DayType.WORKDAY),  # the Tuesday after
        (date(2026, 6, 25), DayType.WORK_FREE),  # Statehood Day, a Thursday
        (
            date(2026, 6, 8),
            DayType.WORKDAY,
        ),  # Primož Trubar Day: holiday, not work-free
        (date(2027, 1, 1), DayType.WORK_FREE),  # New Year, a Friday
    ],
)
def test_day_type(day: date, expected: DayType) -> None:
    """Weekends and work-free holidays use the work-free table."""
    assert day_type(day) is expected


def test_holiday_on_weekday_uses_work_free_table() -> None:
    """Christmas 2026 is a Friday but gets weekend blocks."""
    assert block_at(local(2026, 12, 25, 8), TZ) == 2
    assert block_at(local(2026, 12, 24, 8), TZ) == 1


def test_block_state_daytime() -> None:
    """Noon on a high-season working day: block 1 from 07:00 to 14:00."""
    state = block_state(local(2026, 12, 1, 12, 30), TZ)
    assert state.current.block == 1
    assert state.current.start == local(2026, 12, 1, 7)
    assert state.current.end == local(2026, 12, 1, 14)
    assert state.next_block == 2
    assert state.season is Season.HIGH
    assert state.day_type is DayType.WORKDAY
    assert state.day == date(2026, 12, 1)


def test_block_state_spans_midnight() -> None:
    """The night block runs from 22:00 to 06:00 the next working day."""
    state = block_state(local(2026, 12, 1, 23), TZ)
    assert state.current.block == 3
    assert state.current.start == local(2026, 12, 1, 22)
    assert state.current.end == local(2026, 12, 2, 6)
    assert state.next_block == 2


def test_block_state_into_weekend() -> None:
    """Friday night is block 3 until midnight, Saturday night is block 4."""
    state = block_state(local(2026, 12, 4, 23), TZ)
    assert state.current.end == local(2026, 12, 5, 0)
    assert state.next_block == 4


def test_block_state_at_schedule_change() -> None:
    """The 2027 schedule takes over at midnight on 1 January (a holiday)."""
    state = block_state(local(2026, 12, 31, 23), TZ)
    assert state.current.block == 3
    assert state.current.end == local(2027, 1, 1, 0)
    assert state.next_block == 4

    # First working morning under the new schedule: block 1 starts at 06:00.
    assert block_at(local(2027, 1, 4, 6), TZ) == 1
    assert block_at(local(2026, 12, 31, 6), TZ) == 2


def test_dst_end_repeated_hour() -> None:
    """On 25 Oct 2026 the clock shows 02:00-03:00 twice; both are block 5."""
    first = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)  # 02:30 CEST
    second = first + timedelta(hours=1)  # 02:30 CET
    assert block_at(first, TZ) == block_at(second, TZ) == 5

    periods = day_periods(date(2026, 10, 25), TZ)
    hours = _hours(periods)
    assert hours == 25
    assert periods[0].start == local(2026, 10, 25, 0)
    assert periods[-1].end == local(2026, 10, 26, 0)


def test_dst_start_missing_hour() -> None:
    """On 28 Mar 2027 (Easter Sunday) the day has 23 hours."""
    periods = day_periods(date(2027, 3, 28), TZ)
    hours = _hours(periods)
    assert hours == 23
    assert [p.block for p in periods] == [5, 4, 5, 4, 5]


def test_day_periods_working_day() -> None:
    """A high-season working day in 2026 has seven periods."""
    periods = day_periods(date(2026, 12, 1), TZ)
    assert [(p.start.hour, p.end.hour, p.block) for p in periods] == [
        (0, 6, 3),
        (6, 7, 2),
        (7, 14, 1),
        (14, 16, 2),
        (16, 20, 1),
        (20, 22, 2),
        (22, 0, 3),
    ]
