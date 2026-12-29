<img src="custom_components/lighthamgr/brand/icon.png" width="96" align="right" alt="">

# LightHA Manager

A Home Assistant integration to manage [LightHA](https://github.com/TheDevRo/LightHA) wall tablets from one place. Each tablet's screen, appearance, voice and intercom settings show up on its own device as switches, dropdowns and numbers.

It uses the connection LightHA already has with Home Assistant: no extra ports or logins.

## Install

Needs Home Assistant 2026.10 or newer, and [LightHA 0.14.0](https://github.com/TheDevRo/LightHA/releases/latest) or newer on the tablets.

### With HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=TheDevRo&repository=LightHAMgr&category=integration)

1. Click the button above, or in HACS go to **⋮ → Custom repositories** and add `https://github.com/TheDevRo/LightHAMgr` with type **Integration**.
2. Download **LightHA Manager** and restart Home Assistant.
3. Add the integration:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=lighthamgr)

4. On each tablet, turn on Settings > This tablet > **Report this tablet to Home Assistant**, then **Let Home Assistant manage this tablet**. It appears as a device under LightHA Manager a few seconds later, with its settings on it.

### Manual

Copy `custom_components/lighthamgr` into your `config/custom_components`, restart Home Assistant, then follow steps 3 and 4.

## Change several tablets at once

Use the `lighthamgr.set_settings` action. Leave out `device_id` to change every managed tablet.

```yaml
action: lighthamgr.set_settings
data:
  settings:
    noiseSuppression: Low
    quickStart: true
```

The setting keys are listed in LightHA's `Managed.kt`. A tablet that doesn't have a setting is skipped, and something no tablet accepts is an error.

## Pair intercoms

Each tablet's page has an **Intercom paired with ...** switch for every other managed tablet. Turning it on or off changes both tablets. To pair them all with each other, run the `lighthamgr.pair_intercom` action without any fields.

Tablets only give Home Assistant a public key and work out the shared secret themselves, so it never passes through Home Assistant or your network. Someone able to alter traffic to Home Assistant (possible on plain `http://`) could swap those keys; pair on the tablets themselves, where you compare a code, if that worries you. Turn off **Let Home Assistant pair the intercom** on a tablet to keep it out.

## Update tablets that have no internet

Home Assistant checks GitHub for new LightHA versions every 6 hours, and each tablet has a **LightHA** update entity (LightHA 0.15.0 or newer).

Turn on **Get updates from Home Assistant** on a tablet, or its switch here, and the tablet gets updates from Home Assistant and never from GitHub. Then press **Install update** on the tablet's page, or **Install** on the update entity. The button is greyed out when there's nothing to install. Home Assistant checks the download against GitHub's checksum, and Android only accepts an app signed with LightHA's key.

- A tablet where LightHA is device owner installs without asking, also by itself every 6 hours while **Update LightHA by itself** is on. On others someone has to tap Install on the tablet.
- Turn this on before you cut a tablet's internet, or update it by hand once.

## Tablets that are off

Changes, pairings and updates wait for the tablet and are saved across restarts of Home Assistant. They show right away, with the attribute `waiting_for_tablet: true` until the tablet confirms them. A change made here wins over one made on the tablet in the meantime.

## Good to know

- A tablet has to have reported once before it can be changed while it's off.
- The Home Assistant login, the PIN and encryption can only be changed on the tablet.
- Turning on the wake word or calls needs the microphone permission to have been granted on the tablet.
