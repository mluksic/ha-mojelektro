"""Data update coordinator: fetches from Moj elektro and feeds Home Assistant.

Two kinds of output come out of each update:

1. A MojElektroData snapshot that the sensor entities read (agreed power,
   yesterday's totals). This is what DataUpdateCoordinator is designed for.
2. Hourly long-term statistics for the Energy dashboard. These are written
   straight into the recorder with timestamps in the past, because the data
   arrives a day late. A normal sensor would record yesterday's usage at the
   moment it is fetched, which puts it on the wrong day in the dashboard.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from decimal import Decimal

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util, slugify
from homeassistant.util.unit_conversion import EnergyConverter, PowerConverter

from .api import (
    MAX_HISTORY_DAYS,
    AgreedPower,
    IntervalReading,
    MeteringPoint,
    MojElektroAccessDeniedError,
    MojElektroAuthError,
    MojElektroClient,
    MojElektroError,
    ReadingType,
    UsagePoint,
)
from .const import (
    API_TIME_ZONE,
    CONF_USAGE_POINT,
    DOMAIN,
    INITIAL_BACKFILL_DAYS,
    LOGGER,
    REFETCH_DAYS,
    STATIC_DATA_MAX_AGE,
    UPDATE_INTERVAL,
)
from .energy import (
    DailySummary,
    MonthSummary,
    hourly_power,
    hourly_totals,
    last_complete_day,
    summarize_day,
    summarize_month,
)

type MojElektroConfigEntry = ConfigEntry[MojElektroCoordinator]

# Which readings become which long-term statistic.
STATISTICS: dict[ReadingType, tuple[str, str]] = {
    ReadingType.ENERGY_IMPORT: ("energy_import", "energy import"),
    ReadingType.ENERGY_EXPORT: ("energy_export", "energy export"),
}
# Hourly mean/min/max of the 15-minute import power, for graphing peaks.
POWER_STATISTIC = ("power", "power")

# How far back to look for the running sum before the first re-imported hour.
SUM_LOOKBACK = timedelta(days=60)


def statistic_id(usage_point_id: str, key: str) -> str:
    """Build an external statistic ID, e.g. "mojelektro_energy:3_123456_energy_import".

    External statistics use "<domain>:<object_id>" instead of an entity ID.
    The domain prefix marks them as owned by this integration.
    """
    return f"{DOMAIN}:{slugify(usage_point_id)}_{key}"


@dataclass(frozen=True, slots=True)
class MojElektroData:
    """Snapshot that the sensor entities read."""

    usage_point: UsagePoint
    metering_point: MeteringPoint | None
    agreed_power: AgreedPower | None
    last_day: DailySummary | None
    month: MonthSummary | None  # the month of last_day
    data_until: datetime | None


class MojElektroCoordinator(DataUpdateCoordinator[MojElektroData]):
    """Fetch Moj elektro data once per interval for one usage point."""

    config_entry: MojElektroConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: MojElektroConfigEntry,
        client: MojElektroClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.usage_point_id: str = config_entry.data[CONF_USAGE_POINT]
        self._tz: tzinfo = dt_util.UTC
        self._usage_point: UsagePoint | None = None
        self._metering_point: MeteringPoint | None = None
        self._static_fetched_at: datetime | None = None

        # A coordinator only polls while something listens to it. If the user
        # disables every sensor, the statistics import must keep running, so
        # register a listener that does nothing.
        @callback
        def _keep_polling() -> None:
            pass

        self.async_add_listener(_keep_polling)

    @property
    def time_zone(self) -> tzinfo:
        """Return Slovenian time, which the API and the tariff tables use."""
        return self._tz

    async def _async_setup(self) -> None:
        """Run once before the first refresh."""
        # Creating a ZoneInfo reads a file. dt_util's async helper does that
        # in an executor so the event loop never blocks (HA warns if it does).
        self._tz = await dt_util.async_get_time_zone(API_TIME_ZONE) or dt_util.UTC

    async def _async_update_data(self) -> MojElektroData:
        """Fetch new data. Errors here mark the entities unavailable."""
        try:
            await self._async_refresh_static_data()
            readings, statistics_from = await self._async_fetch_readings()
        except (MojElektroAuthError, MojElektroAccessDeniedError) as err:
            # Starts the reauth flow: the user gets a notification asking
            # for a new token, and polling stops until they provide one.
            raise ConfigEntryAuthFailed(str(err)) from err
        except MojElektroError as err:
            raise UpdateFailed(str(err)) from err

        await self._async_import_statistics(readings, statistics_from)

        assert self._usage_point is not None
        imports = readings.get(ReadingType.ENERGY_IMPORT, [])
        exports = readings.get(ReadingType.ENERGY_EXPORT, [])
        day = last_complete_day(imports, self._tz)
        today = dt_util.now(self._tz).date()
        month = (
            summarize_month(
                day, imports, self._metering_point.agreed_power_for, self._tz
            )
            if day and self._metering_point
            else None
        )
        return MojElektroData(
            usage_point=self._usage_point,
            metering_point=self._metering_point,
            agreed_power=(
                self._metering_point.agreed_power_for(today)
                if self._metering_point
                else None
            ),
            last_day=summarize_day(day, imports, exports, self._tz) if day else None,
            month=month,
            data_until=imports[-1].end if imports else None,
        )

    async def _async_refresh_static_data(self) -> None:
        """Fetch usage point and agreed power if missing or stale."""
        now = dt_util.utcnow()
        if (
            self._static_fetched_at is not None
            and now - self._static_fetched_at < STATIC_DATA_MAX_AGE
        ):
            return
        self._usage_point = await self.client.get_usage_point(self.usage_point_id)
        gsrn = self._usage_point.consumption_metering_point
        self._metering_point = (
            await self.client.get_metering_point(gsrn) if gsrn else None
        )
        self._static_fetched_at = now

    async def _async_fetch_readings(
        self,
    ) -> tuple[dict[ReadingType, list[IntervalReading]], datetime]:
        """Fetch readings for the statistics and the month-to-date summary.

        Statistics only need the re-read window (or the history after a gap
        or on first setup). The monthly peaks need the whole current month,
        so the request starts at whichever is earlier. Returns the readings
        and the moment from which statistics should be written.
        """
        today = dt_util.now(self._tz).date()
        start = today - timedelta(days=REFETCH_DAYS)
        data_month: date | None = None

        for key, _ in STATISTICS.values():
            last_start = await self._async_last_statistic_start(
                statistic_id(self.usage_point_id, key)
            )
            if last_start is None:
                # Nothing imported yet: backfill history.
                start = today - timedelta(days=INITIAL_BACKFILL_DAYS)
                data_month = None
                break
            # If HA was off for a while, continue from where we stopped.
            last_day = last_start.astimezone(self._tz).date()
            start = min(start, last_day)
            data_month = last_day.replace(day=1)

        oldest = today - timedelta(days=MAX_HISTORY_DAYS - 1)
        start = max(start, oldest)
        # New data can only extend the month of the newest statistic (or a
        # later one), so fetching from its first day covers the summary.
        fetch_from = max(min(start, data_month), oldest) if data_month else start

        LOGGER.debug("Fetching readings from %s to %s", fetch_from, today)
        readings = await self.client.get_readings(
            self.usage_point_id, fetch_from, today, STATISTICS
        )
        statistics_from = datetime(start.year, start.month, start.day, tzinfo=self._tz)
        return readings, statistics_from

    async def _async_last_statistic_start(self, stat_id: str) -> datetime | None:
        """Return the start of the newest hour stored for a statistic."""
        # Recorder queries do blocking database I/O, so they run in the
        # recorder's executor, never directly in the event loop.
        last = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics, self.hass, 1, stat_id, True, set()
        )
        if not last:
            return None
        return dt_util.utc_from_timestamp(last[stat_id][0]["start"])

    async def _async_sum_before(self, stat_id: str, hour: datetime) -> float:
        """Return the running total of a statistic just before an hour."""
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            hour - SUM_LOOKBACK,
            hour,
            {stat_id},
            "hour",
            None,
            {"sum"},
        )
        records = rows.get(stat_id) or []
        if not records or records[-1].get("sum") is None:
            return 0.0
        return float(records[-1]["sum"])

    async def _async_import_statistics(
        self,
        readings: dict[ReadingType, list[IntervalReading]],
        statistics_from: datetime,
    ) -> None:
        """Write hourly energy statistics, overwriting the re-read window.

        Long-term statistics store a running "sum" per hour; the Energy
        dashboard shows the difference between two sums. When we re-import an
        hour, its sum must continue from the hour before it, so we look that
        value up and add our hourly totals on top. Writing the same hour again
        replaces the old row, so repeating an import is safe (idempotent).
        """
        recent = {
            reading_type: [r for r in values if r.start >= statistics_from]
            for reading_type, values in readings.items()
        }
        for reading_type, (key, label) in STATISTICS.items():
            hours = hourly_totals(recent.get(reading_type, []))
            if not hours:
                continue
            stat_id = statistic_id(self.usage_point_id, key)
            running_sum = Decimal(
                str(await self._async_sum_before(stat_id, hours[0][0]))
            )

            statistics: list[StatisticData] = []
            for hour, total in hours:
                running_sum += total
                statistics.append(
                    StatisticData(
                        start=hour, state=float(total), sum=float(running_sum)
                    )
                )

            metadata = StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"Moj elektro {self.usage_point_id} {label}",
                source=DOMAIN,
                statistic_id=stat_id,
                unit_class=EnergyConverter.UNIT_CLASS,
                unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            )
            LOGGER.debug(
                "Importing %d hours into %s (%s to %s)",
                len(statistics),
                stat_id,
                hours[0][0],
                hours[-1][0],
            )
            async_add_external_statistics(self.hass, metadata, statistics)

        self._import_power_statistics(recent.get(ReadingType.ENERGY_IMPORT, []))

    @callback
    def _import_power_statistics(self, readings: list[IntervalReading]) -> None:
        """Write hourly mean/min/max import power.

        Unlike energy, power is not summed: each hour stores its own mean,
        min and max, so there is no running total to continue. A statistics
        graph card can then show the max line, i.e. the 15-minute peaks.
        """
        hours = hourly_power(readings)
        if not hours:
            return
        key, label = POWER_STATISTIC
        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.ARITHMETIC,
            has_sum=False,
            name=f"Moj elektro {self.usage_point_id} {label}",
            source=DOMAIN,
            statistic_id=statistic_id(self.usage_point_id, key),
            unit_class=PowerConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfPower.KILO_WATT,
        )
        async_add_external_statistics(
            self.hass,
            metadata,
            [
                StatisticData(
                    start=hour, mean=float(mean), min=float(low), max=float(high)
                )
                for hour, mean, low, high in hours
            ],
        )
