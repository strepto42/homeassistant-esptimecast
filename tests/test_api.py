"""Unit tests for the self-contained ESPTimeCast API client.

These run without Home Assistant installed (any OS). The client module is loaded
by file path via the ``api_module`` fixture in conftest.py.
"""

from __future__ import annotations

from datetime import time

import aiohttp
import pytest
from aioresponses import aioresponses


@pytest.fixture
async def session():
    async with aiohttp.ClientSession() as s:
        yield s


@pytest.fixture
def client(api_module, session):
    return api_module.ESPTimeCastClient("esptimecast.local", session=session)


# --- URL construction -------------------------------------------------------


def test_base_url_default_port(api_module, session):
    client = api_module.ESPTimeCastClient("1.2.3.4", session=session)
    assert client.base_url == "http://1.2.3.4"


def test_base_url_custom_port(api_module, session):
    client = api_module.ESPTimeCastClient("1.2.3.4", session=session, port=8080)
    assert client.base_url == "http://1.2.3.4:8080"


def test_host_with_scheme_is_normalised(api_module, session):
    client = api_module.ESPTimeCastClient("http://host.local/", session=session)
    assert client.base_url == "http://host.local"


# --- get_status parsing -----------------------------------------------------


async def test_get_status_top_level_fields(client, status_payload):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", payload=status_payload)
        status = await client.get_status()

    assert status.id == "esptimecast"
    assert status.version == "1.6.0"
    assert status.board == "ESP32"
    assert status.mode == "weather"
    assert status.display_mode == 1
    assert status.brightness == 3
    assert status.wifi_signal == -38
    assert status.display_off is False
    assert status.display_busy is False
    assert status.time_synced is True
    assert status.local_time == "11:03:36"
    assert status.session_runtime == 50166


async def test_get_status_weather_parsing(client, status_payload):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", payload=status_payload)
        status = await client.get_status()

    w = status.weather
    assert w.temperature == 22
    assert w.humidity == 56
    # The form-feed icon glyph must be stripped from the description.
    assert w.description == "CLEAR SKY"
    assert "\f" not in (w.description or "")
    assert w.sunrise == time(6, 24)
    assert w.sunset == time(17, 4)


async def test_get_status_weather_nulls_become_none(client, status_payload):
    status_payload["weather"]["currentTemperature"] = None
    status_payload["weather"]["currentHumidity"] = None
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", payload=status_payload)
        status = await client.get_status()

    assert status.weather.temperature is None
    assert status.weather.humidity is None


async def test_get_status_nightscout_inactive(client, status_payload):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", payload=status_payload)
        status = await client.get_status()

    ns = status.nightscout
    assert ns.active is False
    assert ns.glucose is None
    assert ns.is_outdated is True


def test_dimming_active_auto_window(api_module, status_payload):
    # Fixture: autoDimmingEnabled true, dimmingEnabled false, sunset 17:04,
    # sunrise 06:24. Auto-dimming applies even when dimmingEnabled is false.
    status_payload["localTime"] = "20:00:00"
    status = api_module.Status.from_dict(status_payload)
    assert status.dimming_active is True  # inside sunset->sunrise overnight window

    status_payload["localTime"] = "12:00:00"
    status = api_module.Status.from_dict(status_payload)
    assert status.dimming_active is False  # daytime


def test_dimming_active_manual_window(api_module, status_payload):
    status_payload["dimming"]["autoDimmingEnabled"] = False
    status_payload["dimming"]["dimmingEnabled"] = True
    status_payload["dimming"]["dimStartHour"] = 18
    status_payload["dimming"]["dimStartMinute"] = 0
    status_payload["dimming"]["dimEndHour"] = 8
    status_payload["dimming"]["dimEndMinute"] = 0

    status_payload["localTime"] = "20:00:00"
    assert api_module.Status.from_dict(status_payload).dimming_active is True
    status_payload["localTime"] = "12:00:00"
    assert api_module.Status.from_dict(status_payload).dimming_active is False


