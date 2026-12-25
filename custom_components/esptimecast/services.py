"""Device-targeted services for ESPTimeCast."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from typing import Any

import voluptuous as vol
from homeassistant.const import ATTR_DEVICE_ID, WEEKDAYS
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .api import ESPTimeCastBusyError, ESPTimeCastError
from .const import DOMAIN
from .coordinator import ESPTimeCastCoordinator

SERVICE_SEND_MESSAGE = "send_message"
SERVICE_CLEAR_MESSAGE = "clear_message"
SERVICE_START_TIMER = "start_timer"
SERVICE_ADJUST_TIMER = "adjust_timer"
SERVICE_CONTROL_TIMER = "control_timer"
SERVICE_CONTROL_STOPWATCH = "control_stopwatch"
SERVICE_START_POMODORO = "start_pomodoro"
SERVICE_CONTROL_POMODORO = "control_pomodoro"
SERVICE_SET_ALARM = "set_alarm"
SERVICE_PLAY_SOUND = "play_sound"

ATTR_MESSAGE = "message"
ATTR_SPEED = "speed"
ATTR_SCROLLS = "scrolls"
ATTR_SECONDS = "seconds"
ATTR_BIG_NUMBERS = "big_numbers"
ATTR_INTERRUPT = "interrupt"
ATTR_SOUND = "sound"
ATTR_DURATION = "duration"
ATTR_MINUTES = "minutes"
ATTR_COMMAND = "command"
ATTR_WORK_MINUTES = "work_minutes"
ATTR_BREAK_MINUTES = "break_minutes"
ATTR_LONG_BREAK_MINUTES = "long_break_minutes"
ATTR_ALARM = "alarm"
ATTR_TIME = "time"
ATTR_DAYS = "days"
ATTR_ENABLED = "enabled"
ATTR_BRIGHTNESS = "brightness"
ATTR_SNOOZE_MINUTES = "snooze_minutes"
ATTR_RTTTL = "rtttl"
ATTR_VOLUME = "volume"
ATTR_REPEAT = "repeat"

# Sounds above this cannot be sent to /save_alarm (the ESP32 ignores them).
_MAX_SAVE_ALARM_SOUND = 3
# Older firmware plays sound 1 in place of any sound above this.
_MAX_OLD_PLAY_SOUND = 3

_ALARM_FIELDS = (
    ATTR_TIME,
    ATTR_DAYS,
    ATTR_ENABLED,
    ATTR_SOUND,
    ATTR_BRIGHTNESS,
    ATTR_SNOOZE_MINUTES,
)

_TARGET: dict[Any, Any] = {
    vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string])
}


def _int_range(low: int, high: int) -> vol.All:
    return vol.All(vol.Coerce(int), vol.Range(min=low, max=high))


_SOUND = _int_range(1, 28)

SEND_MESSAGE_SCHEMA = vol.Schema(
    {
        **_TARGET,
        vol.Required(ATTR_MESSAGE): cv.string,
        vol.Optional(ATTR_SPEED): _int_range(10, 200),
        vol.Optional(ATTR_SCROLLS): _int_range(0, 100),
        vol.Optional(ATTR_SECONDS): _int_range(0, 3600),
        vol.Optional(ATTR_BIG_NUMBERS): cv.boolean,
        vol.Optional(ATTR_INTERRUPT): cv.boolean,
        vol.Optional(ATTR_SOUND): _SOUND,
    }
)
CLEAR_MESSAGE_SCHEMA = vol.Schema(_TARGET)
START_TIMER_SCHEMA = vol.Schema(
    {
        **_TARGET,
        vol.Required(ATTR_DURATION): vol.All(
            cv.positive_time_period,
            vol.Range(min=timedelta(seconds=1), max=timedelta(hours=24)),
        ),
    }
)
ADJUST_TIMER_SCHEMA = vol.Schema(
    {
        **_TARGET,
        vol.Required(ATTR_MINUTES): vol.All(_int_range(-1440, 1440), vol.NotIn([0])),
    }
)


def _command_schema(*commands: str) -> vol.Schema:
    return vol.Schema({**_TARGET, vol.Required(ATTR_COMMAND): vol.In(commands)})


CONTROL_TIMER_SCHEMA = _command_schema("pause", "resume", "stop", "restart")
CONTROL_STOPWATCH_SCHEMA = _command_schema(
    "start", "pause", "resume", "restart", "reset", "clear"
)
CONTROL_POMODORO_SCHEMA = _command_schema("pause", "resume", "stop", "restart")
START_POMODORO_SCHEMA = vol.Schema(
    {
        **_TARGET,
        vol.Optional(ATTR_WORK_MINUTES, default=25): _int_range(1, 60),
        vol.Optional(ATTR_BREAK_MINUTES, default=5): _int_range(1, 60),
        vol.Optional(ATTR_LONG_BREAK_MINUTES, default=15): _int_range(1, 60),
    }
)
SET_ALARM_SCHEMA = vol.All(
    vol.Schema(
        {
            **_TARGET,
            vol.Required(ATTR_ALARM): _int_range(1, 4),
            vol.Optional(ATTR_TIME): cv.time,
            vol.Optional(ATTR_DAYS): vol.All(cv.weekdays, vol.Length(min=1)),
            vol.Optional(ATTR_ENABLED): cv.boolean,
            vol.Optional(ATTR_SOUND): _SOUND,
            vol.Optional(ATTR_BRIGHTNESS): _int_range(0, 15),
            vol.Optional(ATTR_SNOOZE_MINUTES): _int_range(1, 60),
        }
    ),
    cv.has_at_least_one_key(*_ALARM_FIELDS),
)


def _tone_only_options(data: dict[str, Any]) -> dict[str, Any]:
    # repeat: false is harmless, and the UI may send it with a tune.
    if ATTR_RTTTL in data and (ATTR_VOLUME in data or data.get(ATTR_REPEAT)):
        raise vol.Invalid("volume and repeat can only be used with sound")
    return data


PLAY_SOUND_SCHEMA = vol.All(
    vol.Schema(
        {
            **_TARGET,
            vol.Exclusive(ATTR_SOUND, "source"): _SOUND,
            vol.Exclusive(ATTR_RTTTL, "source"): vol.All(cv.string, vol.Length(min=1)),
            vol.Optional(ATTR_VOLUME): _int_range(1, 10),
            vol.Optional(ATTR_REPEAT): cv.boolean,
        }
    ),
    cv.has_at_least_one_key(ATTR_SOUND, ATTR_RTTTL),
    _tone_only_options,
)


def _coordinators_for_call(
    hass: HomeAssistant, call: ServiceCall
) -> list[ESPTimeCastCoordinator]:
    """Resolve ESPTimeCast coordinators from the call's target device_ids."""
    dev_reg = dr.async_get(hass)
    coordinators = []
    for device_id in call.data[ATTR_DEVICE_ID]:
        device = dev_reg.async_get(device_id)
        if device is None:
            raise ServiceValidationError(f"Unknown device: {device_id}")
        for entry_id in device.config_entries:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is not None and entry.domain == DOMAIN:
                coordinators.append(entry.runtime_data)
    if not coordinators:
        raise ServiceValidationError("No ESPTimeCast devices in service target")
    return coordinators


