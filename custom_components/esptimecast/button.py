"""Button platform for ESPTimeCast."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import ESPTimeCastClient, Status
from .coordinator import ESPTimeCastConfigEntry, ESPTimeCastCoordinator
from .entity import ESPTimeCastEntity


@dataclass(frozen=True, kw_only=True)
class ESPTimeCastButtonDescription(ButtonEntityDescription):
    """Describes an ESPTimeCast button."""

    press_fn: Callable[[ESPTimeCastClient], Awaitable[Any]]
    # Refresh the coordinator after the press so HA state updates immediately.
    refresh: bool = False
    # Whether this device has the capability; unsupported actions fail silently.
    exists_fn: Callable[[Status], bool] = lambda _: True


BUTTONS: tuple[ESPTimeCastButtonDescription, ...] = (
    ESPTimeCastButtonDescription(
        key="restart",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda c: c.restart(),
    ),
    ESPTimeCastButtonDescription(
        key="next_mode",
        translation_key="next_mode",
        press_fn=lambda c: c.next_mode(),
        refresh=True,
    ),
    ESPTimeCastButtonDescription(
        key="previous_mode",
        translation_key="previous_mode",
        press_fn=lambda c: c.previous_mode(),
        refresh=True,
    ),
    ESPTimeCastButtonDescription(
        key="clear_message",
        translation_key="clear_message",
        press_fn=lambda c: c.clear_message(),
        refresh=True,
    ),
    ESPTimeCastButtonDescription(
        key="clear_all_messages",
        translation_key="clear_all_messages",
        press_fn=lambda c: c.clear_all_messages(),
        refresh=True,
        exists_fn=lambda s: s.version_tuple >= (1, 9, 5),
    ),
    ESPTimeCastButtonDescription(
        key="stop_alarm",
        translation_key="stop_alarm",
        press_fn=lambda c: c.stop_alarm(),
        refresh=True,
        exists_fn=lambda s: bool(s.alarms),
    ),
    ESPTimeCastButtonDescription(
        key="snooze_alarm",
        translation_key="snooze_alarm",
        press_fn=lambda c: c.snooze_alarm(),
        refresh=True,
        exists_fn=lambda s: bool(s.alarms),
    ),
    ESPTimeCastButtonDescription(
        key="stop_buzzer",
        translation_key="stop_buzzer",
        press_fn=lambda c: c.stop_buzzer(),
        refresh=True,
        exists_fn=lambda s: s.buzzer is not None and s.buzzer.configured,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ESPTimeCastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up ESPTimeCast buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        ESPTimeCastButton(coordinator, description)
        for description in BUTTONS
        if description.exists_fn(coordinator.data.status)
    )


class ESPTimeCastButton(ESPTimeCastEntity, ButtonEntity):
    """An ESPTimeCast action button."""

    entity_description: ESPTimeCastButtonDescription

    def __init__(
        self,
        coordinator: ESPTimeCastCoordinator,
        description: ESPTimeCastButtonDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        await self.entity_description.press_fn(self.coordinator.client)
        if self.entity_description.refresh:
            await self.coordinator.async_request_refresh()
