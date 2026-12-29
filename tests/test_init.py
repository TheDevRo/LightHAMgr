"""Runs against Home Assistant's real mobile_app integration, with a WebSocket client playing the tablet."""

import custom_components.lighthamgr  # noqa: F401  before the test plugin's own custom_components folder is found
import hashlib
import json
from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

SETTINGS = [
    {"key": "quickStart", "name": "Talk right after the wake word", "page": "Voice", "type": "switch", "value": False},
    {"key": "noiseSuppression", "name": "Noise suppression", "page": "Voice", "type": "select", "value": "Off", "options": ["Off", "Low", "High"]},
    {"key": "screensaverMinutes", "name": "Screensaver after", "page": "Screen", "type": "number", "value": 5, "min": 0, "max": 240},
]


LATEST = "https://api.github.com/repos/TheDevRo/LightHA/releases/latest"
APK_URL = "https://github.com/TheDevRo/LightHA/releases/download/v0.15.0/LightHA-0.15.0.apk"
APK = b"the apk"
RELEASE = {"tag_name": "v0.15.0", "html_url": "https://github.com/TheDevRo/LightHA/releases/tag/v0.15.0", "assets": [
    {"name": "LightHA-0.15.0.apk", "browser_download_url": APK_URL, "digest": "sha256:" + hashlib.sha256(APK).hexdigest()}]}
FROM_HA = {"key": "updateFromHa", "name": "Get updates from Home Assistant", "page": "This tablet", "type": "switch", "value": True}


@pytest.fixture(autouse=True)
def custom(hass, enable_custom_integrations, aioclient_mock, tmp_path):
    """Load custom_components from this repo, with a pretend GitHub."""
    hass.config.cache_path = lambda *p: str(tmp_path.joinpath(*p))
    aioclient_mock.get(LATEST, json=RELEASE)
    aioclient_mock.get(APK_URL, content=APK)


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


async def report(client, webhook, device, settings=SETTINGS, managed=True, applied="", intercom=None, name="Kitchen", version="0.14.0", update=""):
    r = await client.post(f"/api/webhook/{webhook}", json={"type": "fire_event", "data": {"event_type": "lightha_settings", "event_data": {
        "device_id": device, "name": name, "version": version, "update": update, "managed": managed, "settings": settings, "applied": applied, "intercom": intercom}}})
    assert r.status == 200


@pytest.fixture
async def fleet(hass, hass_client, hass_ws_client):
    """LightHA Manager with one connected, managed tablet."""
    assert await async_setup_component(hass, "notify", {})
    assert await async_setup_component(hass, "mobile_app", {})
    assert await async_setup_component(hass, "lighthamgr", {})  # the test server takes no new addresses once it runs; HA's own does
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


async def test_each_tablet_is_a_device_with_its_settings(hass, fleet):
    _, _, _, device, _ = fleet
    assert hass.states.get(entity(hass, "switch", device, "quickStart")).state == "off"
    select = hass.states.get(entity(hass, "select", device, "noiseSuppression"))
    assert (select.state, select.attributes["options"]) == ("Off", ["Off", "Low", "High"])
    assert float(hass.states.get(entity(hass, "number", device, "screensaverMinutes")).state) == 5
    entry = fleet[-1]
    [own] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert (own.name, own.manufacturer, own.via_device_id) == ("Tablet abc", "Amazon", device)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert len(entities) == 3 and {e.device_id for e in entities} == {own.id}


async def test_entities_from_0_2_0_move_to_the_new_device(hass, fleet):
    """There they were on the mobile_app device. Their ids, which dashboards and automations use, must stay."""
    device, entry = fleet[-2:]
    registry = er.async_get(hass)
    old = entity(hass, "switch", device, "quickStart")
    assert await hass.config_entries.async_unload(entry.entry_id)
    registry.async_update_entity(old, device_id=device, new_entity_id="switch.my_own_name")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    [own] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert entity(hass, "switch", device, "quickStart") == "switch.my_own_name"
    assert registry.async_get("switch.my_own_name").device_id == own.id


