"""Constants for the ESPTimeCast integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "esptimecast"

# Config entry data keys
CONF_HOST: Final = "host"

# Default polling interval. The /status payload is ~1.5 KB and cheap to fetch.
DEFAULT_SCAN_INTERVAL: Final = timedelta(seconds=30)

# Default networking
DEFAULT_PORT: Final = 80
DEFAULT_TIMEOUT: Final = 10.0

# Manufacturer / model strings for the device registry.
MANUFACTURER: Final = "mfactory-osaka"
MODEL: Final = "ESPTimeCast"

# Zeroconf service type advertised by the firmware (MDNS.addService("http", "tcp", 80)).
ZEROCONF_SERVICE_TYPE: Final = "_http._tcp.local."

# Languages supported by the firmware web UI (code -> English name).
LANGUAGES: Final[dict[str, str]] = {
    "af": "Afrikaans",
    "hr": "Croatian",
    "cz": "Czech",
    "da": "Danish",
    "nl": "Dutch",
    "en": "English",
    "eo": "Esperanto",
    "et": "Estonian",
    "fi": "Finnish",
    "fr": "French",
    "de": "German",
    "hu": "Hungarian",
    "it": "Italian",
    "ga": "Irish",
    "ja": "Japanese",
    "lv": "Latvian",
    "lt": "Lithuanian",
    "no": "Norwegian",
    "pl": "Polish",
    "pt": "Portuguese",
    "ro": "Romanian",
    "ru": "Russian",
    "sr": "Serbian",
    "sk": "Slovak",
    "sl": "Slovenian",
    "es": "Spanish",
    "sv": "Swedish",
    "sw": "Swahili",
    "tr": "Turkish",
}

# Weather unit options.
UNITS: Final = ["metric", "imperial"]
