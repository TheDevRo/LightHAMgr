"""On/off settings."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FleetEntry
from .const import SIGNAL_REPORT
from .entity import SettingEntity, add_settings, tablet_device
from .fleet import Fleet


async def async_setup_entry(hass: HomeAssistant, entry: FleetEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add switches as tablets report."""
    add_settings(hass, entry, async_add_entities, "switch", SettingSwitch)
    fleet = entry.runtime_data
    known: set[tuple[str, str]] = set()

    @callback
    def pairable(_device_id: str | None = None) -> None:
        """Add a switch on both tablets for every two that can be paired."""
        devices = {i: d for i in fleet.tablets if fleet.can_pair(i) and (d := dr.async_get(hass).async_get(i))}
        new = [(a, b) for a in devices for b in devices if a != b and (a, b) not in known]
        known.update(new)
        async_add_entities([PairSwitch(fleet, devices[a], b) for a, b in new])

    pairable()
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_REPORT, pairable))


class SettingSwitch(SettingEntity, SwitchEntity):
    """An on/off setting."""

    @property
    def is_on(self) -> bool | None:
        return self.value

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.send(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.send(False)


class PairSwitch(SwitchEntity):
    """Whether this tablet's intercom is paired with another one's. Both tablets have this switch."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, fleet: Fleet, device: DeviceEntry, other: str) -> None:
        self._fleet = fleet
        self._pair = (device.id, other)
        self._attr_unique_id = f"{device.id}_pair_{other}"
        self._attr_name = f"Intercom paired with {fleet.tablets[other].name}"
        self._attr_device_info = tablet_device(device)

    @property
    def available(self) -> bool:
        return all(self._fleet.can_pair(i) for i in self._pair)

    @property
    def is_on(self) -> bool | None:
        return self._fleet.paired(*self._pair) if self.available else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        a, b = self._pair
        return {"waiting_for_tablet": any((p := self._fleet.pending.get(x)) is not None and y in p.pairs for x, y in ((a, b), (b, a)))}

    async def async_added_to_hass(self) -> None:
        @callback
        def reported(device_id: str) -> None:
            if device_id in self._pair:
                self.async_write_ha_state()

        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_REPORT, reported))

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self.is_on:
            await self._fleet.pair(*self._pair, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._fleet.pair(*self._pair, False)