async def test_actions_take_either_device_and_only_unmanaged_tablets_can_be_deleted(hass, fleet):
    client, webhook, ws, device, entry = fleet
    [own] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    for ids in ([own.id], [device], [own.id, device]):
        await hass.services.async_call("lighthamgr", "set_settings", {"settings": {"quickStart": True}, "device_id": ids}, blocking=True)
        assert (await ws.receive_json())["event"]["data"]["settings"] == {"quickStart": True}
    assert not await custom_components.lighthamgr.async_remove_config_entry_device(hass, entry, own)
    await report(client, webhook, device, [], managed=False)
    await hass.async_block_till_done()
    assert await custom_components.lighthamgr.async_remove_config_entry_device(hass, entry, own)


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
        assert event["data"]["settings"][key] == sent
    switch = entity(hass, "switch", device, "quickStart")
    assert (hass.states.get(switch).state, hass.states.get(switch).attributes["waiting_for_tablet"]) == ("on", True)
    # Confirmed: from here on the tablet's own values count, even where it did something else.
    await report(client, webhook, device, [{**SETTINGS[0], "value": True}, *SETTINGS[1:]], applied=event["data"]["request"])
    await hass.async_block_till_done()
    assert (hass.states.get(switch).state, hass.states.get(switch).attributes["waiting_for_tablet"]) == ("on", False)
    assert hass.states.get(entity(hass, "select", device, "noiseSuppression")).state == "Off"


async def test_the_action_changes_all_tablets(hass, fleet):
    _, _, ws, device, _ = fleet
    await hass.services.async_call("lighthamgr", "set_settings", {"settings": {"quickStart": True, "noiseSuppression": "High"}}, blocking=True)
    assert (await ws.receive_json())["event"]["data"]["settings"] == {"quickStart": True, "noiseSuppression": "High"}
    for bad in ({"noiseSuppression": "Loud"}, {"screensaverMinutes": 999}, {"pin": "1234"}):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call("lighthamgr", "set_settings", {"settings": bad}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("lighthamgr", "set_settings", {"settings": {"quickStart": True}, "device_id": "nope"}, blocking=True)


async def connect(hass, hass_ws_client, webhook):
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "mobile_app/push_notification_channel", "webhook_id": webhook})
    assert (await ws.receive_json())["success"]
    return ws


async def test_changes_wait_for_a_tablet_thats_off(hass, fleet, hass_ws_client, hass_storage):
    client, webhook, ws, device, entry = fleet
    switch = entity(hass, "switch", device, "quickStart")
    await ws.close()
    await hass.async_block_till_done()
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await hass.services.async_call("lighthamgr", "set_settings", {"settings": {"screensaverMinutes": 7}}, blocking=True)
    # The integration restarts meanwhile: the tablet is still there, and so is the change.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    json.dumps(hass_storage["lighthamgr"])
    assert (hass.states.get(switch).state, hass.states.get(switch).attributes["waiting_for_tablet"]) == ("on", True)
    # It connects, and reports its old values: it gets both changes at once.
    ws = await connect(hass, hass_ws_client, webhook)
    await report(client, webhook, device)
    await hass.async_block_till_done()
    first = (await ws.receive_json())["event"]["data"]
    assert first["settings"] == {"quickStart": True, "screensaverMinutes": 7}
    # The confirmation got lost: it's sent again.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=40))
    await hass.async_block_till_done()
    assert (await ws.receive_json())["event"]["data"] == first
    await report(client, webhook, device, [{**SETTINGS[0], "value": True}, *SETTINGS[1:]], applied=first["request"])
    await hass.async_block_till_done()
    assert not entry.runtime_data.pending
    assert hass.states.get(switch).attributes["waiting_for_tablet"] is False


async def test_a_newer_change_isnt_cleared_by_an_older_confirmation(hass, fleet):
    client, webhook, ws, device, entry = fleet
    switch = entity(hass, "switch", device, "quickStart")
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    old = (await ws.receive_json())["event"]["data"]["request"]
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    await report(client, webhook, device, [{**SETTINGS[0], "value": True}], applied=old)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "off"
    assert entry.runtime_data.pending[device].settings == {"quickStart": False}


async def test_turning_management_off(hass, fleet):
    client, webhook, _, device, entry = fleet
    switch = entity(hass, "switch", device, "quickStart")
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await report(client, webhook, device, [], managed=False)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "unavailable"
    assert not entry.runtime_data.pending
    await report(client, webhook, device)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "off"


