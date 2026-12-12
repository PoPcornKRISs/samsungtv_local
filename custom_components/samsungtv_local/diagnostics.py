"""Diagnostics for Samsung TV Local."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_MAC, CONF_TOKEN
from homeassistant.core import HomeAssistant

from .coordinator import SamsungTVConfigEntry

TO_REDACT = {CONF_TOKEN, CONF_MAC, "wifiMac", "id", "duid", "udn", "ip"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SamsungTVConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "device_info": async_redact_data(coordinator.device_info, TO_REDACT),
        "state": asdict(coordinator.data) if coordinator.data else None,
        "upnp_supported": coordinator.client.upnp_supported,
        "apps": coordinator.apps,
    }