@contextmanager
def _device_errors() -> Iterator[None]:
    """Turn client errors into errors Home Assistant shows to the user."""
    try:
        yield
    except ESPTimeCastBusyError as err:
        raise HomeAssistantError(
            "The display is busy: protected message, timer, alarm or quiet mode"
        ) from err
    except ESPTimeCastError as err:
        raise HomeAssistantError(f"Error communicating with device: {err}") from err


def _require(coordinator: ESPTimeCastCoordinator, ok: bool, need: str) -> None:
    if not ok:
        raise ServiceValidationError(f"{coordinator.config_entry.title} needs {need}")


def _require_firmware(
    coordinator: ESPTimeCastCoordinator, version: tuple[int, int, int]
) -> None:
    _require(
        coordinator,
        coordinator.data.status.version_tuple >= version,
        f"firmware {'.'.join(map(str, version))} or later",
    )


def _require_buzzer(coordinator: ESPTimeCastCoordinator) -> None:
    buzzer = coordinator.data.status.buzzer
    _require(coordinator, buzzer is not None and buzzer.configured, "a wired buzzer")


async def _refuse_while_alarm_rings(coordinator: ESPTimeCastCoordinator) -> None:
    # Read now, as a poll can be 30 s old. When a new sound ends, the firmware
    # also switches a ringing alarm off.
    if (await coordinator.client.get_status()).alarm_ringing:
        raise HomeAssistantError(
            f"Cannot play a sound on {coordinator.config_entry.title}: "
            "an alarm is ringing"
        )


