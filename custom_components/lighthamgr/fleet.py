"""What Home Assistant knows about each tablet, and what each still has to be told."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations
import logging
from typing import Any
from uuid import uuid4

from homeassistant.components.mobile_app.util import get_notify_service, webhook_id_from_device_id
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store

from .const import DOMAIN, SIGNAL_REPORT
from .releases import Releases

_LOGGER = logging.getLogger(__name__)
SAVE_DELAY = 1


@dataclass
class Tablet:
    """A managed tablet, as of its last report."""

    name: str
    settings: dict[str, dict[str, Any]] = field(default_factory=dict)
    # {id, key, paired}: its intercom id, public key and the ids it's paired with. None = it may not be paired from here.
    intercom: dict[str, Any] | None = None
    version: str = ""
    update: str = ""  # how its last update went, in its own words; "downloading" while it's at it


@dataclass
class Pending:
    """Changes a tablet hasn't confirmed. The id changes with every edit, so confirming an older batch clears nothing."""

    id: str = ""
    settings: dict[str, Any] = field(default_factory=dict)
    pairs: dict[str, bool] = field(default_factory=dict)  # other tablet's device id -> paired or not
    update: bool = False


def clean(row: dict[str, Any], value: Any) -> Any:
    """The value as the tablet reports it, or None if it doesn't fit this setting."""
    text = str(value).lower()
    if row["type"] == "switch":
        return {"true": True, "on": True, "1": True, "false": False, "off": False, "0": False}.get(text)
    if row["type"] == "select":
        return next((o for o in row.get("options", []) if o.lower() == text), None)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() and row.get("min", 0) <= number <= row.get("max", 100) else None


def _intercom(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) and data[k] for k in ("id", "key")):
        return None
    paired = data.get("paired")
    return {"id": data["id"], "key": data["key"], "paired": [p for p in paired if isinstance(p, str)] if isinstance(paired, list) else []}


