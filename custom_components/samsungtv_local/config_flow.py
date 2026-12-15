"""Config flow for Samsung TV Local."""

from __future__ import annotations

import html
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

try:  # Home Assistant 2026.10+ ships probatio, older releases voluptuous.
    import probatio as vol
except ImportError:  # pragma: no cover
    import voluptuous as vol  # type: ignore[no-redef]
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_MODEL, CONF_NAME, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
)
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

from .client import (
    SamsungTVAuthError,
    SamsungTVConnectionError,
    async_get_device_info,
    async_pair,
)
from .const import CONF_APPS, CONF_CUSTOM_APPS, DEFAULT_APPS, DOMAIN, KNOWN_APPS, LOGGER
from .coordinator import SamsungTVConfigEntry


def _clean_name(name: str) -> str:
    # Some TVs return the name HTML-encoded twice, e.g. "Kristoffer&amp;apos;s".
    for _ in range(2):
        name = html.unescape(name)
    return name.removeprefix("[TV]").strip() or "Samsung TV"


class SamsungTVLocalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Samsung TV Local."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._host: str = ""
        self._mac: str | None = None
        self._name: str = "Samsung TV"
        self._model: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: SamsungTVConfigEntry,
    ) -> OptionsFlowHandler:
        """Return the options flow."""
        return OptionsFlowHandler()

    async def _async_load_device(self, host: str) -> None:
        """Read device info and set the unique id. Raises SamsungTVConnectionError."""
        info = await async_get_device_info(async_get_clientsession(self.hass), host)
        device = info["device"]
        self._host = host
        self._name = _clean_name(device.get("name") or info.get("name") or "")
        self._model = device.get("modelName")
        if mac := device.get("wifiMac"):
            self._mac = format_mac(mac)
        unique_id = self._mac or str(
            device.get("id") or info.get("id") or ""
        ).removeprefix("uuid:")
        if not unique_id:
            raise SamsungTVConnectionError("TV did not report an identifier")
        await self.async_set_unique_id(unique_id, raise_on_progress=False)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the host."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._async_load_device(user_input[CONF_HOST].strip())
            except SamsungTVConnectionError:
                errors["base"] = "cannot_connect"
            else:
                self._abort_if_unique_id_configured(updates={CONF_HOST: self._host})
                return await self.async_step_pair()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_HOST): str}), user_input
            ),
            errors=errors,
        )

    async def async_step_ssdp(
        self, discovery_info: SsdpServiceInfo
    ) -> ConfigFlowResult:
        """Handle SSDP discovery."""
        host = urlparse(discovery_info.ssdp_location or "").hostname
        if not host:
            return self.async_abort(reason="not_supported")
        return await self._async_discovered(host)

    async def async_step_dhcp(
        self, discovery_info: DhcpServiceInfo
    ) -> ConfigFlowResult:
        """Handle DHCP discovery."""
        await self.async_set_unique_id(format_mac(discovery_info.macaddress))
        self._abort_if_unique_id_configured(updates={CONF_HOST: discovery_info.ip})
        return await self._async_discovered(discovery_info.ip)

    async def _async_discovered(self, host: str) -> ConfigFlowResult:
        try:
            await self._async_load_device(host)
        except SamsungTVConnectionError:
            return self.async_abort(reason="not_supported")
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm a discovered TV."""
        if user_input is not None:
            return await self.async_step_pair()
        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": self._name, "host": self._host},
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user to accept the connection on the TV."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                token = await async_pair(self._host)
            except SamsungTVAuthError:
                errors["base"] = "auth_denied"
            except SamsungTVConnectionError as err:
                LOGGER.debug("Pairing with %s failed: %r", self._host, err)
                errors["base"] = "cannot_connect"
            else:
                return self._async_finish(token)
        return self.async_show_form(
            step_id="pair",
            description_placeholders={"name": self._name},
            errors=errors,
        )

    @callback
    def _async_finish(self, token: str | None) -> ConfigFlowResult:
        data = {
            CONF_HOST: self._host,
            CONF_TOKEN: token,
            CONF_MAC: self._mac,
            CONF_NAME: self._name,
            CONF_MODEL: self._model,
        }
        if self.source == "reauth":
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates={CONF_TOKEN: token}
            )
        return self.async_create_entry(
            title=self._name, data=data, options={CONF_APPS: DEFAULT_APPS}
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-pairing when the TV rejects the token."""
        self._host = entry_data[CONF_HOST]
        self._name = entry_data.get(CONF_NAME) or self._name
        return await self.async_step_pair()

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the host of an existing TV."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._async_load_device(user_input[CONF_HOST].strip())
            except SamsungTVConnectionError:
                errors["base"] = "cannot_connect"
            else:
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_HOST: self._host}
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_HOST): str}),
                user_input or {CONF_HOST: entry.data[CONF_HOST]},
            ),
            errors=errors,
        )


class OptionsFlowHandler(OptionsFlowWithReload):
    """Choose which apps show up as sources."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        schema = vol.Schema(
            {
                vol.Optional(CONF_APPS): SelectSelector(
                    SelectSelectorConfig(options=list(KNOWN_APPS), multiple=True)
                ),
                vol.Optional(CONF_CUSTOM_APPS): TextSelector(
                    TextSelectorConfig(multiline=True)
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                {
                    CONF_APPS: self.config_entry.options.get(CONF_APPS, DEFAULT_APPS),
                    CONF_CUSTOM_APPS: self.config_entry.options.get(
                        CONF_CUSTOM_APPS, ""
                    ),
                },
            ),
        )
