"""Sensor entities for Moj elektro.

Energy values here have NO state_class on purpose. A state_class makes HA
compile long-term statistics from the sensor's state history, stamped with
the time HA saw each state. Moj elektro data is a day late, so that would
book yesterday's usage on today. The Energy dashboard uses the external
statistics from the coordinator instead; these sensors are for display and
automations.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api import NUM_TIME_BLOCKS
from .const import DOMAIN
from .coordinator import MojElektroConfigEntry, MojElektroCoordinator, MojElektroData
from .energy import BlockMonthStats, interval_as_dict, kw
from .tariff import BlockState, block_state, day_periods, periods_as_dicts

# Entities only read coordinator data, they never call the API themselves.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class MojElektroSensorDescription(SensorEntityDescription):
    """Describes a sensor and how to read its value from the snapshot."""

    value_fn: Callable[[MojElektroData], StateType | datetime]
    attributes_fn: Callable[[MojElektroData], dict[str, Any] | None] = lambda _: None


def _agreed_power(block: int) -> MojElektroSensorDescription:
    def value(data: MojElektroData) -> float | None:
        if data.agreed_power is None:
            return None
        return float(data.agreed_power.blocks[block - 1])

    return MojElektroSensorDescription(
        key=f"agreed_power_block_{block}",
        translation_key="agreed_power_block",
        translation_placeholders={"block": str(block)},
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=1,
        value_fn=value,
    )


def _month_stats(data: MojElektroData, block: int) -> BlockMonthStats | None:
    return data.month.blocks.get(block) if data.month else None


def _optional_float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _month_peak(block: int) -> MojElektroSensorDescription:
    def value(data: MojElektroData) -> float | None:
        stats = _month_stats(data, block)
        return float(stats.peak_power_kw) if stats else None

    def attributes(data: MojElektroData) -> dict[str, Any] | None:
        if (stats := _month_stats(data, block)) is None or data.month is None:
            return None
        return {
            "month": data.month.month.strftime("%Y-%m"),
            "interval_start": stats.peak_power_at.isoformat(),
            "agreed_power": _optional_float(stats.agreed_power_kw),
            "overshoot_intervals": stats.overshoot_intervals,
            "max_overshoot": float(stats.max_overshoot_kw),
        }

    return MojElektroSensorDescription(
        key=f"month_peak_power_block_{block}",
        translation_key="month_peak_power_block",
        translation_placeholders={"block": str(block)},
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value_fn=value,
        attributes_fn=attributes,
    )


def _month_excess(block: int) -> MojElektroSensorDescription:
    def value(data: MojElektroData) -> float | None:
        stats = _month_stats(data, block)
        return float(stats.excess_power_kw) if stats else None

    def attributes(data: MojElektroData) -> dict[str, Any] | None:
        if (stats := _month_stats(data, block)) is None or data.month is None:
            return None
        return {
            "month": data.month.month.strftime("%Y-%m"),
            "overshoot_intervals": stats.overshoot_intervals,
        }

    return MojElektroSensorDescription(
        key=f"month_excess_power_block_{block}",
        translation_key="month_excess_power_block",
        translation_placeholders={"block": str(block)},
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value_fn=value,
        attributes_fn=attributes,
    )


def _month_overview(data: MojElektroData) -> dict[str, Any] | None:
    """The month per block, with its highest peaks, for the dashboard card.

    "blocks" has the same shape as the get_peaks action's response, plus the
    excess power, so the card shows this month and older ones the same way.
    """
    if (month := data.month) is None:
        return None
    return {
        "month": month.month.strftime("%Y-%m"),
        "blocks": [
            {
                "block": block,
                "intervals": stats.intervals,
                "overshoot_intervals": stats.overshoot_intervals,
                "excess_power_kw": kw(stats.excess_power_kw),
                "peaks": [
                    interval_as_dict(peak, month.time_zone) for peak in stats.top_peaks
                ],
            }
            for block, stats in sorted(month.blocks.items())
        ],
    }


def _day_attributes(data: MojElektroData) -> dict[str, Any] | None:
    if data.last_day is None:
        return None
    return {
        "date": data.last_day.day.isoformat(),
        "estimated_intervals": data.last_day.estimated_intervals,
    }


def _peak_attributes(data: MojElektroData) -> dict[str, Any] | None:
    if data.last_day is None or data.last_day.peak_power_at is None:
        return None
    return {
        "date": data.last_day.day.isoformat(),
        "interval_start": data.last_day.peak_power_at.isoformat(),
    }


SENSORS: tuple[MojElektroSensorDescription, ...] = (
    *(_agreed_power(block) for block in range(1, NUM_TIME_BLOCKS + 1)),
    MojElektroSensorDescription(
        key="last_day_energy_import",
        translation_key="last_day_energy_import",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda d: float(d.last_day.energy_import_kwh) if d.last_day else None,
        attributes_fn=_day_attributes,
    ),
    MojElektroSensorDescription(
        key="last_day_energy_export",
        translation_key="last_day_energy_export",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda d: float(d.last_day.energy_export_kwh) if d.last_day else None,
        attributes_fn=_day_attributes,
    ),
    MojElektroSensorDescription(
        key="last_day_peak_power",
        translation_key="last_day_peak_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value_fn=lambda d: (
            float(d.last_day.peak_power_kw)
            if d.last_day and d.last_day.peak_power_kw is not None
            else None
        ),
        attributes_fn=_peak_attributes,
    ),
    *(_month_peak(block) for block in range(1, NUM_TIME_BLOCKS + 1)),
    *(_month_excess(block) for block in range(1, NUM_TIME_BLOCKS + 1)),
    MojElektroSensorDescription(
        key="month_overshoots",
        translation_key="month_overshoots",
        value_fn=lambda d: d.month.overshoot_intervals if d.month else None,
        attributes_fn=_month_overview,
    ),
    MojElektroSensorDescription(
        key="data_until",
        translation_key="data_until",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.data_until,
    ),
)


@dataclass(frozen=True, kw_only=True)
class MojElektroTimeBlockSensorDescription(SensorEntityDescription):
    """Describes a sensor that follows the current tariff time block.

    These are computed from the clock, not from API data, so most of them
    stay available when the API is down. needs_data marks the ones that
    also need the coordinator snapshot (agreed power).
    """

    value_fn: Callable[[BlockState, MojElektroData | None], StateType | datetime]
    attributes_fn: Callable[
        [BlockState, MojElektroData | None], dict[str, Any] | None
    ] = lambda *_: None
    needs_data: bool = False


def _current_agreed_power(
    state: BlockState, data: MojElektroData | None
) -> float | None:
    if data is None or data.metering_point is None:
        return None
    # Look up by the block's own date, so the new year's values apply from
    # midnight on 1 January rather than from the next API poll.
    agreed = data.metering_point.agreed_power_for(state.current.start.date())
    if agreed is None:
        return None
    return float(agreed.blocks[state.current.block - 1])


def _agreed_power_attributes(
    state: BlockState, data: MojElektroData | None
) -> dict[str, Any] | None:
    # All five values in one place, for the dashboard card.
    if data is None or data.metering_point is None:
        return None
    agreed = data.metering_point.agreed_power_for(state.current.start.date())
    if agreed is None:
        return None
    return {
        "agreed_power_by_block": {
            str(block): float(power) for block, power in enumerate(agreed.blocks, 1)
        }
    }


def _block_attributes(state: BlockState, _: MojElektroData | None) -> dict[str, Any]:
    tz = state.current.start.tzinfo
    assert tz is not None
    return {
        "season": state.season,
        "day_type": state.day_type,
        "schedule_today": periods_as_dicts(day_periods(state.day, tz)),
    }


TIME_BLOCK_SENSORS: tuple[MojElektroTimeBlockSensorDescription, ...] = (
    MojElektroTimeBlockSensorDescription(
        key="time_block",
        translation_key="time_block",
        device_class=SensorDeviceClass.ENUM,
        options=[str(block) for block in range(1, NUM_TIME_BLOCKS + 1)],
        value_fn=lambda state, _: str(state.current.block),
        attributes_fn=_block_attributes,
    ),
    MojElektroTimeBlockSensorDescription(
        key="next_time_block_change",
        translation_key="next_time_block_change",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda state, _: state.current.end,
        attributes_fn=lambda state, _: {"next_block": state.next_block},
    ),
    MojElektroTimeBlockSensorDescription(
        key="current_agreed_power",
        translation_key="current_agreed_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=1,
        value_fn=_current_agreed_power,
        attributes_fn=_agreed_power_attributes,
        needs_data=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MojElektroConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors for one config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(MojElektroSensor(coordinator, description) for description in SENSORS),
            *(
                MojElektroTimeBlockSensor(coordinator, description)
                for description in TIME_BLOCK_SENSORS
            ),
        ]
    )


class MojElektroEntity(CoordinatorEntity[MojElektroCoordinator], SensorEntity):
    """Base for all sensors: unique ID and the device they belong to."""

    # Entity name = device name + translated entity name,
    # e.g. "Moj elektro 3-123456 Agreed power block 1".
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MojElektroCoordinator,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        usage_point = coordinator.usage_point_id
        # unique_id must be stable forever: it ties the entity to its
        # settings (name, area, history) in the entity registry.
        self._attr_unique_id = f"{usage_point}_{description.key}"
        data = coordinator.data
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, usage_point)},
            name=f"Moj elektro {usage_point}",
            model=data.usage_point.meter_type if data else None,
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://mojelektro.si",
        )


class MojElektroSensor(MojElektroEntity):
    """A sensor whose value comes from the coordinator snapshot."""

    entity_description: MojElektroSensorDescription
    # The month's peak list is for the card; keep it out of the state history.
    _unrecorded_attributes = frozenset({"blocks"})

    @property
    def native_value(self) -> StateType | datetime:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes, such as which day a total belongs to."""
        return self.entity_description.attributes_fn(self.coordinator.data)


