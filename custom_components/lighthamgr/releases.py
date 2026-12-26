"""LightHA releases: Home Assistant gets them from GitHub, and tablets without internet get them from here."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
import re
import time

import aiohttp
from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
LATEST = "https://api.github.com/repos/TheDevRo/LightHA/releases/latest"
DOWNLOADS = "https://github.com/TheDevRo/LightHA/releases/download/"
FRESH = 15 * 60  # seconds a check stays good for when a tablet asks
TIMEOUT = aiohttp.ClientTimeout(total=90)


class Releases:
    """The latest release, and its APK once a tablet needs it."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.version: str | None = None
        self.page: str | None = None
        self._url = ""
        self._sha256 = ""
        self._checked: float | None = None
        self._lock = asyncio.Lock()
        self._dir = Path(hass.config.cache_path(DOMAIN))

    @property
    def stale(self) -> bool:
        """Whether the last check is too old to answer a tablet with."""
        return self._checked is None or time.monotonic() - self._checked > FRESH

    async def check(self) -> None:
        """Look for a new release. If GitHub can't be reached, the last one found stays."""
        self._checked = time.monotonic()
        try:
            response = await async_get_clientsession(self.hass).get(LATEST, timeout=TIMEOUT)
            response.raise_for_status()
            release = await response.json()
            version = release["tag_name"].removeprefix("v")
            apk = next(a for a in release["assets"] if a["name"].endswith(".apk"))
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", apk.get("digest") or "")
            if not re.fullmatch(r"\d+(\.\d+)*", version) or not digest or not apk["browser_download_url"].startswith(DOWNLOADS):
                raise ValueError("unexpected release")
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError, AttributeError, StopIteration) as err:
            _LOGGER.warning("Couldn't check for a new LightHA version: %r", err)
            return
        self.version, self.page = version, release.get("html_url")
        self._url, self._sha256 = apk["browser_download_url"], digest[1]

    async def apk(self) -> Path:
        """The latest APK, downloaded once and checked against GitHub's checksum."""
        async with self._lock:
            if self.version is None:
                raise HomeAssistantError("Home Assistant hasn't found a LightHA release on GitHub yet")
            url, sha256 = self._url, self._sha256
            path = self._dir / f"{sha256}.apk"
            if await self.hass.async_add_executor_job(path.is_file):
                return path
            try:
                response = await async_get_clientsession(self.hass).get(url, timeout=TIMEOUT)
                response.raise_for_status()
                data = await response.read()
            except (aiohttp.ClientError, TimeoutError) as err:
                raise HomeAssistantError(f"Couldn't download LightHA from GitHub: {err!r}") from err

            def save() -> None:
                if hashlib.sha256(data).hexdigest() != sha256:
                    raise HomeAssistantError("The LightHA download doesn't match GitHub's checksum")
                self._dir.mkdir(parents=True, exist_ok=True)
                for old in self._dir.iterdir():
                    old.unlink()
                part = path.with_suffix(".part")
                part.write_bytes(data)
                part.replace(path)

            try:
                await self.hass.async_add_executor_job(save)
            except OSError as err:
                raise HomeAssistantError(f"Couldn't save LightHA: {err}") from err
            return path


class UpdateView(HomeAssistantView):
    """Tells a signed-in tablet the latest version."""

    url = "/api/lighthamgr/update"
    name = "api:lighthamgr:update"

    async def get(self, request: web.Request) -> web.Response:
        """Return the version, checking GitHub first if that's a while ago."""
        entries = request.app["hass"].config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            return self.json_message("LightHA Manager isn't set up", 503)
        fleet = entries[0].runtime_data
        if fleet.releases.stale:
            await fleet.check_releases()
        if fleet.releases.version is None:
            return self.json_message("No LightHA release found", 503)
        return self.json({"version": fleet.releases.version})


class ApkView(HomeAssistantView):
    """Gives a signed-in tablet the APK."""

    url = "/api/lighthamgr/update/{version}.apk"
    name = "api:lighthamgr:update:apk"

    async def get(self, request: web.Request, version: str) -> web.StreamResponse:
        """Return the APK of the latest version, and only that one."""
        entries = request.app["hass"].config_entries.async_loaded_entries(DOMAIN)
        if not entries or entries[0].runtime_data.releases.version != version:
            return self.json_message("Not the latest version", 410)
        try:
            path = await entries[0].runtime_data.releases.apk()
        except HomeAssistantError as err:
            _LOGGER.warning("%s", err)
            return self.json_message(str(err), 503)
        return web.FileResponse(path, headers={"Content-Type": "application/vnd.android.package-archive"})
