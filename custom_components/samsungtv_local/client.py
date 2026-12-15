"""Local client for Samsung Tizen TVs (WebSocket, REST, UPnP and Wake-on-LAN).

This module does not depend on Home Assistant so it can be tested and reused
on its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import socket
from collections.abc import Callable
from html import escape
from typing import Any

import aiohttp
from samsungtvws.async_remote import SamsungTVWSAsyncRemote
from samsungtvws.async_rest import SamsungTVAsyncRest
from samsungtvws.command import SamsungTVCommand, SamsungTVSleepCommand
from samsungtvws.event import ED_INSTALLED_APP_EVENT, parse_installed_app
from samsungtvws.exceptions import (
    ConnectionFailure,
    HttpApiError,
    ResponseError,
    UnauthorizedError,
)
from samsungtvws.remote import (
    ChannelEmitCommand,
    SendInputEnd,
    SendInputString,
    SendRemoteKey,
)
from websockets.exceptions import ConnectionClosed, WebSocketException

from .const import (
    BROWSER_APP_ID,
    CLIENT_NAME,
    LOGGER,
    REST_PORT,
    TIMEOUT_PAIRING,
    TIMEOUT_REST,
    TIMEOUT_WS,
    UPNP_MAX_FAILURES,
    UPNP_PORT,
    WS_PORT,
)

_WS_ERRORS = (
    ConnectionFailure,
    WebSocketException,
    OSError,
    TimeoutError,
)
_REST_ERRORS = (
    HttpApiError,
    ResponseError,
    aiohttp.ClientError,
    TimeoutError,
    ValueError,
)

_UPNP_SERVICE = "urn:schemas-upnp-org:service:RenderingControl:1"
_UPNP_PATH = "/upnp/control/RenderingControl1"


class SamsungTVError(Exception):
    """Base error for the client."""


class SamsungTVConnectionError(SamsungTVError):
    """The TV could not be reached."""


class SamsungTVAuthError(SamsungTVError):
    """The TV refused the connection (token missing, denied or revoked)."""


def normalize_key(key: str) -> str:
    """Turn 'volup' or 'KEY_VOLUP' into 'KEY_VOLUP'."""
    key = key.strip().upper()
    return key if key.startswith("KEY_") else f"KEY_{key}"


def build_magic_packet(mac: str) -> bytes:
    """Build a Wake-on-LAN magic packet."""
    clean = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(clean) != 12:
        raise ValueError(f"Invalid MAC address: {mac}")
    return b"\xff" * 6 + bytes.fromhex(clean) * 16


def send_magic_packet(mac: str, broadcast: str = "255.255.255.255") -> None:
    """Send a Wake-on-LAN packet (blocking, run in an executor)."""
    packet = build_magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(3):
            sock.sendto(packet, (broadcast, 9))


async def async_get_device_info(
    session: aiohttp.ClientSession, host: str
) -> dict[str, Any]:
    """Read device info from the REST API. Works without pairing."""
    rest = SamsungTVAsyncRest(
        host, session=session, port=REST_PORT, timeout=TIMEOUT_REST
    )
    try:
        info = await rest.rest_device_info()
    except _REST_ERRORS as err:
        raise SamsungTVConnectionError(str(err)) from err
    if not isinstance(info, dict) or "device" not in info:
        raise SamsungTVConnectionError("Unexpected response from TV")
    return info


async def async_pair(host: str) -> str | None:
    """Open the remote channel so the TV shows the allow prompt; return the token."""
    remote = SamsungTVWSAsyncRemote(
        host, port=WS_PORT, timeout=TIMEOUT_PAIRING, name=CLIENT_NAME
    )
    try:
        await remote.open()
    except UnauthorizedError as err:
        raise SamsungTVAuthError(str(err)) from err
    except _WS_ERRORS as err:
        raise SamsungTVConnectionError(str(err)) from err
    finally:
        with contextlib.suppress(*_WS_ERRORS, ConnectionClosed):
            await remote.close()
    return remote.token


class SamsungTVClient:
    """Keeps one remote connection to a TV and exposes the actions we need."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        token: str | None,
        mac: str | None = None,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self.host = host
        self.token = token
        self.mac = mac
        self._rest = SamsungTVAsyncRest(
            host, session=session, port=REST_PORT, timeout=TIMEOUT_REST
        )
        self._remote: SamsungTVWSAsyncRemote | None = None
        self._lock = asyncio.Lock()
        self.installed_apps: dict[str, str] = {}
        self.upnp_supported: bool | None = None
        self._upnp_failures = 0
        self.on_token_changed: Callable[[str], None] | None = None
        self.on_apps_changed: Callable[[dict[str, str]], None] | None = None

    # ---- REST -------------------------------------------------------------

    async def async_device_info(self) -> dict[str, Any] | None:
        """Return device info, or None if the TV does not answer."""
        try:
            info = await self._rest.rest_device_info()
        except _REST_ERRORS as err:
            LOGGER.debug("REST device info from %s failed: %r", self.host, err)
            return None
        return info if isinstance(info, dict) else None

    async def async_app_visible(self, app_id: str) -> bool:
        """Return True if the app is running in the foreground."""
        try:
            status = await self._rest.rest_app_status(app_id)
        except _REST_ERRORS:
            return False
        return bool(status.get("visible")) if isinstance(status, dict) else False

    # ---- WebSocket ----------------------------------------------------------

    async def _async_get_remote(self) -> SamsungTVWSAsyncRemote:
        """Return a live remote connection, creating it if needed."""
        if self._remote is not None and self._remote.is_alive():
            return self._remote
        remote = SamsungTVWSAsyncRemote(
            self.host,
            port=WS_PORT,
            token=self.token,
            timeout=TIMEOUT_WS,
            name=CLIENT_NAME,
        )
        try:
            await remote.start_listening(self._on_event)
        except UnauthorizedError as err:
            raise SamsungTVAuthError(str(err)) from err
        except _WS_ERRORS as err:
            raise SamsungTVConnectionError(str(err)) from err
        if remote.token and remote.token != self.token:
            LOGGER.debug("TV %s issued a new token", self.host)
            self.token = remote.token
            if self.on_token_changed:
                self.on_token_changed(remote.token)
        self._remote = remote
        return remote

    def _on_event(self, event: str, response: Any) -> None:
        """Handle unsolicited events from the TV."""
        if event == ED_INSTALLED_APP_EVENT:
            try:
                apps = {
                    app["name"]: app["appId"]
                    for app in parse_installed_app(response)
                    if app.get("name") and app.get("appId")
                }
            except (AssertionError, AttributeError, KeyError, TypeError) as err:
                LOGGER.debug("Unexpected app list from %s: %r", self.host, err)
                return
            self.installed_apps = dict(sorted(apps.items()))
            if self.on_apps_changed:
                self.on_apps_changed(self.installed_apps)

    async def async_send_commands(
        self, commands: list[SamsungTVCommand], key_press_delay: float = 0.3
    ) -> None:
        """Send commands, reconnecting once if the connection dropped."""
        async with self._lock:
            for attempt in (1, 2):
                remote = await self._async_get_remote()
                try:
                    await remote.send_commands(commands, key_press_delay)
                except (ConnectionClosed, *_WS_ERRORS) as err:
                    LOGGER.debug(
                        "Send to %s failed (attempt %s): %r", self.host, attempt, err
                    )
                    await self._async_drop_remote()
                    if attempt == 2:
                        raise SamsungTVConnectionError(str(err)) from err
                else:
                    return

    async def async_send_keys(
        self, keys: list[str], delay: float = 0.3, hold: float = 0
    ) -> None:
        """Click (or hold) remote keys."""
        commands: list[SamsungTVCommand] = []
        for key in keys:
            key = normalize_key(key)
            if hold > 0:
                commands += [
                    SendRemoteKey.press(key),
                    SamsungTVSleepCommand(hold),
                    SendRemoteKey.release(key),
                ]
            else:
                commands.append(SendRemoteKey.click(key))
        await self.async_send_commands(commands, delay)

    async def async_launch_app(self, app_id: str, meta_tag: str = "") -> None:
        """Launch an app. The browser needs NATIVE_LAUNCH, other apps DEEP_LINK."""
        app_type = "NATIVE_LAUNCH" if app_id == BROWSER_APP_ID else "DEEP_LINK"
        await self.async_send_commands(
            [ChannelEmitCommand.launch_app(app_id, app_type, meta_tag)]
        )

    async def async_open_url(self, url: str) -> None:
        """Open a URL in the TV browser."""
        await self.async_launch_app(BROWSER_APP_ID, url)

    async def async_send_text(self, text: str) -> None:
        """Type text into the focused input field on the TV."""
        await self.async_send_commands([SendInputString.send(text), SendInputEnd()])

    async def async_request_installed_apps(self) -> None:
        """Ask the TV for its app list. The answer arrives as an event (if ever)."""
        await self.async_send_commands([ChannelEmitCommand.get_installed_app()], 0)

    async def _async_drop_remote(self) -> None:
        remote, self._remote = self._remote, None
        if remote is not None:
            with contextlib.suppress(ConnectionClosed, *_WS_ERRORS):
                await remote.close()

    async def async_close(self) -> None:
        """Close the remote connection."""
        async with self._lock:
            await self._async_drop_remote()

    # ---- Power --------------------------------------------------------------

    async def async_wake(self) -> None:
        """Send Wake-on-LAN if the MAC address is known."""
        if not self.mac:
            return
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(None, send_magic_packet, self.mac)
        except (OSError, ValueError) as err:
            LOGGER.debug("Wake-on-LAN to %s failed: %r", self.mac, err)

    # ---- UPnP volume --------------------------------------------------------

    async def _async_upnp(self, action: str, args: str = "") -> str:
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{_UPNP_SERVICE}">'
            f"<InstanceID>0</InstanceID><Channel>Master</Channel>{args}"
            f"</u:{action}></s:Body></s:Envelope>"
        )
        headers = {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPAction": f'"{_UPNP_SERVICE}#{action}"',
        }
        url = f"http://{self.host}:{UPNP_PORT}{_UPNP_PATH}"
        try:
            async with self._session.post(
                url,
                data=body,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=TIMEOUT_REST),
            ) as resp:
                text = await resp.text()
                if resp.status != 200:
                    raise SamsungTVConnectionError(
                        f"UPnP {action} returned {resp.status}"
                    )
                return text
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SamsungTVConnectionError(str(err)) from err

    async def async_get_volume(self) -> tuple[float, bool] | None:
        """Return (volume 0..1, muted), or None when UPnP is not available."""
        if self.upnp_supported is False:
            return None
        try:
            vol = await self._async_upnp("GetVolume")
            mute = await self._async_upnp("GetMute")
            level = int(_xml_value(vol, "CurrentVolume"))
            muted = _xml_value(mute, "CurrentMute") == "1"
        except (SamsungTVConnectionError, ValueError) as err:
            if self.upnp_supported is None:
                self._upnp_failures += 1
                if self._upnp_failures >= UPNP_MAX_FAILURES:
                    LOGGER.debug("UPnP volume not available on %s: %r", self.host, err)
                    self.upnp_supported = False
            return None
        self.upnp_supported = True
        return max(0, min(level, 100)) / 100, muted

    async def async_set_volume(self, volume: float) -> None:
        """Set volume level 0..1 through UPnP."""
        level = round(max(0.0, min(volume, 1.0)) * 100)
        await self._async_upnp(
            "SetVolume", f"<DesiredVolume>{escape(str(level))}</DesiredVolume>"
        )

    async def async_set_mute(self, mute: bool) -> None:
        """Set mute through UPnP."""
        await self._async_upnp(
            "SetMute", f"<DesiredMute>{1 if mute else 0}</DesiredMute>"
        )


def _xml_value(xml: str, tag: str) -> str:
    match = re.search(rf"<{tag}>([^<]*)</{tag}>", xml)
    if match is None:
        raise ValueError(f"{tag} missing in UPnP response")
    return match.group(1).strip()