def _check_send_message(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    if ATTR_SOUND in call.data:
        _require_buzzer(coordinator)
        _require_firmware(coordinator, (2, 2, 2))


def _check_control_stopwatch(
    coordinator: ESPTimeCastCoordinator, call: ServiceCall
) -> None:
    if call.data[ATTR_COMMAND] in ("reset", "clear"):
        _require_firmware(coordinator, (1, 9, 1))


def _check_adjust_timer(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    _require_firmware(coordinator, (2, 2, 2))


def _check_set_alarm(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    _require(
        coordinator,
        call.data[ATTR_ALARM] <= len(coordinator.data.status.alarms),
        "firmware 2.1.0 or later for alarms",
    )


def _check_play_sound(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    _require_buzzer(coordinator)
    if ATTR_RTTTL in call.data or call.data[ATTR_SOUND] > _MAX_OLD_PLAY_SOUND:
        _require_firmware(coordinator, (2, 2, 0))


async def _send_message(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    if ATTR_SOUND in call.data:
        await _refuse_while_alarm_rings(coordinator)
    await coordinator.client.send_message(
        call.data[ATTR_MESSAGE],
        speed=call.data.get(ATTR_SPEED),
        scrolls=call.data.get(ATTR_SCROLLS),
        seconds=call.data.get(ATTR_SECONDS),
        big_numbers=call.data.get(ATTR_BIG_NUMBERS),
        interrupt=call.data.get(ATTR_INTERRUPT),
        sound=call.data.get(ATTR_SOUND),
    )


async def _clear_message(
    coordinator: ESPTimeCastCoordinator, call: ServiceCall
) -> None:
    await coordinator.client.clear_message()


async def _start_timer(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    total = int(call.data[ATTR_DURATION].total_seconds())
    parts = (total // 3600, "H"), (total % 3600 // 60, "M"), (total % 60, "S")
    spec = "".join(f"{value}{unit}" for value, unit in parts if value)
    await coordinator.client.start_timer(spec)


async def _adjust_timer(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    await coordinator.client.adjust_timer(call.data[ATTR_MINUTES])


async def _control_timer(
    coordinator: ESPTimeCastCoordinator, call: ServiceCall
) -> None:
    await coordinator.client.timer_command(call.data[ATTR_COMMAND])


async def _control_stopwatch(
    coordinator: ESPTimeCastCoordinator, call: ServiceCall
) -> None:
    command = call.data[ATTR_COMMAND]
    if command == "restart":
        # The firmware restarts by clearing and then starting. If it would
        # ignore the start, the clear alone loses the stopwatch.
        status = await coordinator.client.get_status()
        if not status.allow_interrupt or (
            status.dimming.clock_only and status.dimming_active
        ):
            raise HomeAssistantError(
                "Cannot restart the stopwatch while the display refuses a new one "
                "(protected message or quiet mode)"
            )
    await coordinator.client.stopwatch_command(command)


async def _start_pomodoro(
    coordinator: ESPTimeCastCoordinator, call: ServiceCall
) -> None:
    await coordinator.client.start_pomodoro(
        f"{call.data[ATTR_WORK_MINUTES]}-{call.data[ATTR_BREAK_MINUTES]}"
        f"-{call.data[ATTR_LONG_BREAK_MINUTES]}"
    )


async def _control_pomodoro(
    coordinator: ESPTimeCastCoordinator, call: ServiceCall
) -> None:
    await coordinator.client.pomodoro_command(call.data[ATTR_COMMAND])


async def _set_alarm(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    client = coordinator.client
    number = call.data[ATTR_ALARM]
    changes = {key: call.data[key] for key in _ALARM_FIELDS if key in call.data}
    if ATTR_DAYS in changes:
        # The firmware numbers days from Sunday; WEEKDAYS starts on Monday.
        changes[ATTR_DAYS] = tuple(
            sorted({(WEEKDAYS.index(day) + 1) % 7 for day in changes[ATTR_DAYS]})
        )
    fields = dict(changes)
    if ATTR_TIME in fields:
        fields["at"] = fields.pop(ATTR_TIME)

    sound = changes.get(ATTR_SOUND)
    if sound is None or sound <= _MAX_SAVE_ALARM_SOUND:
        await client.save_alarm(number, **fields)
    else:
        # Higher sounds need a command that rewrites the whole alarm, so merge
        # the changes into what the device holds now, not into the last poll.
        alarms = (await client.get_status()).alarms
        if number > len(alarms):
            raise HomeAssistantError(f"The device no longer reports alarm {number}")
        merged = replace(alarms[number - 1], **changes)
        if merged.time is None:
            raise HomeAssistantError(f"Alarm {number} has no time; set one as well")
        del fields[ATTR_SOUND]
        if fields:
            await client.save_alarm(number, **fields)
        await client.set_alarm_sound(number, merged, sound)

    if sound is None:
        return
    # The firmware silently ignores sound ids it does not have.
    alarms = (await client.get_status()).alarms
    if number > len(alarms) or alarms[number - 1].sound != sound:
        raise HomeAssistantError(
            f"The device did not accept alarm {number} sound {sound}"
        )


async def _play_sound(coordinator: ESPTimeCastCoordinator, call: ServiceCall) -> None:
    await _refuse_while_alarm_rings(coordinator)
    if ATTR_RTTTL in call.data:
        await coordinator.client.play_rtttl(call.data[ATTR_RTTTL])
        return
    await coordinator.client.play_sound(
        call.data[ATTR_SOUND],
        volume=call.data.get(ATTR_VOLUME),
        repeat=call.data.get(ATTR_REPEAT, False),
    )


_Action = Callable[[ESPTimeCastCoordinator, ServiceCall], Awaitable[None]]
_Check = Callable[[ESPTimeCastCoordinator, ServiceCall], None]

_SERVICES: tuple[tuple[str, _Action, Any, _Check | None], ...] = (
    (SERVICE_SEND_MESSAGE, _send_message, SEND_MESSAGE_SCHEMA, _check_send_message),
    (SERVICE_CLEAR_MESSAGE, _clear_message, CLEAR_MESSAGE_SCHEMA, None),
    (SERVICE_START_TIMER, _start_timer, START_TIMER_SCHEMA, None),
    (SERVICE_ADJUST_TIMER, _adjust_timer, ADJUST_TIMER_SCHEMA, _check_adjust_timer),
    (SERVICE_CONTROL_TIMER, _control_timer, CONTROL_TIMER_SCHEMA, None),
    (
        SERVICE_CONTROL_STOPWATCH,
        _control_stopwatch,
        CONTROL_STOPWATCH_SCHEMA,
        _check_control_stopwatch,
    ),
    (SERVICE_START_POMODORO, _start_pomodoro, START_POMODORO_SCHEMA, None),
    (SERVICE_CONTROL_POMODORO, _control_pomodoro, CONTROL_POMODORO_SCHEMA, None),
    (SERVICE_SET_ALARM, _set_alarm, SET_ALARM_SCHEMA, _check_set_alarm),
    (SERVICE_PLAY_SOUND, _play_sound, PLAY_SOUND_SCHEMA, _check_play_sound),
)


def _register(
    hass: HomeAssistant,
    name: str,
    action: _Action,
    schema: Any,
    check: _Check | None,
) -> None:
    async def _handle(call: ServiceCall) -> None:
        coordinators = _coordinators_for_call(hass, call)
        # Check every target before the first command goes to any of them.
        if check is not None:
            for coordinator in coordinators:
                check(coordinator, call)
        for coordinator in coordinators:
            try:
                with _device_errors():
                    await action(coordinator, call)
            finally:
                # A failed action may still have changed something.
                await coordinator.async_request_refresh()

    hass.services.async_register(DOMAIN, name, _handle, schema=schema)


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's services (idempotent)."""
    for name, action, schema, check in _SERVICES:
        if not hass.services.has_service(DOMAIN, name):
            _register(hass, name, action, schema, check)
