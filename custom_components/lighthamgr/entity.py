"""One device per tablet, with an entity for each of its settings."""

from __future__ import annotations

from typing import Any

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntry, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FleetEntry
from .const import DOMAIN, SIGNAL_REPORT
from .fleet import Fleet


def tablet_device(device: DeviceEntry) -> DeviceInfo:
    """The tablet's device in this integration, from its mobile_app one. A device belongs to a single integration."""
    return DeviceInfo(
        identifiers={(DOMAIN, device.id)},
        name=device.name_by_user or device.name,
        manufacturer=device.manufacturer,
        model=device.model,
        via_device_id=device.id,
    )


class SettingEntity(Entity):
    """A setting: what was asked for while the tablet hasn't confirmed it, else what the tablet last reported."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, fleet: Fleet, device: DeviceEntry, key: str) -> None:
        self._fleet = fleet
        self._device_id = device.id
        self._key = key
        self._attr_unique_id = f"{device.id}_{key}"
        self._attr_name = self.row["name"]
        self._attr_device_info = tablet_device(device)

    @property
    def row(self) -> dict[str, Any]:
        """The tablet's description of this setting; empty when it isn't managed."""
        tablet = self._fleet.tablets.get(self._device_id)
        return tablet.settings.get(self._key, {}) if tablet else {}

    @property
    def waiting(self) -> bool:
        """Whether the tablet still has to confirm a change."""
        pending = self._fleet.pending.get(self._device_id)
        return pending is not None and self._key in pending.settings

    @property
    def value(self) -> Any:
        return self._fleet.pending[self._device_id].settings[self._key] if self.waiting else self.row.get("value")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"waiting_for_tablet": self.waiting}

    @property
    def available(self) -> bool:
        return bool(self.row)

    async def async_added_to_hass(self) -> None:
        @callback
        def reported(device_id: str) -> None:
            if device_id == self._device_id:
                self.async_write_ha_state()

        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_REPORT, reported))

    async def send(self, value: Any) -> None:
        """Change it on the tablet, now or when it's back."""
        await self._fleet.set([self._device_id], {self._key: value})


@callback
def add_settings(hass: HomeAssistant, entry: FleetEntry, add: AddConfigEntryEntitiesCallback, kind: str, cls: type[SettingEntity]) -> None:
    """Add an entity for every setting of this kind, or with this key, the first time a tablet reports it."""
    fleet = entry.runtime_data
    known: set[tuple[str, str]] = set()

    @callback
    def reported(device_id: str) -> None:
        tablet = fleet.tablets.get(device_id)
        device = dr.async_get(hass).async_get(device_id)
        if tablet is None or device is None:
            return
        new = [k for k, row in tablet.settings.items() if kind in (k, row["type"]) and (device_id, k) not in known]
        known.update((device_id, k) for k in new)
        add([cls(fleet, device, k) for k in new])

    for device_id in fleet.tablets:
        reported(device_id)
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_REPORT, reported))