def test_dimming_active_off_when_disabled(api_module, status_payload):
    status_payload["dimming"]["autoDimmingEnabled"] = False
    status_payload["dimming"]["dimmingEnabled"] = False
    status_payload["localTime"] = "20:00:00"
    assert api_module.Status.from_dict(status_payload).dimming_active is False


async def test_get_status_config_parsing(client, status_payload):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", payload=status_payload)
        status = await client.get_status()

    cfg = status.config
    assert cfg.weather_units == "metric"
    assert cfg.time_zone == "Australia/Brisbane"
    assert cfg.twelve_hour is True
    assert cfg.show_humidity is True
    assert cfg.flip_display is False
    # The masked key should be reported as "configured" without leaking it.
    assert cfg.has_api_key is True


async def test_get_status_keeps_raw(client, status_payload):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", payload=status_payload)
        status = await client.get_status()
    assert status.raw["nextDonationTime"] == "N/A"


async def test_get_status_tolerates_raw_control_chars(client):
    # The firmware embeds a raw form-feed byte (0x0c) as an icon glyph inside
    # JSON strings. That is invalid per the JSON spec and rejected by strict
    # parsers (e.g. orjson, or stdlib json with the default strict=True). The
    # client must parse leniently so polling does not crash.
    # Use 0x10 here (not 0x0c) because the icon byte varies per weather icon;
    # the client must strip any control character, not just form-feed.
    raw_body = (
        '{"id":"esptimecast","mode":"weather_desc","brightness":3,'
        '"weather":{"weatherDescription":"\x10 LIGHT RAIN","icon":"\x10",'
        '"currentTemperature":23}}'
    )
    with aioresponses() as m:
        m.get(
            "http://esptimecast.local/status",
            body=raw_body,
            content_type="application/json",
        )
        status = await client.get_status()
    assert status.mode == "weather_desc"
    assert status.weather.temperature == 23
    assert status.weather.description == "LIGHT RAIN"
    assert status.weather.icon is None  # control-only glyph reduces to nothing


async def test_get_status_tolerates_invalid_utf8(client):
    # The firmware can emit raw non-UTF-8 bytes (e.g. 0xa8) as icon/symbol
    # glyphs inside the JSON. resp.text() would raise UnicodeDecodeError, so the
    # client must decode the raw bytes leniently and still parse.
    raw_bytes = (
        b'{"id":"esptimecast","mode":"weather","brightness":3,'
        b'"weather":{"weatherDescription":"\xa8 CLEAR SKY","icon":"\xa8",'
        b'"currentTemperature":22}}'
    )
    with aioresponses() as m:
        m.get(
            "http://esptimecast.local/status",
            body=raw_bytes,
            content_type="application/json",
        )
        status = await client.get_status()
    assert status.mode == "weather"
    assert status.weather.temperature == 22
    assert status.weather.description == "CLEAR SKY"
    assert status.weather.icon is None


# --- get_config (full /config.json) -----------------------------------------


async def test_get_config_parsing(client, config_payload):
    with aioresponses() as m:
        m.get("http://esptimecast.local/config.json", payload=config_payload)
        cfg = await client.get_config()

    # Settings the /status block did not expose.
    assert cfg.show_day_of_week is False
    assert cfg.colon_blink is True
    assert cfg.show_weather_description is True
    assert cfg.custom_message == ""
    assert cfg.hostname == "esptimecast"
    assert cfg.clock_duration == 10000
    assert cfg.weather_duration == 5000
    # String booleans must be coerced.
    assert cfg.auto_dimming is True
    assert cfg.countdown.enabled is False
    assert cfg.countdown.is_dramatic is True
    # dimming schedule
    assert cfg.dim_start == time(18, 0)
    assert cfg.dim_end == time(8, 0)
    assert cfg.hide_donation_msg is True
    # secrets reported as configured, never leaked
    assert cfg.has_api_key is True


async def test_get_device_data_combines_status_and_config(
    client, status_payload, config_payload
):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", payload=status_payload)
        m.get("http://esptimecast.local/config.json", payload=config_payload)
        data = await client.get_device_data()

    assert data.status.mode == "weather"
    assert data.config.hostname == "esptimecast"


