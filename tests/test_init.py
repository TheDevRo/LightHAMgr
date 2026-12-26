"""Runs against Home Assistant's real mobile_app integration, with a WebSocket client playing the tablet."""

import custom_components.lighthamgr  # noqa: F401  before the test plugin's own custom_components folder is found
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component

SETTINGS = [
    {"key": "quickStart", "name": "Talk right after the wake word", "page": "Voice", "type": "switch", "value": False},
    {"key": "noiseSuppression", "name": "Noise suppression", "page": "Voice", "type": "select", "value": "Off", "options": ["Off", "Low", "High"]},
    {"key": "screensaverMinutes", "name": "Screensaver after", "page": "Screen", "type": "number", "value": 5, "min": 0, "max": 240},
]


@pytest.fixture(autouse=True)
def custom(enable_custom_integrations):
    """Load custom_components from this repo."""


async def register(client, app_name="LightHA", device_id="abc"):
    """Register an app the way LightHA does; returns its webhook."""
    r = await client.post("/api/mobile_app/registrations", json={
        "app_id": "home.kiosk", "app_name": app_name, "app_version": "0.14.0", "device_id": device_id, "device_name": f"Tablet {device_id}",
        "manufacturer": "Amazon", "model": "KFTRWI", "os_name": "Android", "os_version": "11", "supports_encryption": False,
        "app_data": {"push_websocket_channel": True}})
    assert r.status == 201
    return (await r.json())["webhook_id"]


def device_of(hass, device_id):
    return next(d.id for d in dr.async_get(hass).devices if ("mobile_app", device_id) in d.identifiers)


async def report(client, webhook, device, settings=SETTINGS, managed=True):
    r = await client.post(f"/api/webhook/{webhook}", json={"type": "fire_event", "data": {"event_type": "lightha_settings", "event_data": {
        "device_id": device, "name": "Kitchen", "version": "0.14.0", "managed": managed, "settings": settings}}})
    assert r.status == 200


@pytest.fixture
async def fleet(hass, hass_client, hass_ws_client):
    """LightHA Manager with one connected, managed tablet."""
    assert await async_setup_component(hass, "notify", {})
    assert await async_setup_component(hass, "mobile_app", {})
    client = await hass_client()
    webhook = await register(client)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "mobile_app/push_notification_channel", "webhook_id": webhook})
    assert (await ws.receive_json())["success"]
    entry = MockConfigEntry(domain="lighthamgr", title="LightHA Manager")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert (await ws.receive_json())["event"]["message"] == "lightha_get_settings"  # asked at start
    device = device_of(hass, "abc")
    await report(client, webhook, device)
    await hass.async_block_till_done()
    return client, webhook, ws, device, entry


def entity(hass, platform, device, key):
    return er.async_get(hass).async_get_entity_id(platform, "lighthamgr", f"{device}_{key}")


async def test_settings_become_entities_on_the_tablets_device(hass, fleet):
    _, _, _, device, _ = fleet
    assert hass.states.get(entity(hass, "switch", device, "quickStart")).state == "off"
    select = hass.states.get(entity(hass, "select", device, "noiseSuppression"))
    assert (select.state, select.attributes["options"]) == ("Off", ["Off", "Low", "High"])
    assert float(hass.states.get(entity(hass, "number", device, "screensaverMinutes")).state) == 5
    assert er.async_get(hass).async_get(entity(hass, "switch", device, "quickStart")).device_id == device


async def test_a_change_reaches_the_tablet_and_shows_once_reported(hass, fleet):
    client, webhook, ws, device, _ = fleet
    for platform, service, key, data, sent in (
        ("switch", "turn_on", "quickStart", {}, True),
        ("select", "select_option", "noiseSuppression", {"option": "Low"}, "Low"),
        ("number", "set_value", "screensaverMinutes", {"value": 10}, 10),
    ):
        await hass.services.async_call(platform, service, {"entity_id": entity(hass, platform, device, key), **data}, blocking=True)
        event = (await ws.receive_json())["event"]
        assert event["message"] == "lightha_set_settings"
        assert event["data"] == {"settings": {key: sent}}
    switch = entity(hass, "switch", device, "quickStart")
    assert hass.states.get(switch).state == "off"  # not until the tablet says so
    await report(client, webhook, device, [{**SETTINGS[0], "value": True}, *SETTINGS[1:]])
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "on"


async def test_the_action_changes_all_tablets(hass, fleet):
    _, _, ws, device, _ = fleet
    await hass.services.async_call("lighthamgr", "set_settings", {"settings": {"quickStart": True, "noiseSuppression": "High"}}, blocking=True)
    assert (await ws.receive_json())["event"]["data"] == {"settings": {"quickStart": True, "noiseSuppression": "High"}}
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("lighthamgr", "set_settings", {"settings": {"quickStart": True}, "device_id": "nope"}, blocking=True)


async def test_turning_management_off_and_offline_tablets(hass, fleet):
    client, webhook, ws, device, _ = fleet
    switch = entity(hass, "switch", device, "quickStart")
    await ws.close()
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await report(client, webhook, device, [], managed=False)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "unavailable"
    await report(client, webhook, device)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "off"


async def test_only_lightha_tablets_count(hass, fleet):
    client, _, _, _, entry = fleet
    webhook = await register(client, "Home Assistant", "phone")
    await hass.async_block_till_done()
    await report(client, webhook, device_of(hass, "phone"))
    await report(client, webhook, "made-up")
    await hass.async_block_till_done()
    assert len(entry.runtime_data.tablets) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
