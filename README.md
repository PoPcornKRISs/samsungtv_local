# Samsung TV Local

A Home Assistant custom integration that controls Samsung Tizen TVs (2016 and newer) **entirely on your local network**. No SmartThings account, no cloud token.

## Features

- **Easy setup**: the TV is discovered automatically (SSDP/DHCP), or you enter its IP. Accept the prompt on the TV once and you are done.
- **Power**: turn on with Wake-on-LAN (and the power key when the TV is in network standby), turn off with the power key. Frame TVs get a long press so they really switch off instead of going to art mode.
- **Sources**: TV, HDMI 1–4 directly, plus apps (Netflix, YouTube, Prime Video, Disney+, Spotify, Apple TV, Plex, Internet, or any app id you add).
- **Current app**: shows which of your apps is in the foreground.
- **Volume**: up/down/mute on every TV; a volume slider when the TV answers UPnP.
- **Media keys**: play, pause, stop, next/previous (channel up/down).
- **play_media**: launch an app (`app`), open a web page (`url`) or tune to a channel number (`channel`).
- **Remote entity**: send any remote key with `remote.send_command`, with repeats, delay and hold. On/off work without automations.
- **Reauth, reconfigure and diagnostics** (token and MAC are redacted).

## Requirements

- Samsung Smart TV with Tizen (2016 or newer). H/J models (2014–2015) and older are not supported; use the built-in Samsung Smart TV integration for those.
- The TV must be on the same subnet/VLAN as Home Assistant (Samsung blocks the remote API across subnets).
- For turning on from off: enable *Settings → General → Network → Expert settings → Power On with Mobile* (name varies by model). A wired connection is the most reliable for Wake-on-LAN.

## Installation

### HACS
1. HACS → Integrations → ⋮ → Custom repositories → add this repository, category *Integration*.
2. Install **Samsung TV Local** and restart Home Assistant.

### Manual
Copy `custom_components/samsungtv_local` into your `config/custom_components/` folder and restart.

## Setup

1. Turn the TV on.
2. Settings → Devices & services → the discovered TV, or **Add integration → Samsung TV Local** and enter the IP.
3. Select **Submit** and choose **Allow** on the TV within 30 seconds.

### Options
- **Apps in the source list**: pick from well known apps.
- **Custom apps**: one per line as `Name: app id`, for example `My app: 3201234567890`. App ids for installed apps can be found with community lists or the `samsungtvws` CLI.

## Examples

```yaml
# Switch to HDMI 2
action: media_player.select_source
target: {entity_id: media_player.living_room}
data: {source: HDMI 2}

# Open YouTube
action: media_player.play_media
target: {entity_id: media_player.living_room}
data: {media_content_type: app, media_content_id: YouTube}

# Go to channel 12
action: media_player.play_media
target: {entity_id: media_player.living_room}
data: {media_content_type: channel, media_content_id: "12"}

# Navigate: Home, then Right twice, then Enter
action: remote.send_command
target: {entity_id: remote.living_room}
data:
  command: [KEY_HOME, KEY_RIGHT, KEY_RIGHT, KEY_ENTER]
  delay_secs: 0.5
```

Keys can be written with or without the `KEY_` prefix (`home` = `KEY_HOME`). Common keys: `KEY_POWER`, `KEY_HOME`, `KEY_MENU`, `KEY_SOURCE`, `KEY_UP`/`DOWN`/`LEFT`/`RIGHT`, `KEY_ENTER`, `KEY_RETURN`, `KEY_VOLUP`, `KEY_VOLDOWN`, `KEY_MUTE`, `KEY_CHUP`, `KEY_CHDOWN`, `KEY_0`–`KEY_9`, `KEY_HDMI1`–`KEY_HDMI4`, `KEY_PLAY`, `KEY_PAUSE`, `KEY_STOP`, `KEY_FF`, `KEY_REWIND`, `KEY_RED`/`GREEN`/`YELLOW`/`BLUE`.

## How it works

The TV state is polled every 10 seconds over the REST API on port 8001 (`PowerState` on/standby on 2018+ models; no answer means off). Commands go over the secure WebSocket on port 8002 with the token issued at pairing. Volume level and mute use UPnP RenderingControl on port 9197 when available. Turning on sends a Wake-on-LAN packet to the MAC address the TV reported.

## Known limitations

- The selected HDMI input and channel names are not exposed by the TV's local APIs, so the source only shows the foreground app.
- The installed-app list from the TV is empty on many newer models; that is why apps are configured in the options.
- Wake-on-LAN over Wi-Fi does not work on all models.

## Troubleshooting

- **Cannot connect**: check that the TV is on, on the same subnet, and that *Settings → General → External Device Manager → Device Connection Manager* allows access.
- **No prompt on the TV / denied**: in *Device Connection Manager → Device List*, remove a denied *Home Assistant* entry and try again.
- **Does not turn on**: enable *Power On with Mobile* and prefer a wired connection.
- Download diagnostics from the device page and enable debug logging for `custom_components.samsungtv_local` and `samsungtvws` when reporting issues.

## Removal

Settings → Devices & services → Samsung TV Local → ⋮ → Delete. Then remove it in HACS (or delete the folder) and restart.

## Development

```bash
pip install -r requirements_test.txt
pytest
```
