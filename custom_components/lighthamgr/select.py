"""Settings with a list of choices."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FleetEntry
from .entity import SettingEntity, add_settings


async def async_setup_entry(hass: HomeAssistant, entry: FleetEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add selects as tablets report."""
    add_settings(hass, entry, async_add_entities, "select", SettingSelect)


class SettingSelect(SettingEntity, SelectEntity):
    """A setting with a list of choices."""

    @property
    def options(self) -> list[str]:
        return self.row.get("options", [])

    @property
    def current_option(self) -> str | None:
        return self.row.get("value") or None

    async def async_select_option(self, option: str) -> None:
        await self.send(option)
