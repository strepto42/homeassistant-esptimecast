"""Entity behaviour against firmware 2.2.6 and capability gating."""

from __future__ import annotations

from datetime import time
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.esptimecast.const import DOMAIN

CLIENT = "custom_components.esptimecast.api.ESPTimeCastClient"
UID = "esptimecast.local"

BASE_ENTITIES = {
    ("binary_sensor", "dimming_active"),
    ("binary_sensor", "time_synced"),
    ("button", "clear_message"),
    ("button", "next_mode"),
    ("button", "previous_mode"),
    ("button", "restart"),
    ("light", "display"),
    ("sensor", "countdown_remaining"),
    ("sensor", "humidity"),
    ("sensor", "signal_strength"),
    ("sensor", "sunrise"),
    ("sensor", "sunset"),
    ("sensor", "temperature"),
    ("sensor", "uptime"),
    ("sensor", "weather_description"),
    ("switch", "animated_seconds"),
    ("switch", "clock_only_dimming"),
    ("switch", "flip"),
    ("switch", "hide_donation"),
    ("switch", "show_date"),
    ("switch", "show_day_of_week"),
    ("switch", "show_humidity"),
    ("switch", "show_weather_description"),
    ("switch", "twelve_hour"),
    ("text", "custom_message"),
}

ALARM_ENTITIES = {
    ("binary_sensor", "alarm_ringing"),
    ("button", "snooze_alarm"),
    ("button", "stop_alarm"),
    *{("switch", f"alarm_{n}_enabled") for n in range(1, 5)},
    *{("time", f"alarm_{n}_time") for n in range(1, 5)},
}

BUZZER_ENTITIES = {
    ("button", "stop_buzzer"),
    ("number", "buzzer_volume"),
    ("switch", "buzzer"),
}

V2_ENTITIES = BASE_ENTITIES | ALARM_ENTITIES | {("button", "clear_all_messages")}


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _registered(hass: HomeAssistant, entry: MockConfigEntry) -> set[tuple[str, str]]:
    registry = er.async_get(hass)
    return {
        (e.domain, e.unique_id.removeprefix(f"{UID}_"))
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }


def _eid(hass: HomeAssistant, platform: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{UID}_{key}")
    assert entity_id is not None, f"{platform} {key} not registered"
    return entity_id


def _state(hass: HomeAssistant, platform: str, key: str) -> str:
    state = hass.states.get(_eid(hass, platform, key))
    assert state is not None
    return state.state


async def _call(
    hass: HomeAssistant, platform: str, service: str, key: str, **data: object
) -> None:
    await hass.services.async_call(
        platform,
        service,
        {ATTR_ENTITY_ID: _eid(hass, platform, key), **data},
        blocking=True,
    )


async def test_v2_light_and_diagnostics(
    hass: HomeAssistant, mock_client_v2, mock_config_entry
) -> None:
    await _setup(hass, mock_config_entry)

    light = hass.states.get(_eid(hass, "light", "display"))
    assert light.state == STATE_ON
    assert light.attributes["brightness"] == 255
    [device] = dr.async_entries_for_config_entry(
        dr.async_get(hass), mock_config_entry.entry_id
    )
    assert device.sw_version == "2.2.6"
    assert device.hw_version == "esp32"
    assert _state(hass, "binary_sensor", "time_synced") == STATE_ON
    assert _state(hass, "switch", "hide_donation") == STATE_ON


async def test_v2_uptime(
    hass: HomeAssistant, mock_client_v2, mock_config_entry
) -> None:
    mock_config_entry.add_to_hass(hass)
    # Disabled by default; an existing registry row without disabled_by enables it.
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{UID}_uptime", config_entry=mock_config_entry
    )
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get(_eid(hass, "sensor", "uptime"))
    seconds = 4758 * 3600 + 29 * 60 + 41
    per_unit = {"h": 3600, "s": 1}[state.attributes["unit_of_measurement"]]
    assert float(state.state) == pytest.approx(seconds / per_unit, abs=0.01)


async def test_issue_13_display_off_is_reported_off(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload
) -> None:
    # Regression: 2.x nests displayOff under "display", so it always read as on.
    v2_payload["display"]["displayOff"] = True
    v2_payload["display"]["brightness"] = -1
    await _setup(hass, mock_config_entry)
    assert _state(hass, "light", "display") == STATE_OFF


async def test_1_6_0_entities_and_unique_ids_unchanged(
    hass: HomeAssistant, mock_client, mock_config_entry
) -> None:
    await _setup(hass, mock_config_entry)
    assert _registered(hass, mock_config_entry) == BASE_ENTITIES


async def test_2_2_6_entities_without_buzzer(
    hass: HomeAssistant, mock_client_v2, mock_config_entry
) -> None:
    # The real capture has no buzzer wired (pin 255).
    await _setup(hass, mock_config_entry)
    assert _registered(hass, mock_config_entry) == V2_ENTITIES


