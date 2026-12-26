"""Whole-number settings."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FleetEntry
from .entity import SettingEntity, add_settings


async def async_setup_entry(hass: HomeAssistant, entry: FleetEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add numbers as tablets report."""
    add_settings(hass, entry, async_add_entities, "number", SettingNumber)


class SettingNumber(SettingEntity, NumberEntity):
    """A whole-number setting."""

    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    @property
    def native_min_value(self) -> float:
        return self.row.get("min", 0)

    @property
    def native_max_value(self) -> float:
        return self.row.get("max", 100)

    @property
    def native_value(self) -> float | None:
        return self.row.get("value")

    async def async_set_native_value(self, value: float) -> None:
        await self.send(int(value))
