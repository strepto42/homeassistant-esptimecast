"""Time platform for ESPTimeCast."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ESPTimeCastConfigEntry, ESPTimeCastCoordinator
from .entity import ESPTimeCastEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ESPTimeCastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one time entity per device alarm."""
    coordinator = entry.runtime_data
    async_add_entities(
        ESPTimeCastAlarmTime(coordinator, number)
        for number in range(1, len(coordinator.data.status.alarms) + 1)
    )


class ESPTimeCastAlarmTime(ESPTimeCastEntity, TimeEntity):
    """The time of one of the device's alarms (numbered from 1)."""

    _attr_translation_key = "alarm_time"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: ESPTimeCastCoordinator, number: int) -> None:
        super().__init__(coordinator, f"alarm_{number}_time")
        self._number = number
        self._attr_translation_placeholders = {"number": str(number)}

    @property
    def available(self) -> bool:
        alarms = self.coordinator.data.status.alarms
        return super().available and self._number <= len(alarms)

    @property
    def native_value(self) -> time | None:
        alarms = self.coordinator.data.status.alarms
        if self._number > len(alarms):
            return None
        return alarms[self._number - 1].time

    async def async_set_value(self, value: time) -> None:
        # A partial save leaves the alarm's enabled state as it is.
        await self.coordinator.client.save_alarm(self._number, at=value)
        await self.coordinator.async_request_refresh()
