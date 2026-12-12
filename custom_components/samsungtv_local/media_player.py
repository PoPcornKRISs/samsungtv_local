"""Media player for Samsung TV Local."""

from __future__ import annotations

from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, SOURCES
from .coordinator import SamsungTVConfigEntry
from .entity import SamsungTVEntity, tv_command

PARALLEL_UPDATES = 0

BASE_FEATURES = (
    MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
    | MediaPlayerEntityFeature.PLAY_MEDIA
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamsungTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media player."""
    async_add_entities([SamsungTVMediaPlayer(entry.runtime_data)])


class SamsungTVMediaPlayer(SamsungTVEntity, MediaPlayerEntity):
    """A Samsung TV."""

    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.TV

    @property
    def state(self) -> MediaPlayerState:
        """Return on or off."""
        return (
            MediaPlayerState.ON if self.coordinator.data.is_on else MediaPlayerState.OFF
        )

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """Volume level is only offered when the TV answers UPnP."""
        if self.client.upnp_supported:
            return BASE_FEATURES | MediaPlayerEntityFeature.VOLUME_SET
        return BASE_FEATURES

    @property
    def volume_level(self) -> float | None:
        """Return the volume level 0..1."""
        return self.coordinator.data.volume

    @property
    def is_volume_muted(self) -> bool | None:
        """Return True if muted."""
        return self.coordinator.data.muted

    @property
    def source_list(self) -> list[str]:
        """Inputs first, then apps."""
        return [*SOURCES, *self.coordinator.apps]

    @property
    def source(self) -> str | None:
        """Return the app in the foreground, if known."""
        return self.coordinator.data.app_name

    @property
    def app_name(self) -> str | None:
        """Return the app in the foreground, if known."""
        return self.coordinator.data.app_name

    @tv_command
    async def async_turn_on(self) -> None:
        """Turn the TV on."""
        await self.async_turn_on_tv()

    @tv_command
    async def async_turn_off(self) -> None:
        """Turn the TV off."""
        await self.async_turn_off_tv()

    @tv_command
    async def async_volume_up(self) -> None:
        """Volume up."""
        await self.client.async_send_keys(["KEY_VOLUP"])

    @tv_command
    async def async_volume_down(self) -> None:
        """Volume down."""
        await self.client.async_send_keys(["KEY_VOLDOWN"])

    @tv_command
    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute."""
        if self.client.upnp_supported:
            await self.client.async_set_mute(mute)
        elif mute != bool(self.coordinator.data.muted):
            await self.client.async_send_keys(["KEY_MUTE"])
        await self.coordinator.async_request_refresh()

    @tv_command
    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume level."""
        await self.client.async_set_volume(volume)
        await self.coordinator.async_request_refresh()

    @tv_command
    async def async_media_play(self) -> None:
        """Play."""
        await self.client.async_send_keys(["KEY_PLAY"])

    @tv_command
    async def async_media_pause(self) -> None:
        """Pause."""
        await self.client.async_send_keys(["KEY_PAUSE"])

    @tv_command
    async def async_media_stop(self) -> None:
        """Stop."""
        await self.client.async_send_keys(["KEY_STOP"])

    @tv_command
    async def async_media_next_track(self) -> None:
        """Next channel or track."""
        await self.client.async_send_keys(["KEY_CHUP"])

    @tv_command
    async def async_media_previous_track(self) -> None:
        """Previous channel or track."""
        await self.client.async_send_keys(["KEY_CHDOWN"])

    @tv_command
    async def async_select_source(self, source: str) -> None:
        """Switch input or launch an app."""
        if source in SOURCES:
            await self.client.async_send_keys([SOURCES[source]])
            return
        if (app_id := self.coordinator.apps.get(source)) is not None:
            await self.client.async_launch_app(app_id)
            await self.coordinator.async_request_refresh()
            return
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_source",
            translation_placeholders={"source": source},
        )

    @tv_command
    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Launch an app, open a URL or tune to a channel number."""
        if media_type == MediaType.APP:
            await self.client.async_launch_app(
                self.coordinator.apps.get(media_id, media_id)
            )
        elif media_type == MediaType.URL:
            await self.client.async_open_url(media_id)
        elif media_type == MediaType.CHANNEL:
            if not media_id.isdigit():
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_channel",
                    translation_placeholders={"channel": media_id},
                )
            await self.client.async_send_keys(
                [f"KEY_{digit}" for digit in media_id] + ["KEY_ENTER"]
            )
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unsupported_media_type",
                translation_placeholders={"media_type": str(media_type)},
            )
