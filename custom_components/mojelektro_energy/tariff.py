"""Network tariff time blocks (časovni bloki) for Slovenian electricity.

Since 2024 network charges depend on five time blocks. Which block applies
depends on the season (high: November-February, low: March-October), on the
day type (working day, or a Saturday, Sunday or work-free holiday) and on the
hour. Agreed power is set per block, so to compare a 15-minute reading with
the agreed power you first need its block.

Source: Akt o metodologiji za obračunavanje omrežnine za elektrooperaterje,
Priloga 2, as amended in Uradni list RS 76/25 (new blocks from 1.1.2027).
The hour tables were taken from published summaries of the act (Enera,
Lider, Avesol), which agree with each other.

Like energy.py this module does not import Home Assistant, so the rules are
easy to test on their own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from enum import StrEnum


class Season(StrEnum):
    """Tariff season."""

    HIGH = "high"
    LOW = "low"


class DayType(StrEnum):
    """Working day, or Saturday/Sunday/work-free holiday."""

    WORKDAY = "workday"
    WORK_FREE = "work_free"


HIGH_SEASON_MONTHS = frozenset({11, 12, 1, 2})

# Work-free days under the Slovenian holidays act, apart from the Easter ones.
# Pentecost (binkošti) is also work-free but always falls on a Sunday.
FIXED_HOLIDAYS = frozenset(
    {
        (1, 1),  # New Year
        (1, 2),  # New Year
        (2, 8),  # Prešeren Day
        (4, 27),  # Day of Uprising Against Occupation
        (5, 1),  # Labour Day
        (5, 2),  # Labour Day
        (6, 25),  # Statehood Day
        (8, 15),  # Assumption Day
        (10, 31),  # Reformation Day
        (11, 1),  # Remembrance Day
        (12, 25),  # Christmas
        (12, 26),  # Independence and Unity Day
    }
)

HOURS_PER_DAY = 24


def _hours(*ranges: tuple[int, int, int]) -> tuple[int, ...]:
    """Expand (from_hour, to_hour, block) ranges into one block per hour.

    The act publishes its tables as hour ranges ("od 6.00 do 7.00"), so the
    schedules below are written the same way and checked to cover the day.
    """
    blocks: list[int] = []
    for start, end, block in ranges:
        if start != len(blocks) or end <= start:
            raise ValueError(f"Gap or overlap at {start}:00")
        blocks.extend([block] * (end - start))
    if len(blocks) != HOURS_PER_DAY:
        raise ValueError("Ranges must cover 0:00 to 24:00")
    return tuple(blocks)


@dataclass(frozen=True, slots=True)
class BlockSchedule:
    """Block per hour for each season and day type, from a given date on."""

    valid_from: date
    hours: Mapping[tuple[Season, DayType], tuple[int, ...]]


SCHEDULES: tuple[BlockSchedule, ...] = (
    # In use since the new network charge started (2024) until 31.12.2026.
    BlockSchedule(
        valid_from=date.min,
        hours={
            (Season.HIGH, DayType.WORKDAY): _hours(
                (0, 6, 3), (6, 7, 2), (7, 14, 1), (14, 16, 2),
                (16, 20, 1), (20, 22, 2), (22, 24, 3),
            ),
            (Season.HIGH, DayType.WORK_FREE): _hours(
                (0, 6, 4), (6, 7, 3), (7, 14, 2), (14, 16, 3),
                (16, 20, 2), (20, 22, 3), (22, 24, 4),
            ),
            (Season.LOW, DayType.WORKDAY): _hours(
                (0, 6, 4), (6, 7, 3), (7, 14, 2), (14, 16, 3),
                (16, 20, 2), (20, 22, 3), (22, 24, 4),
            ),
            (Season.LOW, DayType.WORK_FREE): _hours(
                (0, 6, 5), (6, 7, 4), (7, 14, 3), (14, 16, 4),
                (16, 20, 3), (20, 22, 4), (22, 24, 5),
            ),
        },
    ),
    # Uradni list RS 76/25: block 1 moves to 6-12 and 17-20, and the low
    # season no longer uses block 2.
    BlockSchedule(
        valid_from=date(2027, 1, 1),
        hours={
            (Season.HIGH, DayType.WORKDAY): _hours(
                (0, 6, 3), (6, 12, 1), (12, 17, 2), (17, 20, 1),
                (20, 22, 2), (22, 24, 3),
            ),
            (Season.HIGH, DayType.WORK_FREE): _hours(
                (0, 6, 4), (6, 12, 3), (12, 17, 4), (17, 22, 3), (22, 24, 4),
            ),
            (Season.LOW, DayType.WORKDAY): _hours(
                (0, 6, 5), (6, 12, 3), (12, 17, 4), (17, 22, 3), (22, 24, 5),
            ),
            (Season.LOW, DayType.WORK_FREE): _hours(
                (0, 6, 5), (6, 12, 4), (12, 17, 5), (17, 22, 4), (22, 24, 5),
            ),
        },
    ),
)  # fmt: skip


def easter_sunday(year: int) -> date:
    """Return Easter Sunday (Gregorian calendar, anonymous algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741 - the algorithm's name
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def is_holiday(day: date) -> bool:
    """Return True for a work-free holiday (not counting plain weekends)."""
    return (day.month, day.day) in FIXED_HOLIDAYS or day == easter_sunday(
        day.year
    ) + timedelta(days=1)


def season(day: date) -> Season:
    """Return the tariff season of a day."""
    return Season.HIGH if day.month in HIGH_SEASON_MONTHS else Season.LOW


def day_type(day: date) -> DayType:
    """Return whether a day is a working day or work-free."""
    if day.weekday() >= 5 or is_holiday(day):
        return DayType.WORK_FREE
    return DayType.WORKDAY


def hourly_blocks(day: date) -> tuple[int, ...]:
    """Return the block for each local hour 0-23 of a day."""
    schedule = next(s for s in reversed(SCHEDULES) if day >= s.valid_from)
    return schedule.hours[season(day), day_type(day)]


def block_at(moment: datetime, tz: tzinfo) -> int:
    """Return the block that applies at a moment.

    The tables use local (Slovenian) clock time. For a 15-minute reading,
    pass its interval start.
    """
    local = moment.astimezone(tz)
    return hourly_blocks(local.date())[local.hour]


@dataclass(frozen=True, slots=True)
class BlockPeriod:
    """A stretch of time in one block, e.g. 22:00 to 06:00 next day."""

    block: int
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class BlockState:
    """Everything the current-block sensors show."""

    day: date  # local date of the moment asked about
    current: BlockPeriod
    next_block: int
    season: Season
    day_type: DayType


# A block lasts at most two days (a weekend night), so a week is plenty.
_SEARCH_LIMIT = timedelta(days=7)
_HOUR = timedelta(hours=1)


def _hour_start(moment: datetime) -> datetime:
    """Floor to the full hour in UTC.

    Slovenian time is UTC+1 or UTC+2, so local and UTC hours start at the
    same moments, and stepping in UTC handles the DST days correctly.
    """
    return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def block_state(moment: datetime, tz: tzinfo) -> BlockState:
    """Return the block at a moment, when it started and ends, and what's next."""
    hour = _hour_start(moment)
    block = block_at(hour, tz)

    start = hour
    while block_at(start - _HOUR, tz) == block and hour - start < _SEARCH_LIMIT:
        start -= _HOUR
    end = hour + _HOUR
    while block_at(end, tz) == block and end - hour < _SEARCH_LIMIT:
        end += _HOUR

    local_day = moment.astimezone(tz).date()
    return BlockState(
        day=local_day,
        current=BlockPeriod(block, start.astimezone(tz), end.astimezone(tz)),
        next_block=block_at(end, tz),
        season=season(local_day),
        day_type=day_type(local_day),
    )


def day_periods(day: date, tz: tzinfo) -> list[BlockPeriod]:
    """Return the blocks of one local day as periods, cut at midnight."""
    start = datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(UTC)
    next_day = day + timedelta(days=1)
    end = datetime(next_day.year, next_day.month, next_day.day, tzinfo=tz)
    end = end.astimezone(UTC)

    periods: list[BlockPeriod] = []
    hour = start
    while hour < end:
        block = block_at(hour, tz)
        period_end = hour + _HOUR
        while period_end < end and block_at(period_end, tz) == block:
            period_end += _HOUR
        periods.append(
            BlockPeriod(block, hour.astimezone(tz), period_end.astimezone(tz))
        )
        hour = period_end
    return periods


def periods_as_dicts(periods: list[BlockPeriod]) -> list[dict[str, str | int]]:
    """Return periods as {"start": "07:00", "end": "14:00", "block": 1}.

    This is the format of the sensor's schedule_today attribute and of the
    websocket command that the dashboard card uses.
    """
    return [
        {
            "start": p.start.strftime("%H:%M"),
            "end": p.end.strftime("%H:%M"),
            "block": p.block,
        }
        for p in periods
    ]
