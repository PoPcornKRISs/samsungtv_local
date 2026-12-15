"""Entity tests."""

from unittest.mock import call

import pytest
from homeassistant.components.media_player import (
    ATTR_APP_NAME,
    ATTR_INPUT_SOURCE,
    ATTR_INPUT_SOURCE_LIST,
    ATTR_MEDIA_VOLUME_LEVEL,
)
from homeassistant.components.media_player import DOMAIN as MP_DOMAIN
from homeassistant.components.remote import DOMAIN as REMOTE_DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.samsungtv_local.client import (
    SamsungTVAuthError,
    SamsungTVConnectionError,
)

MP = "media_player.stue"
REMOTE = "remote.stue"


@pytest.fixture
async def setup(hass: HomeAssistant, mock_entry, mock_client):
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    return mock_client


async def test_state(hass: HomeAssistant, setup) -> None:
    """The TV is on, shows volume and the foreground app."""
    state = hass.states.get(MP)
    assert state.state == "on"
    assert state.attributes[ATTR_MEDIA_VOLUME_LEVEL] == 0.25
    assert state.attributes[ATTR_INPUT_SOURCE] == "Netflix"
    assert state.attributes[ATTR_APP_NAME] == "Netflix"
    assert state.attributes[ATTR_INPUT_SOURCE_LIST] == [
        "TV",
        "HDMI 1",
        "HDMI 2",
        "HDMI 3",
        "HDMI 4",
        "Netflix",
        "YouTube",
    ]
    assert hass.states.get(REMOTE).state == "on"


async def test_off_when_unreachable(
    hass: HomeAssistant, mock_entry, mock_client
) -> None:
    """Setup succeeds with the TV off."""
    mock_client.async_device_info.return_value = None
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(MP).state == "off"


async def test_standby_is_off(hass: HomeAssistant, mock_entry, mock_client) -> None:
    """PowerState standby counts as off."""
    info = {"device": {"PowerState": "standby"}}
    mock_client.async_device_info.return_value = info
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(MP).state == "off"


@pytest.mark.parametrize(
    ("service", "data", "key"),
    [
        ("volume_up", {}, "KEY_VOLUP"),
        ("volume_down", {}, "KEY_VOLDOWN"),
        ("media_play", {}, "KEY_PLAY"),
        ("media_pause", {}, "KEY_PAUSE"),
        ("media_stop", {}, "KEY_STOP"),
        ("media_next_track", {}, "KEY_CHUP"),
        ("media_previous_track", {}, "KEY_CHDOWN"),
        ("select_source", {"source": "HDMI 2"}, "KEY_HDMI2"),
    ],
)
async def test_keys(hass: HomeAssistant, setup, service, data, key) -> None:
    """Services map to keys."""
    await hass.services.async_call(
        MP_DOMAIN, service, {"entity_id": MP, **data}, blocking=True
    )
    setup.async_send_keys.assert_called_with([key])


async def test_turn_off_and_on(hass: HomeAssistant, setup) -> None:
    """Power off sends the power key and the TV reports off at once."""
    await hass.services.async_call(
        MP_DOMAIN, "turn_off", {"entity_id": MP}, blocking=True
    )
    setup.async_send_keys.assert_called_with(["KEY_POWER"])
    assert hass.states.get(MP).state == "off"
    setup.async_send_keys.reset_mock()
    await hass.services.async_call(
        MP_DOMAIN, "turn_on", {"entity_id": MP}, blocking=True
    )
    setup.async_wake.assert_called_once()
    setup.async_send_keys.assert_called_with(["KEY_POWER"])


async def test_turn_on_from_off_only_wol(hass: HomeAssistant, setup) -> None:
    """When the TV does not answer, only Wake-on-LAN is sent."""
    setup.async_device_info.return_value = None
    await hass.services.async_call(
        MP_DOMAIN, "turn_on", {"entity_id": MP}, blocking=True
    )
    setup.async_wake.assert_called_once()
    setup.async_send_keys.assert_not_called()


async def test_frame_tv_power_off(hass: HomeAssistant, mock_entry, mock_client) -> None:
    """Frame TVs hold the power key to really turn off."""
    info = {"device": {"PowerState": "on", "FrameTVSupport": "true"}}
    mock_client.async_device_info.return_value = info
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call(
        MP_DOMAIN, "turn_off", {"entity_id": MP}, blocking=True
    )
    mock_client.async_send_keys.assert_called_with(["KEY_POWER"], hold=3.0)


