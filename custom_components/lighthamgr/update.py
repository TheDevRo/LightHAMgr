"""LightHA itself: which version a tablet has, and installing the latest."""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FleetEntry
from .entity import SettingEntity, add_settings
from .fleet import Fleet

FROM_HA = "updateFromHa"


async def async_setup_entry(hass: HomeAssistant, entry: FleetEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add an update for every tablet that can get them from Home Assistant."""
    add_settings(hass, entry, async_add_entities, FROM_HA, TabletUpdate)


class TabletUpdate(SettingEntity, UpdateEntity):
    """The tablet's LightHA. Can be installed from here while the tablet's Get updates from Home Assistant is on."""

    _attr_title = "LightHA"

    def __init__(self, fleet: Fleet, device: DeviceEntry, key: str) -> None:
        super().__init__(fleet, device, key)
        self._attr_unique_id = f"{device.id}_update"
        self._attr_name = "LightHA"

    @property
    def _queued(self) -> bool:
        pending = self._fleet.pending.get(self._device_id)
        return pending is not None and pending.update

    @property
    def _status(self) -> str:
        tablet = self._fleet.tablets.get(self._device_id)
        return tablet.update if tablet else ""

    @property
    def supported_features(self) -> UpdateEntityFeature:
        return UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS if self.value is True else UpdateEntityFeature(0)

    @property
    def installed_version(self) -> str | None:
        tablet = self._fleet.tablets.get(self._device_id)
        return tablet.version or None if tablet else None

    @property
    def latest_version(self) -> str | None:
        return self._fleet.releases.version

    @property
    def release_url(self) -> str | None:
        return self._fleet.releases.page

    @property
    def in_progress(self) -> bool:
        return self._queued or self._status == "downloading"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"waiting_for_tablet": self._queued, "tablet_status": self._status}

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """Have the tablet install the latest version, now or when it's back."""
        await self._fleet.update(self._device_id)
