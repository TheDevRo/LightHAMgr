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

The setting keys are listed in LightHA's `Managed.kt`. A tablet ignores keys and values it doesn't know.

## Good to know

- An entity shows what the tablet last reported, so a change appears a second or two after you make it.
- After a restart, entities are unavailable until their tablet reports. A tablet that's off can't be changed, and changes aren't queued.
- The Home Assistant login, the PIN, encryption and intercom pairings can only be changed on the tablet.
- Turning on the wake word or calls needs the microphone permission to have been granted on the tablet.
