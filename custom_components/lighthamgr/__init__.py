"""Manage LightHA wall tablets from Home Assistant.

Tablets with "Let Home Assistant manage this tablet" on describe their settings in a `lightha_settings` event.
Changes go back through the tablet's own mobile_app notify action, so there is no extra connection or login.
"""

from __future__ import annotations

from datetime import timedelta

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_ID, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, EVENT_SETTINGS
from .fleet import Fleet
from .releases import ApkView, UpdateView

PLATFORMS = [Platform.BUTTON, Platform.NUMBER, Platform.SELECT, Platform.SWITCH, Platform.UPDATE]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
RETRY = timedelta(seconds=30)
CHECK_RELEASES = timedelta(hours=6)
DEVICES = {vol.Optional(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string])}
SET_SCHEMA = vol.Schema({vol.Required("settings"): vol.All({cv.string: vol.Any(bool, int, float, str)}, vol.Length(min=1)), **DEVICES})
PAIR_SCHEMA = vol.Schema(DEVICES)

type FleetEntry = ConfigEntry[Fleet]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions that cover several tablets at once, and where tablets get updates."""

    def chosen(call: ServiceCall) -> tuple[Fleet, list[str]]:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("LightHA Manager isn't set up")
        fleet: Fleet = entries[0].runtime_data
        found = {i: fleet.tablet_id(i) for i in call.data.get(ATTR_DEVICE_ID) or fleet.tablets}
        if unknown := [i for i, tablet in found.items() if tablet is None]:
            raise ServiceValidationError(f"Not a managed LightHA tablet: {', '.join(unknown)}")
        ids = list(dict.fromkeys(tablet for tablet in found.values() if tablet))
        if not ids:
            raise ServiceValidationError("No tablet is being managed yet")
        return fleet, ids

    async def set_settings(call: ServiceCall) -> None:
        fleet, ids = chosen(call)
        await fleet.set(ids, call.data["settings"])

    async def pair(call: ServiceCall) -> None:
        fleet, ids = chosen(call)
        able = [i for i in ids if fleet.can_pair(i)]
        if call.data.get(ATTR_DEVICE_ID) and len(able) < len(ids):
            names = ", ".join(fleet.tablets[i].name for i in ids if i not in able)
            raise ServiceValidationError(f"Turn on Let Home Assistant pair the intercom on: {names}")
        if len(able) < 2:
            raise ServiceValidationError("Pairing needs two tablets that let Home Assistant pair the intercom")
        await fleet.pair_all(able)

    hass.http.register_view(UpdateView())
    hass.http.register_view(ApkView())
    hass.services.async_register(DOMAIN, "set_settings", set_settings, SET_SCHEMA)
    hass.services.async_register(DOMAIN, "pair_intercom", pair, PAIR_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FleetEntry) -> bool:
    """Show the tablets known so far, then listen for reports and ask for them."""
    entry.runtime_data = fleet = Fleet(hass)
    await fleet.load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(hass.bus.async_listen(EVENT_SETTINGS, fleet.on_report))
    entry.async_on_unload(async_track_time_interval(hass, fleet.deliver_all, RETRY))
    entry.async_on_unload(async_track_time_interval(hass, fleet.check_releases, CHECK_RELEASES))
    entry.async_on_unload(async_at_started(hass, fleet.ask_all))
    entry.async_create_background_task(hass, fleet.check_releases(), "lighthamgr releases")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FleetEntry) -> bool:
    """Unload the entities and save."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.save()
    return unloaded


async def async_remove_config_entry_device(hass: HomeAssistant, entry: FleetEntry, device: DeviceEntry) -> bool:
    """Let a tablet that's no longer managed be deleted."""
    return entry.runtime_data.tablet_id(device.id) is None
