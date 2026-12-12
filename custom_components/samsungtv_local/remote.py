"""Remote entity for Samsung TV Local."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.components.remote import (
    ATTR_DELAY_SECS,
    ATTR_HOLD_SECS,
    ATTR_NUM_REPEATS,
    DEFAULT_DELAY_SECS,
    RemoteEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SamsungTVConfigEntry
from .entity import SamsungTVEntity, tv_command

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamsungTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the remote."""
    async_add_entities([SamsungTVRemote(entry.runtime_data)])


class SamsungTVRemote(SamsungTVEntity, RemoteEntity):
    """Send any remote key to the TV.

    Keys can be written with or without the KEY_ prefix, e.g. KEY_HOME or home.
    """

    _attr_name = None

    @property
    def is_on(self) -> bool:
        """Return True if the TV is on."""
        return self.coordinator.data.is_on

    @tv_command
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the TV on."""
        await self.async_turn_on_tv()

    @tv_command
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the TV off."""
        await self.async_turn_off_tv()

    @tv_command
    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        """Send keys, with repeats, delay and hold."""
        keys = list(command)
        delay = float(kwargs.get(ATTR_DELAY_SECS, DEFAULT_DELAY_SECS))
        hold = float(kwargs.get(ATTR_HOLD_SECS) or 0)
        for _ in range(int(kwargs.get(ATTR_NUM_REPEATS) or 1)):
            await self.client.async_send_keys(keys, delay=delay, hold=hold)
