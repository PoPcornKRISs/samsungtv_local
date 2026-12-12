"""Fixtures for Samsung TV Local tests."""

from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsungtv_local.const import CONF_APPS, DOMAIN

HOST = "192.168.1.50"
MAC = "aa:bb:cc:dd:ee:ff"
TOKEN = "123456"

DEVICE_INFO = {
    "id": "uuid:abc",
    "name": "[TV] Stue",
    "device": {
        "id": "uuid:abc",
        "name": "[TV] Stue",
        "modelName": "QE55Q80B",
        "wifiMac": "AA:BB:CC:DD:EE:FF",
        "PowerState": "on",
        "FrameTVSupport": "false",
        "OS": "Tizen",
    },
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations."""
    return


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    """A configured TV."""
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=MAC,
        title="Stue",
        data={
            "host": HOST,
            "token": TOKEN,
            "mac": MAC,
            "name": "Stue",
            "model": "QE55Q80B",
        },
        options={CONF_APPS: ["Netflix", "YouTube"]},
    )


@pytest.fixture
def mock_client() -> Generator[MagicMock]:
    """Patch the client used by the integration."""
    with patch(
        "custom_components.samsungtv_local.SamsungTVClient", autospec=True
    ) as cls:
        client = cls.return_value
        client.host = HOST
        client.mac = MAC
        client.installed_apps = {}
        client.upnp_supported = True
        client.async_device_info = AsyncMock(return_value=DEVICE_INFO)
        client.async_get_volume = AsyncMock(return_value=(0.25, False))
        client.async_app_visible = AsyncMock(
            side_effect=lambda app_id: app_id == "3201907018807"
        )
        yield client


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Skip setting up the entry in config flow tests."""
    with patch(
        "custom_components.samsungtv_local.async_setup_entry", return_value=True
    ) as mock:
        yield mock