# --- get_version ------------------------------------------------------------


async def test_get_version(client):
    with aioresponses() as m:
        m.get(
            "http://esptimecast.local/get_version",
            payload={"version": "1.6.0", "board": "esp32"},
        )
        info = await client.get_version()
    assert info == {"version": "1.6.0", "board": "esp32"}


# --- commands ---------------------------------------------------------------


async def test_send_action_posts_form(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/action", status=200, body="OK")
        await client.send_action("next_mode")
        m.assert_called_once()
        req = m.requests[("POST", _url("http://esptimecast.local/action"))][0]
        assert req.kwargs["data"] == {"next_mode": ""}


async def test_send_action_with_value(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/action", status=200, body="OK")
        await client.send_action("go_to_mode", "clock")
        req = m.requests[("POST", _url("http://esptimecast.local/action"))][0]
        assert req.kwargs["data"] == {"go_to_mode": "clock"}


async def test_restart_sends_restart_action(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/action", status=200, body="OK")
        await client.restart()
        req = m.requests[("POST", _url("http://esptimecast.local/action"))][0]
        assert req.kwargs["data"] == {"restart": ""}


async def test_save_config_posts_form(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/save", status=200, body="OK")
        await client.save_config(
            {
                "clockDuration": 12000,
                "dimmingEnabled": True,
                "countdownEnabled": False,
                "hostname": "lobby",
                "openWeatherApiKey": None,  # unchanged -> omitted
            }
        )
        req = m.requests[("POST", _url("http://esptimecast.local/save"))][0]
        data = req.kwargs["data"]
        assert data["clockDuration"] == 12000
        # Booleans must be sent as the firmware's "true"/"false" strings.
        assert data["dimmingEnabled"] == "true"
        assert data["countdownEnabled"] == "false"
        assert data["hostname"] == "lobby"
        # None values are dropped (e.g. a masked secret left unchanged).
        assert "openWeatherApiKey" not in data


async def test_send_message_posts_all_params(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/set_custom_message", status=200, body="OK")
        await client.send_message(
            "HELLO",
            speed=80,
            scrolls=3,
            seconds=15,
            big_numbers=True,
            interrupt=False,
        )
        req = m.requests[("POST", _url("http://esptimecast.local/set_custom_message"))][
            0
        ]
        data = req.kwargs["data"]
        assert data["message"] == "HELLO"
        assert data["speed"] == 80
        assert data["scrolltimes"] == 3
        assert data["seconds"] == 15
        assert data["bignumbers"] == 1
        assert data["allowInterrupt"] == 0


async def test_send_message_omits_unset_params(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/set_custom_message", status=200, body="OK")
        await client.send_message("HI")
        req = m.requests[("POST", _url("http://esptimecast.local/set_custom_message"))][
            0
        ]
        assert req.kwargs["data"] == {"message": "HI"}


async def test_set_brightness_posts_value(client):
    with aioresponses() as m:
        m.post(
            "http://esptimecast.local/set_brightness", status=200, body='{"ok":true}'
        )
        await client.set_brightness(7)
        req = m.requests[("POST", _url("http://esptimecast.local/set_brightness"))][0]
        assert req.kwargs["data"] == {"value": 7}


async def test_set_flip_bool_becomes_int(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/set_flip", status=200, body='{"ok":true}')
        await client.set_flip(True)
        req = m.requests[("POST", _url("http://esptimecast.local/set_flip"))][0]
        assert req.kwargs["data"] == {"value": 1}


# --- grouped /status (firmware 1.9.8+) ---------------------------------------


async def test_grouped_status_identity_and_display(client, status_payload_v2):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", payload=status_payload_v2)
        status = await client.get_status()

    assert status.id == "esptimecast"
    assert status.version == "2.2.6"
    assert status.hardware == "MAX7219_FC16"
    assert status.board == "esp32"
    assert status.display_mode == 0
    assert status.mode == "clock"
    assert status.message == ""
    assert status.display_busy is False
    assert status.allow_interrupt is True
    assert status.display_off is False
    assert status.brightness == 15
    assert status.raw == status_payload_v2
    assert "identity" in status.raw


def test_grouped_status_runtime_and_donations(api_module, status_payload_v2):
    status = api_module.Status.from_dict(status_payload_v2)

    assert status.device_runtime == "4758:29:41"
    assert status.session_runtime == 234
    assert status.wifi_signal == -45
    assert status.mdns_url == "esptimecast.local"
    assert status.time_synced is True
    assert status.local_time == "18:38:37"
    assert status.epoch_time == 1798187917
    assert status.hide_donation is True


def test_grouped_status_new_sections(api_module, status_payload_v2):
    status = api_module.Status.from_dict(status_payload_v2)

    assert status.social == api_module.Social(None, None, None, None)
    assert status.buzzer == api_module.Buzzer(False, 255, 7, False)
    assert status.buzzer.configured is False
    assert len(status.alarms) == 4
    assert status.alarms[0] == api_module.Alarm(
        enabled=False,
        time=time(7, 0),
        days=(0, 1, 2, 3, 4, 5, 6),
        snooze_minutes=15,
        brightness=10,
        sound=3,
    )
    assert status.alarm_ringing is False


def test_flat_status_has_empty_new_sections(api_module, status_payload):
    status = api_module.Status.from_dict(status_payload)

    assert status.hide_donation is True
    assert status.social == api_module.Social(None, None, None, None)
    assert status.buzzer is None
    assert status.alarms == ()
    assert status.alarm_ringing is False


def test_non_dict_groups_are_ignored(api_module):
    status = api_module.Status.from_dict(
        {
            "identity": "x",
            "display": [1],
            "runtime": None,
            "donations": 3,
            "sns": "none",
            "buzzer": [],
            "alarm": "off",
            "version": "1.6.0",
        }
    )
    assert status.version == "1.6.0"
    assert status.mode is None
    assert status.buzzer is None
    assert status.alarms == ()
    assert status.social.type is None


def test_single_alarm_shape_is_treated_as_no_alarms(api_module):
    status = api_module.Status.from_dict(
        {"alarm": {"enabled": True, "hour": 7, "minute": 0}}
    )
    assert status.alarms == ()


def test_alarm_days_are_active_indexes(api_module, status_payload_v2):
    status_payload_v2["alarm"]["alarms"][1]["days"] = [
        False,
        True,
        False,
        False,
        False,
        True,
        False,
    ]
    status_payload_v2["alarm"]["ringing"] = True
    status = api_module.Status.from_dict(status_payload_v2)
    assert status.alarms[1].days == (1, 5)
    assert status.alarm_ringing is True


@pytest.mark.parametrize(
    ("pin", "configured"), [(None, False), (255, False), (-1, False), (4, True)]
)
def test_buzzer_configured(api_module, pin, configured):
    assert api_module.Buzzer.from_dict({"pin": pin}).configured is configured


def test_social_values(api_module):
    social = api_module.Social.from_dict(
        {
            "type": "rss",
            "youtubeSubscribers": 1200,
            "instagramFollowers": 34,
            "rssTitle": "\x10 Top\x07 story",
        }
    )
    assert social == api_module.Social("rss", 1200, 34, "Top story")


@pytest.mark.parametrize("absent", [None, "", "null"])
def test_social_absent_values(api_module, absent):
    social = api_module.Social.from_dict(
        {
            "type": "none",
            "youtubeSubscribers": 0,
            "instagramFollowers": 0,
            "rssTitle": absent,
        }
    )
    assert social == api_module.Social(None, None, None, None)


def test_temperature_prefers_full_precision(api_module, status_payload_v2):
    status = api_module.Status.from_dict(status_payload_v2)
    assert status.weather.temperature == 24.8

    status_payload_v2["weather"]["currentTemperatureFull"] = None
    status = api_module.Status.from_dict(status_payload_v2)
    assert status.weather.temperature == 25


def test_description_is_upper_cased(api_module, status_payload_v2):
    status = api_module.Status.from_dict(status_payload_v2)
    assert status.weather.description == "CLEAR SKY"


def test_midnight_sunrise_and_sunset_mean_unavailable(api_module, status_payload):
    for key in ("sunriseHour", "sunriseMinute", "sunsetHour", "sunsetMinute"):
        status_payload["weather"][key] = 0
    weather = api_module.Status.from_dict(status_payload).weather
    assert weather.sunrise is None
    assert weather.sunset is None


def test_glucose_sentinels_become_none(api_module, status_payload_v2):
    ns = api_module.Status.from_dict(status_payload_v2).nightscout
    assert ns.glucose is None
    assert ns.trend is None


@pytest.mark.parametrize(
    ("version", "expected"),
    [("2.2.6", (2, 2, 6)), ("1.6.0", (1, 6, 0)), ("dev", ()), (None, ())],
)
def test_version_tuple(api_module, version, expected):
    status = api_module.Status.from_dict({"version": version})
    assert status.version_tuple == expected


@pytest.mark.parametrize(
    ("sns_type", "active", "expected"),
    [
        ("nightscout", False, True),
        ("nightscout", True, True),
        (None, True, True),
        (None, False, False),
        ("none", True, True),
        ("youtube", True, False),
        ("rss", False, False),
    ],
)
def test_has_nightscout(api_module, sns_type, active, expected):
    data = {"nightscout": {"active": active}}
    if sns_type is not None:
        data["sns"] = {"type": sns_type}
    assert api_module.Status.from_dict(data).has_nightscout is expected


@pytest.mark.parametrize(
    ("local_time", "expected"),
    [("22:00:00", True), ("05:59:00", True), ("06:00:00", False), ("18:38:37", False)],
)
def test_dimming_active_grouped_window(
    api_module, status_payload_v2, local_time, expected
):
    status_payload_v2["runtime"]["localTime"] = local_time
    status = api_module.Status.from_dict(status_payload_v2)
    assert status.dimming_active is expected


# --- firmware 2.x commands ---------------------------------------------------


def _bodies(m, path: str) -> list:
    """Form bodies of every POST to ``path``, in order."""
    requests = m.requests.get(("POST", _url(f"http://esptimecast.local{path}")), [])
    return [r.kwargs["data"] for r in requests]


@pytest.mark.parametrize(
    ("method", "args", "kwargs", "body"),
    [
        ("clear_all_messages", (), {}, {"clear_message_all": ""}),
        ("timer_command", ("pause",), {}, {"timer_pause": ""}),
        ("timer_command", ("resume",), {}, {"timer_resume": ""}),
        ("timer_command", ("stop",), {}, {"timer_stop": ""}),
        ("timer_command", ("restart",), {}, {"timer_restart": ""}),
        ("adjust_timer", (5,), {}, {"timer_add": 5}),
        ("adjust_timer", (-3,), {}, {"timer_sub": 3}),
        ("stopwatch_command", ("start",), {}, {"stopwatch_start": ""}),
        ("stopwatch_command", ("pause",), {}, {"stopwatch_pause": ""}),
        ("stopwatch_command", ("resume",), {}, {"stopwatch_resume": ""}),
        ("stopwatch_command", ("reset",), {}, {"stopwatch_reset": ""}),
        ("stopwatch_command", ("clear",), {}, {"stopwatch_clear": ""}),
        ("pomodoro_command", ("pause",), {}, {"pomodoro_pause": ""}),
        ("pomodoro_command", ("resume",), {}, {"pomodoro_resume": ""}),
        ("pomodoro_command", ("stop",), {}, {"pomodoro_stop": ""}),
        ("pomodoro_command", ("restart",), {}, {"pomodoro_restart": ""}),
        ("start_timer", ("5M",), {}, {"timer": "5M"}),
        ("start_pomodoro", ("25-5-15",), {}, {"pomodoro": "25-5-15"}),
        ("set_buzzer_enabled", (True,), {}, {"buzzer_enable": 1}),
        ("set_buzzer_enabled", (False,), {}, {"buzzer_enable": 0}),
        ("set_buzzer_volume", (7,), {}, {"buzzer_volume": 7}),
        ("stop_buzzer", (), {}, {"buzzer_stop": ""}),
        ("play_sound", (4,), {}, {"play_sound": "4"}),
        ("play_sound", (4,), {"volume": 8}, {"play_sound": "4:8"}),
        ("play_sound", (4,), {"volume": 8, "repeat": True}, {"play_sound": "4:8:1"}),
        ("play_sound", (4,), {"repeat": True}, {"play_sound": "4:0:1"}),
        (
            "play_rtttl",
            ("d=4,o=5,b=100:c,e",),
            {},
            {"buzzer_rtttl": "d=4,o=5,b=100:c,e"},
        ),
        ("stop_alarm", (), {}, {"alarm_stop": ""}),
        ("snooze_alarm", (), {}, {"alarm_snooze": ""}),
        ("set_alarm_enabled", (1, True), {}, {"alarm_enable": 1}),
        ("set_alarm_enabled", (2, False), {}, {"alarm2_enable": 0}),
        ("set_alarm_enabled", (4, True), {}, {"alarm4_enable": 1}),
    ],
)
async def test_command_posts_action(client, method, args, kwargs, body):
    with aioresponses() as m:
        m.post("http://esptimecast.local/action", body="OK", repeat=True)
        await getattr(client, method)(*args, **kwargs)
        assert _bodies(m, "/action") == [body]


async def test_stopwatch_restart_clears_then_starts(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/action", body="OK", repeat=True)
        await client.stopwatch_command("restart")
        assert _bodies(m, "/action") == [
            {"stopwatch_clear": ""},
            {"stopwatch_start": ""},
        ]


async def test_save_alarm_sends_only_given_fields(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/save_alarm", body="OK")
        await client.save_alarm(2, enabled=False)
        assert _bodies(m, "/save_alarm") == [{"alarm1_enabled": 0}]


async def test_save_alarm_all_fields(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/save_alarm", body="OK")
        await client.save_alarm(
            1,
            enabled=True,
            at=time(6, 5),
            days=[1, 5],
            snooze_minutes=10,
            brightness=0,
            sound=2,
        )
        assert _bodies(m, "/save_alarm") == [
            {
                "alarm0_enabled": 1,
                "alarm0_hour": 6,
                "alarm0_minute": 5,
                "alarm0_day0": 0,
                "alarm0_day1": 1,
                "alarm0_day2": 0,
                "alarm0_day3": 0,
                "alarm0_day4": 0,
                "alarm0_day5": 1,
                "alarm0_day6": 0,
                "alarm0_snoozeMinutes": 10,
                "alarm0_brightness": 0,
                "alarm0_sound": 2,
            }
        ]


def _alarm(api_module, *, enabled=True, at=time(7, 5), days=(1, 5)):
    return api_module.Alarm(
        enabled=enabled,
        time=at,
        days=days,
        snooze_minutes=15,
        brightness=10,
        sound=3,
    )


async def test_set_alarm_sound_uses_alarm_set(client, api_module):
    with aioresponses() as m:
        m.post("http://esptimecast.local/action", body="OK", repeat=True)
        await client.set_alarm_sound(1, _alarm(api_module), 5)
        assert _bodies(m, "/action") == [{"alarm_set": "07:05:15:5"}]


async def test_set_alarm_sound_restores_disabled_state(client, api_module):
    alarm = _alarm(api_module, enabled=False, days=())
    with aioresponses() as m:
        m.post("http://esptimecast.local/action", body="OK", repeat=True)
        await client.set_alarm_sound(3, alarm, 12)
        assert _bodies(m, "/action") == [
            {"alarm3_set": "07:05:-:12"},
            {"alarm3_enable": 0},
        ]


async def test_set_alarm_sound_low_id_uses_save_alarm(client, api_module):
    with aioresponses() as m:
        m.post("http://esptimecast.local/save_alarm", body="OK")
        await client.set_alarm_sound(2, _alarm(api_module, enabled=False), 1)
        assert _bodies(m, "/save_alarm") == [{"alarm1_sound": 1}]
        assert _bodies(m, "/action") == []


async def test_set_alarm_sound_without_time_raises(client, api_module):
    with pytest.raises(ValueError):
        await client.set_alarm_sound(1, _alarm(api_module, at=None), 5)


@pytest.mark.parametrize("number", [0, 5])
async def test_alarm_number_out_of_range_raises(client, api_module, number):
    with aioresponses() as m:
        with pytest.raises(ValueError):
            await client.set_alarm_enabled(number, True)
        with pytest.raises(ValueError):
            await client.save_alarm(number, enabled=True)
        with pytest.raises(ValueError):
            await client.set_alarm_sound(number, _alarm(api_module), 5)
        assert not m.requests


async def test_adjust_timer_zero_raises(client):
    with pytest.raises(ValueError):
        await client.adjust_timer(0)


@pytest.mark.parametrize(
    "method", ["timer_command", "stopwatch_command", "pomodoro_command"]
)
async def test_unknown_command_raises(client, method):
    # The firmware answers 200 to unknown actions, so a typo would be silent.
    with pytest.raises(ValueError):
        await getattr(client, method)("bogus")


async def test_send_message_with_sound(client):
    with aioresponses() as m:
        m.post("http://esptimecast.local/set_custom_message", body="OK")
        await client.send_message("HI", sound=2)
        assert _bodies(m, "/set_custom_message") == [{"message": "HI", "play_sound": 2}]


# --- error handling ---------------------------------------------------------


async def test_busy_409_raises_busy_error(client, api_module):
    with aioresponses() as m:
        m.post("http://esptimecast.local/set_custom_message", status=409, body="busy")
        with pytest.raises(api_module.ESPTimeCastBusyError):
            await client.send_message("HELLO")


async def test_server_error_raises_generic_error(client, api_module):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", status=500, body="boom")
        with pytest.raises(api_module.ESPTimeCastError):
            await client.get_status()


async def test_connection_error_raises_connection_error(client, api_module):
    with aioresponses() as m:
        m.get(
            "http://esptimecast.local/status",
            exception=aiohttp.ClientConnectionError("nope"),
        )
        with pytest.raises(api_module.ESPTimeCastConnectionError):
            await client.get_status()


async def test_timeout_raises_timeout_error(client, api_module):
    with aioresponses() as m:
        m.get("http://esptimecast.local/status", exception=TimeoutError())
        with pytest.raises(api_module.ESPTimeCastTimeoutError):
            await client.get_status()


def _url(raw: str):
    """aioresponses keys its request registry by yarl.URL."""
    from yarl import URL

    return URL(raw)


# --- review fixes -----------------------------------------------------------


def test_status_ip_address(api_module, status_payload, status_payload_v2):
    assert api_module.Status.from_dict(status_payload_v2).ip_address == "192.0.2.10"
    # Not reported before firmware 2.0.2.
    assert api_module.Status.from_dict(status_payload).ip_address is None
    assert api_module.Status.from_dict({"debug": None}).ip_address is None


def test_normalise_host(api_module):
    assert api_module.normalise_host(" HTTP://clock.local/ ") == "clock.local"


async def test_set_alarm_sound_retries_disable(client, api_module):
    url = "http://esptimecast.local/action"
    with aioresponses() as m:
        m.post(url, body="OK")
        m.post(url, status=409, body="busy")
        m.post(url, body="OK")
        await client.set_alarm_sound(3, _alarm(api_module, enabled=False), 12)
        assert [list(b) for b in _bodies(m, "/action")] == [
            ["alarm3_set"],
            ["alarm3_enable"],
            ["alarm3_enable"],
        ]


async def test_set_alarm_sound_reports_alarm_left_on(client, api_module):
    url = "http://esptimecast.local/action"
    with aioresponses() as m:
        m.post(url, body="OK")
        m.post(url, status=409, body="busy", repeat=True)
        with pytest.raises(api_module.ESPTimeCastError, match="may now be on") as err:
            await client.set_alarm_sound(3, _alarm(api_module, enabled=False), 12)
        assert isinstance(err.value.__cause__, api_module.ESPTimeCastBusyError)
        assert len(_bodies(m, "/action")) == 3
