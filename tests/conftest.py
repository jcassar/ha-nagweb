"""Fixtures: a Nagios Web UI answering on a mocked HTTP session."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
try:  # The newest test harness patches habluetooth.util.recover_adapter, which newer habluetooth releases dropped.
    import habluetooth.util as _habluetooth_util

    if not hasattr(_habluetooth_util, "recover_adapter"):  # pragma: no cover
        async def _recover_adapter(*args: Any, **kwargs: Any) -> bool:
            return False

        _habluetooth_util.recover_adapter = _recover_adapter
except ImportError:  # pragma: no cover
    pass
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.nagweb.const import CONF_CA_PEM, DOMAIN

URL = "https://nagios.test/nagios4"
STATUS_URL = f"{URL}/api/v1/status"
COMMAND_URL = f"{URL}/api/v1/command"
TOKEN = "nagweb_test-token"


def _row(host: str, state: str, problem: bool, service: str = "", **kw: Any) -> dict[str, Any]:
    row = {
        "host": host,
        "state": state,
        "problem": problem,
        "handled": False,
        "hard": True,
        "attempt": 1,
        "max_attempts": 3,
        "output": f"{state} - test output",
        "long_output": "",
        "last_check": 1_900_000_000,
        "next_check": 1_900_000_300,
        "last_change": 1_899_990_000,
        "acked": False,
        "downtime": False,
        "notifications": True,
        "active_checks": True,
        "flapping": False,
    }
    if service:
        row["service"] = service
        row["host_problem"] = False
    else:
        row.update(alias=f"{host} alias", address="192.168.103.20", groups=["servers"])
    row.update(kw)
    return row


STATUS: dict[str, Any] = {
    "version": "1.3.0",
    "token": {"name": "homeassistant", "role": "operator"},
    "error": None,
    "stale": False,
    "status_time": 1_900_000_000,
    "program_start": 1_899_000_000,
    "counts": {
        "hosts": {"DOWN": 1, "UNREACHABLE": 0, "PENDING": 0, "UP": 1},
        "services": {"CRITICAL": 1, "UNKNOWN": 0, "WARNING": 1, "PENDING": 0, "OK": 1},
        "unhandled_hosts": 1,
        "unhandled_services": 1,
    },
    "hosts": [
        _row("garage-cam", "DOWN", True, alias="Garage camera"),
        _row("nas", "UP", False),
    ],
    "services": [
        _row("garage-cam", "CRITICAL", True, "RTSP", host_problem=True, handled=True),
        _row("nas", "WARNING", True, "Disk /srv"),
        _row("nas", "OK", False, "PING"),
    ],
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Loads custom_components/ in every test."""


@pytest.fixture
def status() -> dict[str, Any]:
    """A fresh copy of the server's status, to change in a test."""
    return copy.deepcopy(STATUS)


@pytest.fixture
def mock_api(aioclient_mock: AiohttpClientMocker, status: dict[str, Any]) -> AiohttpClientMocker:
    """The Nagios Web UI answering status and commands."""
    aioclient_mock.get(STATUS_URL, json=status)
    aioclient_mock.post(COMMAND_URL, json={"ok": True, "message": "Sent"})
    return aioclient_mock


def entry_data(**kw: Any) -> dict[str, Any]:
    data = {CONF_URL: URL, CONF_API_TOKEN: TOKEN, CONF_VERIFY_SSL: True, CONF_CA_PEM: ""}
    data.update(kw)
    return data


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """The entry for the mocked server (not added to hass yet)."""
    return MockConfigEntry(
        domain=DOMAIN, title="Nagios (nagios.test)", unique_id=URL.lower(), data=entry_data()
    )


@pytest.fixture
async def setup_integration(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> MockConfigEntry:
    """The integration set up against the mocked server."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry


def set_status(aioclient_mock: AiohttpClientMocker, body: dict[str, Any] | None = None, **kw: Any) -> None:
    """Replaces the server's answers (a status body, or kw such as exc= or status=)."""
    aioclient_mock.clear_requests()
    if body is not None:
        aioclient_mock.get(STATUS_URL, json=body)
    else:
        aioclient_mock.get(STATUS_URL, **kw)
    aioclient_mock.post(COMMAND_URL, json={"ok": True, "message": "Sent"})
