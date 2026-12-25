"""Tests for the firmware 2.x services."""

from __future__ import annotations

from datetime import time
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.esptimecast.api import (
    ESPTimeCastBusyError,
    ESPTimeCastConnectionError,
    Status,
)
from custom_components.esptimecast.const import CONF_HOST, DOMAIN

CLIENT = "custom_components.esptimecast.api.ESPTimeCastClient"

COMMANDS = (
    "send_message",
    "clear_message",
    "start_timer",
    "adjust_timer",
    "timer_command",
    "stopwatch_command",
    "start_pomodoro",
    "pomodoro_command",
    "save_alarm",
    "set_alarm_sound",
    "play_sound",
    "play_rtttl",
)


@pytest.fixture
def commands(v2_payload: dict):
    """Mock every client command the services can send."""
    patchers = {name: patch(f"{CLIENT}.{name}", new=AsyncMock()) for name in COMMANDS}
    mocks = {name: patcher.start() for name, patcher in patchers.items()}

    # The alarm writes change the reported sound, as a real device would.
    def _apply(number: int, sound: int | None) -> None:
        if sound is not None:
            v2_payload["alarm"]["alarms"][number - 1]["sound"] = sound

    mocks["save_alarm"].side_effect = lambda n, **kw: _apply(n, kw.get("sound"))
    mocks["set_alarm_sound"].side_effect = lambda n, alarm, sound: _apply(n, sound)
    yield mocks
    for patcher in patchers.values():
        patcher.stop()


def _sent(commands: dict[str, AsyncMock]) -> list[str]:
    return [name for name, mock in commands.items() if mock.await_count]


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return device.id


async def _call(hass: HomeAssistant, service: str, device_id, **data) -> None:
    await hass.services.async_call(
        DOMAIN, service, {"device_id": device_id, **data}, blocking=True
    )