async def test_buzzer_entities_with_pin(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    await _setup(hass, mock_config_entry)
    assert _registered(hass, mock_config_entry) == V2_ENTITIES | BUZZER_ENTITIES
    assert _state(hass, "switch", "buzzer") == STATE_OFF
    assert float(_state(hass, "number", "buzzer_volume")) == 7


@pytest.mark.parametrize(
    ("sns_type", "key", "field", "value", "expected"),
    [
        ("youtube", "youtube_subscribers", "youtubeSubscribers", 1234, "1234"),
        ("instagram", "instagram_followers", "instagramFollowers", 56, "56"),
        ("rss", "rss_title", "rssTitle", "x" * 300, "x" * 255),
    ],
)
async def test_social_sensors(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    sns_type,
    key,
    field,
    value,
    expected,
) -> None:
    v2_payload["sns"]["type"] = sns_type
    v2_payload["sns"][field] = value
    await _setup(hass, mock_config_entry)
    assert _registered(hass, mock_config_entry) == V2_ENTITIES | {("sensor", key)}
    assert _state(hass, "sensor", key) == expected


async def test_glucose_entities_follow_configured_source(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload
) -> None:
    # nightscout.active is false whenever glucose is not on screen right now.
    v2_payload["sns"]["type"] = "nightscout"
    await _setup(hass, mock_config_entry)
    assert _registered(hass, mock_config_entry) == V2_ENTITIES | {
        ("sensor", "glucose"),
        ("binary_sensor", "glucose_outdated"),
    }


async def test_alarm_switch_and_time(
    hass: HomeAssistant, mock_client_v2, mock_config_entry
) -> None:
    await _setup(hass, mock_config_entry)
    assert _state(hass, "switch", "alarm_2_enabled") == STATE_OFF
    assert _state(hass, "time", "alarm_2_time") == "07:00:00"
    assert _state(hass, "binary_sensor", "alarm_ringing") == STATE_OFF

    with (
        patch(f"{CLIENT}.set_alarm_enabled", new=AsyncMock()) as enable,
        patch(f"{CLIENT}.persist", new=AsyncMock()),
    ):
        await _call(hass, "switch", "turn_on", "alarm_2_enabled")
    enable.assert_awaited_once_with(2, True)
    assert _state(hass, "switch", "alarm_2_enabled") == STATE_ON

    coordinator = mock_config_entry.runtime_data
    with (
        patch(f"{CLIENT}.save_alarm", new=AsyncMock()) as save,
        patch.object(coordinator, "async_request_refresh", new=AsyncMock()) as poll,
    ):
        await _call(hass, "time", "set_value", "alarm_3_time", time="06:15:00")
    # Partial write: setting the time must not enable the alarm.
    save.assert_awaited_once_with(3, at=time(6, 15))
    poll.assert_awaited_once()


async def test_alarm_entities_survive_shorter_alarm_list(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload
) -> None:
    await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data

    del v2_payload["alarm"]["alarms"][1:]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success
    assert _state(hass, "switch", "alarm_1_enabled") == STATE_OFF
    assert _state(hass, "switch", "alarm_4_enabled") == "unavailable"
    assert _state(hass, "time", "alarm_4_time") == "unavailable"


async def test_buzzer_controls(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    await _setup(hass, mock_config_entry)
    with (
        patch(f"{CLIENT}.set_buzzer_enabled", new=AsyncMock()) as enable,
        patch(f"{CLIENT}.set_buzzer_volume", new=AsyncMock()) as volume,
        patch(f"{CLIENT}.persist", new=AsyncMock()),
    ):
        await _call(hass, "switch", "turn_on", "buzzer")
        await _call(hass, "number", "set_value", "buzzer_volume", value=3)
    enable.assert_awaited_once_with(True)
    volume.assert_awaited_once_with(3)


@pytest.mark.parametrize(
    "key", ["stop_alarm", "snooze_alarm", "stop_buzzer", "clear_all_messages"]
)
async def test_v2_buttons(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload, key
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    await _setup(hass, mock_config_entry)
    # The button keys match the client method names.
    with patch(f"{CLIENT}.{key}", new=AsyncMock()) as press:
        await _call(hass, "button", "press", key)
    press.assert_awaited_once_with()


async def test_unconfirmed_optimistic_switch_expires(
    hass: HomeAssistant, mock_client_v2, mock_config_entry
) -> None:
    await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    clock = "custom_components.esptimecast.switch.monotonic"

    with (
        patch(clock, return_value=1000.0),
        patch(f"{CLIENT}.set_alarm_enabled", new=AsyncMock()),
        patch(f"{CLIENT}.persist", new=AsyncMock()),
    ):
        await _call(hass, "switch", "turn_on", "alarm_1_enabled")

    # The device keeps reporting the alarm as off.
    for now, expected in ((1119.0, STATE_ON), (1120.0, STATE_OFF)):
        with patch(clock, return_value=now):
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert _state(hass, "switch", "alarm_1_enabled") == expected


async def _poll_buzzer(
    hass: HomeAssistant, entry: MockConfigEntry, payload: dict, **state: object
) -> float:
    payload["buzzer"].update(state)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    return float(_state(hass, "number", "buzzer_volume"))


async def test_buzzer_volume_ignores_temporary_playback_volume(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    await _setup(hass, mock_config_entry)
    entry = mock_config_entry

    assert await _poll_buzzer(hass, entry, v2_payload, playing=True, volume=10) == 7

    with patch(f"{CLIENT}.set_buzzer_volume", new=AsyncMock()):
        await _call(hass, "number", "set_value", "buzzer_volume", value=3)
    assert float(_state(hass, "number", "buzzer_volume")) == 3
    assert await _poll_buzzer(hass, entry, v2_payload, playing=True, volume=10) == 3
    assert await _poll_buzzer(hass, entry, v2_payload, playing=False, volume=5) == 5


async def test_buzzer_volume_when_first_read_is_while_playing(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload
) -> None:
    v2_payload["buzzer"].update(pin=4, playing=True, volume=9)
    await _setup(hass, mock_config_entry)
    assert float(_state(hass, "number", "buzzer_volume")) == 9
