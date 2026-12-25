"""Tests for the ESPTimeCast config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.esptimecast.api import ESPTimeCastConnectionError
from custom_components.esptimecast.const import CONF_HOST, DOMAIN


def _zeroconf_info(hostname: str = "esptimecast.local.") -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address="192.168.1.50",
        ip_addresses=[],
        hostname=hostname,
        name="esptimecast._http._tcp.local.",
        port=80,
        type="_http._tcp.local.",
        properties={},
    )


async def test_user_flow_success(hass: HomeAssistant, mock_client) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "esptimecast.local"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "esptimecast.local"
    assert result["data"] == {CONF_HOST: "esptimecast.local"}
    assert result["result"].unique_id == "esptimecast.local"


async def test_user_flow_cannot_connect(hass: HomeAssistant) -> None:
    with patch(
        "custom_components.esptimecast.api.ESPTimeCastClient.get_status",
        new=AsyncMock(side_effect=ESPTimeCastConnectionError("nope")),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "bad.local"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_duplicate_aborts(
    hass: HomeAssistant, mock_client, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "esptimecast.local"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_flow_success(hass: HomeAssistant, mock_client) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf_info()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: "192.168.1.50"}
    assert result["result"].unique_id == "esptimecast.local"


async def test_zeroconf_ignores_non_esptimecast(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=_zeroconf_info(hostname="some-printer.local."),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_esptimecast"


def _legacy_entry(host: str) -> MockConfigEntry:
    # The previous release could not read the grouped 2.x payload, so it used
    # the host as the unique ID.
    return MockConfigEntry(domain=DOMAIN, unique_id=host, data={CONF_HOST: host})


async def test_user_flow_aborts_on_legacy_entry_with_same_host(
    hass: HomeAssistant, mock_client
) -> None:
    _legacy_entry("192.168.1.50").add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.50"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize("stored", ["192.168.1.50", "esptimecast.local"])
async def test_zeroconf_aborts_on_legacy_entry(
    hass: HomeAssistant, mock_client, stored
) -> None:
    _legacy_entry(stored).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_unique_id_match_still_updates_host(
    hass: HomeAssistant, mock_client, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert mock_config_entry.data[CONF_HOST] == "192.168.1.50"


async def _user_flow(hass: HomeAssistant, host: str):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host}
    )


async def test_same_ip_on_normal_entry_does_not_block(
    hass: HomeAssistant, mock_client
) -> None:
    # Another clock that has since lost this address to the new one.
    MockConfigEntry(
        domain=DOMAIN, unique_id="kitchen.local", data={CONF_HOST: "192.168.1.50"}
    ).add_to_hass(hass)
    result = await _user_flow(hass, "192.168.1.50")
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("stored", "entered"),
    [
        ("HTTP://Clock.Local./", "clock.local"),
        ("clock.local", "http://CLOCK.local/"),
        # Only the device's own report links these (mdns name and debug.ip).
        ("esptimecast.local", "192.168.1.9"),
        ("192.0.2.10", "clock.local"),
    ],
)
async def test_legacy_entry_matched_by_any_device_address(
    hass: HomeAssistant, mock_client_v2, stored, entered
) -> None:
    MockConfigEntry(
        domain=DOMAIN, unique_id=stored.lower(), data={CONF_HOST: stored}
    ).add_to_hass(hass)
    result = await _user_flow(hass, entered)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_legacy_entry_matched_by_device_ip(
    hass: HomeAssistant, mock_client_v2
) -> None:
    _legacy_entry("192.0.2.10").add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
