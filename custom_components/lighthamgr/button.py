"""One press to update a tablet, usable only while there is an update for it."""

from __future__ import annotations

from awesomeversion import AwesomeVersion, AwesomeVersionException

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FleetEntry
from .entity import SettingEntity, add_settings
from .fleet import Fleet
from .update import FROM_HA


async def async_setup_entry(hass: HomeAssistant, entry: FleetEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add a button for every tablet that can get updates from Home Assistant."""
    add_settings(hass, entry, async_add_entities, FROM_HA, UpdateButton)


class UpdateButton(SettingEntity, ButtonEntity):
    """Installs the latest LightHA, like Install on the update entity."""

    _attr_entity_category = None  # with the tablet's controls, not among its settings

    def __init__(self, fleet: Fleet, device: DeviceEntry, key: str) -> None:
        super().__init__(fleet, device, key)
        self._attr_unique_id = f"{device.id}_install_update"
        self._attr_name = "Install update"

    @property
    def available(self) -> bool:
        tablet, latest = self._fleet.tablets.get(self._device_id), self._fleet.releases.version
        if tablet is None or latest is None or self.value is not True or self._fleet.updating(self._device_id):
            return False
        try:
            return AwesomeVersion(latest) > AwesomeVersion(tablet.version)
        except AwesomeVersionException:
            return False

    async def async_press(self) -> None:
        """Have the tablet install the latest version, now or when it's back."""
        await self._fleet.update(self._device_id)