class Fleet:
    """Every managed tablet. Kept on disk, so tablets that are off can still be seen and changed."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.tablets: dict[str, Tablet] = {}
        self.pending: dict[str, Pending] = {}
        self.releases = Releases(hass)
        self._store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN, private=True)

    async def load(self) -> None:
        """Read what was known before the restart, minus tablets removed from Home Assistant since."""
        data = await self._store.async_load() or {}
        self.tablets = {i: Tablet(**t) for i, t in data.get("tablets", {}).items() if self._entry_of(i)}
        self.pending = {i: Pending(**p) for i, p in data.get("pending", {}).items() if i in self.tablets}

    def _data(self) -> dict[str, Any]:
        return {"tablets": {i: vars(t) for i, t in self.tablets.items()}, "pending": {i: vars(p) for i, p in self.pending.items()}}

    async def save(self) -> None:
        """Write now, so a reload doesn't read the file before a delayed save."""
        await self._store.async_save(self._data())

    @callback
    def _changed(self, device_id: str) -> None:
        self._store.async_delay_save(self._data, SAVE_DELAY)
        async_dispatcher_send(self.hass, SIGNAL_REPORT, device_id)

    def tablet_id(self, device_id: str) -> str | None:
        """The managed tablet behind a device: this integration's own, or the mobile_app one tablets are known by."""
        device = dr.async_get(self.hass).async_get(device_id)
        ids = [device_id, *(i[1] for i in device.identifiers if i[0] == DOMAIN)] if device else [device_id]
        return next((i for i in ids if i in self.tablets), None)

    def _entries(self) -> list[ConfigEntry]:
        return [e for e in self.hass.config_entries.async_entries("mobile_app") if e.data.get("app_name") == "LightHA"]

    def _entry_of(self, device_id: str) -> ConfigEntry | None:
        device = dr.async_get(self.hass).async_get(device_id)
        return next((e for e in self._entries() if device and e.entry_id == device.config_entry_id), None)

    @callback
    def on_report(self, event: Event) -> None:
        """Take a tablet's report.

        Any mobile app can fire this event, so it only counts for a LightHA tablet signed in as the same user:
        otherwise another account could swap in its own intercom key.
        """
        device_id = event.data.get("device_id")
        entry = self._entry_of(device_id) if isinstance(device_id, str) else None
        if entry is None or event.context.user_id != entry.data.get("user_id"):
            return
        if not event.data.get("managed"):
            self.tablets.pop(device_id, None)
            self.pending.pop(device_id, None)
            self._changed(device_id)
            return
        rows = event.data.get("settings")
        settings = {
            r["key"]: r
            for r in (rows if isinstance(rows, list) else [])
            if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("key", "name", "type")) and "value" in r
        }
        self.tablets[device_id] = Tablet(
            str(event.data.get("name") or "Tablet"),
            settings,
            _intercom(event.data.get("intercom")),
            str(event.data.get("version") or ""),
            str(event.data.get("update") or ""),
        )
        if (waiting := self.pending.get(device_id)) and event.data.get("applied") == waiting.id:
            del self.pending[device_id]
        self._changed(device_id)
        if device_id in self.pending:
            self.hass.async_create_task(self._deliver(device_id))

    def paired(self, a: str, b: str) -> bool:
        """Whether two tablets are paired, or will be once they've heard."""
        for one, other in ((a, b), (b, a)):
            if (waiting := self.pending.get(one)) and other in waiting.pairs:
                return waiting.pairs[other]
        x, y = self.tablets[a].intercom, self.tablets[b].intercom
        return bool(x and y and y["id"] in x["paired"] and x["id"] in y["paired"])

    def can_pair(self, device_id: str) -> bool:
        """Whether the tablet lets Home Assistant pair it."""
        return device_id in self.tablets and self.tablets[device_id].intercom is not None

    async def set(self, device_ids: list[str], changes: dict[str, Any]) -> None:
        """Change settings. Each tablet gets what it supports; something none of them supports is an error."""
        fits = {
            i: {k: v for k, raw in changes.items() if (row := self.tablets[i].settings.get(k)) and (v := clean(row, raw)) is not None}
            for i in device_ids
        }
        if bad := [k for k in changes if not any(k in f for f in fits.values())]:
            raise ServiceValidationError(f"No tablet accepts: {', '.join(f'{k}={changes[k]}' for k in bad)}")
        for device_id, settings in fits.items():
            if settings:
                self._waiting(device_id).settings.update(settings)
                self._changed(device_id)
                await self._deliver(device_id)

    async def pair(self, a: str, b: str, on: bool) -> None:
        """Pair or unpair two tablets, on both sides."""
        for one, other in ((a, b), (b, a)):
            self._waiting(one).pairs[other] = on
        for one in (a, b):
            self._changed(one)
            await self._deliver(one)

    async def pair_all(self, device_ids: list[str]) -> None:
        """Pair every one of these tablets with every other. Ones already paired keep their key."""
        for a, b in combinations(device_ids, 2):
            if not self.paired(a, b):
                await self.pair(a, b, True)

    async def check_releases(self, _now: datetime | None = None) -> None:
        """Look for a new LightHA and show it on every tablet."""
        await self.releases.check()
        for device_id in self.tablets:
            async_dispatcher_send(self.hass, SIGNAL_REPORT, device_id)

    def updating(self, device_id: str) -> bool:
        """Whether an update is waiting for the tablet or being downloaded by it."""
        waiting, tablet = self.pending.get(device_id), self.tablets.get(device_id)
        return bool(waiting and waiting.update) or bool(tablet and tablet.update == "downloading")

    async def update(self, device_id: str) -> None:
        """Have a tablet install the latest LightHA. Downloads it first, so a problem with that shows up here."""
        await self.releases.apk()
        self._waiting(device_id).update = True
        self._changed(device_id)
        await self._deliver(device_id)

    def _waiting(self, device_id: str) -> Pending:
        waiting = self.pending.setdefault(device_id, Pending())
        waiting.id = uuid4().hex
        return waiting

    async def deliver_all(self, _now: datetime | None = None) -> None:
        """Try again for every tablet that hasn't confirmed its changes."""
        for device_id in list(self.pending):
            await self._deliver(device_id)

    async def _deliver(self, device_id: str) -> None:
        """Send a tablet everything it hasn't confirmed. Harmless twice. If it's off, the next report or timer tries again."""
        if (waiting := self.pending.get(device_id)) is None:
            return
        data: dict[str, Any] = {"request": waiting.id, "settings": dict(waiting.settings), "pair": [], "unpair": [], "update": waiting.update}
        for other, on in waiting.pairs.items():
            tablet = self.tablets.get(other)
            if tablet is None or tablet.intercom is None:
                continue
            if on:
                data["pair"].append({"id": tablet.intercom["id"], "name": tablet.name, "key": tablet.intercom["key"]})
            else:
                data["unpair"].append(tablet.intercom["id"])
        try:
            await self._send(webhook_id_from_device_id(self.hass, device_id), "lightha_set_settings", data)
        except HomeAssistantError as err:
            _LOGGER.debug("%s isn't connected, will try again: %s", device_id, err)

    async def ask_all(self, _hass: HomeAssistant | None = None) -> None:
        """Ask every LightHA tablet to report. Ones that are off or not managed don't answer."""
        for entry in self._entries():
            try:
                await self._send(entry.data.get("webhook_id"), "lightha_get_settings", {})
            except HomeAssistantError:
                continue  # it reports by itself when it connects

    async def _send(self, webhook_id: str | None, message: str, data: dict[str, Any]) -> None:
        """Send a command through the tablet's notify action. Raises if it isn't connected."""
        service = get_notify_service(self.hass, webhook_id) if webhook_id else None
        if service is None:
            raise HomeAssistantError("The tablet isn't registered with Home Assistant")
        await self.hass.services.async_call("notify", service, {"message": message, "data": data}, blocking=True)
