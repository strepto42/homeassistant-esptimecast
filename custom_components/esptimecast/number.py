"""Number platform for ESPTimeCast."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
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
    """Set up the ESPTimeCast buzzer volume, when a buzzer is wired."""
    coordinator = entry.runtime_data
    buzzer = coordinator.data.status.buzzer
    if buzzer is not None and buzzer.configured:
        async_add_entities([ESPTimeCastBuzzerVolume(coordinator)])


class ESPTimeCastBuzzerVolume(ESPTimeCastEntity, NumberEntity):
    """The buzzer volume (1-10)."""

    _attr_translation_key = "buzzer_volume"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 1
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: ESPTimeCastCoordinator) -> None:
        super().__init__(coordinator, "buzzer_volume")

    @property
    def native_value(self) -> float | None:
        buzzer = self.coordinator.data.status.buzzer
        return None if buzzer is None else buzzer.volume

    async def async_set_native_value(self, value: float) -> None:
        # The firmware saves the volume itself, so no persist() is needed.
        await self.coordinator.client.set_buzzer_volume(int(value))
        await self.coordinator.async_request_refresh()
