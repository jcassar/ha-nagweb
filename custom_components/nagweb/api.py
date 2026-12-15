"""A small client for the nagweb token API (/api/v1/): nagweb-api, or the Nagios Web UI 1.3 or later."""

from __future__ import annotations

import asyncio
import ssl
from typing import Any

import aiohttp

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=15)


class NagwebError(Exception):
    """Any failure talking to the Nagios Web UI."""


class NagwebConnectionError(NagwebError):
    """The server could not be reached or did not answer as the Nagios Web UI."""


class NagwebSSLError(NagwebConnectionError):
    """The server's certificate was refused."""


class NagwebHostNotAllowedError(NagwebConnectionError):
    """The Nagios Web UI does not answer to the name or address in the URL (its Host allowlist)."""


class NagwebAuthError(NagwebError):
    """The API token was refused."""


class NagwebCommandError(NagwebError):
    """The Nagios Web UI refused a command; the message says why."""


def normalize_url(url: str) -> str:
    """The base URL without a trailing slash, for example https://192.168.103.52/nagios4."""
    return url.strip().rstrip("/")


def build_ssl(verify: bool, ca_pem: str | None) -> ssl.SSLContext | bool:
    """What aiohttp's ssl= takes: False (no verification), a context trusting ca_pem, or True (the system CAs).

    Blocking (it reads the system CA store): run it in the executor. Raises ValueError for an unusable PEM.
    """
    if not verify:
        return False
    if not ca_pem or not ca_pem.strip():
        return True
    try:
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cadata=ca_pem.strip())
    except (ssl.SSLError, ValueError) as err:
        raise ValueError(str(err)) from err
    return ctx


class NagwebClient:
    """Reads /api/v1/status and posts /api/v1/command with a bearer token."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        token: str,
        ssl_param: ssl.SSLContext | bool = True,
    ) -> None:
        self._session = session
        self._url = normalize_url(url)
        self._token = token
        self._ssl = ssl_param

    @property
    def url(self) -> str:
        """The base URL."""
        return self._url

    async def _request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> tuple[int, Any]:
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        try:
            async with self._session.request(
                method,
                f"{self._url}{path}",
                headers=headers,
                json=body,
                ssl=self._ssl,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
            ) as resp:
                if resp.status == 421:
                    raise NagwebHostNotAllowedError(
                        "the Nagios Web UI does not answer to this name or address"
                    )
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = None
                return resp.status, data
        except aiohttp.ClientConnectorCertificateError as err:
            raise NagwebSSLError(str(err)) from err
        except aiohttp.ClientSSLError as err:
            raise NagwebSSLError(str(err)) from err
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise NagwebConnectionError(str(err) or type(err).__name__) from err

    async def async_get_status(self) -> dict[str, Any]:
        """The whole status: engine, counts, hosts and services."""
        status, data = await self._request("GET", "/api/v1/status")
        if status == 401:
            raise NagwebAuthError("the API token was refused")
        if status != 200 or not isinstance(data, dict) or "hosts" not in data:
            raise NagwebConnectionError(
                f"unexpected answer (HTTP {status}): is this nagweb-api, or the Nagios Web UI 1.3 or later?"
            )
        return data

    async def async_command(self, body: dict[str, Any]) -> str:
        """Sends one command; returns the server's message."""
        status, data = await self._request("POST", "/api/v1/command", body)
        if status == 401:
            raise NagwebAuthError("the API token was refused")
        error = data.get("error") if isinstance(data, dict) else None
        if status == 200 and isinstance(data, dict) and data.get("ok"):
            return str(data.get("message", ""))
        if status in (400, 403) and error:
            raise NagwebCommandError(str(error))
        raise NagwebConnectionError(f"unexpected answer (HTTP {status})")
