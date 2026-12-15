"""Constants for the Samsung TV Local integration."""

import logging
from datetime import timedelta

DOMAIN = "samsungtv_local"
LOGGER = logging.getLogger(__package__)

CONF_APPS = "apps"
CONF_CUSTOM_APPS = "custom_apps"

CLIENT_NAME = "Home Assistant"
REST_PORT = 8001
WS_PORT = 8002
UPNP_PORT = 9197

TIMEOUT_REST = 5
TIMEOUT_WS = 5
TIMEOUT_PAIRING = 30

SCAN_INTERVAL = timedelta(seconds=10)
# The REST API keeps answering for a while after the TV is switched off.
POWER_OFF_GRACE = timedelta(seconds=20)
# Consecutive unanswered polls before an on TV is reported off.
MAX_MISSES = 2
# Failed UPnP probes before volume level is treated as unsupported.
UPNP_MAX_FAILURES = 3

FRAME_POWER_HOLD_SECONDS = 3.0

SOURCE_TV = "TV"
SOURCES: dict[str, str] = {
    SOURCE_TV: "KEY_TV",
    "HDMI 1": "KEY_HDMI1",
    "HDMI 2": "KEY_HDMI2",
    "HDMI 3": "KEY_HDMI3",
    "HDMI 4": "KEY_HDMI4",
}

# Well known Tizen app ids. Users can add their own in the options.
KNOWN_APPS: dict[str, str] = {
    "Netflix": "3201907018807",
    "YouTube": "111299001912",
    "Prime Video": "3201910019365",
    "Disney+": "3201901017640",
    "Spotify": "3201606009684",
    "Apple TV": "3201807016597",
    "Plex": "3201512006963",
    "Internet": "org.tizen.browser",
}
DEFAULT_APPS = ["Netflix", "YouTube"]
BROWSER_APP_ID = "org.tizen.browser"
