"""Tests for the TV client."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from samsungtvws.exceptions import UnauthorizedError
from websockets.exceptions import ConnectionClosedError

from custom_components.samsungtv_local.client import (
    SamsungTVAuthError,
    SamsungTVClient,
    SamsungTVConnectionError,
    async_get_device_info,
    async_pair,
    build_magic_packet,
    normalize_key,
)
from custom_components.samsungtv_local.coordinator import parse_custom_apps


def test_normalize_key() -> None:
    assert normalize_key("home") == "KEY_HOME"
    assert normalize_key(" KEY_VOLUP ") == "KEY_VOLUP"


def test_magic_packet() -> None:
    packet = build_magic_packet("aa:bb:cc:dd:ee:ff")
    assert len(packet) == 102
    assert packet[:6] == b"\xff" * 6
    assert packet[6:12] == bytes.fromhex("aabbccddeeff")
    with pytest.raises(ValueError):
        build_magic_packet("nope")


def test_parse_custom_apps() -> None:
    assert parse_custom_apps("A: 1\nbad line\n B : 2 \n:3") == {"A": "1", "B": "2"}
    assert parse_custom_apps(None) == {}


HOST = "192.168.1.50"
UPNP_URL = f"http://{HOST}:9197/upnp/control/RenderingControl1"


async def test_device_info(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(
        f"http://{HOST}:8001/api/v2/", json={"device": {"PowerState": "on"}}
    )
    info = await async_get_device_info(async_get_clientsession(hass), HOST)
    assert info["device"]["PowerState"] == "on"


async def test_device_info_unreachable(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"http://{HOST}:8001/api/v2/", exc=TimeoutError)
    with pytest.raises(SamsungTVConnectionError):
        await async_get_device_info(async_get_clientsession(hass), HOST)
    client = SamsungTVClient(async_get_clientsession(hass), HOST, None)
    assert await client.async_device_info() is None


async def test_app_visible(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(
        f"http://{HOST}:8001/api/v2/applications/111",
        json={"id": "111", "running": True, "visible": True},
    )
    aioclient_mock.get(
        f"http://{HOST}:8001/api/v2/applications/222", status=404, text="{}"
    )
    client = SamsungTVClient(async_get_clientsession(hass), HOST, None)
    assert await client.async_app_visible("111") is True
    assert await client.async_app_visible("222") is False


async def test_upnp_volume(hass: HomeAssistant, aioclient_mock) -> None:
    client = SamsungTVClient(async_get_clientsession(hass), HOST, None)
    aioclient_mock.post(
        UPNP_URL,
        text="<s:Envelope><CurrentVolume>17</CurrentVolume><CurrentMute>1</CurrentMute></s:Envelope>",
    )
    assert await client.async_get_volume() == (0.17, True)
    assert client.upnp_supported is True
    await client.async_set_volume(0.5)
    body = aioclient_mock.mock_calls[-1][2]
    assert "<DesiredVolume>50</DesiredVolume>" in body


async def test_upnp_missing(hass: HomeAssistant, aioclient_mock) -> None:
    client = SamsungTVClient(async_get_clientsession(hass), HOST, None)
    aioclient_mock.post(UPNP_URL, status=500, text="")
    for _ in range(3):
        assert await client.async_get_volume() is None
    assert client.upnp_supported is False
    calls = aioclient_mock.call_count
    assert await client.async_get_volume() is None
    assert aioclient_mock.call_count == calls


REMOTE = "custom_components.samsungtv_local.client.SamsungTVWSAsyncRemote"


def _fake_remote(token="tok"):
    remote = MagicMock()
    remote.token = token
    remote.is_alive.return_value = True
    remote.start_listening = AsyncMock()
    remote.send_commands = AsyncMock()
    remote.open = AsyncMock()
    remote.close = AsyncMock()
    return remote


async def test_send_reconnects_once(hass: HomeAssistant) -> None:
    first, second = _fake_remote(), _fake_remote()
    first.send_commands.side_effect = ConnectionClosedError(None, None)
    with patch(REMOTE, side_effect=[first, second]):
        client = SamsungTVClient(async_get_clientsession(hass), HOST, "tok")
        await client.async_send_keys(["home"])
    second.send_commands.assert_awaited_once()
    assert second.send_commands.call_args[0][0][0].params["DataOfCmd"] == "KEY_HOME"


async def test_new_token_is_reported(hass: HomeAssistant) -> None:
    with patch(REMOTE, return_value=_fake_remote("new")):
        client = SamsungTVClient(async_get_clientsession(hass), HOST, "old")
        seen = []
        client.on_token_changed = seen.append
        await client.async_send_keys(["KEY_MUTE"])
    assert seen == ["new"]


async def test_send_unauthorized(hass: HomeAssistant) -> None:
    remote = _fake_remote()
    remote.start_listening.side_effect = UnauthorizedError("denied")
    with patch(REMOTE, return_value=remote):
        client = SamsungTVClient(async_get_clientsession(hass), HOST, None)
        with pytest.raises(SamsungTVAuthError):
            await client.async_send_keys(["KEY_MUTE"])


async def test_pair() -> None:
    remote = _fake_remote("abc")
    with patch(REMOTE, return_value=remote):
        assert await async_pair(HOST) == "abc"
    remote.close.assert_awaited_once()
    remote.open.side_effect = UnauthorizedError("denied")
    with patch(REMOTE, return_value=remote), pytest.raises(SamsungTVAuthError):
        await async_pair(HOST)
    remote.open.side_effect = OSError
    with patch(REMOTE, return_value=remote), pytest.raises(SamsungTVConnectionError):
        await async_pair(HOST)


def test_installed_apps_event() -> None:
    client = SamsungTVClient(MagicMock(), HOST, None)
    seen = []
    client.on_apps_changed = seen.append
    client._on_event(
        "ed.installedApp.get",
        {
            "event": "ed.installedApp.get",
            "data": {
                "data": [
                    {"name": "B", "appId": "2", "app_type": 2, "icon": ""},
                    {"name": "A", "appId": "1", "app_type": 2, "icon": ""},
                ]
            },
        },
    )
    assert list(client.installed_apps) == ["A", "B"]
    assert seen == [{"A": "1", "B": "2"}]


def test_bad_event_is_ignored() -> None:
    client = SamsungTVClient(MagicMock(), HOST, None)
    client._on_event("ed.installedApp.get", {"data": None})
    assert client.installed_apps == {}
