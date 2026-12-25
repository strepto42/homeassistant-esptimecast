"""Number platform for ESPTimeCast."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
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
        # While a sound plays, the device may report that sound's own volume.
        self._quiet_volume: float | None = None
        self._remember_quiet_volume()

    def _remember_quiet_volume(self) -> None:
        buzzer = self.coordinator.data.status.buzzer
        if buzzer is not None and not buzzer.playing:
            self._quiet_volume = buzzer.volume

    @callback
    def _handle_coordinator_update(self) -> None:
        self._remember_quiet_volume()
        super()._handle_coordinator_update()

    @property
    def native_value(self) -> float | None:
        buzzer = self.coordinator.data.status.buzzer
        if self._quiet_volume is not None or buzzer is None:
            return self._quiet_volume
        return buzzer.volume

    async def async_set_native_value(self, value: float) -> None:
        # The firmware saves the volume itself, so no persist() is needed.
        await self.coordinator.client.set_buzzer_volume(int(value))
        self._quiet_volume = int(value)
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
