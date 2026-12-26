# LightHA Manager

A Home Assistant integration to manage [LightHA](https://github.com/TheDevRo/LightHA) wall tablets from one place. Each tablet's screen, appearance, voice and intercom settings show up on its device page as switches, dropdowns and numbers.

It uses the connection LightHA already has with Home Assistant: no extra ports, logins or cloud.

## Setup

Needs Home Assistant 2026.10 or newer.

1. Copy `custom_components/lighthamgr` into your `config/custom_components` and restart Home Assistant. Once this repository is public, HACS can do it: add `https://github.com/TheDevRo/LightHAMgr` as a custom repository (type: Integration).
2. Go to Settings > Devices & services > Add integration > **LightHA Manager**.
3. On each tablet, turn on Settings > This tablet > **Report this tablet to Home Assistant**, then **Let Home Assistant manage this tablet**. This needs a LightHA version that has the second switch.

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

## Tablets that are off

Changes and pairings wait for the tablet and are saved across restarts of Home Assistant. They show right away, with the attribute `waiting_for_tablet: true` until the tablet confirms them. A change made here wins over one made on the tablet in the meantime.

## Good to know

- A tablet has to have reported once before it can be changed while it's off.
- The Home Assistant login, the PIN and encryption can only be changed on the tablet.
- Turning on the wake word or calls needs the microphone permission to have been granted on the tablet.
