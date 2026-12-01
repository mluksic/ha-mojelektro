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
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import NUM_TIME_BLOCKS
from .const import DOMAIN
from .coordinator import MojElektroConfigEntry, MojElektroCoordinator, MojElektroData

# Entities only read coordinator data, they never call the API themselves.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class MojElektroSensorDescription(SensorEntityDescription):
    """Describes a sensor and how to read its value from the snapshot."""

    value_fn: Callable[[MojElektroData], float | datetime | None]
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
    MojElektroSensorDescription(
        key="data_until",
        translation_key="data_until",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.data_until,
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
        MojElektroSensor(coordinator, description) for description in SENSORS
    )


class MojElektroSensor(CoordinatorEntity[MojElektroCoordinator], SensorEntity):
    """A sensor whose value comes from the coordinator snapshot."""

    # Entity name = device name + translated entity name,
    # e.g. "Moj elektro 3-123456 Agreed power block 1".
    _attr_has_entity_name = True
    entity_description: MojElektroSensorDescription

    def __init__(
        self,
        coordinator: MojElektroCoordinator,
        description: MojElektroSensorDescription,
    ) -> None:
        """Initialize the sensor."""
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

    @property
    def native_value(self) -> float | datetime | None:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes, such as which day a total belongs to."""
        return self.entity_description.attributes_fn(self.coordinator.data)