class MojElektroTimeBlockSensor(MojElektroEntity):
    """A sensor that follows the tariff time block of the current hour.

    Blocks only change on the full hour, so the entity recalculates at
    minute 0 of every hour instead of waiting for the hourly API poll,
    which runs at an arbitrary minute.
    """

    entity_description: MojElektroTimeBlockSensorDescription

    # The day's schedule is the same all day. Keeping it out of the recorder
    # saves storing it again with every state change.
    _unrecorded_attributes = frozenset({"schedule_today"})

    def __init__(
        self,
        coordinator: MojElektroCoordinator,
        description: MojElektroTimeBlockSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description)
        self._state = block_state(dt_util.utcnow(), coordinator.time_zone)

    async def async_added_to_hass(self) -> None:
        """Start the hourly recalculation when the entity is added."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(
                self.hass, self._handle_new_hour, minute=0, second=0
            )
        )

    @callback
    def _handle_new_hour(self, now: datetime) -> None:
        self._state = block_state(now, self.coordinator.time_zone)
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Clock-based sensors stay available even if the API is down."""
        return super().available if self.entity_description.needs_data else True

    @property
    def native_value(self) -> StateType | datetime:
        """Return the sensor value."""
        return self.entity_description.value_fn(self._state, self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        return self.entity_description.attributes_fn(self._state, self.coordinator.data)
