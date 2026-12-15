"""Config flow tests."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

from custom_components.samsungtv_local.client import (
    SamsungTVAuthError,
    SamsungTVConnectionError,
)
from custom_components.samsungtv_local.const import CONF_APPS, CONF_CUSTOM_APPS, DOMAIN

from .conftest import DEVICE_INFO, HOST, MAC, TOKEN

FLOW = "custom_components.samsungtv_local.config_flow"

pytestmark = pytest.mark.usefixtures("mock_setup_entry")


@pytest.fixture
def mock_info():
    with patch(
        f"{FLOW}.async_get_device_info", AsyncMock(return_value=DEVICE_INFO)
    ) as m:
        yield m


@pytest.fixture
def mock_pair():
    with patch(f"{FLOW}.async_pair", AsyncMock(return_value=TOKEN)) as m:
        yield m


async def test_user_flow(hass: HomeAssistant, mock_info, mock_pair) -> None:
    """Happy path: host, then pairing."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": HOST}
    )
    assert result["step_id"] == "pair"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Stue"
    assert result["result"].unique_id == MAC
    assert result["data"] == {
        "host": HOST,
        "token": TOKEN,
        "mac": MAC,
        "name": "Stue",
        "model": "QE55Q80B",
    }


async def test_user_cannot_connect_then_recover(
    hass: HomeAssistant, mock_info, mock_pair
) -> None:
    """Errors are shown and the user can retry."""
    mock_info.side_effect = SamsungTVConnectionError
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": HOST}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    mock_info.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": HOST}
    )
    assert result["step_id"] == "pair"


@pytest.mark.parametrize(
    ("error", "key"),
    [(SamsungTVAuthError, "auth_denied"), (SamsungTVConnectionError, "cannot_connect")],
)
async def test_pair_errors(
    hass: HomeAssistant, mock_info, mock_pair, error, key
) -> None:
    """Pairing errors are shown and the user can retry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": HOST}
    )
    mock_pair.side_effect = error
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": key}
    mock_pair.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_already_configured_updates_host(
    hass: HomeAssistant, mock_entry, mock_info
) -> None:
    """A known TV at a new address updates the entry."""
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "192.168.1.99"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_entry.data["host"] == "192.168.1.99"


async def test_ssdp_flow(hass: HomeAssistant, mock_info, mock_pair) -> None:
    """SSDP discovery leads to confirm and pairing."""
    info = SsdpServiceInfo(
        ssdp_usn="uuid:abc",
        ssdp_st="urn:samsung.com:device:RemoteControlReceiver:1",
        ssdp_location=f"http://{HOST}:7676/rcr/",
        upnp={},
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_SSDP}, data=info
    )
    assert result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "pair"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_dhcp_not_a_tv(hass: HomeAssistant, mock_info) -> None:
    """A tizen hostname that does not answer the REST API is ignored."""
    mock_info.side_effect = SamsungTVConnectionError
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip=HOST, hostname="tizen", macaddress="aabbccddeeff"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_dhcp_known_updates_host(
    hass: HomeAssistant, mock_entry, mock_info
) -> None:
    """DHCP updates the host of a known TV."""
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(
            ip="192.168.1.77", hostname="tizen", macaddress="aabbccddeeff"
        ),
    )
    assert result["reason"] == "already_configured"
    assert mock_entry.data["host"] == "192.168.1.77"


async def test_reauth(hass: HomeAssistant, mock_entry, mock_pair) -> None:
    """Re-pairing stores the new token."""
    mock_entry.add_to_hass(hass)
    mock_pair.return_value = "999"
    result = await mock_entry.start_reauth_flow(hass)
    assert result["step_id"] == "pair"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["reason"] == "reauth_successful"
    assert mock_entry.data["token"] == "999"


async def test_reconfigure(hass: HomeAssistant, mock_entry, mock_info) -> None:
    """Reconfigure changes the host."""
    mock_entry.add_to_hass(hass)
    result = await mock_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "192.168.1.60"}
    )
    assert result["reason"] == "reconfigure_successful"
    assert mock_entry.data["host"] == "192.168.1.60"


async def test_reconfigure_wrong_device(
    hass: HomeAssistant, mock_entry, mock_info
) -> None:
    """Reconfigure refuses another TV."""
    mock_entry.add_to_hass(hass)
    other = {
        **DEVICE_INFO,
        "device": {**DEVICE_INFO["device"], "wifiMac": "11:22:33:44:55:66"},
    }
    mock_info.return_value = other
    result = await mock_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "192.168.1.60"}
    )
    assert result["reason"] == "wrong_device"


async def test_options(hass: HomeAssistant, mock_entry) -> None:
    """Options store apps."""
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_APPS: ["Spotify"], CONF_CUSTOM_APPS: "Min app: 123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {
        CONF_APPS: ["Spotify"],
        CONF_CUSTOM_APPS: "Min app: 123",
    }


def test_clean_name() -> None:
    """HTML-encoded names from the TV are decoded."""
    from custom_components.samsungtv_local.config_flow import _clean_name

    assert _clean_name("[TV] Kristoffer&amp;apos;s Beauty") == "Kristoffer's Beauty"
    assert _clean_name("") == "Samsung TV"
