"""The config flow: set-up, errors, re-authentication, reconfiguration."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.nagweb.api import NagwebSSLError, build_ssl
from custom_components.nagweb.const import CONF_CA_PEM, DOMAIN

from .conftest import STATUS_URL, TOKEN, URL, set_status


def make_ca_pem() -> str:
    """A self-signed CA certificate, as the Nagios Web UI's ca.pem."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "nagweb test CA")])
    now = datetime.now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode()


USER_INPUT = {CONF_URL: URL + "/", CONF_API_TOKEN: TOKEN, CONF_VERIFY_SSL: True, CONF_CA_PEM: ""}


async def _start(hass: HomeAssistant) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


async def test_user_flow(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    """A good URL and token make the entry; the URL loses its trailing slash."""
    result = await _start(hass)
    with patch("custom_components.nagweb.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Nagios (nagios.test)"
    assert result["data"] == {CONF_URL: URL, CONF_API_TOKEN: TOKEN, CONF_VERIFY_SSL: True, CONF_CA_PEM: ""}
    assert result["result"].unique_id == URL.lower()
    # the token goes as a bearer header
    _method, _url, _data, headers = mock_api.mock_calls[-1]
    assert headers["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status": 401, "json": {"error": "a valid API token is required"}}, "invalid_auth"),
        ({"status": 421, "json": {"error": "refused: unknown Host"}}, "host_not_allowed"),
        ({"exc": aiohttp.ClientConnectionError()}, "cannot_connect"),
        ({"exc": TimeoutError()}, "cannot_connect"),
        ({"status": 200, "text": "<html>not the API</html>"}, "cannot_connect"),
        ({"status": 404, "text": "not found"}, "cannot_connect"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: dict, answer: dict, error: str
) -> None:
    """Each failure shows its error; fixing it then creates the entry."""
    aioclient_mock.get(STATUS_URL, **answer)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    set_status(aioclient_mock, status)
    with patch("custom_components.nagweb.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_ssl_error(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    """A refused certificate says so."""
    result = await _start(hass)
    with patch(
        "custom_components.nagweb.config_flow.NagwebClient.async_get_status",
        side_effect=NagwebSSLError("certificate verify failed"),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["errors"] == {"base": "ssl_error"}


async def test_unexpected_error(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    result = await _start(hass)
    with patch(
        "custom_components.nagweb.config_flow.NagwebClient.async_get_status",
        side_effect=RuntimeError("boom"),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["errors"] == {"base": "unknown"}


async def test_invalid_url_and_ca(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_URL: "ftp://nagios.test"}
    )
    assert result["errors"] == {CONF_URL: "invalid_url"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_CA_PEM: "not a certificate"}
    )
    assert result["errors"] == {CONF_CA_PEM: "invalid_ca"}


async def test_ca_pem_accepted(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    """A real CA certificate is accepted and stored."""
    pem = make_ca_pem()
    result = await _start(hass)
    with patch("custom_components.nagweb.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**USER_INPUT, CONF_CA_PEM: "\n" + pem + "\n"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_CA_PEM] == pem.strip()


def test_build_ssl() -> None:
    assert build_ssl(False, "anything") is False
    assert build_ssl(True, "") is True
    ctx = build_ssl(True, make_ca_pem())
    assert ctx not in (True, False)
    assert ctx.check_hostname
    with pytest.raises(ValueError):
        build_ssl(True, "-----BEGIN CERTIFICATE-----\nbad\n-----END CERTIFICATE-----")


async def test_already_configured(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: dict, config_entry: MockConfigEntry
) -> None:
    """A refused token asks for a new one; a good one is stored."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    aioclient_mock.get(STATUS_URL, status=401, json={"error": "a valid API token is required"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: "nagweb_still-wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    set_status(aioclient_mock, status)
    with patch("custom_components.nagweb.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_TOKEN: "nagweb_new-token"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_API_TOKEN] == "nagweb_new-token"


async def test_reconfigure(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: dict, config_entry: MockConfigEntry
) -> None:
    """A new address is checked and stored, with the same token."""
    config_entry.add_to_hass(hass)
    new_url = "https://nagios.lan/nagios4"
    aioclient_mock.get(f"{new_url}/api/v1/status", json=status)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    with patch("custom_components.nagweb.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_URL: new_url, CONF_VERIFY_SSL: False, CONF_CA_PEM: ""}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_URL] == new_url
    assert config_entry.data[CONF_API_TOKEN] == TOKEN
    assert config_entry.data[CONF_VERIFY_SSL] is False
    assert config_entry.unique_id == new_url


async def test_reconfigure_errors_and_duplicate(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    other = MockConfigEntry(domain=DOMAIN, unique_id="https://other.test/nagios4", data={})
    other.add_to_hass(hass)
    aioclient_mock.get(STATUS_URL, exc=aiohttp.ClientConnectionError())
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: URL, CONF_VERIFY_SSL: True, CONF_CA_PEM: ""}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: "https://other.test/nagios4", CONF_VERIFY_SSL: True, CONF_CA_PEM: ""}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_new_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: dict, config_entry: MockConfigEntry
) -> None:
    """A token typed in reconfigure is checked against the server and replaces the stored one."""
    config_entry.add_to_hass(hass)
    aioclient_mock.get(STATUS_URL, json=status)
    result = await config_entry.start_reconfigure_flow(hass)
    token_key = next(k for k in result["data_schema"].schema if k == CONF_API_TOKEN)
    assert token_key.default() == ""  # the stored token is never put in the form
    with patch("custom_components.nagweb.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_URL: URL, CONF_VERIFY_SSL: True, CONF_CA_PEM: "", CONF_API_TOKEN: " nagweb_rotated "},
        )
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_API_TOKEN] == "nagweb_rotated"
    assert aioclient_mock.mock_calls[-1][3]["Authorization"] == "Bearer nagweb_rotated"