async def test_volume_and_mute(hass: HomeAssistant, setup) -> None:
    """Volume uses UPnP."""
    await hass.services.async_call(
        MP_DOMAIN, "volume_set", {"entity_id": MP, "volume_level": 0.4}, blocking=True
    )
    setup.async_set_volume.assert_called_once_with(0.4)
    await hass.services.async_call(
        MP_DOMAIN,
        "volume_mute",
        {"entity_id": MP, "is_volume_muted": True},
        blocking=True,
    )
    setup.async_set_mute.assert_called_once_with(True)


async def test_mute_without_upnp(hass: HomeAssistant, setup) -> None:
    """Without UPnP, mute toggles with the key."""
    setup.upnp_supported = False
    await hass.services.async_call(
        MP_DOMAIN,
        "volume_mute",
        {"entity_id": MP, "is_volume_muted": True},
        blocking=True,
    )
    setup.async_send_keys.assert_called_with(["KEY_MUTE"])


async def test_select_app_source(hass: HomeAssistant, setup) -> None:
    """App sources launch the app."""
    await hass.services.async_call(
        MP_DOMAIN,
        "select_source",
        {"entity_id": MP, "source": "YouTube"},
        blocking=True,
    )
    setup.async_launch_app.assert_called_once_with("111299001912")


async def test_unknown_source(hass: HomeAssistant, setup) -> None:
    """Unknown sources raise a validation error."""
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            MP_DOMAIN,
            "select_source",
            {"entity_id": MP, "source": "Nope"},
            blocking=True,
        )


async def test_play_media(hass: HomeAssistant, setup) -> None:
    """play_media handles app, url and channel."""

    async def play(media_type, media_id):
        await hass.services.async_call(
            MP_DOMAIN,
            "play_media",
            {
                "entity_id": MP,
                "media_content_type": media_type,
                "media_content_id": media_id,
            },
            blocking=True,
        )

    await play("app", "Netflix")
    setup.async_launch_app.assert_called_with("3201907018807")
    await play("url", "https://example.com")
    setup.async_open_url.assert_called_with("https://example.com")
    await play("channel", "12")
    setup.async_send_keys.assert_called_with(["KEY_1", "KEY_2", "KEY_ENTER"])
    with pytest.raises(ServiceValidationError):
        await play("channel", "abc")
    with pytest.raises(ServiceValidationError):
        await play("music", "x")


async def test_remote_send_command(hass: HomeAssistant, setup) -> None:
    """Remote sends keys with repeats, delay and hold."""
    await hass.services.async_call(
        REMOTE_DOMAIN,
        "send_command",
        {
            "entity_id": REMOTE,
            "command": ["home", "KEY_ENTER"],
            "num_repeats": 2,
            "delay_secs": 0.1,
            "hold_secs": 0,
        },
        blocking=True,
    )
    assert setup.async_send_keys.call_args_list == [
        call(["home", "KEY_ENTER"], delay=0.1, hold=0.0),
        call(["home", "KEY_ENTER"], delay=0.1, hold=0.0),
    ]


async def test_command_errors(hass: HomeAssistant, setup, mock_entry) -> None:
    """Connection errors raise HomeAssistantError; auth errors start reauth."""
    setup.async_send_keys.side_effect = SamsungTVConnectionError("boom")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            MP_DOMAIN, "volume_up", {"entity_id": MP}, blocking=True
        )
    setup.async_send_keys.side_effect = SamsungTVAuthError
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            MP_DOMAIN, "volume_up", {"entity_id": MP}, blocking=True
        )
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


async def test_unload(hass: HomeAssistant, setup, mock_entry) -> None:
    """Unloading closes the connection."""
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    setup.async_close.assert_called_once()


async def test_reauth_on_auth_failure(
    hass: HomeAssistant, mock_entry, mock_client
) -> None:
    """An auth error while polling starts reauth."""
    mock_client.async_request_installed_apps.side_effect = SamsungTVAuthError
    mock_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


async def test_diagnostics(hass: HomeAssistant, setup, mock_entry) -> None:
    """Diagnostics hide secrets."""
    from custom_components.samsungtv_local.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    diag = await async_get_config_entry_diagnostics(hass, mock_entry)
    assert diag["entry"]["data"]["token"] == "**REDACTED**"
    assert diag["entry"]["data"]["mac"] == "**REDACTED**"
    assert diag["state"]["is_on"] is True


async def test_single_missed_poll_keeps_on(hass: HomeAssistant, setup, freezer) -> None:
    """One missed REST answer keeps the TV on; two report it off."""
    from datetime import timedelta

    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    setup.async_device_info.return_value = None
    for expected in ("on", "off"):
        freezer.tick(timedelta(seconds=11))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert hass.states.get(MP).state == expected
