"""Setup from the UI: nothing to fill in, tablets are found by themselves."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class LightHAMgrConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry covers every tablet."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm, then create the entry."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="LightHA Manager", data={})
