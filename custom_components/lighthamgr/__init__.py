"""Manage LightHA wall tablets from Home Assistant.

Tablets with "Let Home Assistant manage this tablet" on describe their settings in a `lightha_settings` event.
Changes go back through the tablet's own mobile_app notify action, so there is no extra connection or login.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol

from homeassistant.components.mobile_app.util import get_notify_service, webhook_id_from_device_id
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_ID, Platform
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, EVENT_SETTINGS, SIGNAL_REPORT

PLATFORMS = [Platform.NUMBER, Platform.SELECT, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
SET_SCHEMA = vol.Schema(
    {
        vol.Required("settings"): vol.All({cv.string: vol.Any(bool, int, float, str)}, vol.Length(min=1)),
        vol.Optional(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
    }
)


@dataclass
class Tablet:
    """A managed tablet, as of its last report."""

    device_id: str
    name: str
    settings: dict[str, dict[str, Any]] = field(default_factory=dict)


class Fleet:
    """Every tablet that has reported since Home Assistant started."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.tablets: dict[str, Tablet] = {}

    @callback
    def on_report(self, event: Event) -> None:
        """Take a tablet's report. Anyone allowed to fire events could send one, so only known tablets count."""
        device_id = event.data.get("device_id")
        if not isinstance(device_id, str) or not self._is_lightha(device_id):
            return
        if event.data.get("managed"):
            rows = event.data.get("settings")
            settings = {
                r["key"]: r
                for r in (rows if isinstance(rows, list) else [])
                if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("key", "name", "type")) and "value" in r
            }
            self.tablets[device_id] = Tablet(device_id, str(event.data.get("name") or "Tablet"), settings)
        else:
            self.tablets.pop(device_id, None)
        async_dispatcher_send(self.hass, SIGNAL_REPORT, device_id)

    def _is_lightha(self, device_id: str) -> bool:
        device = dr.async_get(self.hass).async_get(device_id)
        return device is not None and any(e.entry_id == device.config_entry_id for e in self._entries())

    def _entries(self) -> list[ConfigEntry]:
        return [e for e in self.hass.config_entries.async_entries("mobile_app") if e.data.get("app_name") == "LightHA"]

    async def send(self, webhook_id: str | None, message: str, data: dict[str, Any] | None = None) -> None:
        """Send a tablet a command through its notify action. Raises if it isn't connected."""
        service = get_notify_service(self.hass, webhook_id) if webhook_id else None
        if service is None:
            raise HomeAssistantError("The tablet isn't registered with Home Assistant")
        await self.hass.services.async_call("notify", service, {"message": message, "data": data or {}}, blocking=True)

    async def set(self, device_id: str, settings: dict[str, Any]) -> None:
        """Change settings on one tablet; its next report shows the result."""
        await self.send(webhook_id_from_device_id(self.hass, device_id), "lightha_set_settings", {"settings": settings})

    async def ask_all(self, _hass: HomeAssistant | None = None) -> None:
        """Ask every LightHA tablet to report. Ones that are off or not managed don't answer."""
        for entry in self._entries():
            try:
                await self.send(entry.data.get("webhook_id"), "lightha_get_settings")
            except HomeAssistantError:
                continue  # it reports by itself when it connects


type FleetEntry = ConfigEntry[Fleet]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the action that changes several tablets at once."""

    async def set_settings(call: ServiceCall) -> None:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("LightHA Manager isn't set up")
        fleet: Fleet = entries[0].runtime_data
        ids = call.data.get(ATTR_DEVICE_ID) or list(fleet.tablets)
        if unknown := [i for i in ids if i not in fleet.tablets]:
            raise ServiceValidationError(f"Not a managed LightHA tablet: {', '.join(unknown)}")
        if not ids:
            raise ServiceValidationError("No tablet is being managed yet")
        failed = []
        for device_id in ids:
            try:
                await fleet.set(device_id, call.data["settings"])
            except HomeAssistantError:
                failed.append(fleet.tablets[device_id].name if device_id in fleet.tablets else device_id)
        if failed:
            raise HomeAssistantError(f"Couldn't reach: {', '.join(failed)}. The other tablets were changed.")

    hass.services.async_register(DOMAIN, "set_settings", set_settings, SET_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FleetEntry) -> bool:
    """Listen for reports, then ask for them."""
    entry.runtime_data = fleet = Fleet(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(hass.bus.async_listen(EVENT_SETTINGS, fleet.on_report))
    entry.async_on_unload(async_at_started(hass, fleet.ask_all))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FleetEntry) -> bool:
    """Unload the entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
