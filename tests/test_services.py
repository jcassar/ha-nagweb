"""The actions: what each sends to the Nagios Web UI, and what is refused before anything is sent."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.nagweb.const import DOMAIN

from .conftest import COMMAND_URL, STATUS_URL

SERVER = "nagios_nagios_test"


def commands(aioclient_mock: AiohttpClientMocker) -> list[dict[str, Any]]:
    return [data for method, url, data, _h in aioclient_mock.mock_calls if str(url) == COMMAND_URL]


async def call(hass: HomeAssistant, service: str, **data: Any) -> None:
    await hass.services.async_call(DOMAIN, service, data, blocking=True)


async def test_services_registered(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    assert set(hass.services.async_services_for_domain(DOMAIN)) == {
        "recheck",
        "acknowledge",
        "remove_acknowledgement",
        "schedule_downtime",
        "enable_notifications",
        "disable_notifications",
    }


async def test_recheck(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_api: AiohttpClientMocker
) -> None:
    """A service, and a host with all its services; two entities of one service send one command."""
    await call(
        hass,
        "recheck",
        entity_id=["binary_sensor.nas_disk_srv", "sensor.nas_disk_srv_state"],
    )
    assert commands(mock_api) == [{"op": "recheck", "host": "nas", "service": "Disk /srv"}]
    await call(hass, "recheck", entity_id="sensor.nas_state", all_services=True)
    assert commands(mock_api)[1:] == [
        {"op": "recheck", "host": "nas", "service": ""},
        {"op": "recheck_services", "host": "nas", "service": ""},
    ]
    # the status was read again after the commands
    assert sum(1 for _m, url, _d, _h in mock_api.mock_calls if str(url) == STATUS_URL) >= 2


async def test_acknowledge(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_api: AiohttpClientMocker
) -> None:
    await call(hass, "acknowledge", entity_id="binary_sensor.garage_cam_problem", comment="unplugged")
    assert commands(mock_api) == [
        {
            "op": "ack",
            "host": "garage-cam",
            "service": "",
            "comment": "unplugged",
            "sticky": True,
            "notify": False,
            "persistent": False,
        }
    ]
    await call(hass, "remove_acknowledgement", entity_id="binary_sensor.garage_cam_problem")
    assert commands(mock_api)[-1] == {"op": "unack", "host": "garage-cam", "service": ""}


async def test_downtime(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_api: AiohttpClientMocker
) -> None:
    start = datetime(2030, 3, 1, 22, 0, tzinfo=UTC)
    await call(
        hass,
        "schedule_downtime",
        entity_id="sensor.nas_state",
        comment="disk swap",
        duration=90,
        start=start.isoformat(),
        include_services=True,
    )
    assert commands(mock_api) == [
        {
            "op": "downtime",
            "host": "nas",
            "service": "",
            "comment": "disk swap",
            "duration": 90,
            "services": True,
            "start": int(start.timestamp()),
        }
    ]
    # a service's downtime never asks for "services"; no start means now
    await call(hass, "schedule_downtime", entity_id="binary_sensor.nas_ping", comment="x", duration=5,
               include_services=True)
    assert commands(mock_api)[-1] == {
        "op": "downtime", "host": "nas", "service": "PING", "comment": "x", "duration": 5, "services": False,
    }


async def test_notifications(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_api: AiohttpClientMocker
) -> None:
    await call(hass, "disable_notifications", entity_id="binary_sensor.nas_ping")
    await call(hass, "enable_notifications", entity_id="binary_sensor.nas_ping")
    assert [c["op"] for c in commands(mock_api)] == ["notify_off", "notify_on"]


async def test_refused_by_the_server(
    hass: HomeAssistant, setup_integration: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.post(COMMAND_URL, status=400, json={"error": "there is no problem to acknowledge"})
    with pytest.raises(HomeAssistantError, match="no problem to acknowledge"):
        await call(hass, "acknowledge", entity_id="binary_sensor.nas_ping", comment="x")


async def test_server_unreachable(
    hass: HomeAssistant, setup_integration: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.post(COMMAND_URL, status=502, text="Bad Gateway")
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "recheck", entity_id="binary_sensor.nas_ping")
    assert not isinstance(err.value, ServiceValidationError)


async def test_viewer_token(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: dict,
    config_entry: MockConfigEntry,
) -> None:
    """A viewer token reads, and its actions are refused before anything is sent."""
    status["token"]["role"] = "viewer"
    aioclient_mock.get(STATUS_URL, json=status)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "recheck", entity_id="binary_sensor.nas_ping")
    assert err.value.translation_key == "read_only_token"
    assert not commands(aioclient_mock)


@pytest.mark.parametrize(
    ("entity_id", "key"),
    [
        ("sensor.does_not_exist", "not_a_nagweb_entity"),
        (f"sensor.{SERVER}_host_problems", "not_a_host_or_service"),
    ],
)
async def test_bad_targets(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    mock_api: AiohttpClientMocker,
    entity_id: str,
    key: str,
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "recheck", entity_id=entity_id)
    assert err.value.translation_key == key
    assert not commands(mock_api)


async def test_unloaded_entry(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_api: AiohttpClientMocker
) -> None:
    await hass.config_entries.async_unload(setup_integration.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "recheck", entity_id="binary_sensor.nas_ping")
    assert err.value.translation_key == "not_loaded"


async def test_schema(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    import voluptuous as vol

    with pytest.raises(vol.Invalid):
        await call(hass, "acknowledge", entity_id="binary_sensor.nas_ping")  # no comment
    with pytest.raises(vol.Invalid):
        await call(hass, "schedule_downtime", entity_id="binary_sensor.nas_ping", comment="x", duration=0)
