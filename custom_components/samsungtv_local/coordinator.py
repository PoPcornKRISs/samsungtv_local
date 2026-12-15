"""Coordinator that polls the TV state."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .client import SamsungTVAuthError, SamsungTVClient, SamsungTVConnectionError
from .const import (
    CONF_APPS,
    CONF_CUSTOM_APPS,
    DEFAULT_APPS,
    DOMAIN,
    KNOWN_APPS,
    LOGGER,
    MAX_MISSES,
    POWER_OFF_GRACE,
    SCAN_INTERVAL,
)

type SamsungTVConfigEntry = ConfigEntry[SamsungTVCoordinator]


@dataclass(frozen=True, slots=True)
class SamsungTVState:
    """Snapshot of the TV state."""

    is_on: bool = False
    volume: float | None = None
    muted: bool | None = None
    app_name: str | None = None


def parse_custom_apps(text: str | None) -> dict[str, str]:
    """Parse 'Name: app_id' lines from the options."""
    apps: dict[str, str] = {}
    for line in (text or "").splitlines():
        name, sep, app_id = line.partition(":")
        if sep and name.strip() and app_id.strip():
            apps[name.strip()] = app_id.strip()
    return apps


class SamsungTVCoordinator(DataUpdateCoordinator[SamsungTVState]):
    """Polls power state, volume and the foreground app."""

    config_entry: SamsungTVConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SamsungTVConfigEntry,
        client: SamsungTVClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
            always_update=False,
        )
        self.client = client
        self.device_info: dict[str, Any] = {}
        self._off_until = dt_util.utcnow()
        self._requested_app_list = False
        self._misses = 0
        client.on_token_changed = self._token_changed
        client.on_apps_changed = lambda _apps: self.async_update_listeners()

    @property
    def apps(self) -> dict[str, str]:
        """Apps shown as sources: chosen known apps, custom apps, then TV apps."""
        options = self.config_entry.options
        apps = {
            name: KNOWN_APPS[name]
            for name in options.get(CONF_APPS, DEFAULT_APPS)
            if name in KNOWN_APPS
        }
        apps.update(parse_custom_apps(options.get(CONF_CUSTOM_APPS)))
        for name, app_id in self.client.installed_apps.items():
            apps.setdefault(name, app_id)
        return apps

    @property
    def frame_tv(self) -> bool:
        """Return True if the TV reports Frame (art mode) support."""
        return self.device_info.get("FrameTVSupport") == "true"

    def _token_changed(self, token: str) -> None:
        self.hass.config_entries.async_update_entry(
            self.config_entry, data={**self.config_entry.data, CONF_TOKEN: token}
        )

    def mark_power_off(self) -> None:
        """Report the TV as off for a while; the REST API lingers after power off."""
        self._off_until = dt_util.utcnow() + POWER_OFF_GRACE
        self.async_set_updated_data(SamsungTVState())

    def mark_power_on(self) -> None:
        """Stop ignoring the TV after we asked it to turn on."""
        self._off_until = dt_util.utcnow()

    @property
    def power_off_in_progress(self) -> bool:
        """Return True while the TV is shutting down."""
        return dt_util.utcnow() < self._off_until

    async def _async_update_data(self) -> SamsungTVState:
        if self.power_off_in_progress:
            return SamsungTVState()

        info = await self.client.async_device_info()
        if info is None:
            self._misses += 1
            if self.data is not None and self.data.is_on and self._misses < MAX_MISSES:
                # The TV sometimes skips a REST answer while on; wait for a second miss.
                return self.data
            await self.client.async_close()
            return SamsungTVState()
        self._misses = 0

        device = info.get("device", {})
        self.device_info = device
        power = device.get("PowerState")
        if power is not None and power != "on":
            # Standby (e.g. network standby or Frame art mode off-screen).
            return SamsungTVState()

        volume = await self.client.async_get_volume()
        app_name = await self._async_foreground_app()

        if not self._requested_app_list:
            self._requested_app_list = True
            try:
                await self.client.async_request_installed_apps()
            except SamsungTVAuthError as err:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="auth_failed"
                ) from err
            except SamsungTVConnectionError as err:
                LOGGER.debug("Could not request app list: %r", err)

        return SamsungTVState(
            is_on=True,
            volume=volume[0] if volume else None,
            muted=volume[1] if volume else None,
            app_name=app_name,
        )

    async def _async_foreground_app(self) -> str | None:
        apps = self.apps
        if not apps:
            return None
        names = list(apps)
        results = await asyncio.gather(
            *(self.client.async_app_visible(apps[name]) for name in names)
        )
        return next(
            (name for name, visible in zip(names, results, strict=True) if visible),
            None,
        )