async def test_send_message_sound(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload, commands
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    device_id = await _setup(hass, mock_config_entry)
    await _call(hass, "send_message", device_id, message="HI", sound=28)
    assert commands["send_message"].await_args.kwargs["sound"] == 28


@pytest.mark.parametrize(
    ("duration", "spec"),
    [
        ({"hours": 1, "minutes": 30, "seconds": 5}, "1H30M5S"),
        ({"minutes": 5}, "5M"),
        ("00:00:01", "1S"),
        ({"hours": 24}, "24H"),
        (90, "1M30S"),
    ],
)
async def test_start_timer(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    commands,
    duration,
    spec,
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    await _call(hass, "start_timer", device_id, duration=duration)
    commands["start_timer"].assert_awaited_once_with(spec)


@pytest.mark.parametrize(
    ("service", "method", "data", "args"),
    [
        ("adjust_timer", "adjust_timer", {"minutes": -5}, (-5,)),
        ("control_timer", "timer_command", {"command": "resume"}, ("resume",)),
        (
            "control_stopwatch",
            "stopwatch_command",
            {"command": "restart"},
            ("restart",),
        ),
        ("start_pomodoro", "start_pomodoro", {}, ("25-5-15",)),
        (
            "start_pomodoro",
            "start_pomodoro",
            {"work_minutes": 50, "break_minutes": 10, "long_break_minutes": 30},
            ("50-10-30",),
        ),
        ("control_pomodoro", "pomodoro_command", {"command": "stop"}, ("stop",)),
    ],
)
async def test_command_services(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    commands,
    service,
    method,
    data,
    args,
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    await _call(hass, service, device_id, **data)
    commands[method].assert_awaited_once_with(*args)
    assert _sent(commands) == [method]


@pytest.mark.parametrize(
    ("service", "data"),
    [
        ("send_message", {"message": "HI", "sound": 29}),
        ("start_timer", {}),
        ("start_timer", {"duration": 0}),
        ("start_timer", {"duration": {"hours": 24, "seconds": 1}}),
        ("adjust_timer", {"minutes": 0}),
        ("adjust_timer", {"minutes": 1441}),
        ("control_timer", {"command": "reset"}),
        ("control_stopwatch", {"command": "stop"}),
        ("start_pomodoro", {"work_minutes": 61}),
        ("control_pomodoro", {"command": "start"}),
        ("set_alarm", {"alarm": 1}),
        ("set_alarm", {"alarm": 5, "enabled": True}),
        ("set_alarm", {"alarm": 1, "days": []}),
        ("set_alarm", {"alarm": 1, "days": ["funday"]}),
        ("set_alarm", {"alarm": 1, "sound": 29}),
        ("set_alarm", {"alarm": 1, "brightness": 16}),
        ("set_alarm", {"alarm": 1, "snooze_minutes": 0}),
        ("play_sound", {}),
        ("play_sound", {"sound": 1, "rtttl": "a:d=4:c"}),
        ("play_sound", {"rtttl": "a:d=4:c", "volume": 5}),
        ("play_sound", {"rtttl": "a:d=4:c", "repeat": True}),
        ("play_sound", {"sound": 1, "volume": 0}),
    ],
)
async def test_invalid_input(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    commands,
    service,
    data,
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    device_id = await _setup(hass, mock_config_entry)
    # The service must exist, so the failure is about the data.
    assert hass.services.has_service(DOMAIN, service)
    with pytest.raises(vol.Invalid):
        await _call(hass, service, device_id, **data)
    assert _sent(commands) == []


async def test_set_alarm_partial(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, commands
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    await _call(
        hass,
        "set_alarm",
        device_id,
        alarm=2,
        time="06:30",
        days=["sat", "sun", "mon"],
        enabled=True,
        sound=2,
        brightness=0,
        snooze_minutes=9,
    )
    commands["save_alarm"].assert_awaited_once_with(
        2,
        at=time(6, 30),
        days=(0, 1, 6),
        enabled=True,
        sound=2,
        brightness=0,
        snooze_minutes=9,
    )
    commands["set_alarm_sound"].assert_not_awaited()


async def test_set_alarm_high_sound(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload, commands
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    # Changed on the device since the last poll: the merge must use a fresh read.
    v2_payload["alarm"]["alarms"][0]["snoozeMinutes"] = 20
    await _call(hass, "set_alarm", device_id, alarm=1, time="05:00", sound=12)

    commands["save_alarm"].assert_awaited_once_with(1, at=time(5, 0))
    number, merged, sound = commands["set_alarm_sound"].await_args.args
    assert (number, sound) == (1, 12)
    assert merged.time == time(5, 0)
    assert merged.enabled is False
    assert merged.snooze_minutes == 20
    assert merged.days == (0, 1, 2, 3, 4, 5, 6)
    assert merged.sound == 12


async def test_set_alarm_high_sound_alone(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, commands
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    await _call(hass, "set_alarm", device_id, alarm=4, sound=4)
    commands["save_alarm"].assert_not_awaited()
    number, _, sound = commands["set_alarm_sound"].await_args.args
    assert (number, sound) == (4, 4)


@pytest.mark.parametrize(
    ("data", "method", "args", "kwargs"),
    [
        ({"sound": 5}, "play_sound", (5,), {"volume": None, "repeat": False}),
        (
            {"sound": 5, "volume": 10, "repeat": True},
            "play_sound",
            (5,),
            {"volume": 10, "repeat": True},
        ),
        ({"rtttl": "a:d=4:c"}, "play_rtttl", ("a:d=4:c",), {}),
    ],
)
async def test_play_sound(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    commands,
    data,
    method,
    args,
    kwargs,
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    device_id = await _setup(hass, mock_config_entry)
    await _call(hass, "play_sound", device_id, **data)
    commands[method].assert_awaited_once_with(*args, **kwargs)


@pytest.mark.parametrize(
    ("version", "pin", "service", "data", "message"),
    [
        ("2.2.1", 4, "adjust_timer", {"minutes": 5}, "2.2.2"),
        ("2.1.0", 255, "play_sound", {"sound": 1}, "buzzer"),
        ("2.1.0", 4, "play_sound", {"rtttl": "a:d=4:c"}, "2.2.0"),
    ],
)
async def test_capability_failures(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    commands,
    version,
    pin,
    service,
    data,
    message,
) -> None:
    v2_payload["identity"]["version"] = version
    v2_payload["buzzer"]["pin"] = pin
    device_id = await _setup(hass, mock_config_entry)
    with pytest.raises(ServiceValidationError, match=message):
        await _call(hass, service, device_id, **data)
    assert _sent(commands) == []


@pytest.mark.parametrize(
    ("service", "data"),
    [
        ("adjust_timer", {"minutes": 5}),
        ("set_alarm", {"alarm": 1, "enabled": True}),
        ("play_sound", {"sound": 1}),
    ],
)
async def test_capability_checked_on_all_targets_first(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    status_obj: Status,
    commands,
    service,
    data,
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    capable = await _setup(hass, mock_config_entry)
    old_entry = MockConfigEntry(
        domain=DOMAIN,
        title="oldclock",
        unique_id="old.local",
        data={CONF_HOST: "old.local"},
    )
    old = await _setup(hass, old_entry)
    old_entry.runtime_data.data.status = status_obj

    with pytest.raises(ServiceValidationError, match="oldclock"):
        await _call(hass, service, [capable, old], **data)
    assert _sent(commands) == []


@pytest.mark.parametrize(
    ("service", "method", "data"),
    [
        ("send_message", "send_message", {"message": "HI"}),
        ("clear_message", "clear_message", {}),
        ("start_timer", "start_timer", {"duration": 60}),
        ("set_alarm", "save_alarm", {"alarm": 1, "enabled": True}),
    ],
)
@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ESPTimeCastBusyError("409"), "display is busy"),
        (ESPTimeCastConnectionError("boom"), "boom"),
    ],
)
async def test_client_errors_become_home_assistant_errors(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    commands,
    service,
    method,
    data,
    error,
    message,
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    commands[method].side_effect = error
    with pytest.raises(HomeAssistantError, match=message):
        await _call(hass, service, device_id, **data)


async def test_play_rtttl_accepts_default_repeat(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, v2_payload, commands
) -> None:
    # The UI may send the unchecked box along with the tune.
    v2_payload["buzzer"]["pin"] = 4
    device_id = await _setup(hass, mock_config_entry)
    await _call(hass, "play_sound", device_id, rtttl="a:d=4:c", repeat=False)
    commands["play_rtttl"].assert_awaited_once_with("a:d=4:c")


@pytest.mark.parametrize("sound", [2, 7])
async def test_set_alarm_reports_ignored_sound(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, commands, sound
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    # The firmware drops unknown sound ids without saying so.
    commands["save_alarm"].side_effect = None
    commands["set_alarm_sound"].side_effect = None
    coordinator = mock_config_entry.runtime_data

    with (
        patch.object(coordinator, "async_request_refresh", new=AsyncMock()) as poll,
        pytest.raises(HomeAssistantError, match=f"alarm 1.*sound {sound}"),
    ):
        await _call(hass, "set_alarm", device_id, alarm=1, enabled=True, sound=sound)
    poll.assert_awaited_once()


@pytest.mark.parametrize(
    ("version", "pin", "service", "data", "message"),
    [
        ("1.9.0", 4, "control_stopwatch", {"command": "reset"}, "1.9.1"),
        ("1.9.0", 4, "control_stopwatch", {"command": "clear"}, "1.9.1"),
        ("2.2.6", 255, "send_message", {"message": "HI", "sound": 1}, "buzzer"),
        ("2.2.1", 4, "send_message", {"message": "HI", "sound": 1}, "2.2.2"),
        ("2.1.0", 4, "play_sound", {"sound": 4}, "2.2.0"),
    ],
)
async def test_more_capability_failures(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    commands,
    version,
    pin,
    service,
    data,
    message,
) -> None:
    v2_payload["identity"]["version"] = version
    v2_payload["buzzer"]["pin"] = pin
    device_id = await _setup(hass, mock_config_entry)
    with pytest.raises(ServiceValidationError, match=message):
        await _call(hass, service, device_id, **data)
    assert _sent(commands) == []


@pytest.mark.parametrize(
    ("version", "service", "data", "method"),
    [
        ("1.6.0", "control_stopwatch", {"command": "restart"}, "stopwatch_command"),
        ("1.9.1", "control_stopwatch", {"command": "reset"}, "stopwatch_command"),
        ("2.1.0", "play_sound", {"sound": 3}, "play_sound"),
    ],
)
async def test_capability_boundaries(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    commands,
    version,
    service,
    data,
    method,
) -> None:
    v2_payload["identity"]["version"] = version
    v2_payload["buzzer"]["pin"] = 4
    device_id = await _setup(hass, mock_config_entry)
    await _call(hass, service, device_id, **data)
    assert _sent(commands) == [method]


@pytest.mark.parametrize(
    ("service", "data"),
    [
        ("play_sound", {"sound": 1}),
        ("play_sound", {"rtttl": "a:d=4:c"}),
        ("send_message", {"message": "HI", "sound": 1}),
    ],
)
async def test_no_sound_while_alarm_rings(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    commands,
    service,
    data,
) -> None:
    v2_payload["buzzer"]["pin"] = 4
    device_id = await _setup(hass, mock_config_entry)
    # Started ringing since the last poll.
    v2_payload["alarm"]["ringing"] = True
    with pytest.raises(HomeAssistantError, match="alarm is ringing"):
        await _call(hass, service, device_id, **data)
    assert _sent(commands) == []


async def test_message_without_sound_does_not_read_status(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, commands
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    with (
        # A poll would read the status too.
        patch.object(coordinator, "async_request_refresh", new=AsyncMock()),
        patch(f"{CLIENT}.get_status", new=AsyncMock()) as read,
    ):
        await _call(hass, "send_message", device_id, message="HI")
    read.assert_not_awaited()


@pytest.mark.parametrize(
    "state",
    [
        {"display": {"allowInterrupt": False}},
        # Clock-only dimming window (21:00 to 06:00) in progress.
        {"runtime": {"localTime": "22:00:00"}},
    ],
)
async def test_stopwatch_restart_refused_when_start_would_be_ignored(
    hass: HomeAssistant,
    mock_client_v2,
    mock_config_entry,
    v2_payload,
    commands,
    state,
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    for group, values in state.items():
        v2_payload[group].update(values)
    with pytest.raises(HomeAssistantError, match="stopwatch"):
        await _call(hass, "control_stopwatch", device_id, command="restart")
    assert _sent(commands) == []


async def test_refresh_after_failed_action(
    hass: HomeAssistant, mock_client_v2, mock_config_entry, commands
) -> None:
    device_id = await _setup(hass, mock_config_entry)
    commands["start_timer"].side_effect = ESPTimeCastConnectionError("boom")
    coordinator = mock_config_entry.runtime_data
    with (
        patch.object(coordinator, "async_request_refresh", new=AsyncMock()) as poll,
        pytest.raises(HomeAssistantError, match="boom"),
    ):
        await _call(hass, "start_timer", device_id, duration=60)
    poll.assert_awaited_once()
