# ESPTimeCast for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)

A Home Assistant integration for [**ESPTimeCast**](https://github.com/mfactory-osaka/ESPTimeCast),
the WiFi LED-matrix clock & weather display for ESP32 / ESP8266.

It polls the device's local HTTP API (no cloud, no auth) and exposes its state and
controls as native Home Assistant entities, plus services for messages and timers.

> **Status:** early development. See [CLAUDE.md](CLAUDE.md) for architecture.

## Features

- **Local polling** of `GET /status` (live state) and `GET /config.json`
  (full settings), default every 30 s.
- **Zeroconf discovery** — devices on your network are offered automatically.
- Entities:
  - **Light:** the display — on/off plus a brightness slider (0–15 on the
    device), mirroring the web UI's single Brightness control.
  - **Text:** custom message — type to scroll a message on the display, clear
    to remove it (mirrors the web UI's Custom Message box).
  - **Sensors:** temperature, humidity, weather description, sunrise, sunset,
    countdown remaining; signal strength and uptime (diagnostic); glucose (when
    Nightscout is configured); YouTube subscribers, Instagram followers or RSS
    title (when the device is set up for one of them).
  - **Binary sensors:** time synced, dimming active — reflects whether the
    display is *currently* dimmed (auto sunset→sunrise or the scheduled window),
    not just whether dimming is enabled — and glucose outdated (when Nightscout
    is configured), all diagnostic; alarm ringing.
  - **Switches:** flip, 12-hour, show day-of-week, show date, show humidity,
    animated seconds, show weather description, quiet mode during dimming, hide
    donation message.
  - **Buttons:** restart, next/previous mode, clear message, clear all messages
    (firmware 1.9.5+).
  - **Alarms** (firmware 2.1.0+): an on/off switch and a time for each of the
    four alarms, plus stop and snooze buttons.
  - **Buzzer** (when a buzzer pin is set on the device): on/off switch, volume,
    and a stop button. *Stop buzzer* also dismisses a ringing alarm.
- **Services:** see [Services](#services).

Alarm, buzzer and social entities appear only when the device reports those
features. After you upgrade the firmware or change them on the device, reload
the integration to pick them up. State is polled, so *alarm ringing* can lag the
device by up to 30 s.

Switch changes apply instantly and are **persisted to the device automatically**
(no reboot), so they survive a power cycle. A few toggles (day-of-week, animated
seconds, weather description) can't be read back from the running device, so
they reflect the last saved value.

### Services

| Service | Purpose |
|---|---|
| `send_message` | Show a message, with speed, scrolls, auto-clear, large font, protection and an optional sound (buzzer and firmware 2.2.2+) |
| `clear_message` | Clear the temporary message |
| `start_timer`, `adjust_timer`, `control_timer` | Start a timer; add or subtract minutes (firmware 2.2.2+); pause, resume, stop or restart it |
| `control_stopwatch` | Start, pause, resume, restart, reset or clear the stopwatch. Reset and clear need firmware 1.9.1+. Clear also ends a countdown timer or Pomodoro |
| `start_pomodoro`, `control_pomodoro` | Start a Pomodoro session with custom durations; pause, resume, stop or restart it |
| `set_alarm` | Set an alarm's time, days, sound, brightness, snooze or enabled state (firmware 2.1.0+). Fields you leave out keep their value |
| `play_sound` | Play a built-in or uploaded sound, or an RTTTL melody. Needs a buzzer; RTTTL and sounds above 3 need firmware 2.2.0+. Refused while an alarm rings, as is a message with a sound |

```yaml
action: esptimecast.set_alarm
data:
  device_id: <your device>
  alarm: 1
  time: "07:30:00"
  days: [mon, tue, wed, thu, fri]
  enabled: true
```

The device refuses new messages while a protected message, a timer or an alarm
is active, or during quiet mode; `send_message` then fails with an error. It
ignores timer commands in some of these states without reporting it.

### Configure dialog

Persistent settings are in the integration's **Configure** dialog (Settings →
Devices & Services → ESPTimeCast → Configure); saving them reboots the device
(~10–20s): **language, units**, time zone, clock/weather durations, NTP servers,
hostname, OpenWeather API key & location, the dimming schedule, and the
**countdown** (enabled, date, time, label, dramatic). Wi-Fi credentials are
intentionally not configurable here — changing them would move the device off
your network; use the device's own web UI for Wi-Fi.

## Installation (HACS)

1. HACS → ⋮ → **Custom repositories**.
2. Add `https://github.com/strepto42/homeassistant-esptimecast`, category **Integration**.
3. Install **ESPTimeCast**, then restart Home Assistant.

### Manual

Copy `custom_components/esptimecast/` into your Home Assistant `config/custom_components/`
directory and restart.

## Configuration

**Settings → Devices & Services → Add Integration → ESPTimeCast.**

A discovered device can be added in one click; otherwise enter its host
(e.g. `esptimecast.local` or its IP address). No API key or password is required —
the device API is unauthenticated on the local network.

## Compatibility

- Home Assistant **2026.5** or newer.
- ESPTimeCast firmware **1.6.0 to 2.2.6** (ESP32 and ESP8266). Firmware 1.9.8
  and later needs this version of the integration or newer, because it changed
  the layout of `/status`.

## Development

```bash
python -m venv .venv
source .venv/bin/activate            # .venv\Scripts\activate on Windows
pip install -e ".[test,dev]"         # client tests + lint
pytest tests/test_api.py             # API client suite (runs on any OS)
pip install -e ".[test-ha]"          # HA integration tests (Linux/macOS/WSL/CI)
pytest tests
```

## License

MIT. ESPTimeCast firmware © mfactory-osaka.
