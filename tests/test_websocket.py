"""The Nagios card's data feed (nagweb/subscribe) and the card's registration."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
from freezegun.api import FrozenDateTimeFactory

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.nagweb.const import CARD_URL, SCAN_INTERVAL
from custom_components.nagweb.frontend import CARD_FILE, async_register_card

from .conftest import URL, set_status


async def test_subscribe(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    aioclient_mock: AiohttpClientMocker,
    status: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The snapshot comes at once, again after each poll, and drops an unloaded server."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "nagweb/subscribe"})
    assert (await client.receive_json())["success"]
    event = (await client.receive_json())["event"]
    [server] = event["servers"]
    assert server["entry_id"] == setup_integration.entry_id
    assert server["url"] == URL
    assert server["can_command"] is True
    assert server["available"] is True
    assert server["counts"]["services"]["CRITICAL"] == 1
    assert [h["host"] for h in server["hosts"]] == ["garage-cam", "nas"]
    cam = server["hosts"][0]
    assert cam["entity"] == "binary_sensor.garage_cam_problem"
    assert cam["state_entity"] == "sensor.garage_cam_state"
    assert cam["address"] == "192.168.103.20"
    assert [(s["host"], s["service"]) for s in server["services"]] == [
        ("garage-cam", "RTSP"), ("nas", "Disk /srv"), ("nas", "PING"),
    ]  # fmt: skip
    rtsp = server["services"][0]
    assert rtsp["entity"] == "binary_sensor.garage_cam_rtsp"
    assert rtsp["host_problem"] is True
    assert rtsp["output"] == "CRITICAL - test output"

    # The next poll pushes the new states.
    status["services"][1].update(state="OK", problem=False, output="DISK OK")
    set_status(aioclient_mock, status)
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    disk = (await client.receive_json())["event"]["servers"][0]["services"][1]
    assert (disk["state"], disk["output"]) == ("OK", "DISK OK")

    # A failed poll: the last states, marked unavailable.
    set_status(aioclient_mock, exc=aiohttp.ClientConnectionError())
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    server = (await client.receive_json())["event"]["servers"][0]
    assert server["available"] is False
    assert server["services"][1]["output"] == "DISK OK"

    # Unloaded: no server left.
    assert await hass.config_entries.async_unload(setup_integration.entry_id)
    await hass.async_block_till_done()
    assert (await client.receive_json())["event"] == {"servers": []}


async def test_subscribe_without_servers(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> None:
    """Without a loaded server the feed says so (the card shows how to add one)."""
    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    assert await async_setup_component(hass, "nagweb", {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "nagweb/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"] == {"servers": []}


async def test_card_registration(hass: HomeAssistant) -> None:
    """The card's file is served and loaded in every dashboard, with the version in its URL."""
    assert CARD_FILE.is_file()
    hass.http = MagicMock(async_register_static_paths=AsyncMock())
    hass.config.components.add("frontend")
    with patch("homeassistant.components.frontend.add_extra_js_url") as add_js:
        await async_register_card(hass)
    [[paths], _] = hass.http.async_register_static_paths.call_args
    assert paths[0].url_path == CARD_URL
    assert paths[0].path == str(CARD_FILE)
    [[_, url], _] = add_js.call_args
    assert url.startswith(f"{CARD_URL}?v=")


async def test_card_not_registered_without_frontend(hass: HomeAssistant) -> None:
    """No web server or no frontend: nothing to register, and no error."""
    hass.http = None
    await async_register_card(hass)
    hass.http = MagicMock(async_register_static_paths=AsyncMock())
    assert "frontend" not in hass.config.components
    await async_register_card(hass)
    hass.http.async_register_static_paths.assert_not_called()
