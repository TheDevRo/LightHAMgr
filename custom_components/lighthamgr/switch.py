"""On/off settings."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FleetEntry
from .entity import SettingEntity, add_settings


async def async_setup_entry(hass: HomeAssistant, entry: FleetEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add switches as tablets report."""
    add_settings(hass, entry, async_add_entities, "switch", SettingSwitch)


class SettingSwitch(SettingEntity, SwitchEntity):
    """An on/off setting."""

    @property
    def is_on(self) -> bool | None:
        return self.row.get("value")

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.send(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.send(False)
