"""Set-up, entities, updates, failures, hosts and services that come and go, unloading, diagnostics."""

from __future__ import annotations

import copy

import aiohttp
from freezegun.api import FrozenDateTimeFactory

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.nagweb import async_remove_config_entry_device
from custom_components.nagweb.const import CONF_CA_PEM, DOMAIN, SCAN_INTERVAL
from custom_components.nagweb.diagnostics import async_get_config_entry_diagnostics

from .conftest import TOKEN, entry_data, set_status

SERVER = "nagios_nagios_test"


def _entity(hass: HomeAssistant, platform: str, entry: MockConfigEntry, host: str, service: str, key: str) -> str:
    """The entity_id of one of our entities, by its unique_id."""
    uid = "|".join((entry.entry_id, host, service, key))
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, uid)
    assert entity_id, uid
    return entity_id


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_setup_and_entities(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    """Every host and service gets its entities; the server its counts."""
    entry = setup_integration
    assert entry.state is ConfigEntryState.LOADED

    assert hass.states.get("binary_sensor.garage_cam_problem").state == STATE_ON
    assert hass.states.get("binary_sensor.nas_problem").state == STATE_OFF
    assert hass.states.get("sensor.garage_cam_state").state == "down"
    nas = hass.states.get("sensor.nas_state")
    assert nas.state == "up"
    assert nas.attributes["alias"] == "nas alias" and nas.attributes["address"] == "192.168.103.20"

    disk = hass.states.get("binary_sensor.nas_disk_srv")
    assert disk.state == STATE_ON
    assert disk.attributes["device_class"] == "problem" and disk.attributes["state"] == "WARNING"
    assert hass.states.get("sensor.nas_disk_srv_state").state == "warning"
    assert hass.states.get("binary_sensor.nas_ping").state == STATE_OFF
    assert hass.states.get("sensor.nas_ping_state").state == "ok"
    rtsp = hass.states.get("binary_sensor.garage_cam_rtsp")
    assert rtsp.state == STATE_ON and rtsp.attributes["handled"] is True

    assert hass.states.get(f"sensor.{SERVER}_host_problems").state == "1"
    assert hass.states.get(f"sensor.{SERVER}_unhandled_host_problems").state == "1"
    assert hass.states.get(f"sensor.{SERVER}_service_problems").state == "2"
    assert hass.states.get(f"sensor.{SERVER}_unhandled_service_problems").state == "1"
    assert hass.states.get(f"sensor.{SERVER}_services_critical").state == "1"
    assert hass.states.get(f"sensor.{SERVER}_services_warning").state == "1"
    assert hass.states.get(f"sensor.{SERVER}_services_unknown").state == "0"
    assert hass.states.get(f"sensor.{SERVER}_hosts").state == "2"
    assert hass.states.get(f"sensor.{SERVER}_services").state == "3"
    assert hass.states.get(f"binary_sensor.{SERVER}_status_not_updating").state == STATE_OFF

    # the output sensors exist but are off by default
    ent_reg = er.async_get(hass)
    out = _entity(hass, "sensor", entry, "nas", "Disk /srv", "output")
    assert ent_reg.async_get(out).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(out) is None

    # one device per host, under the server's
    dev_reg = dr.async_get(hass)
    server = dev_reg.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
    assert server and server.sw_version == "1.3.0"
    nas_dev = dev_reg.async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}|nas")})
    assert nas_dev.via_device_id == server.id and nas_dev.name == "nas"
    assert nas_dev.configuration_url == "https://nagios.test/nagios4/host?name=nas"


