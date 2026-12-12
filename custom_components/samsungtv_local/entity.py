"""Base entity for Samsung TV Local."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable, Coroutine
from functools import wraps
from typing import Any, Concatenate

from homeassistant.const import CONF_MAC, CONF_MODEL, CONF_NAME
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import SamsungTVAuthError, SamsungTVConnectionError
from .const import DOMAIN, FRAME_POWER_HOLD_SECONDS
from .coordinator import SamsungTVCoordinator


class SamsungTVEntity(CoordinatorEntity[SamsungTVCoordinator]):
    """Common entity setup."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SamsungTVCoordinator) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        assert entry.unique_id
        self._attr_unique_id = entry.unique_id
        mac = entry.data.get(CONF_MAC)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            connections={(CONNECTION_NETWORK_MAC, mac)} if mac else set(),
            manufacturer="Samsung",
            model=entry.data.get(CONF_MODEL),
            name=entry.data.get(CONF_NAME) or entry.title,
        )

    @property
    def client(self):
        """Shortcut to the TV client."""
        return self.coordinator.client

    @property
    def available(self) -> bool:
        """Entities stay available so the TV can be turned on while off."""
        return True

    async def async_turn_on_tv(self) -> None:
        """Turn the TV on with Wake-on-LAN, or the power key from standby."""
        self.coordinator.mark_power_on()
        await self.client.async_wake()
        if await self.client.async_device_info() is not None:
            # Network standby: the TV answers, so the power key wakes it.
            with contextlib.suppress(SamsungTVConnectionError):
                await self.client.async_send_keys(["KEY_POWER"])
        await self.coordinator.async_request_refresh()

    async def async_turn_off_tv(self) -> None:
        """Turn the TV off. Frame TVs need a long press to skip art mode."""
        if self.coordinator.frame_tv:
            await self.client.async_send_keys(
                ["KEY_POWER"], hold=FRAME_POWER_HOLD_SECONDS
            )
        else:
            await self.client.async_send_keys(["KEY_POWER"])
        self.coordinator.mark_power_off()


def tv_command[E: SamsungTVEntity, **P](
    func: Callable[Concatenate[E, P], Awaitable[Any]],
) -> Callable[Concatenate[E, P], Coroutine[Any, Any, None]]:
    """Turn client errors into Home Assistant errors with translations."""

    @wraps(func)
    async def wrapper(self: E, *args: P.args, **kwargs: P.kwargs) -> None:
        try:
            await func(self, *args, **kwargs)
        except SamsungTVAuthError as err:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except SamsungTVConnectionError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err

    return wrapper