async def test_pairing_with_one_tablet_off(hass, fleet, hass_ws_client):
    client, webhook, ws, a, entry = fleet
    hook_b = await register(client, device_id="def")
    await hass.async_block_till_done()
    b = device_of(hass, "def")
    with pytest.raises(ServiceValidationError):  # neither lets HA pair it yet
        await hass.services.async_call("lighthamgr", "pair_intercom", {}, blocking=True)
    kitchen, hall = {"id": "A", "key": "aa", "paired": []}, {"id": "B", "key": "bb", "paired": []}
    await report(client, webhook, a, intercom=kitchen)
    await report(client, hook_b, b, intercom=hall, name="Hall")
    await hass.async_block_till_done()
    on_a, on_b = entity(hass, "switch", a, f"pair_{b}"), entity(hass, "switch", b, f"pair_{a}")
    assert hass.states.get(on_a).state == hass.states.get(on_b).state == "off"
    await hass.services.async_call("lighthamgr", "pair_intercom", {}, blocking=True)
    sent = (await ws.receive_json())["event"]["data"]
    assert sent["pair"] == [{"id": "B", "name": "Hall", "key": "bb"}]
    await report(client, webhook, a, intercom={**kitchen, "paired": ["B"]}, applied=sent["request"])
    await hass.async_block_till_done()
    assert (hass.states.get(on_a).state, hass.states.get(on_a).attributes["waiting_for_tablet"]) == ("on", True)  # the hall is off
    ws_b = await connect(hass, hass_ws_client, hook_b)
    await report(client, hook_b, b, intercom=hall, name="Hall")
    await hass.async_block_till_done()
    sent = (await ws_b.receive_json())["event"]["data"]
    assert sent["pair"] == [{"id": "A", "name": "Kitchen", "key": "aa"}]
    await report(client, hook_b, b, intercom={**hall, "paired": ["A"]}, applied=sent["request"], name="Hall")
    await hass.async_block_till_done()
    assert (hass.states.get(on_b).state, hass.states.get(on_b).attributes["waiting_for_tablet"]) == ("on", False)
    await hass.services.async_call("lighthamgr", "pair_intercom", {}, blocking=True)
    assert not entry.runtime_data.pending  # already paired: left alone
    await hass.services.async_call("switch", "turn_off", {"entity_id": on_b}, blocking=True)
    assert (await ws.receive_json())["event"]["data"]["unpair"] == ["B"]
    assert (await ws_b.receive_json())["event"]["data"]["unpair"] == ["A"]


async def test_another_user_cant_report_for_a_tablet(hass, fleet):
    _, _, _, device, entry = fleet
    hass.bus.async_fire("lightha_settings", {"device_id": device, "managed": True, "name": "Fake", "settings": [], "intercom": {"id": "A", "key": "evil", "paired": []}}, context=Context(user_id="someone-else"))
    await hass.async_block_till_done()
    assert entry.runtime_data.tablets[device].name == "Kitchen"


async def test_only_lightha_tablets_count(hass, fleet):
    client, _, _, _, entry = fleet
    webhook = await register(client, "Home Assistant", "phone")
    await hass.async_block_till_done()
    await report(client, webhook, device_of(hass, "phone"))
    await report(client, webhook, "made-up")
    await hass.async_block_till_done()
    assert len(entry.runtime_data.tablets) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


def github_calls(aioclient_mock, url):
    return sum(str(c[1]) == url for c in aioclient_mock.mock_calls)