async def test_output_sensor_when_enabled(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{config_entry.entry_id}|nas|Disk /srv|output",
        config_entry=config_entry,
        suggested_object_id="nas_disk_srv_output",
        disabled_by=None,
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nas_disk_srv_output").state == "WARNING - test output"


async def test_unload(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(setup_integration.entry_id)
    await hass.async_block_till_done()
    assert setup_integration.state is ConfigEntryState.NOT_LOADED


async def test_setup_auth_failure_starts_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    aioclient_mock.get(f"{config_entry.data['url']}/api/v1/status", status=401, json={})
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


async def test_setup_not_ready(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    aioclient_mock.get(f"{config_entry.data['url']}/api/v1/status", exc=aiohttp.ClientConnectionError())
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_bad_stored_ca(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=entry_data(**{CONF_CA_PEM: "garbage"}))
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_update_failure_and_recovery(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    status: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failed poll makes the entities unavailable; the next good one brings them back."""
    set_status(aioclient_mock, exc=aiohttp.ClientConnectionError())
    await _tick(hass, freezer)
    assert hass.states.get("binary_sensor.nas_disk_srv").state == STATE_UNAVAILABLE
    assert hass.states.get(f"sensor.{SERVER}_host_problems").state == STATE_UNAVAILABLE

    status["services"][1].update(state="OK", problem=False)
    set_status(aioclient_mock, status)
    await _tick(hass, freezer)
    assert hass.states.get("binary_sensor.nas_disk_srv").state == STATE_OFF
    assert hass.states.get("sensor.nas_disk_srv_state").state == "ok"


async def test_update_auth_failure(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A token revoked while running starts re-authentication."""
    set_status(aioclient_mock, status=401, json={"error": "a valid API token is required"})
    await _tick(hass, freezer)
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == SOURCE_REAUTH for f in flows)


async def test_stale_status(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    status: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    status["stale"] = True
    set_status(aioclient_mock, status)
    await _tick(hass, freezer)
    assert hass.states.get(f"binary_sensor.{SERVER}_status_not_updating").state == STATE_ON


async def test_hosts_and_services_come_and_go(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    status: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A new host or service gets entities at the next poll; one Nagios drops loses its entities and device."""
    entry = setup_integration
    dev_reg = dr.async_get(hass)
    new = copy.deepcopy(status)
    new["hosts"].append(dict(status["hosts"][1], host="printer", alias="Printer"))
    new["services"].append(dict(status["services"][2], host="printer", service="Web UI"))
    new["hosts"] = [h for h in new["hosts"] if h["host"] != "garage-cam"]
    new["services"] = [s for s in new["services"] if s["host"] != "garage-cam" and s["service"] != "PING"]
    set_status(aioclient_mock, new)
    await _tick(hass, freezer)

    assert hass.states.get("binary_sensor.printer_problem").state == STATE_OFF
    assert hass.states.get("sensor.printer_web_ui_state").state == "ok"
    assert hass.states.get("binary_sensor.garage_cam_problem") is None
    assert hass.states.get("binary_sensor.nas_ping") is None
    assert dev_reg.async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}|garage-cam")}) is None
    assert dev_reg.async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}|printer")}) is not None

    # PING comes back: a new entity again
    set_status(aioclient_mock, status)
    await _tick(hass, freezer)
    assert hass.states.get("binary_sensor.nas_ping").state == STATE_OFF


async def test_error_status_removes_nothing(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    status: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    """When the server cannot read Nagios's files, the hosts are not taken for gone."""
    broken = dict(status, hosts=[], services=[], error="Nagios's status file was not found")
    set_status(aioclient_mock, broken)
    await _tick(hass, freezer)
    assert hass.states.get(f"binary_sensor.{SERVER}_status_not_updating").state == STATE_ON
    assert hass.states.get("binary_sensor.nas_problem").state == STATE_UNAVAILABLE
    dev_reg = dr.async_get(hass)
    assert dev_reg.async_get_device(identifiers={(DOMAIN, f"{setup_integration.entry_id}|nas")})


async def test_remove_device(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    """Only a host Nagios no longer lists may be deleted by hand."""
    entry = setup_integration
    dev_reg = dr.async_get(hass)
    server = dev_reg.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
    nas = dev_reg.async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}|nas")})
    old = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"{entry.entry_id}|old-host")}
    )
    assert not await async_remove_config_entry_device(hass, entry, server)
    assert not await async_remove_config_entry_device(hass, entry, nas)
    assert await async_remove_config_entry_device(hass, entry, old)


async def test_diagnostics(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_integration)
    assert diag["entry"]["api_token"] == "**REDACTED**"
    assert TOKEN not in str(diag)
    assert diag["server"]["hosts"] == 2 and diag["server"]["services"] == 3
    assert diag["server"]["token_role"] == "operator"


async def test_yaml_is_not_supported(hass: HomeAssistant) -> None:
    """The integration is set up from the UI only; an empty YAML block is harmless."""
    assert await async_setup_component(hass, DOMAIN, {})


async def test_no_deprecated_via_device(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    """Recent Home Assistant refuses DeviceInfo's via_device: the hosts are linked through the registry instead."""
    from custom_components.nagweb.entity import host_device, server_device

    coordinator = setup_integration.runtime_data
    assert "via_device" not in dict(host_device(coordinator, "nas"))
    assert "via_device" not in dict(server_device(coordinator))
    dev_reg = dr.async_get(hass)
    server = dev_reg.async_get_device(identifiers={(DOMAIN, setup_integration.entry_id)})
    for host in ("nas", "garage-cam"):
        dev = dev_reg.async_get_device(identifiers={(DOMAIN, f"{setup_integration.entry_id}|{host}")})
        assert dev.via_device_id == server.id