async def test_a_tablet_updates_through_home_assistant(hass, fleet, aioclient_mock, hass_client_no_auth):
    client, webhook, ws, device, _ = fleet
    assert entity(hass, "update", device, "update") is None  # 0.14.0 can't
    await report(client, webhook, device, [*SETTINGS, {**FROM_HA, "value": False}])
    await hass.async_block_till_done(wait_background_tasks=True)
    update = entity(hass, "update", device, "update")
    state = hass.states.get(update)
    assert (state.state, state.attributes["installed_version"], state.attributes["latest_version"]) == ("on", "0.14.0", "0.15.0")
    with pytest.raises(HomeAssistantError):  # the tablet still gets them from GitHub
        await hass.services.async_call("update", "install", {"entity_id": update}, blocking=True)
    await report(client, webhook, device, [*SETTINGS, FROM_HA])
    await hass.async_block_till_done()
    assert github_calls(aioclient_mock, APK_URL) == 0
    await hass.services.async_call("update", "install", {"entity_id": update}, blocking=True)
    sent = (await ws.receive_json())["event"]["data"]
    assert sent["update"] is True
    assert hass.states.get(update).attributes["in_progress"] is True
    # What the tablet does next. Only signed in, and Home Assistant downloads the APK just once.
    for path in ("update", "update/0.15.0.apk"):
        assert (await (await hass_client_no_auth()).get(f"/api/lighthamgr/{path}")).status == 401
    assert await (await client.get("/api/lighthamgr/update")).json() == {"version": "0.15.0"}
    for _ in range(2):
        r = await client.get("/api/lighthamgr/update/0.15.0.apk")
        assert (r.status, await r.read(), r.content_length) == (200, APK, len(APK))
    assert github_calls(aioclient_mock, APK_URL) == 1
    assert (await client.get("/api/lighthamgr/update/0.14.0.apk")).status == 410
    await report(client, webhook, device, [*SETTINGS, FROM_HA], applied=sent["request"], update="installing 0.15.0")
    await hass.async_block_till_done()
    state = hass.states.get(update)
    assert (state.state, state.attributes["in_progress"], state.attributes["tablet_status"]) == ("on", False, "installing 0.15.0")
    await report(client, webhook, device, [*SETTINGS, FROM_HA], version="0.15.0")
    await hass.async_block_till_done()
    assert hass.states.get(update).state == "off"


async def test_the_update_button_works_only_while_there_is_an_update(hass, fleet):
    client, webhook, ws, device, _ = fleet
    off = [*SETTINGS, {**FROM_HA, "value": False}]
    on = [*SETTINGS, FROM_HA]

    async def state(settings, **kwargs):
        await report(client, webhook, device, settings, **kwargs)
        await hass.async_block_till_done(wait_background_tasks=True)
        return hass.states.get(entity(hass, "button", device, "install_update")).state

    assert await state(off) == "unavailable"  # it gets them from GitHub
    for version in ("0.15.0", "0.16.0", ""):
        assert await state(on, version=version) == "unavailable"
    assert await state(on) == "unknown"  # never pressed
    button = entity(hass, "button", device, "install_update")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    sent = (await ws.receive_json())["event"]["data"]
    assert sent["update"] is True
    assert hass.states.get(button).state == "unavailable"  # on its way
    assert await state(on, applied=sent["request"], update="downloading") == "unavailable"
    assert await state(on, update="failed: timeout") != "unavailable"  # can be tried again
    assert await state(on, version="0.15.0") == "unavailable"


async def test_an_update_waits_for_a_tablet_thats_off(hass, fleet, hass_ws_client):
    client, webhook, ws, device, entry = fleet
    await report(client, webhook, device, [*SETTINGS, FROM_HA])
    await hass.async_block_till_done(wait_background_tasks=True)
    await ws.close()
    await hass.async_block_till_done()
    await hass.services.async_call("update", "install", {"entity_id": entity(hass, "update", device, "update")}, blocking=True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    ws = await connect(hass, hass_ws_client, webhook)
    await report(client, webhook, device, [*SETTINGS, FROM_HA])
    await hass.async_block_till_done()
    assert (await ws.receive_json())["event"]["data"]["update"] is True


async def test_a_bad_download_never_reaches_a_tablet(hass, fleet, aioclient_mock):
    client, webhook, _, device, entry = fleet
    await report(client, webhook, device, [*SETTINGS, FROM_HA])
    await hass.async_block_till_done(wait_background_tasks=True)
    aioclient_mock.clear_requests()
    aioclient_mock.get(APK_URL, content=b"something else")
    with pytest.raises(HomeAssistantError, match="checksum"):
        await hass.services.async_call("update", "install", {"entity_id": entity(hass, "update", device, "update")}, blocking=True)
    assert not entry.runtime_data.pending
    assert (await client.get("/api/lighthamgr/update/0.15.0.apk")).status == 503
    # GitHub down: the version already found stays.
    aioclient_mock.clear_requests()
    aioclient_mock.get(LATEST, status=500)
    await entry.runtime_data.check_releases()
    assert entry.runtime_data.releases.version == "0.15.0"
